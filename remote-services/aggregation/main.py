import io
import os
import json
import logging
import time
import numpy as np
import cv2
import requests
import networkx as nx
from flask import Flask, request, jsonify
from async_inference_tasks import register_inference_tasks
from shapely.geometry import Polygon, box, Point
from shapely.strtree import STRtree
from shapely.ops import unary_union
from PIL import Image

# 导入荧光点强度分析器
from analyzers import FluorescenceIntensityAnalyzer

# --- 配置日志 ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

app = Flask(__name__)

# --- 配置常量 ---
CELL_DETECTION_URL = os.getenv("DONET_CELL_DETECTION_URL", "http://localhost:5201/predict")
VGDONET_CELL_DETECTION_URL = os.getenv("VGDONET_CELL_DETECTION_URL", "http://localhost:15201/predict")
FLUORESCENCE_DETECTION_URL = "http://localhost:5202/imgRectDetect"
PROGRESS_CALLBACK_TIMEOUT = 2
SEGMENTATION_ONLY_MODES = {"segmentation_only", "single_only"}
FLUORESCENCE_ONLY_MODES = {"fluorescence_only"}
SEGMENTATION_MODEL_ALIASES = {
    "donet": "base-vgdonet-amodal",
    "legacy-donet": "base-vgdonet-amodal",
    "original": "base-vgdonet-amodal",
    "default": "base-vgdonet-amodal",
    "vgdonet": "base-vgdonet-amodal",
    "vgdonet-amodal": "base-vgdonet-amodal",
    "base-vgdonet-amodal": "base-vgdonet-amodal",
}
SEGMENTATION_MODEL_URLS = {
    "base-vgdonet-amodal": VGDONET_CELL_DETECTION_URL,
}


def normalize_segmentation_model_id(raw_model_id):
    raw = str(raw_model_id or "base-vgdonet-amodal").strip()
    return SEGMENTATION_MODEL_ALIASES.get(raw, raw or "base-vgdonet-amodal")


def parse_confidence_value(*values, default=None):
    for value in values:
        if value is None or value == "":
            continue
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            continue
        return max(0.0, min(1.0, parsed))
    return default


def report_progress(callback_url, progress, stage, message, detail=None):
    if not callback_url:
        return
    try:
        requests.post(
            callback_url,
            json={
                "status": "running",
                "progress": int(progress),
                "stage": stage,
                "message": message,
                "detail": detail or {},
            },
            timeout=PROGRESS_CALLBACK_TIMEOUT,
        )
    except Exception as e:
        logger.warning(f"进度回调失败: {e}")


