import os, sys, time, traceback, json, threading, shutil, subprocess, uuid, re
from pathlib import Path
from datetime import datetime
from io import BytesIO

import gzip
import cv2
from dark_background_filter import resolve_reference, filter_candidates, as_bool
import numpy as np
import torch
import requests
from sahi_tile_merge import merge_tile_duplicates as merge_sahi_tile_duplicates
from PIL import Image
from feedback_training_progress import atomic_json, read_event, update_timing, event
from feedback_parameter_preview import preview as preview_feedback_parameters
from feedback_auto_parameters import configure as configure_auto_parameters
from feedback_selection import split_samples, tag_bounds
from flask import Flask, request, jsonify

ROOT = "/home/xjm/project/VGDoNet_migration/projects/VGDoNet"
D2_ROOT = "/home/xjm/project/VGDoNet_migration"
sys.path.insert(0, ROOT)
sys.path.insert(0, D2_ROOT)
os.chdir(ROOT)

from detectron2.config import get_cfg
from detectron2.engine import DefaultPredictor
from detectron2.structures import Boxes, Instances
from detectron2.modeling.postprocessing import detector_postprocess
from modeling.roi_heads import VGDROIHeads  # noqa

CONFIG_PATH = os.environ.get("VGDONET_CONFIG_PATH", f"{ROOT}/configs/local/donet_cell_0523_vgdonet_full.yaml")
WEIGHTS_PATH = os.environ.get("VGDONET_WEIGHTS_PATH", "/home/xjm/project/VGDoNet_migration/projects/VGDoNet/deployed_models/cell_dim_aug_20261017/model_inference.pth")
DEVICE = os.environ.get("VGDONET_DEVICE", "cuda" if torch.cuda.is_available() else "cpu")
INTERNAL_SCORE_THRESH = float(os.environ.get("VGDONET_INTERNAL_SCORE_THRESH", "0.05"))
DEFAULT_REQUEST_SCORE_THRESH = float(os.environ.get("VGDONET_SCORE_THRESH", "0.90"))
DETECTIONS_PER_IMAGE = int(os.environ.get("VGDONET_DETECTIONS_PER_IMAGE", "500"))
MASK_THRESH = float(os.environ.get("VGDONET_MASK_THRESH", "0.5"))
INFERENCE_TILE_SIZE = int(os.environ.get("VGDONET_TILE_SIZE", "512"))
INFERENCE_TILE_OVERLAP = float(os.environ.get("VGDONET_TILE_OVERLAP", "0.2"))
INFERENCE_TILE_MERGE_IOS = float(os.environ.get("VGDONET_TILE_MERGE_IOS", "0.6"))
WORK_DIR = Path(os.environ.get("SEGMENTATION_FEEDBACK_DIR", f"{ROOT}/feedback_training"))
QPTIFF_CROP_URL = os.environ.get("QPTIFF_CROP_SERVICE_URL", "http://127.0.0.1:7001")
SHARE_DIR = Path(os.environ.get("qptiff_share", "/home/xjm/share/upload"))

app = Flask(__name__)
predictors = {}
predictor_lock = threading.Lock()


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def registry_path():
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    return WORK_DIR / "model_registry.json"


def ensure_registry():
    p = registry_path()
    if p.exists():
        return
    save_registry({
        "active_model_id": "base-vgdonet-amodal",
        "models": [{
            "id": "base-vgdonet-amodal",
            "name": "VGDoNet 基础分割模型（amodal）",
            "kind": "base",
            "path": WEIGHTS_PATH,
            "active": True,
            "created_at": "",
            "status": "ready",
            "deletable": False,
        }],
    })


def load_registry():
    ensure_registry()
    with registry_path().open("r", encoding="utf-8") as f:
        return json.load(f)


def save_registry(data):
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    tmp = registry_path().with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(registry_path())


def resolve_model_path(model_id=None):
    reg = load_registry()
    target = model_id or reg.get("active_model_id") or "base-vgdonet-amodal"
    if target in {"vgdonet", "vgdonet-amodal", "base", "base-vgdonet"}:
        target = "base-vgdonet-amodal"
    for m in reg.get("models", []):
        if m.get("id") == target and not m.get("deleted"):
            p = Path(m.get("path", ""))
            return target, p
    return "base-vgdonet-amodal", Path(WEIGHTS_PATH)


def config_path_for_weights(weights_path):
    target = Path(weights_path).resolve()
    for model in load_registry().get("models", []):
        if not model.get("deleted") and Path(model.get("path", "")).resolve() == target:
            return model.get("config_path") or CONFIG_PATH
    return CONFIG_PATH


def feedback_base_config(payload):
    _, weights = resolve_model_path(payload.get("base_model_id") or "base-vgdonet-amodal")
    path = config_path_for_weights(weights)
    cfg = get_cfg()
    cfg.set_new_allowed(True)
    cfg.merge_from_file(path)
    return path, int(cfg.MODEL.ROI_HEADS.NUM_CLASSES)


def build_predictor(weights_path):
    cfg = get_cfg()
    cfg.set_new_allowed(True)
    cfg.merge_from_file(config_path_for_weights(weights_path))
    cfg.MODEL.WEIGHTS = str(weights_path)
    cfg.MODEL.DEVICE = DEVICE
    cfg.MODEL.ROI_HEADS.SCORE_THRESH_TEST = INTERNAL_SCORE_THRESH
    if hasattr(cfg.TEST, "DETECTIONS_PER_IMAGE"):
        cfg.TEST.DETECTIONS_PER_IMAGE = DETECTIONS_PER_IMAGE
    cfg.freeze()
    return DefaultPredictor(cfg)


def get_predictor(model_id=None):
    resolved_id, weights = resolve_model_path(model_id)
    if not weights.exists():
        raise FileNotFoundError(f"模型权重不存在: {weights}")
    key = f"{resolved_id}:{weights}:{weights.stat().st_mtime}"
    with predictor_lock:
        if key not in predictors:
            predictors.clear()
            predictors[key] = build_predictor(weights)
            print(f"VGDoNet loaded model_id={resolved_id} weights={weights}", flush=True)
        return predictors[key], resolved_id, str(weights)


def run_predictor_with_qar(predictor, image, disable_qar=False):
    """Run one image, optionally disabling QAR for a diagnostic ablation only."""
    roi_heads = getattr(predictor.model, "roi_heads", None)
    attribute = "vgd_quality_rescorer_enabled"
    original = getattr(roi_heads, attribute, None) if roi_heads is not None else None
    if disable_qar and roi_heads is not None and original is not None:
        setattr(roi_heads, attribute, False)
    try:
        return predictor(image)
    finally:
        if disable_qar and roi_heads is not None and original is not None:
            setattr(roi_heads, attribute, original)


