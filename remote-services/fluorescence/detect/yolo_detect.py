import os
from typing import List, Any
from PIL import Image
from sahi.predict import get_sliced_prediction, get_prediction, POSTPROCESS_NAME_TO_CLASS
from sahi.prediction import PredictionResult
from sahi.slicing import slice_image
from sahi import AutoDetectionModel
from configs.config import ConfigManager
from img_process.image_process import ImageProcessor
from ultralytics import YOLO
import requests
import time


def post_progress(callback_url, progress, stage, message, detail=None):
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
            timeout=2,
        )
    except Exception as e:
        print(f"进度回调失败: {e}")


def _prediction_score(pred):
    try:
        return float(pred.score.value)
    except Exception:
        return 0.0


def _prediction_class_id(pred):
    try:
        return int(pred.category.id)
    except Exception:
        return None


def _prediction_bbox(pred):
    x1, y1, x2, y2 = pred.bbox.to_voc_bbox()
    return float(x1), float(y1), float(x2), float(y2)


def _box_area(box):
    x1, y1, x2, y2 = box
    return max(0.0, x2 - x1) * max(0.0, y2 - y1)


def _intersection_area(a, b):
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    return max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)


def filter_contained_predictions(predictions):
    """
    SAHI/YOLO NMS mainly removes high-IoU duplicates. When a small box is fully
    inside a much larger box, IoU can still be low, so both boxes may survive.
    For fluorescence points, that pattern is almost always a duplicate around
    the same signal. Keep the higher-confidence prediction and remove the lower
    one when two boxes strongly contain each other.
    """
    if len(predictions) <= 1:
        return predictions

    containment_threshold = float(os.getenv("YOLO_CONTAINMENT_THRESHOLD", "0.9"))
    min_area_ratio = float(os.getenv("YOLO_CONTAINMENT_MIN_AREA_RATIO", "1.15"))
    class_agnostic = os.getenv("YOLO_CONTAINMENT_CLASS_AGNOSTIC", "true").lower() != "false"

    enriched = []
    for pred in predictions:
        box = _prediction_bbox(pred)
        area = _box_area(box)
        if area <= 0:
            continue
        enriched.append({
            "pred": pred,
            "box": box,
            "area": area,
            "score": _prediction_score(pred),
            "class_id": _prediction_class_id(pred),
        })

    kept = []
    removed = 0
    for item in sorted(enriched, key=lambda value: value["score"], reverse=True):
        duplicate = False
        for keep in kept:
            if not class_agnostic and item["class_id"] != keep["class_id"]:
                continue
            min_area = max(1e-6, min(item["area"], keep["area"]))
            max_area = max(item["area"], keep["area"])
            containment = _intersection_area(item["box"], keep["box"]) / min_area
            if containment >= containment_threshold and max_area / min_area >= min_area_ratio:
                duplicate = True
                removed += 1
                break
        if not duplicate:
            kept.append(item)

    if removed:
        print(f"包含框过滤移除 {removed} 个重复荧光点框")
    return [item["pred"] for item in kept]


def get_sliced_prediction_with_progress(
    image,
    detection_model=None,
    slice_height=None,
    slice_width=None,
    overlap_height_ratio=0.2,
    overlap_width_ratio=0.2,
    perform_standard_pred=True,
    postprocess_type="GREEDYNMM",
    postprocess_match_metric="IOS",
    postprocess_match_threshold=0.5,
    postprocess_class_agnostic=False,
    exclude_classes_by_name=None,
    exclude_classes_by_id=None,
    progress_callback_url=None,
    progress_start=0,
    progress_end=100,
    progress_stage="fluorescence_detection",
    progress_label="荧光点检测",
):
    durations_in_seconds = {}
    num_batch = 1
    time_start = time.time()
    slice_image_result = slice_image(
        image=image,
        slice_height=slice_height,
        slice_width=slice_width,
        overlap_height_ratio=overlap_height_ratio,
        overlap_width_ratio=overlap_width_ratio,
    )
    try:
        from sahi.models.ultralytics import UltralyticsDetectionModel
        if isinstance(detection_model, UltralyticsDetectionModel) and detection_model.is_obb:
            postprocess_type = "NMS"
    except Exception:
        pass

    num_slices = len(slice_image_result)
    durations_in_seconds["slice"] = time.time() - time_start
    postprocess = POSTPROCESS_NAME_TO_CLASS[postprocess_type](
        match_threshold=postprocess_match_threshold,
        match_metric=postprocess_match_metric,
        class_agnostic=postprocess_class_agnostic,
    )

    num_group = int(num_slices / num_batch)
    print(f"Performing prediction on {num_slices} slices.")
    post_progress(
        progress_callback_url,
        progress_start,
        progress_stage,
        f"{progress_label} 0/{num_slices}",
        {"current_tile": 0, "total_tiles": num_slices},
    )

    object_prediction_list = []
    for group_ind in range(num_group):
        image_ind = 0
        image_part = slice_image_result.images[group_ind * num_batch + image_ind]
        shift_amount = slice_image_result.starting_pixels[group_ind * num_batch + image_ind]
        prediction_result = get_prediction(
            image=image_part,
            detection_model=detection_model,
            shift_amount=shift_amount,
            full_shape=[
                slice_image_result.original_image_height,
                slice_image_result.original_image_width,
            ],
            exclude_classes_by_name=exclude_classes_by_name,
            exclude_classes_by_id=exclude_classes_by_id,
        )
        for object_prediction in prediction_result.object_prediction_list:
            if object_prediction:
                object_prediction_list.append(object_prediction.get_shifted_object_prediction())

        current_tile = group_ind + 1
        progress = progress_start + (progress_end - progress_start) * current_tile / max(num_group, 1)
        post_progress(
            progress_callback_url,
            progress,
            progress_stage,
            f"{progress_label} {current_tile}/{num_slices}",
            {"current_tile": current_tile, "total_tiles": num_slices},
        )

    if num_slices > 1 and perform_standard_pred:
        prediction_result = get_prediction(
            image=image,
            detection_model=detection_model,
            shift_amount=[0, 0],
            full_shape=[
                slice_image_result.original_image_height,
                slice_image_result.original_image_width,
            ],
            postprocess=None,
            exclude_classes_by_name=exclude_classes_by_name,
            exclude_classes_by_id=exclude_classes_by_id,
        )
        object_prediction_list.extend(prediction_result.object_prediction_list)

    if len(object_prediction_list) > 1:
        object_prediction_list = postprocess(object_prediction_list)
        object_prediction_list = filter_contained_predictions(object_prediction_list)
    durations_in_seconds["prediction"] = time.time() - time_start
    return PredictionResult(
        image=image,
        object_prediction_list=object_prediction_list,
        durations_in_seconds=durations_in_seconds,
    )