class ExternalClient:
    """
    职责: 负责与外部微服务通信，处理网络请求的重试和基本错误捕捉。
    """
    
    @staticmethod
    def get_cell_coordinates(
        file_storage,
        data_field,
        progress_callback_url=None,
        segmentation_model_id="base-vgdonet-amodal",
        segmentation_confidence=None,
        diagnostics=None,
    ):
        """调用细胞检测服务"""
        file_storage.seek(0)
        try:
            selected_model_id = normalize_segmentation_model_id(segmentation_model_id)
            detection_url = SEGMENTATION_MODEL_URLS.get(selected_model_id, VGDONET_CELL_DETECTION_URL)
            data = {'data': data_field}
            if segmentation_confidence is not None:
                data.update({
                    'segmentationConfidence': str(segmentation_confidence),
                    'segmentation_confidence': str(segmentation_confidence),
                    'cellSegmentationConfidence': str(segmentation_confidence),
                    'cell_segmentation_confidence': str(segmentation_confidence),
                    'score_thresh': str(segmentation_confidence),
                    'confidence': str(segmentation_confidence),
                })
            if progress_callback_url:
                data.update({
                    'progress_callback_url': progress_callback_url,
                    'progress_start': '10',
                    'progress_end': '60',
                    'progress_stage': 'cell_segmentation',
                })
            logger.info(f"细胞分割模型: {selected_model_id}, URL: {detection_url}")
            res = requests.post(
                detection_url,
                files={'image': file_storage},
                data=data,
                timeout=(10, None)
            )
            if res.status_code == 200:
                result = res.json()
                if diagnostics is not None:
                    diagnostics.update(result.get('dark_background_filter', {}))
                return result.get('masks', [])
            raise RuntimeError(f"细胞分割服务返回HTTP {res.status_code}: {res.text[:500]}")
        except Exception as e:
            raise RuntimeError(f"细胞分割服务异常: {str(e) or type(e).__name__}") from e

    @staticmethod
    def get_fluorescence_rects(
        img_bytes_io,
        data_field,
        progress_callback_url=None,
        fluorescence_confidence=None,
        progress_start=60,
        progress_end=85,
    ):
        """调用荧光点检测服务"""
        img_bytes_io.seek(0)
        try:
            data = {'data': data_field}
            if fluorescence_confidence is not None:
                data.update({
                    'fluorescenceConfidence': str(fluorescence_confidence),
                    'fluorescence_confidence': str(fluorescence_confidence),
                    'fluorescenceScoreThreshold': str(fluorescence_confidence),
                    'fluorescence_score_threshold': str(fluorescence_confidence),
                    'score_thresh': str(fluorescence_confidence),
                    'confidence': str(fluorescence_confidence),
                })
            try:
                data_payload = json.loads(data_field)
            except Exception:
                data_payload = {}
            fluorescence_model_id = (
                data_payload.get('fluorescenceModelId')
                or data_payload.get('fluorescence_model_id')
            )
            if fluorescence_model_id:
                data['fluorescenceModelId'] = fluorescence_model_id
                data['fluorescence_model_id'] = fluorescence_model_id
            if progress_callback_url:
                data.update({
                    'progress_callback_url': progress_callback_url,
                    'progress_start': str(progress_start),
                    'progress_end': str(progress_end),
                    'progress_stage': 'fluorescence_detection',
                })
            res = requests.post(
                FLUORESCENCE_DETECTION_URL,
                files={'file': ('masked.png', img_bytes_io, 'image/png')},
                data=data,
                timeout=(10, None)
            )
            if res.status_code == 200:
                return res.json()
            raise RuntimeError(f"荧光点服务返回HTTP {res.status_code}: {res.text[:500]}")
        except Exception as e:
            raise RuntimeError(f"荧光点服务异常: {str(e) or type(e).__name__}") from e


class ImageProcessor:
    """
    职责: 处理图像的底层操作，包括解码、掩膜生成、位运算和编码。
    使用 OpenCV 以获得最高性能。
    """

    @staticmethod
    def create_masked_image_stream(file_storage, coordinates_cell):
        """
        生成只包含细胞区域的图像流
        :param file_storage: 原始上传文件
        :param coordinates_cell: 细胞坐标列表
        :return: BytesIO (PNG格式)
        """
        file_storage.seek(0)
        file_bytes = np.frombuffer(file_storage.read(), np.uint8)
        img = cv2.imdecode(file_bytes, cv2.IMREAD_COLOR)
        
        if img is None:
            raise ValueError("无法解码图像文件")

        # 创建纯黑背景
        mask = np.zeros(img.shape[:2], dtype=np.uint8)
        contours = []
        # 批量构建轮廓数据 (Numpy array 效率远高于 Python list loop)
        for mask_data in coordinates_cell:        # 第 1 层
            for ring in mask_data:                # 第 2 层
                pts = np.array([[p[0], p[1]] for p in ring], dtype=np.int32)
                contours.append(pts)

        # 极速填充多边形
        cv2.fillPoly(mask, contours, 255)
        # 应用掩膜
        masked_img = cv2.bitwise_and(img, img, mask=mask)
        # 编码回 BytesIO
        success, encoded_img = cv2.imencode('.png', masked_img)
        if not success:
            raise ValueError("图像编码失败")
        return io.BytesIO(encoded_img.tobytes())


