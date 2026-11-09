from flask import Flask, request, jsonify
from flask_cors import CORS  # 跨域支持
import numpy as np
from PIL import Image, ImageDraw
from io import BytesIO
import requests
import rtree
from shapely.geometry import Polygon, box
from shapely.ops import unary_union
import concurrent.futures
from collections import defaultdict
import time
import logging
import os

# 导入荧光点强度分析器
from analyzers import FluorescenceIntensityAnalyzer

# 初始化Flask应用
app = Flask(__name__)
CORS(app)  # 允许跨域请求

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# 配置参数
BATCH_SIZE = 1000  # 批处理大小
REQUEST_TIMEOUT = 30  # 请求超时时间（秒）

# 确保必要的服务URL
CELL_DETECTION_URL = "http://localhost:5201/predict"
FLUORESCENCE_DETECTION_URL = "http://localhost:5202/imgRectDetect"

@app.route('/chromosomeDetectSupre', methods=['POST'])
def chromosome_detect_supre():
    """高效染色体检测接口，支持10万级细胞和荧光点"""
    # 1. 参数验证和初始化
    if 'image' not in request.files:
        return jsonify({"status": "error", "message": "Missing fields"}), 400
    
    start_time = time.time()
    files = request.files['image']
    data = request.form['data']
    
    logger.info(f"开始处理请求，数据大小: {files.content_length} bytes")
    
    # 保存文件副本用于并行处理
    file_content = files.read()
    files1 = BytesIO(file_content)
    files2 = BytesIO(file_content)
    
    # 2. 并行获取细胞和荧光点检测结果
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        # 提交细胞检测任务
        cell_future = executor.submit(
            detect_cells, 
            files1, 
            data
        )
        # 提交荧光点检测任务
        files2.seek(0)
        img = Image.open(files2)
        mask_future = executor.submit(
            detect_fluorescence_with_mask,
            img, 
            files2, 
            data
        )
        
        # 获取结果
        try:
            coordinates_cell = cell_future.result(timeout=REQUEST_TIMEOUT)
            fluorescene_rects, rect_labels = mask_future.result(timeout=REQUEST_TIMEOUT)
        except concurrent.futures.TimeoutError:
            logger.error("检测服务超时")
            return jsonify({"status": "error", "message": "Detection timeout"}), 408
        except Exception as e:
            logger.error(f"检测过程中出错: {str(e)}")
            return jsonify({"status": "error", "message": str(e)}), 500
    
    logger.info(f"细胞数量: {len(coordinates_cell)}, 荧光点数量: {len(fluorescene_rects)}")
    
    # 3. 高效合并重叠荧光点（使用R-tree空间索引）
    logger.info("开始合并重叠荧光点...")
    fluorescene_rects, rect_labels = merge_overlapping_fluorescence(
        fluorescene_rects, 
        rect_labels,
        overlap_threshold=0.6
    )
    logger.info(f"合并后荧光点数量: {len(fluorescene_rects)}")
    
    # 4. 批量匹配荧光点到细胞（使用空间索引和批处理）
    logger.info("开始匹配荧光点到细胞...")
    matches, fluorescene_polygons, merge_relations = match_fluorescence_to_cells_batch(
        coordinates_cell, 
        fluorescene_rects, 
        rect_labels
    )
    
    # 5. 合并共享荧光点的细胞
    logger.info("开始合并细胞...")
    filtered_coordinates, filter_matches, cell_groups = merge_cells_by_relations(
        coordinates_cell, 
        matches, 
        merge_relations
    )
    
    # 6. 计算荧光点强度并更新标签
    logger.info("开始计算荧光点强度...")
    img.seek(0)
    img_for_intensity = Image.open(img)
    
    # 创建强度分析器（使用均值计算器）
    intensity_analyzer = FluorescenceIntensityAnalyzer(calculator_type="mean")
    
    # 分析所有荧光点强度
    intensity_results = intensity_analyzer.analyze_fluorescence(
        img_for_intensity, 
        fluorescene_rects, 
        rect_labels
    )
    
    # 格式化荧光点标签，添加强度信息
    rect_labels_with_intensity = intensity_analyzer.format_labels_with_intensity(rect_labels)
    
    # 获取强度统计信息
    intensity_stats = intensity_analyzer.get_intensity_statistics()
    logger.info(f"荧光点强度统计: {intensity_stats}")
    
    # 7. 生成结果（细胞标签保持原样，荧光点标签带强度）
    filter_labels = []
    for i, match in enumerate(filter_matches):
        group_size = len(cell_groups.get(i, []))
        if group_size == 0:
            group_size = 1
        filter_labels.append(
            f"{match[0]}红点, {match[1]}绿点, {match[2]}黄点, 共{group_size}个细胞"
        )
    
    total_time = time.time() - start_time
    logger.info(f"总处理时间: {total_time:.2f}秒")
    
    return jsonify({
        "status": "success",
        "content": filtered_coordinates + fluorescene_polygons,
        "labels": filter_labels + rect_labels_with_intensity,
        "stats": {
            "cells": len(filtered_coordinates),
            "fluorescence": len(fluorescene_polygons),
            "processing_time": total_time,
            "intensity": intensity_stats
        }
    }), 200


