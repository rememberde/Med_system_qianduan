from __future__ import annotations
from feedback_training_progress import atomic_json, update_timing, event, yolo_callbacks
from feedback_auto_parameters import configure as configure_auto_parameters
from feedback_selection import split_samples, tag_bounds, run as run_selection

import json
import os
import shutil
import sys
import threading
import time
import traceback
import uuid
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Tuple

import requests
from PIL import Image, ImageDraw
from ultralytics import YOLO


CLASS_TO_ID = {"red": 0, "green": 1, "yellow": 2}
ID_TO_CLASS = {0: "red", 1: "green", 2: "yellow"}


@dataclass
class FeedbackConfig:
    share_dir: Path
    work_dir: Path
    qptiff_module_dir: Path
    default_base_model: Path
    default_rect_model: Path
    device: str
    qptiff_crop_url: str
    slice_size: int = 512
    overlap: float = 0.2


class FluorescenceFeedbackTrainer:
    """
    荧光点反馈训练管理器。

    只把用户修正后的具体荧光点框转为 YOLO 训练集；原始权重不会被覆盖。
    """

    def __init__(self, config):
        self.yolo_config = config
        self.config = FeedbackConfig(
            share_dir=Path(os.getenv("qptiff_share", "/home/xjm/share/upload")),
            work_dir=Path(os.getenv("FLUORESCENCE_FEEDBACK_DIR", "/home/xjm/project/yolo/feedback_training")),
            qptiff_module_dir=Path(os.getenv("QPTIFF_TILE_MODULE_DIR", "/home/xjm/project/qptiff/tiles/qptiff_tile")),
            default_base_model=Path(getattr(config, "model_path", "")),
            default_rect_model=Path(getattr(config, "model_rect_path", "")),
            device=os.getenv("YOLO_TRAIN_DEVICE", getattr(config, "device", "cuda:1")),
            qptiff_crop_url=os.getenv("QPTIFF_CROP_SERVICE_URL", "http://127.0.0.1:7001"),
        )
        self.config.work_dir.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.config.work_dir / "model_registry.json"
        self.jobs_dir = self.config.work_dir / "jobs"
        self.models_dir = self.config.work_dir / "models"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self.cancelled_jobs = set()
        self._lock = threading.Lock()
        self._ensure_registry()

    def _now(self) -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _cleanup_training_checkpoints(self, job_dir: Path) -> None:
        """Remove per-run weight files after the selected model is preserved."""
        weights_dir = job_dir / "runs" / "train" / "weights"
        try:
            resolved_job_dir = job_dir.resolve()
            resolved_weights_dir = weights_dir.resolve()
            resolved_weights_dir.relative_to(resolved_job_dir)
            if not resolved_weights_dir.is_dir():
                return

            for checkpoint in resolved_weights_dir.glob("*.pt"):
                if checkpoint.is_symlink() or not checkpoint.is_file():
                    continue
                checkpoint.unlink()
        except Exception as exc:
            # A cleanup failure must not turn a valid trained model into a failed job.
            print(f"[feedback-training] checkpoint cleanup warning for {job_dir}: {exc}", flush=True)

    def _ensure_registry(self) -> None:
        if self.registry_path.exists():
            return
        registry = {
            "active_model_id": "base-fluorescence",
            "models": [
                {
                    "id": "base-fluorescence",
                    "name": "原始荧光点模型",
                    "kind": "base",
                    "path": str(self.config.default_base_model),
                    "active": True,
                    "created_at": "",
                    "status": "ready",
                    "deletable": False,
                }
            ],
        }
        self._save_registry(registry)

    def _load_registry(self) -> Dict[str, Any]:
        self._ensure_registry()
        with self.registry_path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def _save_registry(self, registry: Dict[str, Any]) -> None:
        tmp = self.registry_path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(registry, fh, ensure_ascii=False, indent=2)
        tmp.replace(self.registry_path)

    def list_models(self) -> Dict[str, Any]:
        registry = self._load_registry()
        active_id = registry.get("active_model_id")
        models = []
        for item in registry.get("models", []):
            if item.get("deleted"):
                continue
            models.append({
                **item,
                "active": item.get("id") == active_id,
                "exists": Path(item.get("path", "")).exists(),
            })
        return {"status": "success", "models": models}

    def delete_model(self, model_id: str) -> Tuple[Dict[str, Any], int]:
        registry = self._load_registry()
        active_id = registry.get("active_model_id")
        for item in registry.get("models", []):
            if item.get("id") != model_id:
                continue
            if item.get("kind") == "base" or not item.get("deletable", True):
                return {"status": "error", "message": "原始模型不能删除"}, 400
            if model_id == active_id:
                return {"status": "error", "message": "当前启用模型不能删除"}, 400
            model_path = Path(item.get("path", ""))
            if model_path.exists() and self.models_dir in model_path.parents:
                model_path.unlink()
            item["deleted"] = True
            item["status"] = "deleted"
            self._save_registry(registry)
            return {"status": "success", "message": "模型已删除"}, 200
        return {"status": "error", "message": "模型不存在"}, 404

    def get_job(self, job_id: str) -> Tuple[Dict[str, Any], int]:
        with self._lock:
            job = self.jobs.get(job_id)
        if not job:
            job_file = self.jobs_dir / job_id / "job.json"
            if job_file.exists():
                with job_file.open("r", encoding="utf-8") as fh:
                    job = json.load(fh)
        if not job:
            return {"status": "error", "message": "训练任务不存在"}, 404
        return {"status": "success", "job": job}, 200

    def list_jobs(self) -> Dict[str, Any]:
        jobs: Dict[str, Dict[str, Any]] = {}
        for job_file in sorted(self.jobs_dir.glob("*/job.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                with job_file.open("r", encoding="utf-8") as fh:
                    job = json.load(fh)
                jobs[job.get("job_id") or job_file.parent.name] = job
            except Exception:
                continue
        with self._lock:
            jobs.update(self.jobs)
        ordered = sorted(
            jobs.values(),
            key=lambda item: item.get("updated_at") or item.get("created_at") or "",
            reverse=True,
        )
        return {"status": "success", "jobs": ordered[:30]}

    def pause_job(self, job_id: str) -> Tuple[Dict[str, Any], int]:
        data, status_code = self.get_job(job_id)
        if status_code != 200:
            return data, status_code
        job = data["job"]
        if job.get("status") not in {"queued", "running"}:
            return {"status": "error", "message": "只有进行中的任务可以暂停"}, 400
        with self._lock:
            self.cancelled_jobs.add(job_id)
            in_memory = job_id in self.jobs
        if in_memory:
            self._update_job(
                job_id,
                status="canceled",
                message="已请求暂停/取消；若 YOLO 正在训练，将在当前训练步骤结束后停止产出模型",
            )
            with self._lock:
                job = self.jobs[job_id]
        else:
            job["status"] = "canceled"
            job["message"] = "已暂停/取消"
            job["updated_at"] = self._now()
            self._write_job(job)
        return {"status": "success", "job": job}, 200

    def delete_job(self, job_id: str) -> Tuple[Dict[str, Any], int]:
        data, status_code = self.get_job(job_id)
        if status_code != 200:
            return data, status_code
        job = data["job"]
        if job.get("status") in {"queued", "running"}:
            return {"status": "error", "message": "进行中的任务请先暂停/取消后再删除"}, 409
        with self._lock:
            self.jobs.pop(job_id, None)
            self.cancelled_jobs.discard(job_id)
        job_dir = self.jobs_dir / job_id
        if job_dir.exists() and self.jobs_dir in job_dir.parents:
            shutil.rmtree(job_dir)
        return {"status": "success", "message": "训练任务已删除"}, 200

    def create_job(self, payload: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
        regions = payload.get("regions") or []
        annotations_count = sum(len(region.get("annotations") or []) for region in regions)
        min_boxes = max(1, int(payload.get("min_boxes") or 10))
        if annotations_count < min_boxes:
            return {
                "status": "error",
                "message": f"可训练荧光点框不足：{annotations_count}/{min_boxes}",
            }, 400
        if not payload.get("md5"):
            return {"status": "error", "message": "缺少 qptiff md5"}, 400

        base_model = self._resolve_model_path(payload.get("base_model_id"))
        if not base_model or not base_model.exists():
            return {"status": "error", "message": "基准权重不存在"}, 400

        job_id = uuid.uuid4().hex
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        job = {
            "job_id": job_id,
            "status": "queued",
            "progress": 0,
            "message": "等待训练",
            "created_at": self._now(),
            "updated_at": self._now(),
            "annotations_count": annotations_count,
            "base_model_id": payload.get("base_model_id") or "base-fluorescence",
            "job_dir": str(job_dir),
        }
        with self._lock:
            self.jobs[job_id] = job
        self._write_job(job)
        with (job_dir / "payload.json").open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)

        thread = threading.Thread(
            target=self._run_job,
            args=(job_id, payload, str(base_model)),
            daemon=True,
        )
        thread.start()
        return {"status": "success", "job": job}, 202

    def _resolve_model_path(self, model_id: str | None) -> Path | None:
        registry = self._load_registry()
        target_id = model_id or registry.get("active_model_id") or "base-fluorescence"
        for item in registry.get("models", []):
            if item.get("id") == target_id and not item.get("deleted"):
                return Path(item.get("path", ""))
        return None

    def _write_job(self, job: Dict[str, Any]) -> None:
        job_dir = Path(job["job_dir"])
        job_dir.mkdir(parents=True, exist_ok=True)
        atomic_json(job_dir / "job.json", job)

    def _update_job(self, job_id: str, **updates) -> None:
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return
            job.update(update_timing(job, updates))
            job["updated_at"] = self._now()
            self._write_job(job)

    def _is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self.cancelled_jobs or self.jobs.get(job_id, {}).get("status") == "canceled"

    def _stop_if_cancelled(self, job_id: str) -> None:
        if self._is_cancelled(job_id):
            raise RuntimeError("__JOB_CANCELED__")

    def _run_job(self, job_id: str, payload: Dict[str, Any], base_model_path: str) -> None:
        try:
            self._stop_if_cancelled(job_id)
            self._update_job(job_id, status="running", progress=5, message="正在生成训练切片")
            job_dir = self.jobs_dir / job_id
            dataset_dir, stats = self._build_dataset(job_dir, payload, lambda **data: self._update_job(job_id, **data))
            self._stop_if_cancelled(job_id)
            self._update_job(
                job_id,
                progress=35,
                message=f"训练集已生成：{stats['images']} 张图，{stats['boxes']} 个框",
                dataset_stats=stats,
            )
            if stats["boxes"] < int(payload.get("min_boxes") or 10):
                raise RuntimeError(f"有效训练框不足：{stats['boxes']}")

            batch = max(1, int(os.getenv("YOLO_FEEDBACK_BATCH", "8")))
            auto = configure_auto_parameters(dataset_dir, "yolo", batch, job_dir, payload.get("parameter_overrides"))
            payload = dict(payload, epochs=auto["epochs"], lr0=auto["lr0"], patience=auto["patience"], freeze=auto["freeze"])
            epochs = auto["epochs"]
            lr0 = float(payload.get("lr0") or 0.0005)
            patience = int(payload.get("patience") or 5)
            freeze = int(payload.get("freeze") or 10)
            imgsz = int(payload.get("slice_size") or self.config.slice_size)

            self._stop_if_cancelled(job_id)
            self._update_job(job_id, progress=35, phase="starting", message="正在启动训练")
            model = YOLO(base_model_path)
            yolo_callbacks(model, lambda **data: self._update_job(job_id, **data), lambda: self._stop_if_cancelled(job_id))
            train_project = job_dir / "runs"
            result = model.train(
                data=str(dataset_dir / "data.yaml"),
                epochs=epochs,
                imgsz=imgsz,
                batch=batch,
                optimizer=auto["optimizer"],
                device=self.config.device,
                project=str(train_project),
                name="train",
                exist_ok=True,
                patience=patience,
                lr0=lr0,
                freeze=freeze if freeze > 0 else None,
                workers=int(os.getenv("YOLO_FEEDBACK_WORKERS", "4")),
                cache=False,
                save_period=1,
            )
            self._stop_if_cancelled(job_id)
            self._update_job(job_id, progress=85, phase="evaluating", message="正在检查训练效果")
            weights_dir = train_project / "train" / "weights"
            candidates = sorted(str(p) for p in weights_dir.glob("*.pt") if p.is_file())
            if not candidates:
                raise RuntimeError("训练完成但没有找到输出权重")
            guard_yaml = Path(os.environ.get("YOLO_FEEDBACK_GUARD_YAML", str(Path(__file__).parent / "feedback_validation" / "data.yaml")))
            spec = dict(kind="yolo", base=str(base_model_path),
                        guard=dict(yaml=str(guard_yaml), imgsz=imgsz),
                        specialty=(dict(yaml=str(dataset_dir / "data.yaml"), imgsz=imgsz)
                                   if stats["specialty_available"] else None),
                        device=self.config.device, candidates=candidates, train_images=str(dataset_dir / "images" / "train"),
                        report=str(job_dir / "selection_report.json"))
            (job_dir / "selection_spec.json").write_text(json.dumps(spec), encoding="utf-8")
            # Keep the training model out of GPU memory while validating candidates.
            del model
            import torch
            if torch.cuda.is_available(): torch.cuda.empty_cache()
            report = run_selection(spec, stop_check=lambda: self._stop_if_cancelled(job_id),
                                   progress_callback=lambda **data: self._update_job(job_id, **data))
            self._update_job(job_id, progress=98, phase="finishing", message="正在保存训练结果")
            self._stop_if_cancelled(job_id)
            if not report["selected"]:
                self._cleanup_training_checkpoints(job_dir)
                self._update_job(job_id, status="success", progress=100,
                                 message="本次训练未获得足够改善，已保留原模型；可补充更多完整复核区域后重试",
                                 model_id=payload.get("base_model_id") or "base-fluorescence")
                return
            best_path = Path(report["selected"])

            model_id = f"fluorescence-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{job_id[:6]}"
            model_path = self.models_dir / f"{model_id}.pt"
            shutil.copy2(best_path, model_path)
            self._register_trained_model(model_id, model_path, payload, stats)
            self._cleanup_training_checkpoints(job_dir)
            self._update_job(
                job_id,
                status="success",
                progress=100,
                message="训练完成，已生成新模型",
                model_id=model_id,
                model_path=str(model_path),
                train_result=str(result),
            )
        except Exception as exc:
            if str(exc) == "__JOB_CANCELED__":
                self._update_job(
                    job_id,
                    status="canceled",
                    message="训练任务已暂停/取消，未生成新模型",
                )
                return
            self._update_job(
                job_id,
                status="error",
                progress=100,
                message=str(exc),
                traceback=traceback.format_exc(),
            )

    def _register_trained_model(self, model_id: str, model_path: Path, payload: Dict[str, Any], stats: Dict[str, Any]) -> None:
        registry = self._load_registry()
        registry.setdefault("models", []).append({
            "id": model_id,
            "name": f"荧光点后训练 {model_id}",
            "kind": "trained",
            "path": str(model_path),
            "created_at": self._now(),
            "status": "ready",
            "deletable": True,
            "base_model_id": payload.get("base_model_id") or "base-fluorescence",
            "stats": stats,
            "params": {
                "epochs": payload.get("epochs"),
                "lr0": payload.get("lr0"),
                "patience": payload.get("patience"),
                "freeze": payload.get("freeze"),
            },
        })
        self._save_registry(registry)

    def _load_image_service(self, md5: str):
        module_dir = self.config.qptiff_module_dir
        if str(module_dir) not in sys.path:
            sys.path.insert(0, str(module_dir))
        from modules.ImageServiceManager import ImageServiceManager

        ufs = str(md5)[:24]
        image_path = self.config.share_dir / f"{ufs}.qptiff"
        if not image_path.exists():
            raise FileNotFoundError(f"找不到 qptiff 文件: {image_path}")
        return ImageServiceManager.get_instance(str(image_path), use_hybrid=True, tile_size=self.config.slice_size)

    def _um_to_px_converter(self, image_service):
        img = image_service.image
        um_per_px = img.get_um_per_px()
        img_width, img_height = img.dimensions

        def point(x_um, y_um):
            return float(x_um) / um_per_px, img_height - float(y_um) / um_per_px

        def region(start_x, start_y, width, height):
            real_start_x = int(float(start_x) / um_per_px)
            real_width = max(1, int(float(width) / um_per_px))
            real_height = max(1, int(float(height) / um_per_px))
            real_start_y = img_height - int(float(start_y) / um_per_px) - real_height
            return real_start_x, real_start_y, real_width, real_height

        return point, region

    def _build_dataset(self, job_dir: Path, payload: Dict[str, Any], progress_callback=None) -> Tuple[Path, Dict[str, Any]]:
        dataset_dir = job_dir / "dataset"
        image_dir = dataset_dir / "images"
        label_dir = dataset_dir / "labels"
        for split in ("train", "val"):
            (image_dir / split).mkdir(parents=True, exist_ok=True)
            (label_dir / split).mkdir(parents=True, exist_ok=True)

        tile_size = int(payload.get("slice_size") or self.config.slice_size)
        overlap = float(payload.get("overlap") if payload.get("overlap") is not None else self.config.overlap)
        stride = max(64, int(tile_size * (1 - overlap)))
        all_samples = []
        total_boxes = 0

        for region_index, region in enumerate(payload.get("regions") or []):
            crop_bytes, _crop_meta = self._fetch_region_crop(payload["md5"], region)
            crop = Image.open(BytesIO(crop_bytes)).convert("RGB")
            # 训练标签必须以实际写入 YOLO 数据集的图片尺寸为基准。
            # qptiff 裁图服务会在响应头里返回裁剪尺寸；正常情况下它和 JPEG 实际尺寸一致。
            # 这里直接使用 PIL 打开的 crop.size，避免以后裁图边界/编码实现变化导致标签和图片错位。
            boxes = self._convert_annotations_for_crop(region, crop.width, crop.height)
            samples = self._slice_region(crop, boxes, tile_size, stride, region_index)
            tag_bounds(samples, region, crop)
            all_samples.extend(samples)
            if progress_callback:
                total = len(payload.get("regions") or [])
                progress_callback(**event("preparing",5+25*(region_index+1)/max(1,total),
                                          f"准备训练数据：{region_index+1}/{total} 个区域", completed_regions=region_index+1,total_regions=total))

        if not all_samples:
            raise RuntimeError("没有生成任何训练切片")

        train_samples, val_samples, specialty_available = split_samples(all_samples)
        split_samples_list = [("train", s) for s in train_samples] + [("val", s) for s in val_samples]

        for index, (split, sample) in enumerate(split_samples_list):
            image_name = f"{sample['name']}_{index:04d}.jpg"
            label_name = image_name.replace(".jpg", ".txt")
            sample["image"].save(image_dir / split / image_name, format="JPEG", quality=92)
            with (label_dir / split / label_name).open("w", encoding="utf-8") as fh:
                fh.write("\n".join(sample["labels"]))
            total_boxes += len(sample["labels"])

        data_yaml = dataset_dir / "data.yaml"
        data_yaml.write_text(
            "\n".join([
                f"path: {dataset_dir}",
                "train: images/train",
                "val: images/val",
                "names:",
                "  0: red",
                "  1: green",
                "  2: yellow",
            ]) + "\n",
            encoding="utf-8",
        )
        return dataset_dir, {
            "images": len(split_samples_list),
            "label_policy_version": 2,
            "annotation_scope": "all_visible",
            "specialty_available": specialty_available,
            "feedback_evaluation_role": "training_fit_not_independent_validation",
            "training_rule_version": 3,
            "unique_tiles": len(all_samples),
            "boxes": total_boxes,
            "tile_size": tile_size,
            "overlap": overlap,
        }

    def _fetch_region_crop(self, md5: str, region: Dict[str, Any]) -> Tuple[bytes, Dict[str, int]]:
        ufs = str(md5)[:24]
        qptiff_path = self.config.share_dir / f"{ufs}.qptiff"
        if not qptiff_path.exists():
            raise FileNotFoundError(f"找不到 qptiff 文件: {qptiff_path}")

        url = f"{self.config.qptiff_crop_url.rstrip('/')}/{ufs}/crop_region"
        response = requests.post(url, json=region, timeout=180)
        if response.status_code != 200:
            raise RuntimeError(f"qptiff 裁图失败: {response.status_code} {response.text[:500]}")
        return response.content, {
            "start_x": int(response.headers.get("X-Region-Start-X", 0)),
            "start_y": int(response.headers.get("X-Region-Start-Y", 0)),
            "width": int(response.headers.get("X-Region-Width", 1)),
            "height": int(response.headers.get("X-Region-Height", 1)),
        }

    def _convert_annotations_for_crop(self, region: Dict[str, Any], crop_width: int, crop_height: int):
        region_x = float(region.get("start_x", 0))
        region_y = float(region.get("start_y", 0))
        region_width_um = max(float(region.get("width", 1)), 1.0)
        region_height_um = max(float(region.get("height", 1)), 1.0)
        px_per_um_x = float(crop_width) / region_width_um
        px_per_um_y = float(crop_height) / region_height_um
        boxes = []

        for ann in region.get("annotations") or []:
            class_id = CLASS_TO_ID.get(str(ann.get("className", "")).lower())
            if class_id is None:
                continue
            extent = ann.get("extent") or []
            if len(extent) != 4:
                continue
            min_x_um, min_y_um, max_x_um, max_y_um = [float(value) for value in extent]
            x1 = (min(min_x_um, max_x_um) - region_x) * px_per_um_x
            x2 = (max(min_x_um, max_x_um) - region_x) * px_per_um_x
            # 前端/地图坐标系以左下角为起点，裁剪图像以左上角为起点，需要翻转 Y。
            y1 = (region_y + region_height_um - max(min_y_um, max_y_um)) * px_per_um_y
            y2 = (region_y + region_height_um - min(min_y_um, max_y_um)) * px_per_um_y
            x1 = max(0.0, min(float(crop_width), x1))
            x2 = max(0.0, min(float(crop_width), x2))
            y1 = max(0.0, min(float(crop_height), y1))
            y2 = max(0.0, min(float(crop_height), y2))
            if x2 - x1 < 1 or y2 - y1 < 1:
                continue
            boxes.append({
                "class_id": class_id,
                "source_id": ann.get("id"),
                "xyxy": [x1, y1, x2, y2],
            })
        return boxes

    def _convert_annotations(self, annotations: List[Dict[str, Any]], point_to_px, region_start_x: int, region_start_y: int):
        boxes = []
        for ann in annotations:
            class_id = CLASS_TO_ID.get(str(ann.get("className", "")).lower())
            if class_id is None:
                continue
            extent = ann.get("extent") or []
            if len(extent) != 4:
                continue
            min_x_um, min_y_um, max_x_um, max_y_um = extent
            p1 = point_to_px(min_x_um, min_y_um)
            p2 = point_to_px(max_x_um, max_y_um)
            x1, x2 = sorted([p1[0], p2[0]])
            y1, y2 = sorted([p1[1], p2[1]])
            x1 -= region_start_x
            x2 -= region_start_x
            y1 -= region_start_y
            y2 -= region_start_y
            if x2 - x1 < 1 or y2 - y1 < 1:
                continue
            boxes.append({
                "class_id": class_id,
                "source_id": ann.get("id"),
                "xyxy": [x1, y1, x2, y2],
            })
        return boxes

    def _slice_region(self, crop: Image.Image, boxes: List[Dict[str, Any]], tile_size: int, stride: int, region_index: int):
        width, height = crop.size
        xs = list(range(0, max(1, width - tile_size + 1), stride))
        ys = list(range(0, max(1, height - tile_size + 1), stride))
        if not xs or xs[-1] != max(0, width - tile_size):
            xs.append(max(0, width - tile_size))
        if not ys or ys[-1] != max(0, height - tile_size):
            ys.append(max(0, height - tile_size))

        samples = []
        negative_budget = max(2, len(boxes) // 5)
        negative_count = 0
        for ty in ys:
            for tx in xs:
                labels = []
                source_ids = []
                for box in boxes:
                    x1, y1, x2, y2 = box["xyxy"]
                    # Keep every visible box intersection, even when its center
                    # belongs to a neighbouring crop. Clamp to real image pixels
                    # before normalising to the padded tile dimensions.
                    clipped_x1 = max(tx, min(tx + tile_size, width, x1)) - tx
                    clipped_y1 = max(ty, min(ty + tile_size, height, y1)) - ty
                    clipped_x2 = max(tx, min(tx + tile_size, width, x2)) - tx
                    clipped_y2 = max(ty, min(ty + tile_size, height, y2)) - ty
                    if clipped_x2 - clipped_x1 < 1 or clipped_y2 - clipped_y1 < 1:
                        continue
                    bw = clipped_x2 - clipped_x1
                    bh = clipped_y2 - clipped_y1
                    bx = clipped_x1 + bw / 2
                    by = clipped_y1 + bh / 2
                    labels.append(
                        f"{box['class_id']} {bx / tile_size:.6f} {by / tile_size:.6f} {bw / tile_size:.6f} {bh / tile_size:.6f}"
                    )

                    source_ids.append(box.get("source_id"))

                if not labels:
                    if negative_count >= negative_budget:
                        continue
                    negative_count += 1

                tile = Image.new("RGB", (tile_size, tile_size), (0, 0, 0))
                region_tile = crop.crop((tx, ty, min(tx + tile_size, width), min(ty + tile_size, height)))
                tile.paste(region_tile, (0, 0))
                samples.append({
                    "name": f"r{region_index}_x{tx}_y{ty}",
                    "image": tile,
                    "labels": labels,
                    "source_ids": source_ids,
                })
        return samples