class YoloDetector:
    """YOLO检测器 - 负责模型加载和对象检测"""
    
    def __init__(self, config: ConfigManager):
        self.config = config
        self.detection_model = None
        self.detection_models = {}
        self.detection_rect_model = None
        self._load_model()
    
    def _load_model(self) -> None:
        """加载检测模型"""
        try:
            if not os.path.exists(self.config.model_path):
                print(f"警告: 荧光点检测模型文件不存在: {self.config.model_path}")
                return
            if not os.path.exists(self.config.model_rect_path):
                print(f"警告: 细胞检测模型文件不存在: {self.config.model_rect_path}")
                return
            self.detection_rect_model = YOLO(self.config.model_rect_path)
            self.detection_model = AutoDetectionModel.from_pretrained(
                model_type="ultralytics",
                model_path=self.config.model_path,
                confidence_threshold=self.config.confidence_threshold,
                device=self.config.device,
            )
            self.detection_models[str(self.config.model_path)] = self.detection_model
            print("模型加载成功")
        except Exception as e:
            print(f"模型加载失败: {e}")
            self.detection_model = None
            self.detection_rect_model = None
    
    def is_ready(self) -> bool:
        """检查模型是否已加载"""
        return self.detection_model is not None and self.detection_rect_model is not None
    
    def _get_detection_model(self, model_path=None):
        if not model_path or str(model_path) == str(self.config.model_path):
            return self.detection_model
        model_path = str(model_path)
        if model_path not in self.detection_models:
            if not os.path.exists(model_path):
                raise FileNotFoundError(f"荧光点模型不存在: {model_path}")
            self.detection_models[model_path] = AutoDetectionModel.from_pretrained(
                model_type="ultralytics",
                model_path=model_path,
                confidence_threshold=self.config.confidence_threshold,
                device=self.config.device,
            )
            print(f"已加载荧光点模型: {model_path}")
        return self.detection_models[model_path]

    def detect_objects(
        self,
        image: Image.Image,
        channels_to_remove: List[str],
        progress_callback_url=None,
        progress_start=60,
        progress_end=85,
        progress_label="荧光点检测",
        model_path=None,
        confidence_threshold=None,
    ) -> List[Any]:
        """对图像进行对象检测"""
        if not self.is_ready():
            raise RuntimeError("检测模型未加载")
        detection_model = self._get_detection_model(model_path)
        
        processed_img = ImageProcessor.rgb_filter(image, channels_to_remove)
        
        results = get_sliced_prediction_with_progress(
            processed_img,
            detection_model,
            slice_height=self.config.slice_height,
            slice_width=self.config.slice_width,
            overlap_height_ratio=self.config.overlap_height_ratio,
            overlap_width_ratio=self.config.overlap_width_ratio,
            progress_callback_url=progress_callback_url,
            progress_start=progress_start,
            progress_end=progress_end,
            progress_stage="fluorescence_detection",
            progress_label=progress_label,
        )
        
        predictions = results.object_prediction_list
        if confidence_threshold is not None:
            try:
                threshold = float(confidence_threshold)
                before = len(predictions)
                predictions = [pred for pred in predictions if _prediction_score(pred) >= threshold]
                removed = before - len(predictions)
                if removed:
                    print(f"荧光点置信度过滤阈值 {threshold:.2f}，移除 {removed} 个低分框")
            except Exception as exc:
                print(f"荧光点置信度过滤失败，沿用原结果: {exc}")
        return predictions

    def detect_cells(self, image: Image.Image) -> List[Any]:
        """对图像进行细胞检测"""
        if not self.is_ready():
            raise RuntimeError("检测模型未加载")
        
        results = self.detection_rect_model.predict(image, iou=0.3, conf=0.1, verbose=False, imgsz=960, max_det=500)
        print("yolo检测完成")
        return results