def detect_cells(files, data):
    """细胞检测"""
    files.seek(0)
    res_polygon = requests.post(
        CELL_DETECTION_URL,
        files={'image': ('cell.jpg', files, 'image/jpeg')},
        data={'data': data},
        timeout=REQUEST_TIMEOUT
    )
    
    if res_polygon.status_code != 200:
        raise Exception(f"Cell detection failed: {res_polygon.status_code}")
    
    return res_polygon.json()['content']


def detect_fluorescence_with_mask(img, files, data):
    """创建掩码并检测荧光点"""
    # 1. 创建细胞区域掩码
    files.seek(0)
    img_array = np.array(img)
    print()
    # 获取细胞坐标
    temp_res = requests.post(
        CELL_DETECTION_URL,
        files={'file': files},
        data={'data': data},
        timeout=REQUEST_TIMEOUT
    )
    
    if temp_res.status_code != 200:
        raise Exception(f"Cell detection for mask failed: {temp_res.status_code}")
    
    coordinates_cell = temp_res.json()['content']
    
    # 使用NumPy创建掩码
    mask = np.zeros(img_array.shape[:2], dtype=np.uint8)
    
    for cell in coordinates_cell:
        # 将多边形转换为掩码
        polygon_points = np.array([(p['x'], p['y']) for p in cell], dtype=np.int32)
        
        # 尝试使用OpenCV加速
        try:
            import cv2
            cv2.fillPoly(mask, [polygon_points], 255)
        except ImportError:
            # 回退到PIL
            temp_mask = Image.new('L', (img_array.shape[1], img_array.shape[0]), 0)
            draw = ImageDraw.Draw(temp_mask)
            draw.polygon([tuple(p) for p in polygon_points], fill=255)
            mask_temp = np.array(temp_mask)
            mask = np.maximum(mask, mask_temp)
    
    # 应用掩码
    for c in range(3):  # RGB三个通道
        img_array[:, :, c] = img_array[:, :, c] * (mask > 0).astype(np.uint8)
    
    # 2. 检测荧光点
    masked_img = Image.fromarray(img_array)
    temp_file = BytesIO()
    masked_img.save(temp_file, format='PNG', optimize=True)
    temp_file.seek(0)
    print("到这里了")
    res_rect = requests.post(
        FLUORESCENCE_DETECTION_URL,
        files={'file': ('masked_image.png', temp_file)},
        data={'data': data},
        timeout=REQUEST_TIMEOUT
    )
    
    if res_rect.status_code != 200:
        raise Exception(f"Fluorescence detection failed: {res_rect.status_code}")
    
    data_rect = res_rect.json()
    fluorescene_rects = data_rect['content']
    rect_labels = ["红点" if label == 0 else "绿点" for label in data_rect["labels"]]
    
    return fluorescene_rects, rect_labels