def run_predictor_with_given_boxes(predictor, image, boxes):
    """Run mask heads using externally supplied xyxy boxes for a diagnostic."""
    height, width = image.shape[:2]
    original = image[:, :, ::-1] if predictor.input_format == "RGB" else image
    transform = predictor.aug.get_transform(original)
    transformed = transform.apply_image(original)
    transformed_boxes = transform.apply_box(np.asarray(boxes, dtype=np.float32))
    image_tensor = torch.as_tensor(transformed.astype("float32").transpose(2, 0, 1))
    device = predictor.model.device
    detected = Instances(transformed.shape[:2])
    detected.pred_boxes = Boxes(torch.as_tensor(transformed_boxes, dtype=torch.float32, device=device))
    detected.pred_classes = torch.zeros(len(transformed_boxes), dtype=torch.int64, device=device)
    detected.scores = torch.ones(len(transformed_boxes), dtype=torch.float32, device=device)
    with torch.no_grad():
        raw = predictor.model.inference(
            [{"image": image_tensor, "height": height, "width": width}],
            detected_instances=[detected], do_postprocess=False,
        )
    instances = raw[0] if isinstance(raw, (tuple, list)) else raw
    if isinstance(instances, list):
        instances = instances[0]
    return {"instances": detector_postprocess(instances, height, width)}


def parse_payload():
    try:
        return json.loads(request.form.get("data", "{}"))
    except Exception:
        return {}


def parse_request_threshold(default_value):
    payload = parse_payload()
    raw_values = [
        request.form.get("segmentationConfidence"),
        request.form.get("segmentation_confidence"),
        request.form.get("cellSegmentationConfidence"),
        request.form.get("cell_segmentation_confidence"),
        request.form.get("score_thresh"),
        request.form.get("confidence"),
        payload.get("segmentationConfidence"),
        payload.get("segmentation_confidence"),
        payload.get("cellSegmentationConfidence"),
        payload.get("cell_segmentation_confidence"),
    ]
    for value in raw_values:
        if value is None or value == "":
            continue
        try:
            return max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            continue
    return default_value


def parse_model_id():
    payload = parse_payload()
    return (
        request.form.get("segmentationModelId")
        or request.form.get("segmentation_model_id")
        or request.form.get("cellSegmentationModelId")
        or request.form.get("cell_segmentation_model_id")
        or payload.get("segmentationModelId")
        or payload.get("segmentation_model_id")
        or payload.get("cellSegmentationModelId")
        or payload.get("cell_segmentation_model_id")
        or "base-vgdonet-amodal"
    )