class GeometryEngine:
    """
    职责: 处理所有几何计算、空间查询和逻辑合并。
    包含 IoU 计算、红绿合并逻辑、细胞聚合逻辑。
    """

    @staticmethod
    def calculate_iou(box1, box2):
        """计算两个矩形框的 Intersection over Union (或 min_area)"""
        ix1 = max(box1[0], box2[0])
        iy1 = max(box1[1], box2[1])
        ix2 = min(box1[2], box2[2])
        iy2 = min(box1[3], box2[3])
        
        if ix2 <= ix1 or iy2 <= iy1:
            return 0.0
            
        intersection = (ix2 - ix1) * (iy2 - iy1)
        area1 = (box1[2] - box1[0]) * (box1[3] - box1[1])
        area2 = (box2[2] - box2[0]) * (box2[3] - box2[1])
        min_area = min(area1, area2)
        
        if min_area == 0: return 0.0
        return intersection / min_area

    def merge_red_green_dots(self, raw_rects, raw_labels):
        """
        兼容旧红绿双类模型的空间合并逻辑。
        :return: (final_rects, final_types) -> type: 0红, 1绿, 2黄
        """
        # 转换数据结构为 Numpy Array 以提升性能
        rect_objs = np.array([[r['startX'], r['startY'], r['startX']+r['width'], r['startY']+r['height']] 
                              for r in raw_rects])
        
        red_indices = [i for i, label in enumerate(raw_labels) if label == 0]
        green_indices = [i for i, label in enumerate(raw_labels) if label != 0]
        
        # 为绿点构建空间索引树
        green_boxes_geom = [box(rect_objs[i][0], rect_objs[i][1], rect_objs[i][2], rect_objs[i][3]) 
                            for i in green_indices]
        green_tree = STRtree(green_boxes_geom) if green_boxes_geom else None
        
        merged_indices = set()
        final_rects = []
        final_types = []
        
        # 遍历红点，查询绿点树
        for r_idx in red_indices:
            if r_idx in merged_indices: continue
            
            r_geom = box(rect_objs[r_idx][0], rect_objs[r_idx][1], rect_objs[r_idx][2], rect_objs[r_idx][3])
            
            matched = False
            if green_tree:
                # 空间查询：返回可能相交的绿框索引
                candidates = green_tree.query(r_geom)
                for cand_idx in candidates:
                    real_g_idx = green_indices[cand_idx]
                    if real_g_idx in merged_indices: continue
                    
                    # 精确计算 IoU
                    if self.calculate_iou(rect_objs[r_idx], rect_objs[real_g_idx]) > 0.6:
                        # 合并为黄点
                        b1, b2 = rect_objs[r_idx], rect_objs[real_g_idx]
                        new_box = [min(b1[0], b2[0]), min(b1[1], b2[1]), max(b1[2], b2[2]), max(b1[3], b2[3])]
                        final_rects.append(new_box)
                        final_types.append(2) # 黄
                        
                        merged_indices.add(r_idx)
                        merged_indices.add(real_g_idx)
                        matched = True
                        break 
            
            if not matched:
                final_rects.append(rect_objs[r_idx].tolist())
                final_types.append(0) # 红
                
        # 添加未合并的绿点
        for g_idx in green_indices:
            if g_idx not in merged_indices:
                final_rects.append(rect_objs[g_idx].tolist())
                final_types.append(1) # 绿
                
        return final_rects, final_types

    def normalize_direct_fluorescence_dots(self, raw_rects, raw_labels):
        """
        方案 A：模型直接输出人工最终类别 red / green / yellow。
        不再把红绿重叠自动合成为黄点。
        """
        final_rects = []
        final_types = []
        for rect, label in zip(raw_rects, raw_labels):
            try:
                dot_type = int(label)
            except Exception:
                dot_type = 1
            dot_type = dot_type if dot_type in (0, 1, 2) else 1
            final_rects.append([
                rect['startX'],
                rect['startY'],
                rect['startX'] + rect['width'],
                rect['startY'] + rect['height'],
            ])
            final_types.append(dot_type)
        return final_rects, final_types

    def aggregate_cells_and_dots(self, coordinates_cell, final_rects, final_types, cell_mode="merge"):
        """
        将荧光点归属到细胞，并按 cell_mode 输出不同细胞集合。

        cell_mode:
        - merge: 合并重叠细胞，保持旧行为。
        - single_only: 只输出没有与其他细胞重叠的单独细胞。
        - overlap_no_merge_nearest: 只输出重叠细胞，但不合并；多细胞命中时按荧光点中心到细胞中心最近分配。
        """
        from shapely.geometry import box
        from shapely.ops import unary_union
        import networkx as nx

        valid_modes = {"merge", "single_only", "overlap_no_merge_nearest"}
        if cell_mode not in valid_modes:
            logger.warning(f"未知 cell_mode={cell_mode}, 回退到 merge")
            cell_mode = "merge"

        def normalize_cell_polygon(cell):
            try:
                ring = cell[0] if isinstance(cell, list) and len(cell) > 0 else []
                if not isinstance(ring, list) or len(ring) < 3:
                    return Polygon()
                if isinstance(ring[0], dict):
                    pts = [(p['x'], p['y']) for p in ring]
                else:
                    pts = [(p[0], p[1]) for p in ring]
                poly = Polygon(pts)
                if not poly.is_valid:
                    poly = poly.buffer(0)
                return poly if (poly.is_valid and not poly.is_empty and poly.area > 0) else Polygon()
            except Exception:
                return Polygon()

        def poly_to_dict_coords(poly_obj):
            return [{'x': float(x), 'y': float(y)} for x, y in poly_obj.exterior.coords]

        def raw_cell_coords(cell_index):
            raw = coordinates_cell[cell_index][0]
            if raw and isinstance(raw[0], dict):
                return [{'x': float(p['x']), 'y': float(p['y'])} for p in raw]
            return [{'x': float(p[0]), 'y': float(p[1])} for p in raw]

        def append_geometry(output_content, output_labels, geom, label):
            if geom.geom_type == 'Polygon':
                output_content.append(poly_to_dict_coords(geom))
                output_labels.append(label)
            elif geom.geom_type == 'MultiPolygon':
                for part in geom.geoms:
                    output_content.append(poly_to_dict_coords(part))
                    output_labels.append(label)
            else:
                parts = list(getattr(geom, 'geoms', []))
                if parts:
                    parts.sort(key=lambda g: g.area, reverse=True)
                    output_content.append(poly_to_dict_coords(parts[0]))
                    output_labels.append(label)

        shapely_polys = [normalize_cell_polygon(cell) for cell in coordinates_cell]
        valid_indices = [i for i, g in enumerate(shapely_polys) if not g.is_empty]
        if not valid_indices:
            return [], [], []

        tree = STRtree(shapely_polys)
        overlap_graph = nx.Graph()
        overlap_graph.add_nodes_from(valid_indices)

        # 先按细胞真实重叠关系建图；只接触边界但没有面积不算重叠。
        for i in valid_indices:
            for j in tree.query(shapely_polys[i]):
                if j <= i or shapely_polys[j].is_empty:
                    continue
                inter = shapely_polys[i].intersection(shapely_polys[j])
                if not inter.is_empty and inter.area > 1e-6:
                    overlap_graph.add_edge(i, j)

        overlap_components = [set(c) for c in nx.connected_components(overlap_graph)]
        overlapping_cells = set()
        single_cells = set()
        for component in overlap_components:
            if len(component) > 1:
                overlapping_cells.update(component)
            else:
                single_cells.update(component)

        if cell_mode == "single_only":
            retained_cells = single_cells
        elif cell_mode == "overlap_no_merge_nearest":
            retained_cells = set(valid_indices)
        else:
            retained_cells = set(valid_indices)

        cell_counts = {i: [0, 0, 0] for i in valid_indices}
        assigned_dot_indices = []
        AREA_RATIO_THRESH = 0.20

        for idx, r in enumerate(final_rects):
            rx1, ry1, rx2, ry2 = r
            rect_poly = box(rx1, ry1, rx2, ry2)
            rect_area = rect_poly.area if rect_poly.area > 0 else 1.0
            rect_center = Point((rx1 + rx2) / 2.0, (ry1 + ry2) / 2.0)

            candidates = []
            covered_cells = []
            for c_idx in tree.query(rect_poly):
                cell_poly = shapely_polys[c_idx]
                if cell_poly.is_empty:
                    continue
                inter = rect_poly.intersection(cell_poly)
                inter_area = inter.area if not inter.is_empty else 0.0
                if inter_area <= 0:
                    continue
                candidates.append((c_idx, inter_area))
                if (inter_area / rect_area) >= AREA_RATIO_THRESH:
                    covered_cells.append(c_idx)

            if cell_mode == "merge" and len(covered_cells) >= 2:
                base = covered_cells[0]
                for other in covered_cells[1:]:
                    overlap_graph.add_edge(base, other)

            if not candidates:
                continue

            if cell_mode == "single_only":
                retained_candidates = [
                    c for c in candidates
                    if c[0] in retained_cells and shapely_polys[c[0]].covers(rect_center)
                ]
                if not retained_candidates:
                    continue
                assigned_cell = max(retained_candidates, key=lambda item: item[1])[0]
            elif cell_mode == "overlap_no_merge_nearest":
                retained_candidates = [c for c in candidates if c[0] in retained_cells]
                if not retained_candidates:
                    continue
                assigned_cell = min(
                    retained_candidates,
                    key=lambda item: rect_center.distance(shapely_polys[item[0]].centroid)
                )[0]
            else:
                assigned_cell = max(candidates, key=lambda item: item[1])[0]
                if assigned_cell not in retained_cells:
                    continue

            t = final_types[idx]
            cell_counts[assigned_cell][t] += 1
            assigned_dot_indices.append(idx)

        output_content = []
        output_labels = []

        if cell_mode == "merge":
            for cluster in nx.connected_components(overlap_graph):
                indices = [i for i in cluster if i in retained_cells and not shapely_polys[i].is_empty]
                if not indices:
                    continue
                merged = unary_union([shapely_polys[i] for i in indices])
                t_counts = [0, 0, 0]
                for i in indices:
                    for k in range(3):
                        t_counts[k] += cell_counts[i][k]
                label_str = f"{t_counts[0]}红点, {t_counts[1]}绿点, {t_counts[2]}黄点, 共{len(indices)}个细胞"
                append_geometry(output_content, output_labels, merged, label_str)
            return output_content, output_labels, assigned_dot_indices

        for i in sorted(retained_cells):
            if shapely_polys[i].is_empty:
                continue
            counts = cell_counts[i]
            label_str = f"{counts[0]}红点, {counts[1]}绿点, {counts[2]}黄点, 共1个细胞"
            output_content.append(raw_cell_coords(i))
            output_labels.append(label_str)

        return output_content, output_labels, assigned_dot_indices
    
