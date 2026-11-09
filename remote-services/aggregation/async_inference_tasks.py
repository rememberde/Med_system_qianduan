"""Disk-backed inference jobs; polling never waits for GPU computation."""
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from flask import jsonify, request, send_file

logger = logging.getLogger(__name__)
TERMINAL = {"success", "error"}


def register_inference_tasks(app, process_inference):
    root = Path(os.getenv("INFERENCE_TASK_DIR", str(Path(__file__).parent / "inference_tasks")))
    root.mkdir(parents=True, exist_ok=True)
    lock = threading.RLock()
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="inference")
    limit = int(os.getenv("INFERENCE_MAX_PENDING", "8"))
    retention = int(os.getenv("INFERENCE_RESULT_TTL", "86400"))
    stall_seconds = int(os.getenv("INFERENCE_STALL_WARNING_SECONDS", "1800"))
    callback_base = os.getenv("INFERENCE_CALLBACK_BASE", "http://127.0.0.1:5000").rstrip("/")

    def valid_id(task_id):
        return re.fullmatch(r"[0-9a-f]{32}", task_id or "") is not None

    def read(task_id):
        if not valid_id(task_id):
            return None
        path = root / task_id / "status.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def write(task):
        path = root / task["task_id"] / "status.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(task, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)

    def update(task_id, **changes):
        with lock:
            task = read(task_id)
            if not task or task["status"] in TERMINAL:
                return
            task.update(changes)
            task["updated_at"] = time.time()
            write(task)

    def cleanup():
        for path in root.glob("*/status.json"):
            task = json.loads(path.read_text(encoding="utf-8"))
            if task["status"] in TERMINAL and time.time() - task["updated_at"] > retention:
                shutil.rmtree(path.parent)

    # No automatic replay: a restart must never silently rerun an interrupted GPU job.
    with lock:
        cleanup()
        for path in root.glob("*/status.json"):
            task = json.loads(path.read_text(encoding="utf-8"))
            if task["status"] not in TERMINAL:
                task.update(status="error", stage="interrupted", updated_at=time.time(),
                            message="推理服务已重启，任务中断，请重新提交")
                write(task)
                (path.parent / "input.image").unlink(missing_ok=True)

    def run(task_id, form):
        stop_heartbeat = threading.Event()

        def heartbeat():
            while not stop_heartbeat.wait(10):
                update(task_id, worker_heartbeat_at=time.time())

        update(task_id, status="running", stage="start", message="推理任务开始处理",
               last_progress_at=time.time(), worker_heartbeat_at=time.time())
        thread = threading.Thread(target=heartbeat, daemon=True)
        thread.start()
        try:
            with (root / task_id / "input.image").open("rb") as image, app.app_context():
                response = app.make_response(process_inference(image, form))
                result = response.get_json(silent=True)
                if response.status_code >= 400 or not isinstance(result, dict) or result.get("status") == "error":
                    message = result.get("message") if isinstance(result, dict) else None
                    raise RuntimeError(message or f"推理服务返回异常 HTTP {response.status_code}")
                result_path = root / task_id / "result.json"
                temporary = result_path.with_suffix(".tmp")
                temporary.write_bytes(response.get_data())
                temporary.replace(result_path)
            update(task_id, status="success", progress=100, stage="done", message="推理完成")
        except Exception as exc:
            logger.exception("Inference job failed: %s", task_id)
            update(task_id, status="error", stage="error", message=str(exc) or type(exc).__name__)
        finally:
            stop_heartbeat.set()
            (root / task_id / "input.image").unlink(missing_ok=True)

    @app.post("/inference_tasks")
    def create_inference_task():
        if "image" not in request.files or "data" not in request.form:
            return jsonify(status="error", message="缺少图像或推理参数"), 400
        task_id = request.form.get("client_task_id") or uuid.uuid4().hex
        if not valid_id(task_id):
            return jsonify(status="error", message="任务ID格式无效"), 400
        form = request.form.to_dict()
        try:
            payload = json.loads(form["data"])
            if not isinstance(payload, dict):
                raise ValueError()
        except (ValueError, TypeError):
            return jsonify(status="error", message="推理参数必须为JSON对象"), 400
        with lock:
            cleanup()
            existing = read(task_id)
            if existing:
                return jsonify(task_id=task_id, status=existing["status"]), 202
            pending = sum(json.loads(p.read_text(encoding="utf-8"))["status"] not in TERMINAL
                          for p in root.glob("*/status.json"))
            if pending >= limit:
                return jsonify(status="error", message="推理队列已满，请稍后再试"), 429
            directory = root / task_id
            directory.mkdir(exist_ok=False)
            try:
                request.files["image"].save(directory / "input.image")
                progress_url = f"{callback_base}/inference_tasks/{task_id}/progress"
                form["progress_callback_url"] = progress_url
                payload["progress_callback_url"] = progress_url
                payload["progress_task_id"] = task_id
                form["data"] = json.dumps(payload, ensure_ascii=False)
                now = time.time()
                write(dict(task_id=task_id, status="queued", progress=0, stage="queued",
                           message="推理任务排队中", detail={}, created_at=now,
                           updated_at=now, last_progress_at=now))
                executor.submit(run, task_id, form)
            except Exception:
                shutil.rmtree(directory, ignore_errors=True)
                raise
        return jsonify(status="accepted", task_id=task_id), 202

    @app.get("/inference_tasks/<task_id>")
    def get_inference_task(task_id):
        with lock:
            task = read(task_id)
        if task is None:
            return jsonify(status="error", message="推理任务不存在或结果已过期"), 404
        age = time.time() - task["last_progress_at"]
        task["seconds_since_progress"] = round(age)
        task["stalled"] = task["status"] == "running" and age > stall_seconds
        task["worker_alive"] = task["status"] == "running" and time.time() - task.get("worker_heartbeat_at", 0) < 60
        if task["stalled"]:
            task["message"] = "长时间未收到新进度，后台任务仍在运行，请检查推理服务"
        return jsonify(task)

    @app.post("/inference_tasks/<task_id>/progress")
    def inference_task_progress(task_id):
        payload = request.get_json(silent=True) or {}
        with lock:
            task = read(task_id)
            if task is None:
                return jsonify(status="error", message="任务不存在"), 404
            if task["status"] in TERMINAL:
                return jsonify(status="ignored")
            # Callbacks report progress, not authoritative completion/failure.
            try:
                progress = max(task["progress"], min(99, int(payload.get("progress", task["progress"]))))
            except (TypeError, ValueError):
                return jsonify(status="error", message="进度格式无效"), 400
            stage = payload.get("stage") or task["stage"]
            detail = payload.get("detail") or task["detail"]
            changed = progress > task["progress"] or stage != task["stage"] or detail != task["detail"]
            update(task_id, progress=progress, stage=stage, detail=detail,
                   message=payload.get("message") or task["message"],
                   last_progress_at=time.time() if changed else task["last_progress_at"])
        return jsonify(status="ok")

    @app.get("/inference_tasks/<task_id>/result")
    def get_inference_result(task_id):
        with lock:
            task = read(task_id)
            if task is None:
                return jsonify(status="error", message="推理任务不存在或结果已过期"), 404
            if task["status"] == "error":
                return jsonify(status="error", message=task["message"]), 409
            if task["status"] != "success":
                return jsonify(status=task["status"], message="推理尚未完成"), 202
            return send_file(root / task_id / "result.json", mimetype="application/json", max_age=0)

    return {"read": read, "update": update, "root": root, "executor": executor}