def masks_to_contours(mask_tensor):
    masks = []
    if mask_tensor is None:
        return masks
    arr = mask_tensor.detach().cpu().numpy()
    for mask in arr:
        if mask.dtype != np.bool_:
            mask = mask > MASK_THRESH
        mask_u8 = mask.astype(np.uint8) * 255
        contours, _ = cv2.findContours(mask_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        instance_contours = []
        for contour in contours:
            if contour is None or len(contour) < 3:
                continue
            points = contour.reshape(-1, 2).tolist()
            instance_contours.append(points)
        if instance_contours:
            masks.append(instance_contours)
    return masks


class SegmentationFeedbackTrainer:
    def __init__(self):
        self.jobs_dir = WORK_DIR / "jobs"
        self.models_dir = WORK_DIR / "models"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.jobs = {}
        self.cancelled = set()
        self.processes = {}
        self.lock = threading.Lock()
        ensure_registry()

    def list_models(self):
        reg = load_registry()
        active = reg.get("active_model_id")
        models = []
        for m in reg.get("models", []):
            if m.get("deleted"):
                continue
            models.append({**m, "active": m.get("id") == active, "exists": Path(m.get("path", "")).exists()})
        return {"status": "success", "models": models}

    def delete_model(self, model_id):
        reg = load_registry()
        for m in reg.get("models", []):
            if m.get("id") != model_id:
                continue
            if m.get("kind") == "base" or not m.get("deletable", True):
                return {"status": "error", "message": "基础模型不能删除"}, 400
            if reg.get("active_model_id") == model_id:
                return {"status": "error", "message": "当前启用模型不能删除"}, 400
            p = Path(m.get("path", ""))
            if p.exists() and self.models_dir in p.parents:
                p.unlink()
            m["deleted"] = True
            m["status"] = "deleted"
            save_registry(reg)
            return {"status": "success", "message": "模型已删除"}, 200
        return {"status": "error", "message": "模型不存在"}, 404

    def get_job(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
        if not job:
            fp = self.jobs_dir / job_id / "job.json"
            if fp.exists():
                job = json.load(open(fp, encoding="utf-8"))
        if not job:
            return {"status": "error", "message": "训练任务不存在"}, 404
        return {"status": "success", "job": job}, 200

    def list_jobs(self):
        jobs = {}
        for fp in sorted(self.jobs_dir.glob("*/job.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                job = json.load(open(fp, encoding="utf-8"))
                jobs[job.get("job_id") or fp.parent.name] = job
            except Exception:
                pass
        with self.lock:
            jobs.update(self.jobs)
        return {"status": "success", "jobs": sorted(jobs.values(), key=lambda j: j.get("updated_at", ""), reverse=True)[:30]}

    def pause_job(self, job_id):
        data, code = self.get_job(job_id)
        if code != 200:
            return data, code
        job = data["job"]
        if job.get("status") not in {"queued", "running"}:
            return {"status": "error", "message": "只有进行中的任务可以暂停"}, 400
        with self.lock:
            self.cancelled.add(job_id)
            proc = self.processes.get(job_id)
        if proc and proc.poll() is None:
            proc.terminate()
        self._update_job(job_id, status="canceled", progress=100, message="已暂停/取消，未生成新模型")
        return self.get_job(job_id)

    def delete_job(self, job_id):
        data, code = self.get_job(job_id)
        if code != 200:
            return data, code
        job = data["job"]
        if job.get("status") in {"queued", "running"}:
            return {"status": "error", "message": "进行中的任务请先暂停后再删除"}, 409
        with self.lock:
            self.jobs.pop(job_id, None)
            self.cancelled.discard(job_id)
        d = self.jobs_dir / job_id
        if d.exists() and self.jobs_dir in d.parents:
            shutil.rmtree(d)
        return {"status": "success", "message": "任务记录已删除"}, 200

    def create_job(self, payload):
        regions = payload.get("regions") or []
        annotations_count = sum(len(r.get("annotations") or []) for r in regions)
        min_boxes = max(1, int(payload.get("min_boxes") or 30))
        if annotations_count < min_boxes:
            return {"status": "error", "message": f"可训练细胞轮廓不足：{annotations_count}/{min_boxes}"}, 400
        if not payload.get("md5"):
            return {"status": "error", "message": "缺少 qptiff md5"}, 400
        base_id, base_path = resolve_model_path(payload.get("base_model_id"))
        if not base_path.exists():
            return {"status": "error", "message": "基准权重不存在"}, 400
        job_id = uuid.uuid4().hex
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        job = {
            "job_id": job_id,
            "status": "queued",
            "progress": 0,
            "message": "等待训练",
            "created_at": now_text(),
            "updated_at": now_text(),
            "annotations_count": annotations_count,
            "base_model_id": payload.get("base_model_id") or base_id,
            "job_dir": str(job_dir),
        }
        with self.lock:
            self.jobs[job_id] = job
        self._write_job(job)
        json.dump(payload, open(job_dir / "payload.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        threading.Thread(target=self._run_job, args=(job_id, payload, str(base_path)), daemon=True).start()
        return {"status": "success", "job": job}, 202

    def _write_job(self, job):
        d = Path(job["job_dir"])
        d.mkdir(parents=True, exist_ok=True)
        atomic_json(d / "job.json", job)

    def _update_job(self, job_id, **updates):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                fp = self.jobs_dir / job_id / "job.json"
                if fp.exists():
                    job = json.load(open(fp, encoding="utf-8"))
                else:
                    return
                self.jobs[job_id] = job
            job.update(update_timing(job, updates))
            job["updated_at"] = now_text()
            self._write_job(job)

    def _is_cancelled(self, job_id):
        with self.lock:
            return job_id in self.cancelled

    def _run_job(self, job_id, payload, base_model_path):
        try:
            job_dir = self.jobs_dir / job_id
            self._update_job(job_id, status="running", progress=5, message="正在生成 COCO 分割训练集")
            dataset_dir, stats = self._build_dataset(job_dir, payload, lambda **data: self._update_job(job_id, **data))
            if self._is_cancelled(job_id):
                raise RuntimeError("__JOB_CANCELED__")
            self._update_job(job_id, progress=35, message=f"训练集已生成：{stats['images']} 张切片，{stats['instances']} 个轮廓", dataset_stats=stats)
            if stats["instances"] < int(payload.get("min_boxes") or 30):
                raise RuntimeError(f"有效细胞轮廓不足：{stats['instances']}")
            auto = configure_auto_parameters(dataset_dir, "seg", 2, job_dir, payload.get("parameter_overrides"))
            payload = dict(payload, epochs=auto["epochs"], lr0=auto["lr0"], patience=auto["patience"], _auto=auto)
            config_path = self._write_training_config(job_dir, dataset_dir, payload, stats)
            output_dir = job_dir / "train_output"
            cmd = [
                "/home/xjm/miniconda3/bin/conda", "run", "-n", "SinSR", "python", "train_net.py",
                "--config-file", str(config_path),
                "--model-weights", str(base_model_path),
                "--output-dir", str(output_dir),
                "--num-gpus", "1",
                "--bs", "2",
                "--trainable-scope", "heads",
                "--experiment-notes", f"segmentation feedback job {job_id}",
            ]
            self._update_job(job_id, progress=35, phase="starting", message="正在启动训练", command=" ".join(cmd))
            log = open(job_dir / "train.log", "w", encoding="utf-8")
            train_env = os.environ.copy()
            python_paths = [ROOT, D2_ROOT]
            python_paths.extend(
                path for path in train_env.get("PYTHONPATH", "").split(os.pathsep) if path
            )
            train_env["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(python_paths))
            train_env["FEEDBACK_PROGRESS_FILE"] = str(job_dir / "training_progress.json")
            train_env["FEEDBACK_STEPS_PER_EPOCH"] = str(auto["steps_per_epoch"])
            proc = subprocess.Popen(
                cmd,
                cwd=ROOT,
                env=train_env,
                stdout=log,
                stderr=subprocess.STDOUT,
                text=True,
            )
            with self.lock:
                self.processes[job_id] = proc
            while proc.poll() is None:
                if self._is_cancelled(job_id):
                    proc.terminate()
                    raise RuntimeError("__JOB_CANCELED__")
                self._update_job(job_id, **read_event(job_dir / "training_progress.json"))
                time.sleep(2)
            log.close()
            if proc.returncode != 0:
                raise RuntimeError(f"VGDoNet 训练失败，退出码 {proc.returncode}，请查看 {job_dir / 'train.log'}")
            self._update_job(job_id, progress=85, phase="evaluating", message="正在检查训练效果")
            report = self._select_feedback_weight(job_dir, output_dir, dataset_dir,
                                                  config_path, base_model_path, stats)
            self._update_job(job_id, progress=98, phase="finishing", message="正在保存训练结果")
            weight = Path(report["selected"]) if report["selected"] else None
            if weight is None:
                self._cleanup_training_checkpoints(output_dir, base_model_path)
                self._update_job(job_id, status="success", progress=100,
                                 message="本次训练未获得足够改善，已保留原模型；可补充更多完整复核区域后重试",
                                 model_id=payload.get("base_model_id") or "base-vgdonet-amodal")
                return
            stats["selected_checkpoint"] = weight.name
            stats["selection_metric"] = "guarded_feedback"
            score_match = re.search(r"model_best_map_([0-9]+(?:\.[0-9]+)?)\.pth$", weight.name)
            if score_match:
                stats["validation_map"] = float(score_match.group(1))
            model_id = f"vgdonet-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{job_id[:6]}"
            model_path = self.models_dir / f"{model_id}.pth"
            shutil.copy2(weight, model_path)
            self._register_model(model_id, model_path, payload, stats)
            self._cleanup_training_checkpoints(output_dir, model_path)
            with predictor_lock:
                predictors.clear()
            self._update_job(job_id, status="success", progress=100, message="训练完成，已生成新模型", model_id=model_id, model_path=str(model_path), selected_checkpoint=weight.name, validation_map=stats.get("validation_map"))
        except Exception as exc:
            if str(exc) == "__JOB_CANCELED__":
                self._update_job(job_id, status="canceled", progress=100, message="训练任务已暂停/取消，未生成新模型")
                return
            self._update_job(job_id, status="error", progress=100, message=str(exc), traceback=traceback.format_exc())
        finally:
            with self.lock:
                self.processes.pop(job_id, None)

    def _fetch_region_crop(self, md5, region):
        ufs = str(md5)[:24]
        qptiff = SHARE_DIR / f"{ufs}.qptiff"
        if not qptiff.exists():
            raise FileNotFoundError(f"找不到 qptiff 文件: {qptiff}")
        url = f"{QPTIFF_CROP_URL.rstrip('/')}/{ufs}/crop_region"
        r = requests.post(url, json=region, timeout=180)
        if r.status_code != 200:
            raise RuntimeError(f"qptiff 裁图失败: {r.status_code} {r.text[:300]}")
        return r.content

    def _map_polygon_to_crop(self, region, polygon, crop_w, crop_h):
        region_x = float(region.get("start_x", 0))
        region_y = float(region.get("start_y", 0))
        region_w = max(float(region.get("width", 1)), 1.0)
        region_h = max(float(region.get("height", 1)), 1.0)
        sx, sy = crop_w / region_w, crop_h / region_h
        pts = []
        for x, y in polygon:
            px = (float(x) - region_x) * sx
            py = (region_y + region_h - float(y)) * sy
            px = max(0.0, min(float(crop_w), px))
            py = max(0.0, min(float(crop_h), py))
            pts.append([px, py])
        return pts

    def _build_dataset(self, job_dir, payload, progress_callback=None):
        dataset = job_dir / "dataset"
        for split in ("train", "val"):
            (dataset / split).mkdir(parents=True, exist_ok=True)
            (dataset / "annotations").mkdir(parents=True, exist_ok=True)
        tile_size = int(payload.get("slice_size") or 512)
        overlap = float(payload.get("overlap") if payload.get("overlap") is not None else 0.2)
        stride = max(64, int(tile_size * (1 - overlap)))
        samples = []
        for ri, region in enumerate(payload.get("regions") or []):
            crop = Image.open(BytesIO(self._fetch_region_crop(payload["md5"], region))).convert("RGB")
            instances = []
            for ann in region.get("annotations") or []:
                poly = ann.get("polygon") or []
                if len(poly) < 3:
                    continue
                pts = self._map_polygon_to_crop(region, poly, crop.width, crop.height)
                instances.append({"polygon": pts, "source_id": ann.get("id")})
            region_samples = self._slice_region(crop, instances, tile_size, stride, ri)
            tag_bounds(region_samples, region, crop)
            samples.extend(region_samples)
            if progress_callback:
                total = len(payload.get("regions") or [])
                progress_callback(**event("preparing", 5+25*(ri+1)/max(1,total),
                                          f"准备训练数据：{ri+1}/{total} 个区域", completed_regions=ri+1,total_regions=total))
        if not samples:
            raise RuntimeError("没有生成任何训练切片")
        train_samples, val_samples, specialty_available = split_samples(samples)
        _, num_classes = feedback_base_config(payload)
        train_json = self._write_coco(dataset, "train", train_samples, num_classes)
        val_json = self._write_coco(dataset, "val", val_samples, num_classes)
        return dataset, {
            "images": len(train_samples) + len(val_samples),
            "unique_tiles": len(samples),
            "instances": sum(len(s["instances"]) for s in train_samples) + sum(len(s["instances"]) for s in val_samples),
            "label_policy_version": 2,
            "annotation_scope": "all_visible",
            "specialty_available": specialty_available,
            "feedback_evaluation_role": "training_fit_not_independent_validation",
            "training_rule_version": 3,
            "train_tiles": len(train_samples),
            "val_tiles": len(val_samples),
            "train_ann": str(train_json),
            "val_ann": str(val_json),
            "tile_size": tile_size,
            "overlap": overlap,
        }

    @staticmethod
    def _polygon_center(points):
        contour = np.asarray(points, dtype=np.float32).reshape(-1, 1, 2)
        moments = cv2.moments(contour)
        if abs(moments["m00"]) > 1e-6:
            return moments["m10"] / moments["m00"], moments["m01"] / moments["m00"]
        arr = contour.reshape(-1, 2)
        return float(arr[:, 0].mean()), float(arr[:, 1].mean())

    @staticmethod
    def _clip_polygon_to_tile(points, tile_x, tile_y, tile_size):
        """Rasterize the polygon into the tile and return its clipped components."""
        local = np.asarray(points, dtype=np.float32).reshape(-1, 2).copy()
        local[:, 0] -= tile_x
        local[:, 1] -= tile_y
        mask = np.zeros((tile_size, tile_size), dtype=np.uint8)
        cv2.fillPoly(mask, [np.rint(local).astype(np.int32)], 1)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        polygons = []
        for contour in contours:
            if len(contour) < 3 or abs(cv2.contourArea(contour)) < 1:
                continue
            contour = cv2.approxPolyDP(contour, 0.5, True)
            if len(contour) < 3:
                continue
            points = contour.reshape(-1, 2).astype(float)
            if (points[:, 0].max() - points[:, 0].min() < 2
                    or points[:, 1].max() - points[:, 1].min() < 2):
                continue
            polygons.append(points.tolist())
        return polygons

    def _slice_region(self, crop, instances, tile_size, stride, region_index):
        width, height = crop.size
        xs = list(range(0, max(1, width - tile_size + 1), stride))
        ys = list(range(0, max(1, height - tile_size + 1), stride))
        if not xs or xs[-1] != max(0, width - tile_size): xs.append(max(0, width - tile_size))
        if not ys or ys[-1] != max(0, height - tile_size): ys.append(max(0, height - tile_size))
        out = []
        neg_budget = 2
        neg_count = 0
        for ty in ys:
            for tx in xs:
                tile_instances = []
                for inst in instances:
                    pts = inst["polygon"]
                    # Training supervision must cover every visible known cell.
                    # Repeated instances in overlapping crops are valid; source
                    # identity is retained separately for audits and statistics.
                    clipped = self._clip_polygon_to_tile(pts, tx, ty, tile_size)
                    if not clipped:
                        continue
                    tile_instances.append({"polygons": clipped, "source_id": inst.get("source_id")})
                if not tile_instances:
                    if neg_count >= neg_budget:
                        continue
                    neg_count += 1
                tile = Image.new("RGB", (tile_size, tile_size), (0, 0, 0))
                crop_tile = crop.crop((tx, ty, min(tx + tile_size, width), min(ty + tile_size, height)))
                tile.paste(crop_tile, (0, 0))
                out.append({"name": f"r{region_index}_x{tx}_y{ty}.jpg", "image": tile, "instances": tile_instances})
        return out

    def _write_coco(self, dataset, split, samples, num_classes=2):
        images, annotations = [], []
        ann_id = 1
        for i, sample in enumerate(samples, 1):
            name = f"{i:06d}_{sample['name']}"
            sample["image"].save(dataset / split / name, format="JPEG", quality=92)
            images.append({"id": i, "file_name": name, "width": sample["image"].width, "height": sample["image"].height})
            for inst in sample["instances"]:
                polygons = inst.get("polygons") or ([inst["polygon"]] if inst.get("polygon") else [])
                segmentation = []
                all_points = []
                area = 0.0
                for pts in polygons:
                    arr = np.asarray(pts, dtype=np.float32).reshape(-1, 2)
                    if len(arr) < 3:
                        continue
                    segmentation.append([float(v) for xy in arr for v in xy])
                    all_points.extend(arr.tolist())
                    area += abs(cv2.contourArea(arr))
                if not segmentation:
                    continue
                all_points = np.asarray(all_points, dtype=float)
                x1, y1 = all_points.min(axis=0)
                x2, y2 = all_points.max(axis=0)
                annotations.append({"id": ann_id, "image_id": i, "category_id": 1, "segmentation": segmentation, "bbox": [float(x1), float(y1), float(x2-x1), float(y2-y1)], "area": max(1.0, area), "iscrowd": 0, "source_annotation_id": inst.get("source_id")})
                ann_id += 1
        categories = [{"id": 1, "name": "cell"}]
        if num_classes == 2:
            categories.append({"id": 2, "name": "nuclei"})
        elif num_classes != 1:
            raise ValueError(f"Unsupported feedback model class count: {num_classes}")
        data = {"images": images, "annotations": annotations, "categories": categories}
        fp = dataset / "annotations" / f"{split}.json"
        with fp.open("w", encoding="utf-8") as output:
            json.dump(data, output, ensure_ascii=False)
        return fp

    def _write_training_config(self, job_dir, dataset, payload, stats):
        epochs = int(payload.get("epochs") or 20)
        lr = float(payload.get("lr0") or 0.0005)
        max_iter = payload["_auto"]["max_iter"]
        total_tiles = int(stats["unique_tiles"])
        val_tiles = max(1, int(total_tiles * 0.2)) if total_tiles > 1 else 1
        train_tiles = stats["train_tiles"]
        steps_per_epoch = max(1, (train_tiles + 1) // 2)
        patience_epochs = max(1, int(payload.get("patience") or 5))
        patience_iters = payload["_auto"]["patience_iters"]
        # Evaluate often enough for epoch-based patience to take effect even on
        # small region datasets; cap at roughly five evaluations per full run.
        eval_period = payload["_auto"]["eval_period"]
        step1 = max(1, int(max_iter * 0.7))
        step2 = max(step1 + 1, int(max_iter * 0.9))
        name = f"seg_feedback_{job_dir.name[:8]}"
        base_config_path, num_classes = feedback_base_config(payload)
        cfg = f'''_BASE_: "{base_config_path}"

DATASETS:
  TRAIN: ("{name}_train",)
  TEST: ("{name}_val",)
  DATASET_PATHS:
    NAME: "{name}"
    TRAIN_ANN: "{dataset / 'annotations' / 'train.json'}"
    TRAIN_IMG: "{dataset / 'train'}"
    VAL_ANN: "{dataset / 'annotations' / 'val.json'}"
    VAL_IMG: "{dataset / 'val'}"

MODEL:
  ROI_HEADS:
    NUM_CLASSES: {num_classes}
    SCORE_THRESH_TEST: 0.05

SOLVER:
  IMS_PER_BATCH: 2
  BASE_LR: {lr}
  MAX_ITER: {max_iter}
  STEPS: ({step1}, {step2})
  WARMUP_ITERS: 0
  CHECKPOINT_PERIOD: {max(10, max_iter // 2)}

TEST:
  EVAL_PERIOD: {eval_period}
  EXPECT_BEST_METRIC: "map"
  FEEDBACK_SELECTION: True
  EARLY_STOP_PATIENCE_ITERS: {patience_iters}

INPUT:
  MIN_SIZE_TRAIN: ({int(payload.get('slice_size') or 512)},)
  MAX_SIZE_TRAIN: {int(payload.get('slice_size') or 512)}
  MIN_SIZE_TEST: {int(payload.get('slice_size') or 512)}
  MAX_SIZE_TEST: {int(payload.get('slice_size') or 512)}

OUTPUT_DIR: "{job_dir / 'train_output'}"
VERSION: 2
'''
        fp = job_dir / "feedback_config.yaml"
        fp.write_text(cfg, encoding="utf-8")
        return fp

    def _select_feedback_weight(self, job_dir, output_dir, dataset, config, base, stats):
        guard = Path(os.environ.get("VGDONET_FEEDBACK_GUARD_DIR", str(Path(ROOT) / "feedback_validation")))
        candidates = sorted({str(p) for p in output_dir.glob("model_candidate_*.pth") if p.is_file()})
        if not candidates:
            candidates = sorted({str(p) for p in output_dir.glob("model_*.pth") if p.is_file()})
        if not candidates:
            raise RuntimeError("训练完成但未找到输出权重")
        spec = dict(kind="seg", base=str(base), config=str(config),
                    guard=dict(ann=str(guard / "val.json"), images=str(guard / "images")),
                    specialty=(dict(ann=str(dataset / "annotations" / "val.json"), images=str(dataset / "val"))
                               if stats["specialty_available"] else None),
                    candidates=candidates, train_images=str(dataset / "train"),
                    report=str(job_dir / "selection_report.json"))
        spec_path = job_dir / "selection_spec.json"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        cmd = ["/home/xjm/miniconda3/envs/SinSR/bin/python", str(Path(ROOT) / "tools" / "feedback_selection.py"), str(spec_path)]
        atomic_json(job_dir / "training_progress.json", event("evaluating",85,"正在检查训练效果"))
        env = os.environ.copy()
        env["FEEDBACK_PROGRESS_FILE"] = str(job_dir / "training_progress.json")
        env["PYTHONPATH"] = os.pathsep.join([ROOT, D2_ROOT, env.get("PYTHONPATH", "")])
        with (job_dir / "selection.log").open("w") as log:
            proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            with self.lock:
                self.processes[job_dir.name] = proc
            while proc.poll() is None:
                if self._is_cancelled(job_dir.name):
                    proc.terminate(); proc.wait(timeout=30)
                    raise RuntimeError("__JOB_CANCELED__")
                self._update_job(job_dir.name, **read_event(job_dir / "training_progress.json"))
                time.sleep(2)
            if proc.returncode:
                raise RuntimeError("模型评估失败，请联系管理员")
        return json.loads((job_dir / "selection_report.json").read_text())

    def _find_output_weight(self, output_dir):
        best_candidates = []
        for path in output_dir.rglob("model_best_map_*.pth"):
            match = re.search(r"model_best_map_([0-9]+(?:\.[0-9]+)?)\.pth$", path.name)
            if path.is_file() and match:
                best_candidates.append((float(match.group(1)), path))
        if best_candidates:
            return max(best_candidates, key=lambda item: item[0])[1]

        # Compatibility fallback for older trainer versions that used a generic
        # best-checkpoint filename; never prefer model_final over a best checkpoint.
        generic_best = [p for p in output_dir.rglob("model_best*.pth") if p.is_file()]
        if generic_best:
            return max(generic_best, key=lambda p: p.stat().st_mtime)
        return None

    def _cleanup_training_checkpoints(self, output_dir, registered_model_path):
        """Remove per-job checkpoints after the selected model is safely registered."""
        output_dir = Path(output_dir).resolve()
        registered_model_path = Path(registered_model_path)
        jobs_root = self.jobs_dir.resolve()
        if jobs_root not in output_dir.parents:
            raise ValueError(f"Refusing to clean checkpoints outside jobs directory: {output_dir}")
        if not registered_model_path.is_file():
            raise FileNotFoundError(
                f"Refusing to clean checkpoints; registered model is missing: {registered_model_path}"
            )

        removed = 0
        for checkpoint in output_dir.rglob("model_*.pth"):
            if not checkpoint.is_file():
                continue
            try:
                checkpoint.unlink()
                removed += 1
            except OSError as exc:
                # The trained model is already registered. A cleanup failure
                # should be visible in logs, but must not mark training as failed.
                print(f"[FeedbackCleanup] Could not remove {checkpoint}: {exc}")
        print(
            f"[FeedbackCleanup] Removed {removed} intermediate checkpoint(s) from {output_dir}; "
            f"registered model retained at {registered_model_path}"
        )

    def _register_model(self, model_id, model_path, payload, stats):
        base_config_path, num_classes = feedback_base_config(payload)
        reg = load_registry()
        reg.setdefault("models", []).append({
            "id": model_id,
            "name": f"VGDoNet 分割后训练 {model_id}",
            "kind": "trained",
            "path": str(model_path),
            "config_path": base_config_path,
            "num_classes": num_classes,
            "created_at": now_text(),
            "status": "ready",
            "deletable": True,
            "base_model_id": payload.get("base_model_id") or "base-vgdonet-amodal",
            "stats": stats,
            "params": {"epochs": payload.get("epochs"), "lr0": payload.get("lr0"), "patience": payload.get("patience")},
        })
        save_registry(reg)


trainer = SegmentationFeedbackTrainer()


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"ok": True, "model": "VGDoNet", "mask_field": "pred_amodal_masks", "weights": WEIGHTS_PATH, "feedback_dir": str(WORK_DIR)})


def report_inference_progress(callback_url, progress, stage, message, detail=None):
    """Send best-effort progress updates to the QPTIFF region task."""
    if not callback_url:
        return
    try:
        requests.post(
            callback_url,
            json={
                "status": "running",
                "progress": int(round(progress)),
                "stage": stage,
                "message": message,
                "detail": detail or {},
            },
            timeout=2,
        )
    except Exception as exc:
        print(f"VGDoNet进度回调失败: {exc}", flush=True)


def inference_tile_starts(length, tile_size=INFERENCE_TILE_SIZE, overlap=INFERENCE_TILE_OVERLAP):
    if length <= tile_size:
        return [0]
    stride = max(1, int(round(tile_size * (1.0 - overlap))))
    last = max(0, length - tile_size)
    starts = list(range(0, last + 1, stride))
    if not starts or starts[-1] != last:
        starts.append(last)
    return sorted(set(starts))


def iter_inference_tiles(image):
    height, width = image.shape[:2]
    if height <= INFERENCE_TILE_SIZE and width <= INFERENCE_TILE_SIZE:
        return [(0, 0, image, width, height)]
    tiles = []
    for y0 in inference_tile_starts(height):
        for x0 in inference_tile_starts(width):
            valid_w = min(INFERENCE_TILE_SIZE, width - x0)
            valid_h = min(INFERENCE_TILE_SIZE, height - y0)
            tile = np.zeros((INFERENCE_TILE_SIZE, INFERENCE_TILE_SIZE, image.shape[2]), dtype=image.dtype)
            tile[:valid_h, :valid_w] = image[y0:y0 + valid_h, x0:x0 + valid_w]
            tiles.append((x0, y0, tile, valid_w, valid_h))
    return tiles


def tile_instances_to_candidates(instances, x0, y0, valid_w, valid_h, tile_id):
    if instances.has("pred_amodal_masks"):
        mask_tensor = instances.pred_amodal_masks
    elif instances.has("pred_masks"):
        mask_tensor = instances.pred_masks
    else:
        return []

    masks = mask_tensor.detach().cpu().numpy()
    scores = instances.scores.detach().cpu().numpy() if instances.has("scores") else np.ones(len(masks))
    classes = instances.pred_classes.detach().cpu().numpy() if instances.has("pred_classes") else np.zeros(len(masks), dtype=np.int64)
    boxes = instances.pred_boxes.tensor.detach().cpu().numpy() if instances.has("pred_boxes") else None
    candidates = []

    for idx, mask in enumerate(masks):
        if mask.dtype != np.bool_:
            mask = mask > MASK_THRESH
        mask = mask[:valid_h, :valid_w]
        ys, xs = np.where(mask)
        if len(xs) == 0:
            continue

        mx1, mx2 = int(xs.min()), int(xs.max()) + 1
        my1, my2 = int(ys.min()), int(ys.max()) + 1
        global_mask_box = (x0 + mx1, y0 + my1, x0 + mx2, y0 + my2)
        if boxes is not None:
            bx1, by1, bx2, by2 = [float(v) for v in boxes[idx]]
            box = (
                x0 + max(0.0, min(float(valid_w), bx1)),
                y0 + max(0.0, min(float(valid_h), by1)),
                x0 + max(0.0, min(float(valid_w), bx2)),
                y0 + max(0.0, min(float(valid_h), by2)),
            )
            if box[2] <= box[0] or box[3] <= box[1]:
                box = tuple(float(v) for v in global_mask_box)
        else:
            box = tuple(float(v) for v in global_mask_box)

        candidates.append({
            "tile_id": tile_id,
            "score": float(scores[idx]),
            "class_id": int(classes[idx]),
            "box": box,
            "mask_box": global_mask_box,
            "mask": mask[my1:my2, mx1:mx2].astype(np.bool_),
        })
    return candidates


def box_ios(box_a, box_b):
    x1 = max(box_a[0], box_b[0])
    y1 = max(box_a[1], box_b[1])
    x2 = min(box_a[2], box_b[2])
    y2 = min(box_a[3], box_b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = max(0.0, box_a[2] - box_a[0]) * max(0.0, box_a[3] - box_a[1])
    area_b = max(0.0, box_b[2] - box_b[0]) * max(0.0, box_b[3] - box_b[1])
    denom = min(area_a, area_b)
    return inter / denom if denom > 0 else 0.0


def merge_tile_duplicates(candidates, ios_threshold=INFERENCE_TILE_MERGE_IOS, progress=None):
    return merge_sahi_tile_duplicates(candidates, ios_threshold, progress=progress)


def merged_candidates_to_contours(candidates, progress=None):
    output = []
    last_report = 0.0
    for number, candidate in enumerate(candidates, 1):
        if progress and (time.monotonic() - last_report >= 2 or number == len(candidates)):
            progress(number, len(candidates))
            last_report = time.monotonic()
        x1, y1, _, _ = candidate["mask_box"]
        mask_u8 = candidate["mask"].astype(np.uint8) * 255
        contours, _ = cv2.findContours(mask_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        instance_contours = []
        for contour in contours:
            if contour is None or len(contour) < 3:
                continue
            points = contour.reshape(-1, 2)
            instance_contours.append([[int(x + x1), int(y + y1)] for x, y in points])
        if instance_contours:
            output.append(instance_contours)
    return output


def apply_dark_background_filter(candidates, reference, info, model_id):
    kept, rejected, stats = filter_candidates(candidates, reference, info)
    if rejected:
        audit_id = uuid.uuid4().hex
        root = Path(ROOT) / "dark_filter_audits"
        path = root / (audit_id + ".json.gz")
        try:
            root.mkdir(exist_ok=True)
            entries = []
            for item in rejected:
                candidate = item['candidate']
                entries.append({k:v for k,v in item.items() if k != 'candidate'})
                entries[-1].update(score=float(candidate['score']),
                    class_id=int(candidate.get('class_id',0)),
                    contours=merged_candidates_to_contours([candidate]))
            with gzip.open(path.with_suffix('.incoming'), 'wt', encoding='utf-8') as f:
                json.dump({'audit_id':audit_id,'model_id':model_id,'stats':stats,'rejected':entries},f)
            path.with_suffix('.incoming').replace(path)
            stats['audit_id'] = audit_id
        except OSError:
            # Do not discard predictions if their recovery record cannot be saved.
            return candidates, dict(stats, applied=False, skip_reason='audit_storage_failed',
                filtered_count=0, after_count=len(candidates))
    return kept, stats


@app.route('/dark_filter/audits/<audit_id>', methods=['GET'])
def dark_filter_audit(audit_id):
    if not re.fullmatch(r'[a-f0-9]{32}', audit_id):return jsonify({'error':'Invalid audit ID'}),400
    path = Path(ROOT) / 'dark_filter_audits' / (audit_id + '.json.gz')
    if not path.is_file():return jsonify({'error':'Audit not found'}),404
    with gzip.open(path,'rt',encoding='utf-8') as f:return jsonify(json.load(f))


@app.route("/predict", methods=["POST"])
def predict():
    start = time.time()
    try:
        file = request.files["image"]
        nparr = np.frombuffer(file.read(), np.uint8)
        image = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if image is None:
            return jsonify({"error": "Invalid image"}), 400

        payload = parse_payload()
        include_instance_scores = as_bool(
            request.form.get("include_instance_scores")
            or payload.get("include_instance_scores")
            or False
        )
        disable_qar = as_bool(
            request.form.get("disable_qar")
            or payload.get("disable_qar")
            or False
        )
        progress_callback_url = (
            request.form.get("progress_callback_url")
            or payload.get("progress_callback_url")
        )
        try:
            progress_start = float(request.form.get("progress_start") or payload.get("progress_start") or 10)
        except (TypeError, ValueError):
            progress_start = 10.0
        try:
            progress_end = float(request.form.get("progress_end") or payload.get("progress_end") or 60)
        except (TypeError, ValueError):
            progress_end = 60.0
        progress_start = max(0.0, min(99.0, progress_start))
        progress_end = max(progress_start, min(99.0, progress_end))
        progress_stage = (
            request.form.get("progress_stage")
            or payload.get("progress_stage")
            or "cell_segmentation"
        )
        request_score_thresh = parse_request_threshold(DEFAULT_REQUEST_SCORE_THRESH)
        height, width = image.shape[:2]
        tiles = iter_inference_tiles(image)
        total_tiles = len(tiles)
        final_candidates = []
        report_inference_progress(
            progress_callback_url,
            progress_start,
            progress_stage,
            f"细胞分割 0/{total_tiles}",
            {"current_tile": 0, "total_tiles": total_tiles},
        )

        reference, dark_info = resolve_reference(image, payload, request.form, QPTIFF_CROP_URL,
            default_enabled=as_bool(os.environ.get("VGDONET_DARK_BACKGROUND_FILTER", "true")))
        predictor, model_id, weights = get_predictor(parse_model_id())
        external_boxes = payload.get("external_boxes")
        if external_boxes is not None and not isinstance(external_boxes, list):
            return jsonify({"error": "external_boxes must be a list of [x1,y1,x2,y2] boxes"}), 400

        if external_boxes is not None and len(tiles) == 1 and height <= INFERENCE_TILE_SIZE and width <= INFERENCE_TILE_SIZE:
            if not external_boxes:
                return jsonify({"error": "external_boxes must not be empty"}), 400
            outputs = run_predictor_with_given_boxes(predictor, image, external_boxes)
            report_inference_progress(progress_callback_url, progress_end, progress_stage,
                f"细胞分割 1/{total_tiles}", {"current_tile": 1, "total_tiles": total_tiles})
            instances = outputs["instances"].to("cpu")
            raw_count = len(instances)
            scores = instances.scores.detach().cpu() if instances.has("scores") else torch.ones(raw_count)
            score_summary = {"min": float(scores.min().item()), "max": float(scores.max().item()),
                             "mean": float(scores.mean().item()), "count": int(len(scores)),
                             "ge_threshold": int((scores >= request_score_thresh).sum().item())} if len(scores) else {}
            instances = instances[instances.scores >= request_score_thresh] if instances.has("scores") else instances
            mask_field = "pred_amodal_masks" if instances.has("pred_amodal_masks") else "pred_masks"
            candidates = tile_instances_to_candidates(instances, 0, 0, width, height, 0)
            merged_count = len(candidates)
            candidates, dark_stats = apply_dark_background_filter(candidates, reference, dark_info, model_id)
            final_candidates = candidates
            masks = merged_candidates_to_contours(candidates)
        elif len(tiles) == 1 and height <= INFERENCE_TILE_SIZE and width <= INFERENCE_TILE_SIZE:
            outputs = run_predictor_with_qar(predictor, image, disable_qar=disable_qar)
            report_inference_progress(
                progress_callback_url,
                progress_end,
                progress_stage,
                f"细胞分割 1/{total_tiles}",
                {"current_tile": 1, "total_tiles": total_tiles},
            )
            instances = outputs["instances"].to("cpu")
            raw_count = len(instances)
            scores = instances.scores.detach().cpu() if instances.has("scores") else torch.ones(raw_count)
            score_summary = {}
            if len(scores):
                score_summary = {
                    "min": float(scores.min().item()),
                    "max": float(scores.max().item()),
                    "mean": float(scores.mean().item()),
                    "count": int(len(scores)),
                    "ge_threshold": int((scores >= request_score_thresh).sum().item()),
                }
            instances = instances[instances.scores >= request_score_thresh] if instances.has("scores") else instances
            if instances.has("pred_amodal_masks"):
                mask_tensor = instances.pred_amodal_masks
                mask_field = "pred_amodal_masks"
            else:
                mask_tensor = instances.pred_masks if instances.has("pred_masks") else None
                mask_field = "pred_masks"
            candidates = tile_instances_to_candidates(instances, 0, 0, width, height, 0)
            merged_count = len(candidates)
            candidates, dark_stats = apply_dark_background_filter(candidates, reference, dark_info, model_id)
            final_candidates = candidates
            masks = merged_candidates_to_contours(candidates)
        else:
            candidates = []
            raw_count = 0
            all_scores = []
            mask_field = "pred_amodal_masks"
            tile_progress_end = progress_start + (progress_end - progress_start) * 0.8
            for tile_id, (x0, y0, tile, valid_w, valid_h) in enumerate(tiles):
                outputs = run_predictor_with_qar(predictor, tile, disable_qar=disable_qar)
                instances = outputs["instances"].to("cpu")
                raw_count += len(instances)
                if instances.has("scores"):
                    all_scores.extend(float(score) for score in instances.scores.detach().cpu().tolist())
                if not instances.has("pred_amodal_masks"):
                    mask_field = "pred_masks"
                candidates.extend(tile_instances_to_candidates(instances, x0, y0, valid_w, valid_h, tile_id))
                current_tile = tile_id + 1
                progress = progress_start + (tile_progress_end - progress_start) * current_tile / max(total_tiles, 1)
                report_inference_progress(
                    progress_callback_url,
                    progress,
                    progress_stage,
                    f"细胞分割 {current_tile}/{total_tiles}",
                    {"current_tile": current_tile, "total_tiles": total_tiles},
                )

            merge_started = time.monotonic()
            def merge_progress(phase, done, total):
                fraction = done / max(total, 1)
                ranges = {'index': (0., .2), 'nmm': (.2, .7), 'masks': (.7, 1.), 'done': (1., 1.)}
                lo, hi = ranges[phase]
                fraction = lo + (hi - lo) * fraction
                value = tile_progress_end + (progress_end - tile_progress_end) * .8 * fraction
                labels = {'index': '建立候选框索引', 'nmm': 'SAHI重复细胞合并', 'masks': '合并细胞掩膜', 'done': '重复细胞合并完成'}
                report_inference_progress(progress_callback_url, value, 'cell_merge',
                    f"{labels[phase]} {done}/{total}",
                    {'merge_phase': phase, 'processed': done, 'total': total, 'candidates': len(candidates)})
            merged = merge_tile_duplicates(candidates, progress=merge_progress)
            print(f"[SAHI-NMM] candidates={len(candidates)} merged={len(merged)} seconds={time.monotonic()-merge_started:.3f}", flush=True)
            merged_count = len(merged)
            score_summary = {}
            if all_scores:
                score_summary = {
                    "min": min(all_scores),
                    "max": max(all_scores),
                    "mean": float(sum(all_scores) / len(all_scores)),
                    "count": len(all_scores),
                    "ge_threshold": sum(score >= request_score_thresh for score in all_scores),
                }
            kept = [item for item in merged if item["score"] >= request_score_thresh]
            kept, dark_stats = apply_dark_background_filter(kept, reference, dark_info, model_id)
            final_candidates = kept
            def contour_progress(done, total):
                start = tile_progress_end + (progress_end - tile_progress_end) * .8
                value = start + (progress_end - start) * done / max(total, 1)
                report_inference_progress(progress_callback_url, value, 'cell_contours',
                    f"生成细胞轮廓 {done}/{total}", {'processed': done, 'total': total})
            masks = merged_candidates_to_contours(kept, progress=contour_progress)
            contour_progress(len(kept), len(kept))

        if dark_stats.get('applied'):
            report_inference_progress(progress_callback_url, progress_end, 'cell_background_filter',
                f"黑背景复核：过滤 {dark_stats['filtered_count']}，保留 {dark_stats['after_count']}", dark_stats)
        diagnostic_scores = {}
        if include_instance_scores:
            diagnostic_scores = {
                "instance_scores": [float(item.get("score", 0.0)) for item in final_candidates],
                "instance_boxes": [list(map(float, item.get("box", (0, 0, 0, 0)))) for item in final_candidates],
                "instance_classes": [int(item.get("class_id", 0)) for item in final_candidates],
            }
        return jsonify({
            "dark_background_filter": dark_stats,
            "masks": masks,
            "num_instances": len(masks),
            "num_masks": len(masks),
            "mask_field": mask_field,
            "score_thresh": request_score_thresh,
            "internal_score_thresh": INTERNAL_SCORE_THRESH,
            "raw_instances": raw_count,
            "merged_instances": merged_count,
            "score_summary": score_summary,
            "model_id": model_id,
            "weights": weights,
            "inference_mode": "overlap_tiles" if len(tiles) > 1 else "single",
            "tile_size": INFERENCE_TILE_SIZE,
            "tile_overlap": INFERENCE_TILE_OVERLAP,
            "tile_count": len(tiles),
            "processing_time": f"{time.time() - start:.3f}秒",
            "qar_enabled": not disable_qar,
            "external_boxes": external_boxes is not None,
            **diagnostic_scores,
        })
    except Exception as e:
        print(traceback.format_exc(), flush=True)
        return jsonify({"error": str(e), "trace": traceback.format_exc()}), 500

@app.route("/feedback/models", methods=["GET"])
def feedback_models():
    return jsonify(trainer.list_models()), 200


@app.route("/feedback/models/<model_id>", methods=["DELETE"])
def feedback_delete_model(model_id):
    data, code = trainer.delete_model(model_id)
    return jsonify(data), code


@app.route("/feedback/parameters", methods=["POST"])
def feedback_parameter_recommendation():
    data, code = preview_feedback_parameters(trainer, request.get_json(silent=True) or {}, "seg", 2)
    return jsonify(data), code


@app.route("/feedback/jobs", methods=["GET"])
def feedback_jobs():
    return jsonify(trainer.list_jobs()), 200


@app.route("/feedback/jobs", methods=["POST"])
def feedback_create_job():
    data, code = trainer.create_job(request.get_json(silent=True) or {})
    return jsonify(data), code


@app.route("/feedback/jobs/<job_id>", methods=["GET"])
def feedback_job(job_id):
    data, code = trainer.get_job(job_id)
    return jsonify(data), code


@app.route("/feedback/jobs/<job_id>", methods=["DELETE"])
def feedback_delete_job(job_id):
    data, code = trainer.delete_job(job_id)
    return jsonify(data), code


@app.route("/feedback/jobs/<job_id>/pause", methods=["POST"])
def feedback_pause_job(job_id):
    data, code = trainer.pause_job(job_id)
    return jsonify(data), code


if __name__ == "__main__":
    get_predictor("base-vgdonet-amodal")
    app.run(host="0.0.0.0", port=int(os.environ.get("VGDONET_PORT", "15201")), debug=False, threaded=True, processes=1)