def merge_overlapping_fluorescence(rects, labels, overlap_threshold=0.6):
    """高效合并重叠的红绿点为黄点，使用R-tree空间索引"""
    if len(rects) < 2:
        return rects, labels
    
    # 分离红点和绿点
    red_indices = [i for i, label in enumerate(labels) if label == "红点"]
    green_indices = [i for i, label in enumerate(labels) if label == "绿点"]
    
    if not red_indices or not green_indices:
        return rects, labels
    
    # 为绿点构建R-tree索引
    green_idx = rtree.index.Index()
    green_rects = {}
    
    for idx, rect_idx in enumerate(green_indices):
        rect = rects[rect_idx]
        x1, y1 = rect['startX'], rect['startY']
        x2, y1 = x1 + rect['width'], y1 + rect['height']
        green_idx.insert(idx, (x1, y1, x2, y1))
        green_rects[idx] = (rect_idx, rect)
    
    # 查找需要合并的红绿点对
    to_merge = set()
    new_yellow_rects = []
    
    # 批量处理红点
    for red_pos, rect_idx in enumerate(red_indices):
        red_rect = rects[rect_idx]
        x1, y1 = red_rect['startX'], red_rect['startY']
        x2, y1 = x1 + red_rect['width'], y1 + red_rect['height']
        
        # 使用R-tree快速查找可能重叠的绿点
        candidate_greens = list(green_idx.intersection((x1, y1, x2, y1)))
        
        for green_idx_num in candidate_greens:
            green_rect_idx, green_rect = green_rects[green_idx_num]
            
            # 快速边界检查
            if (x1 > green_rect['startX'] + green_rect['width'] or 
                green_rect['startX'] > x2 or
                y1 > green_rect['startY'] + green_rect['height'] or 
                green_rect['startY'] > y1):
                continue
            
            # 计算重叠比例
            x_overlap = max(0, min(x2, green_rect['startX'] + green_rect['width']) - 
                          max(x1, green_rect['startX']))
            y_overlap = max(0, min(y1 + red_rect['height'], 
                          green_rect['startY'] + green_rect['height']) - 
                          max(y1, green_rect['startY']))
            
            overlap_area = x_overlap * y_overlap
            min_area = min(red_rect['width'] * red_rect['height'],
                         green_rect['width'] * green_rect['height'])
            
            if overlap_area / min_area > overlap_threshold:
                # 合并为黄点
                new_startX = min(x1, green_rect['startX'])
                new_startY = min(y1, green_rect['startY'])
                new_width = max(x2, green_rect['startX'] + green_rect['width']) - new_startX
                new_height = max(y1 + red_rect['height'], 
                               green_rect['startY'] + green_rect['height']) - new_startY
                
                new_yellow_rects.append({
                    'startX': new_startX,
                    'startY': new_startY,
                    'width': new_width,
                    'height': new_height
                })
                
                to_merge.add(rect_idx)
                to_merge.add(green_rect_idx)
                break  # 一个红点最多合并一个绿点
    
    # 构建新的荧光点列表
    new_rects = []
    new_labels = []
    
    # 添加未合并的点
    for i, (rect, label) in enumerate(zip(rects, labels)):
        if i not in to_merge:
            new_rects.append(rect)
            new_labels.append(label)
    
    # 添加新的黄点
    for rect in new_yellow_rects:
        new_rects.append(rect)
        new_labels.append("黄点")
    
    return new_rects, new_labels


def build_cell_spatial_index(coordinates_cell, batch_size=1000):
    """批量构建细胞空间索引"""
    cell_idx = rtree.index.Index()
    cell_polygons = []
    
    # 分批处理，避免内存爆炸
    for i in range(0, len(coordinates_cell), batch_size):
        batch = coordinates_cell[i:i+batch_size]
        
        for batch_idx, cell in enumerate(batch):
            cell_id = i + batch_idx
            numeric_cell = [(p['x'], p['y']) for p in cell]
            poly = Polygon(numeric_cell)
            cell_polygons.append(poly)
            
            # 插入边界框
            bounds = poly.bounds
            cell_idx.insert(cell_id, bounds)
    
    return cell_idx, cell_polygons