# --- Web Layer (Controller) ---

@app.route('/chromosomeDetectSuper', methods=['POST'])
def chromosome_detect_super():
    if 'image' not in request.files or 'data' not in request.form:
        return jsonify({"status": "error", "message": "Missing fields"}), 400
    return process_inference(request.files['image'], request.form)


def process_inference(file, form):
    start_time = time.time()
    now_time = time.time()
    # 1. 校验请求
    data_field = form['data']
    try:
        data_payload = json.loads(data_field)
    except Exception:
        data_payload = {}
    cell_mode = (
        form.get('cellMode')
        or form.get('cellAssignmentMode')
        or data_payload.get('cellMode')
        or data_payload.get('cellAssignmentMode')
        or 'merge'
    )
    fluorescence_model_id = (
        form.get('fluorescenceModelId')
        or form.get('fluorescence_model_id')
        or data_payload.get('fluorescenceModelId')
        or data_payload.get('fluorescence_model_id')
    )
    segmentation_model_id = normalize_segmentation_model_id(
        form.get('segmentationModelId')
        or form.get('segmentation_model_id')
        or form.get('cellSegmentationModelId')
        or form.get('cell_segmentation_model_id')
        or data_payload.get('segmentationModelId')
        or data_payload.get('segmentation_model_id')
        or data_payload.get('cellSegmentationModelId')
        or data_payload.get('cell_segmentation_model_id')
    )
    data_payload['segmentationModelId'] = segmentation_model_id
    data_payload['segmentation_model_id'] = segmentation_model_id
    data_payload['cellSegmentationModelId'] = segmentation_model_id
    data_payload['cell_segmentation_model_id'] = segmentation_model_id
    segmentation_confidence = parse_confidence_value(
        form.get('segmentationConfidence'),
        form.get('segmentation_confidence'),
        form.get('cellSegmentationConfidence'),
        form.get('cell_segmentation_confidence'),
        data_payload.get('segmentationConfidence'),
        data_payload.get('segmentation_confidence'),
        data_payload.get('cellSegmentationConfidence'),
        data_payload.get('cell_segmentation_confidence'),
        default=None,
    )
    fluorescence_confidence = parse_confidence_value(
        form.get('fluorescenceConfidence'),
        form.get('fluorescence_confidence'),
        form.get('fluorescenceScoreThreshold'),
        form.get('fluorescence_score_threshold'),
        data_payload.get('fluorescenceConfidence'),
        data_payload.get('fluorescence_confidence'),
        data_payload.get('fluorescenceScoreThreshold'),
        data_payload.get('fluorescence_score_threshold'),
        default=None,
    )
    if fluorescence_model_id:
        data_payload['fluorescenceModelId'] = fluorescence_model_id
        data_payload['fluorescence_model_id'] = fluorescence_model_id
    if segmentation_confidence is not None:
        data_payload['segmentationConfidence'] = segmentation_confidence
        data_payload['segmentation_confidence'] = segmentation_confidence
        data_payload['cellSegmentationConfidence'] = segmentation_confidence
        data_payload['cell_segmentation_confidence'] = segmentation_confidence
    if fluorescence_confidence is not None:
        data_payload['fluorescenceConfidence'] = fluorescence_confidence
        data_payload['fluorescence_confidence'] = fluorescence_confidence
        data_payload['fluorescenceScoreThreshold'] = fluorescence_confidence
        data_payload['fluorescence_score_threshold'] = fluorescence_confidence
    if form.get('darkBackgroundFilter') is not None:
        data_payload['darkBackgroundFilter'] = form.get('darkBackgroundFilter')
    data_field = json.dumps(data_payload, ensure_ascii=False)
    progress_callback_url = (
        form.get('progress_callback_url')
        or data_payload.get('progress_callback_url')
    )
    try:
        if cell_mode in FLUORESCENCE_ONLY_MODES:
            report_progress(
                progress_callback_url,
                8,
                "fluorescence_detection",
                "仅荧光点模式：准备检测所选区域",
            )
            fluo_res = ExternalClient.get_fluorescence_rects(
                file,
                data_field,
                progress_callback_url,
                fluorescence_confidence,
                progress_start=10,
                progress_end=82,
            )
            if fluo_res is None:
                return jsonify({"status": "error", "message": "Fluorescence detection failed"}), 400

            geo_engine = GeometryEngine()
            final_rects, final_types = geo_engine.normalize_direct_fluorescence_dots(
                fluo_res.get('content', []),
                fluo_res.get('labels', []),
            )

            display_rects = final_rects
            display_types = final_types
            fluorescence_rects_for_analysis = [
                {
                    'startX': rect[0],
                    'startY': rect[1],
                    'width': rect[2] - rect[0],
                    'height': rect[3] - rect[1],
                }
                for rect in display_rects
            ]

            enable_intensity_display_str = form.get('enableIntensityDisplay', 'true')
            enable_intensity_display = str(enable_intensity_display_str).strip().lower() in ('1', 'true', 'yes', 'y', 'on')
            mode_str = form.get('intensityMode', 'simple_trim')
            font_path = form.get('fontPath')
            try:
                font_size_val = int(form.get('fontSize', '14'))
            except Exception:
                font_size_val = 14

            intensity_analyzer = FluorescenceIntensityAnalyzer(
                calculator_type="color",
                enable_intensity_display=enable_intensity_display,
                mode=mode_str,
                font_path=font_path,
                font_size=font_size_val,
            )
            file.seek(0)
            original_img = Image.open(file).convert('RGB')
            intensity_analyzer.analyze_fluorescence(
                original_img,
                fluorescence_rects_for_analysis,
                display_types,
            )
            fluo_labels_with_intensity = intensity_analyzer.format_labels_with_intensity(
                display_types,
                force_display=enable_intensity_display,
            )
            intensity_stats = intensity_analyzer.get_intensity_statistics()

            fluorescence_polygons = [
                [
                    {'x': float(rect[0]), 'y': float(rect[1])},
                    {'x': float(rect[2]), 'y': float(rect[1])},
                    {'x': float(rect[2]), 'y': float(rect[3])},
                    {'x': float(rect[0]), 'y': float(rect[3])},
                ]
                for rect in display_rects
            ]
            elapsed = time.time() - start_time
            report_progress(
                progress_callback_url,
                95,
                "format",
                "荧光点检测完成",
                {'cells': 0, 'fluorescence': len(display_rects)},
            )
            logger.info(
                "仅荧光点模式完成. 耗时: %.3f秒, 荧光点: %s",
                elapsed,
                len(display_rects),
            )
            return jsonify({
                "status": "success",
                "message": "Fluorescence detection completed without cell segmentation",
                "content": fluorescence_polygons,
                "labels": fluo_labels_with_intensity,
                "result_type": "fluorescence_only",
                "fluorescence_detected": True,
                "stats": {
                    "cells": 0,
                    "fluorescence": len(display_rects),
                    "cellMode": "fluorescence_only",
                    "fluorescenceModelId": fluorescence_model_id,
                    "fluorescenceConfidence": fluorescence_confidence,
                    "fluorescence_confidence": fluorescence_confidence,
                    "processing_time": elapsed,
                    "intensity": intensity_stats,
                },
            }), 200

        # 2. 获取细胞坐标 (调用外部服务)
        report_progress(
            progress_callback_url,
            9,
            "cell_segmentation",
            f"准备细胞分割（{segmentation_model_id}）",
        )
        dark_filter_stats = {}
        coordinates_cell = ExternalClient.get_cell_coordinates(
            file,
            data_field,
            progress_callback_url,
            segmentation_model_id,
            segmentation_confidence,
            diagnostics=dark_filter_stats,
        )
        if coordinates_cell is None:
            return jsonify({"status": "error", "message": "Cell detection failed"}), 400
        print(f'细胞坐标获取成功，共{time.time() - now_time}s')
        now_time = time.time()

        # 分割结果模式：只返回细胞轮廓，跳过掩膜、荧光点检测和强度分析。
        # 保留 single_only 作为兼容别名，避免旧版前端提交时请求失败。
        if cell_mode in SEGMENTATION_ONLY_MODES:
            elapsed = time.time() - start_time
            report_progress(
                progress_callback_url,
                95,
                "segmentation",
                "细胞分割完成，已跳过荧光点检测",
                {
                    "cells": len(coordinates_cell),
                    "fluorescence_detected": False,
                },
            )
            segmentation_labels = [
                "分割细胞（未检测荧光点），共1个细胞"
                for _ in coordinates_cell
            ]
            logger.info(
                "分割结果模式完成. 耗时: %.3f秒, 细胞: %s",
                elapsed,
                len(coordinates_cell),
            )
            return jsonify({
                "status": "success",
                "message": "Cell segmentation completed; fluorescence detection skipped",
                "content": coordinates_cell,
                "labels": segmentation_labels,
                "result_type": "segmentation_only",
                "fluorescence_detected": False,
                "stats": {
                    "cells": len(coordinates_cell),
                    "dark_background_filter": dark_filter_stats,
                    "cellMode": "segmentation_only",
                    "segmentationModelId": segmentation_model_id,
                    "cell_segmentation_model_id": segmentation_model_id,
                    "segmentationConfidence": segmentation_confidence,
                    "segmentation_confidence": segmentation_confidence,
                    "fluorescenceConfidence": fluorescence_confidence,
                    "fluorescence_confidence": fluorescence_confidence,
                    "processing_time": elapsed,
                    "fluorescence_detected": False,
                },
            }), 200

        # 3. 图像处理 (生成掩膜)
        report_progress(progress_callback_url, 60, "mask", "正在生成细胞掩膜")
        try:
            masked_img_io = ImageProcessor.create_masked_image_stream(file, coordinates_cell)
        except Exception as e:
            logger.error(f"Image processing error: {e}")
            return jsonify({"status": "error", "message": "Image processing failed"}), 500
        print(f'掩膜图像生成成功，共{time.time() - now_time}s')
        now_time = time.time()
        # 4. 获取荧光点 (调用外部服务)
        report_progress(progress_callback_url, 62, "fluorescence_detection", "准备荧光点检测")
        fluo_res = ExternalClient.get_fluorescence_rects(
            masked_img_io,
            data_field,
            progress_callback_url,
            fluorescence_confidence,
        )
        if fluo_res is None:
            return jsonify({"status": "error", "message": "Fluorescence detection failed"}), 400
        print(f'荧光点获取成功，共{time.time() - now_time}s')
        now_time = time.time()
        # 5. 核心分析 (合并点、匹配细胞)
        report_progress(progress_callback_url, 86, "aggregation", "正在归属细胞与荧光点")
        geo_engine = GeometryEngine()
        # 5.1 方案 A：荧光点模型直接输出红/绿/黄最终类别，不再按红绿重叠合黄。
        final_rects, final_types = geo_engine.normalize_direct_fluorescence_dots(
            fluo_res['content'], 
            fluo_res['labels']
        )
        print(f'荧光点类别整理成功，共{time.time() - now_time}s')
        now_time = time.time()
        # 5.2 聚合细胞与点
        report_progress(progress_callback_url, 88, "aggregation", "正在统计每个细胞的荧光点")
        merged_cells, merged_labels, assigned_dot_indices = geo_engine.aggregate_cells_and_dots(
            coordinates_cell, 
            final_rects, 
            final_types,
            cell_mode
        )
        display_rects = [final_rects[i] for i in assigned_dot_indices]
        display_types = [final_types[i] for i in assigned_dot_indices]
        print(f'聚合细胞与点成功，模式={cell_mode}，共{time.time() - now_time}s')
        now_time = time.time()
        # 6. 计算荧光点强度并格式化输出
        report_progress(progress_callback_url, 91, "intensity", "正在计算荧光点强度")
        logger.info("开始计算荧光点强度...")
        enable_intensity_display_str = form.get('enableIntensityDisplay', 'true')
        print('enable', enable_intensity_display_str)
        enable_intensity_display = str(enable_intensity_display_str).strip().lower() in ('1','true','yes','y','on')
        
        # 转换矩形为分析器需要的格式
        fluorescence_rects_for_analysis = []
        for r in display_rects:
            fluorescence_rects_for_analysis.append({
                'startX': r[0],
                'startY': r[1],
                'width': r[2] - r[0],
                'height': r[3] - r[1]
            })
        
        # 创建强度分析器
        mode_str = form.get('intensityMode', 'simple_trim')
        font_path = form.get('fontPath')
        font_size_str = form.get('fontSize', '14')
        try:
            font_size_val = int(font_size_str)
        except Exception:
            font_size_val = 14
        intensity_analyzer = FluorescenceIntensityAnalyzer(
            calculator_type="color",
            enable_intensity_display=enable_intensity_display,
            mode=mode_str,
            font_path=font_path,
            font_size=font_size_val
        )
                
        # 重新读取原始图像用于强度分析
        file.seek(0)
        original_img = Image.open(file)
        
        # 分析所有荧光点强度
        intensity_results = intensity_analyzer.analyze_fluorescence(
            original_img,
            fluorescence_rects_for_analysis,
            display_types
        )
        
        # 格式化荧光点标签，添加强度信息
        fluo_labels_with_intensity = intensity_analyzer.format_labels_with_intensity(display_types, force_display=enable_intensity_display)
        
        # 获取强度统计信息
        intensity_stats = intensity_analyzer.get_intensity_statistics()
        logger.info(f"荧光点强度统计: {intensity_stats}")
        
        # 转换矩形为多边形格式用于前端展示
        fluorescene_polygons = []
        
        for idx, r in enumerate(display_rects):
            poly = [
                {'x': float(r[0]), 'y': float(r[1])},
                {'x': float(r[2]), 'y': float(r[1])},
                {'x': float(r[2]), 'y': float(r[3])},
                {'x': float(r[0]), 'y': float(r[3])}
            ]
            fluorescene_polygons.append(poly)
        
        print(f'格式化输出成功，共{time.time() - now_time}s')
        report_progress(progress_callback_url, 95, "format", "正在格式化检测结果")
        now_time = time.time()
        elapsed = time.time() - start_time
        logger.info(f"处理完成. 耗时: {elapsed:.3f}s, 细胞组: {len(merged_cells)}, 荧光点: {len(final_rects)}")

        return jsonify({
            "status": "success",
            "content": merged_cells + fluorescene_polygons,
            "labels": merged_labels + fluo_labels_with_intensity,
            "stats": {
                "cells": len(merged_cells),
                "fluorescence": len(display_rects),
                "dark_background_filter": dark_filter_stats,
                "cellMode": cell_mode,
                "segmentationModelId": segmentation_model_id,
                "cell_segmentation_model_id": segmentation_model_id,
                "segmentationConfidence": segmentation_confidence,
                "segmentation_confidence": segmentation_confidence,
                "fluorescenceConfidence": fluorescence_confidence,
                "fluorescence_confidence": fluorescence_confidence,
                "processing_time": elapsed,
                "intensity": intensity_stats
            }
        }), 200

    except Exception as e:
        logger.exception("未知错误")
        return jsonify({"status": "error", "message": str(e)}), 500


inference_task_store = register_inference_tasks(app, process_inference)


if __name__ == '__main__':
    # 打印启动信息
    logger.info("启动染色体检测服务 (High Performance Mode)...")
    logger.info(f"DoNet细胞检测服务URL: {CELL_DETECTION_URL}")
    logger.info(f"VGDoNet细胞检测服务URL: {VGDONET_CELL_DETECTION_URL}")
    logger.info(f"荧光点检测服务URL: {FLUORESCENCE_DETECTION_URL}")
    
    # 启动Flask应用
    app.run(
        host='0.0.0.0',  # 允许外部访问
        port=5000,       # 端口号
        debug=False,
        use_reloader=False,      # 调试模式
        threaded=True    # 多线程支持
    )