def match_fluorescence_to_cells_batch(coordinates_cell, fluorescene_rects, rect_labels):
    """批量匹配荧光点到细胞，返回匹配结果和合并关系"""
    
    # 1. 构建细胞空间索引
    cell_idx, cell_polygons = build_cell_spatial_index(coordinates_cell)
    
    # 2. 初始化数据结构
    matches = defaultdict(lambda: [0, 0, 0])
    fluorescene_polygons = []
    merge_relations = []  # 记录需要合并的细胞关系
    
    # 荧光点类别到索引的映射
    label_to_idx = {"红点": 0, "绿点": 1, "黄点": 2}
    
    # 3. 批量处理荧光点
    for idx, (fluorescene, label) in enumerate(zip(fluorescene_rects, rect_labels)):
        if label not in label_to_idx:
            continue
        
        # 构建荧光点多边形
        x1, y1 = fluorescene["startX"], fluorescene["startY"]
        x2, y1 = x1 + fluorescene["width"], y1 + fluorescene["height"]
        y2 = y1 + fluorescene["height"]
        
        fluorescene_polygons.append([
            {'x': x1, 'y': y1},
            {'x': x2, 'y': y1},
            {'x': x2, 'y': y2},
            {'x': x1, 'y': y2}
        ])
        
        # 构建矩形多边形用于相交判断
        rect_poly = box(x1, y1, x2, y2)
        
        # 使用空间索引快速查找可能相交的细胞
        rect_bounds = rect_poly.bounds
        candidate_cells = list(cell_idx.intersection(rect_bounds))
        
        if not candidate_cells:
            continue
        
        # 精确判断相交的细胞
        intersected_cells = []
        for cell_id in candidate_cells:
            if cell_polygons[cell_id].intersects(rect_poly):
                intersected_cells.append(cell_id)
        
        if not intersected_cells:
            continue
        
        # 根据相交细胞数量处理
        if len(intersected_cells) == 1:
            # 单个细胞，直接计数
            cell_id = intersected_cells[0]
            matches[cell_id][label_to_idx[label]] += 1
        else:
            # 多个细胞共享荧光点，记录合并关系
            # 荧光点计数暂时分配给第一个细胞，后续合并时会重新分配
            primary_cell = intersected_cells[0]
            matches[primary_cell][label_to_idx[label]] += 1
            
            # 记录需要合并的细胞关系
            for other_cell in intersected_cells[1:]:
                merge_relations.append((primary_cell, other_cell))
    
    return matches, fluorescene_polygons, merge_relations


def merge_cells_by_relations(coordinates_cell, matches, merge_relations):
    """根据合并关系高效合并细胞"""
    
    # 1. 使用并查集管理合并关系
    parent = list(range(len(coordinates_cell)))
    
    def find(x):
        # 路径压缩
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    
    def union(x, y):
        root_x = find(x)
        root_y = find(y)
        if root_x != root_y:
            # 按秩合并（总是合并到较小的根）
            if root_x < root_y:
                parent[root_y] = root_x
                # 合并计数
                for i in range(3):
                    matches[root_x][i] += matches[root_y][i]
            else:
                parent[root_x] = root_y
                for i in range(3):
                    matches[root_y][i] += matches[root_x][i]
    
    # 2. 应用所有合并关系
    for cell1, cell2 in merge_relations:
        union(cell1, cell2)
    
    # 3. 分组细胞
    cell_groups = defaultdict(list)
    for i in range(len(coordinates_cell)):
        root = find(i)
        cell_groups[root].append(i)
    
    # 4. 合并多边形和计数
    filtered_coordinates = []
    filter_matches = []
    processed_roots = set()
    
    for root, group in cell_groups.items():
        if root in processed_roots:
            continue
        
        if len(group) == 1:
            # 无需合并
            cell_id = group[0]
            filtered_coordinates.append(coordinates_cell[cell_id])
            filter_matches.append(matches[cell_id])
        else:
            # 合并多个细胞
            # 合并多边形
            polygons_to_merge = []
            for cell_id in group:
                numeric_cell = [(p['x'], p['y']) for p in coordinates_cell[cell_id]]
                polygons_to_merge.append(Polygon(numeric_cell))
            
            merged_polygon = unary_union(polygons_to_merge)
            
            # 处理合并后的多边形
            if merged_polygon.geom_type == 'MultiPolygon':
                # 取面积最大的多边形
                largest = max(merged_polygon.geoms, key=lambda p: p.area)
                merged_coords = [{'x': x, 'y': y} for x, y in largest.exterior.coords]
            else:
                merged_coords = [{'x': x, 'y': y} for x, y in merged_polygon.exterior.coords]
            
            filtered_coordinates.append(merged_coords)
            filter_matches.append(matches[root])
        
        processed_roots.add(root)
    
    return filtered_coordinates, filter_matches, cell_groups


@app.route('/health', methods=['GET'])
def health_check():
    """健康检查接口"""
    return jsonify({"status": "healthy", "service": "chromosome_detect_supre"}), 200


if __name__ == '__main__':
    # 打印启动信息
    logger.info("启动染色体检测服务...")
    logger.info(f"细胞检测服务URL: {CELL_DETECTION_URL}")
    logger.info(f"荧光点检测服务URL: {FLUORESCENCE_DETECTION_URL}")
    
    # 启动Flask应用
    app.run(
        host='0.0.0.0',  # 允许外部访问
        port=5000,       # 端口号
        debug=True,      # 调试模式
        threaded=True    # 多线程支持
    )