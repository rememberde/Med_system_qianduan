from __future__ import annotations
import asyncio
import atexit
import logging
import os
import uuid
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response, JSONResponse
from PIL import Image
from io import BytesIO

from modules.ImageServiceManager import ImageServiceManager
from modules.ServerPool import ServerPool
from modules.ImageFilter import FilterManager

from schemas.schemas import RegionRequest

import httpx, json
from async_inference_client import wait_for_inference_task

import time

# 获取环境变量或使用默认值
QPTIFF_SHARE = os.getenv('qptiff_share', '/home/xjm/share/upload')
print(QPTIFF_SHARE)
 
import numpy as np
from shapely.geometry import Polygon
from shapely.vectorized import contains   # 向量化神器

logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

class QptiffServer:
    """
    把"打开文件 + 提供瓦片 + 提供 info"这三件事包在一个类里。
    对外只暴露 start() 方法，其余全是内部细节。
    """

    # -------------- 类常量 --------------
    TILE_SIZE: int = 512
    BLANK_JPEG: bytes  # 后面在 __init__ 里生成
    BASE_DIR: str = QPTIFF_SHARE
    THUMBS_DIR = Path(QPTIFF_SHARE) / "thumbs"
    REAGIONS_DIR = Path(QPTIFF_SHARE) / "reagions"
    
    # INFERENCE_URL = "http://172.27.111.135:5201/predict"
    INFERENCE_URL = "http://172.27.111.135:5000/chromosomeDetectSuper"

    # -------------- 构造/析构 --------------
    def __init__(self, ufs: str) -> None:
        """初始化：打开图片、生成空白瓦片、注册清理函数"""
        self.ufs = ufs
        self.file_path = Path(self.BASE_DIR) / f"{ufs}.qptiff"
        self._service = self._open_image()
        self._make_blank_tile()
        self.last_accessed = time.time() 

    # -------------- 公开接口 --------------
    def start(self, host: str = "0.0.0.0", port: int = 8000) -> None:
        """启动 FastAPI 服务器，只有这一行是暴露给外面的"""
        uvicorn.run(self._build_app(), host=host, port=port)

    def close(self) -> None:
        """关掉底层句柄(会被 atexit 自动调用)"""
        logger.info("调用 clean")
        if self._service:
            self._service.close()

    # -------------- 内部工具 --------------
    def _open_image(self) -> ImageServiceManager | None:
        """尝试打开图片文件，失败就返回 None"""
        try:
            svc = ImageServiceManager.get_instance(
                str(self.file_path), use_hybrid=True, tile_size=self.TILE_SIZE
            )
            logger.info("✅ Loaded image: %s", self.file_path.name)
            logger.info("   Dimensions: %s", svc.image.dimensions)
            logger.info("   Levels: %s", svc.image.level_count)
            return svc
        except Exception as e:
            logger.error("❌ Failed to load image: %s", e)
            return None

    def _make_blank_tile(self) -> None:
        """生成一张 256×256 的黑色 JPEG，后面遇到异常直接返回它"""
        blank = Image.new("RGB", (256, 256), color=(0, 0, 0))
        buf = BytesIO()
        blank.save(buf, format="JPEG", quality=75)
        self.BLANK_JPEG = buf.getvalue()

    # -------------- FastAPI 构造 --------------
    def _build_app(self) -> FastAPI:
        """把路由绑到实例方法上，返回一个 FastAPI 对象"""
        app = FastAPI(title="QPTIFF Tile Microservice")
        pool = ServerPool()  # 创建单例池
        pool.set_server_class(QptiffServer)
        region_tasks = {}
        task_ttl_seconds = 60 * 60

        def prune_region_tasks():
            now = time.time()
            expired = [
                task_id
                for task_id, task in region_tasks.items()
                if task.get("status") in {"success", "error"}
                and now - task.get("updated_at", now) > task_ttl_seconds
            ]
            for task_id in expired:
                region_tasks.pop(task_id, None)

        def update_region_task(task_id: str, **updates):
            task = region_tasks.get(task_id)
            if not task:
                return
            if "progress" in updates:
                try:
                    next_progress = int(updates["progress"])
                except Exception:
                    next_progress = int(task.get("progress", 0))

                if updates.get("status") == "success":
                    updates["progress"] = 100
                elif updates.get("status") == "error":
                    updates["progress"] = max(int(task.get("progress", 0)), min(100, next_progress))
                else:
                    updates["progress"] = max(int(task.get("progress", 0)), max(0, min(99, next_progress)))
            task.update(updates)
            task["updated_at"] = time.time()

        # 瓦片路由
        @app.get("/tiles/{ufs}/{z:int}/{x:int}/{y:int}.jpg")
        async def get_tile(ufs: str, z: int, x: int, y: int) -> Response:
            server = pool.get_server(ufs)
            if server is None or server._service is None:
                raise HTTPException(status_code=500, detail="Image service not ready")

            try:
                tile_bytes = server._service.image.get_tile(z, x, y)
            except ValueError:
                logger.warning("ValueError: ufs=%s, z=%s, x=%s, y=%s", ufs, z, x, y)
                tile_bytes = self.BLANK_JPEG
            except Exception as e:
                logger.exception("Exception: ufs=%s, z=%s, x=%s, y=%s, %s", ufs, z, x, y, e)
                tile_bytes = self.BLANK_JPEG

            return Response(
                tile_bytes,
                media_type="image/jpeg",
                headers={"Cache-Control": "public, max-age=31536000, immutable"},
            )

        # info 路由
        @app.get("/info/{ufs}")
        async def info(ufs: str) -> dict:
            server = pool.get_server(ufs)
            if server is None or server._service is None:
                return {"status": "error", "message": f"Image not found for ufs: {ufs}"}

            level_map, clean_dims = server._extract_level_pyramid()
            w, h = server._get_dimensions_in_um()
            return {
                "status": "ok",
                "ufs": ufs,
                "filename": f"{ufs}.qptiff",
                "dimensions": (w, h),
                "level_count": len(level_map),
                "level_dimensions": clean_dims,
                "level_map": level_map,
                "tile_size": self.TILE_SIZE,
            }

        @app.post("/{ufs}/save_region")
        async def save_region(ufs: str, region: RegionRequest) -> dict:
            """
            保存指定区域到文件，并将图片发送到推理服务器获取结果
            region 里的坐标是在前端坐标系下的微米坐标, 其中区域多边形点是去除了最后一个重复的点(前端最后一个点与第一个点重复)
            """
            
            server = pool.get_server(ufs)
            
            if server is None or server._service is None:
                return {"status": "error", "message": f"Image not found for ufs: {ufs}"}

            # 转换为后端坐标系下(左上角为起点)的像素坐标
            start_x, start_y, width, height = server._get_real_pos(
                region.start_x, region.start_y, region.width, region.height
            )
            roi_poly_px = server._get_real_pos_pts(region.polygon)
            poly = Polygon(roi_poly_px)
            
            # 构造保存文件的路径
            file_name = f"{ufs}_{region.level}_{int(start_x)}_{int(start_y)}_{int(width)}_{int(height)}.jpg"
            file_path = self.REAGIONS_DIR / file_name

            try:
                # 创建过滤器配置
                filter_manager = FilterManager()
                filter_config = filter_manager.create_filter_config(
                    filter_enable=region.filter_enable,
                    filter_window=region.filter_window,
                    filter_level=region.filter_level,
                    filter_red=region.filter_red,
                    filter_green=region.filter_green,
                    filter_blue=region.filter_blue
                )
                
                # 1. 保存图片到本地 (带过滤器)
                server._service.image.save_region(
                    region.level,
                    int(start_x),
                    int(start_y),    
                    int(width),
                    int(height),
                    str(file_path), # 确保转为字符串路径
                    filter_config=filter_config if region.filter_enable else None
                )
                
                # 2. 发送图片到推理服务器
                inference_result = {}
                
                # 使用异步客户端发送请求，避免阻塞 FastAPI 主线程
                async with httpx.AsyncClient(trust_env=False) as client:
                    with open(file_path, "rb") as f:
                        files = {
                            'image': (file_name, f, 'image/jpeg')
                        }
                        data = {
                            "data": json.dumps({          # 对应 request.form['data']
                                "use_sahi": True,
                                "visualize": False,
                                "save_result": False,
                                "darkBackgroundFilter": getattr(region, 'darkBackgroundFilter', True),
                                "dark_filter_input_filtered": bool(region.filter_enable),
                                "dark_filter_original": {
                                    'ufs': ufs,
                                    'region': dict({key: value for key, value in region.model_dump().items()
                                        if key in ('level','start_x','start_y','width','height','polygon')},
                                        polygon_type='rectangle'),
                                },
                            })
                        }
                        response = await client.post(
                            self.INFERENCE_URL, 
                            files=files, 
                            data=data, 
                            timeout=600.0
                        )
                        
                        if response.status_code == 200:
                            inference_result = response.json()
                            if (region.polygon_type == 'polygon'): # 如果输入的多边形不是矩形，需要根据多边形进行过滤
                                inference_result = server.filter_masks_by_poly_all(inference_result, poly, start_x, start_y)
                            geojson = server.masks_to_geojson(
                                inference_result["content"],
                                int(start_x), int(start_y)
                            )
                        else:
                            print(f"Inference Error: {response.text}")
                            geojson = {"type": "FeatureCollection", "features": []}
                            

                # 3. 返回结果 (包含本地保存状态和推理结果)
                return {
                    "status": "success", 
                    "message": "Region saved and analyzed",
                    "local_file": str(file_path),
                    "inference": geojson,
                    "labels": inference_result["labels"],
                    "result_type": inference_result.get("result_type", "full_analysis"),
                    "fluorescence_detected": inference_result.get(
                        "fluorescence_detected", True
                    ),
                    "stats": inference_result.get("stats", {}),
                }

            except Exception as e:
                # 打印详细错误日志以便调试
                import traceback
                traceback.print_exc()
                raise HTTPException(status_code=500, detail=f"Failed to process region: {str(e)}")

        @app.post("/{ufs}/crop_region")
        async def crop_region(ufs: str, region: RegionRequest) -> Response:
            """
            只裁剪区域图像，不触发 AI 推理。
            给后训练服务使用：qptiff 读取/坐标转换仍留在 qptiff 专用环境里。
            """
            server = pool.get_server(ufs)
            if server is None or server._service is None:
                raise HTTPException(status_code=404, detail=f"Image not found for ufs: {ufs}")

            try:
                start_x, start_y, width, height = server._get_real_pos(
                    region.start_x, region.start_y, region.width, region.height
                )
                roi_poly_px = server._get_real_pos_pts(region.polygon)

                filter_manager = FilterManager()
                filter_config = filter_manager.create_filter_config(
                    filter_enable=region.filter_enable,
                    filter_window=region.filter_window,
                    filter_level=region.filter_level,
                    filter_red=region.filter_red,
                    filter_green=region.filter_green,
                    filter_blue=region.filter_blue,
                    filter_algorithm="center",
                )

                jpeg_bytes = server._service.image.get_region_jpg_masked(
                    region.level,
                    int(start_x),
                    int(start_y),
                    int(width),
                    int(height),
                    poly_px=roi_poly_px,
                    apply_mask=(region.polygon_type == "polygon"),
                    filter_config=filter_config if region.filter_enable else None,
                )

                return Response(
                    jpeg_bytes,
                    media_type="image/jpeg",
                    headers={
                        "X-Region-Start-X": str(int(start_x)),
                        "X-Region-Start-Y": str(int(start_y)),
                        "X-Region-Width": str(int(width)),
                        "X-Region-Height": str(int(height)),
                    },
                )
            except Exception as e:
                import traceback
                traceback.print_exc()
                raise HTTPException(status_code=500, detail=f"Failed to crop region: {str(e)}")
        
        async def process_post_region(
            ufs: str,
            region: RegionRequest,
            progress=None,
            task_id: str = None,
        ) -> dict:
            """
            内存直传版本：不再落盘，直接裁图 → 推理 → 返回
            """
            def set_progress(percent: int, stage: str, message: str):
                if progress:
                    progress(percent, stage, message)

            start_time = time.time()
            access_time = time.time()
            set_progress(2, "prepare", "正在获取切片服务")
            server = pool.get_server(ufs)
            print(f"获取服务用时{time.time() - access_time}s")
            if server is None or server._service is None:
                return {"status": "error", "message": f"Image not found for ufs: {ufs}"}

            # 1. 坐标转换
            set_progress(4, "coordinate", "正在转换区域坐标")
            start_x, start_y, width, height = server._get_real_pos(
                region.start_x, region.start_y, region.width, region.height
            )
            roi_poly_px = server._get_real_pos_pts(region.polygon)

            # 创建过滤器配置
            set_progress(6, "filter", "正在准备滤镜参数")
            cell_mode = region.cellMode or region.cellAssignmentMode or "merge"
            logger.info(f"post_region cell_mode={cell_mode}")

            filter_manager = FilterManager()
            filter_config = filter_manager.create_filter_config(
                filter_enable=region.filter_enable,
                filter_window=region.filter_window,
                filter_level=region.filter_level,
                filter_red=region.filter_red,
                filter_green=region.filter_green,
                filter_blue=region.filter_blue,
                filter_algorithm='center' # bound
            )

            # 2. 内存裁图
            set_progress(8, "crop", "正在裁剪区域图像")
            access_time = time.time()
            # jpeg_bytes = server._service.image.get_region_jpg(
            #     region.level, int(start_x), int(start_y), int(width), int(height)
            # )
            jpeg_bytes = await asyncio.to_thread(
                server._service.image.get_region_jpg_masked,
                region.level,
                int(start_x),
                int(start_y),
                int(width),
                int(height),
                poly_px=roi_poly_px,
                apply_mask=(region.polygon_type == "polygon"),  # 仅多边形才置黑
                filter_config=filter_config if region.filter_enable else None
            )
            print(f"裁剪图片用时{time.time() - access_time}s")
            file_name = f"{ufs}_{region.level}_{int(start_x)}_{int(start_y)}_{int(width)}_{int(height)}.jpg"

            # 3. 上传
            set_progress(8, "inference", "正在提交远程AI检测")
            async with httpx.AsyncClient(trust_env=False) as client:
                files = {"image": (file_name, BytesIO(jpeg_bytes), "image/jpeg")}
                payload = {
                    "use_sahi": True,
                    "visualize": False,
                    "save_result": False,
                    "cellMode": cell_mode,
                    "cellAssignmentMode": cell_mode,
                }
                payload['darkBackgroundFilter'] = getattr(region, 'darkBackgroundFilter', True)
                payload['dark_filter_input_filtered'] = bool(region.filter_enable)
                if region.filter_enable:
                    payload['dark_filter_original'] = {
                        'ufs': ufs,
                        'region': {key: value for key, value in region.model_dump().items()
                            if key in ('level','start_x','start_y','width','height','polygon','polygon_type')},
                    }
                fluorescence_model_id = (
                    getattr(region, "fluorescenceModelId", None)
                    or getattr(region, "fluorescence_model_id", None)
                )
                if fluorescence_model_id:
                    payload["fluorescenceModelId"] = fluorescence_model_id
                    payload["fluorescence_model_id"] = fluorescence_model_id
                segmentation_model_id = (
                    getattr(region, "segmentationModelId", None)
                    or getattr(region, "segmentation_model_id", None)
                    or getattr(region, "cellSegmentationModelId", None)
                    or getattr(region, "cell_segmentation_model_id", None)
                    or "base-vgdonet-amodal"
                )
                payload["segmentationModelId"] = segmentation_model_id
                payload["segmentation_model_id"] = segmentation_model_id
                payload["cellSegmentationModelId"] = segmentation_model_id
                payload["cell_segmentation_model_id"] = segmentation_model_id
                segmentation_confidence = (
                    getattr(region, "segmentationConfidence", None)
                    or getattr(region, "segmentation_confidence", None)
                    or getattr(region, "cellSegmentationConfidence", None)
                    or getattr(region, "cell_segmentation_confidence", None)
                )
                fluorescence_confidence = (
                    getattr(region, "fluorescenceConfidence", None)
                    or getattr(region, "fluorescence_confidence", None)
                    or getattr(region, "fluorescenceScoreThreshold", None)
                    or getattr(region, "fluorescence_score_threshold", None)
                )
                if segmentation_confidence is not None:
                    payload["segmentationConfidence"] = float(segmentation_confidence)
                    payload["segmentation_confidence"] = float(segmentation_confidence)
                    payload["cellSegmentationConfidence"] = float(segmentation_confidence)
                    payload["cell_segmentation_confidence"] = float(segmentation_confidence)
                if fluorescence_confidence is not None:
                    payload["fluorescenceConfidence"] = float(fluorescence_confidence)
                    payload["fluorescence_confidence"] = float(fluorescence_confidence)
                    payload["fluorescenceScoreThreshold"] = float(fluorescence_confidence)
                    payload["fluorescence_score_threshold"] = float(fluorescence_confidence)
                logger.info(
                    f"post_region segmentation_model_id={segmentation_model_id}, "
                    f"segmentation_confidence={segmentation_confidence}, "
                    f"fluorescence_confidence={fluorescence_confidence}"
                )
                if task_id:
                    payload["progress_task_id"] = task_id
                    payload["progress_callback_url"] = f"http://127.0.0.1:7001/region_tasks/{task_id}"
                data = {
                    "data": json.dumps(payload),
                    "progress_task_id": task_id or "",
                    "progress_callback_url": payload.get("progress_callback_url", ""),
                }
                access_time = time.time()
                def inference_status(snapshot):
                    if task_id:
                        update_region_task(
                            task_id,
                            inference_task_id=snapshot['task_id'],
                            stalled=snapshot.get('stalled', False),
                            worker_alive=snapshot.get('worker_alive', False),
                            detail=snapshot.get('detail', {}),
                            seconds_since_progress=snapshot.get('seconds_since_progress', 0),
                        )
                response = await wait_for_inference_task(
                    client, self.INFERENCE_URL, files, data,
                    progress=set_progress, task_id=task_id, on_status=inference_status,
                )
                print(f"后台AI任务用时{time.time() - access_time}s")

            if response.status_code == 200:
                access_time = time.time()
                set_progress(96, "parse", "正在解析AI检测结果")
                inference_result = await asyncio.to_thread(response.json)
                print(f"获取推理结果用时{time.time() - access_time}s")
                access_time = time.time()
                set_progress(98, "geojson", "正在转换显示数据")
                geojson = await asyncio.to_thread(server.masks_to_geojson, inference_result["content"], int(start_x), int(start_y))
                if region.polygon_type == "polygon":
                    geojson = await asyncio.to_thread(server.clip_geojson_to_region, geojson, roi_poly_px)
                print(f"数据转换用时{time.time() - access_time}s")
                print(f"总共用时{time.time() - start_time}s")
            else:
                logger.error("Inference Error: %s", response.text)
                inference_result = {}
                geojson = {"type": "FeatureCollection", "features": []}

            set_progress(99, "finalize", "正在返回区域结果")
            return {
                "status": "success",
                "message": "Region analyzed (memory only)",
                "local_file": None,
                "inference": geojson,
                "labels": inference_result.get("labels", []),
                "result_type": inference_result.get("result_type", "full_analysis"),
                "fluorescence_detected": inference_result.get(
                    "fluorescence_detected", True
                ),
                "stats": inference_result.get("stats", {}),
            }

        @app.post("/{ufs}/post_region")                       # ← 新接口
        async def post_region(ufs: str, region: RegionRequest) -> dict:
            return await process_post_region(ufs, region)

        @app.post("/{ufs}/post_region_task")
        async def post_region_task(ufs: str, region: RegionRequest) -> dict:
            prune_region_tasks()
            task_id = uuid.uuid4().hex
            region_tasks[task_id] = {
                "status": "queued",
                "progress": 0,
                "stage": "queued",
                "message": "区域任务已提交",
                "created_at": time.time(),
                "updated_at": time.time(),
            }

            def progress_cb(percent: int, stage: str, message: str):
                update_region_task(
                    task_id,
                    status="running",
                    progress=max(0, min(99, int(percent))),
                    stage=stage,
                    message=message,
                )

            async def runner():
                try:
                    update_region_task(
                        task_id,
                        status="running",
                        progress=1,
                        stage="start",
                        message="区域任务开始处理",
                    )
                    result = await process_post_region(ufs, region, progress_cb, task_id)
                    if result.get("status") == "error":
                        raise RuntimeError(result.get("message") or "区域处理失败")
                    update_region_task(
                        task_id,
                        status="success",
                        progress=100,
                        stage="done",
                        message="区域处理完成",
                        result=result,
                    )
                except Exception as exc:
                    logger.exception("Region task failed: %s", task_id)
                    update_region_task(
                        task_id,
                        status="error",
                        progress=100,
                        stage="error",
                        message=str(exc) or type(exc).__name__,
                    )

            asyncio.create_task(runner())
            return {"status": "accepted", "task_id": task_id}

        @app.get("/region_tasks/{task_id}")
        async def get_region_task(task_id: str) -> dict:
            prune_region_tasks()
            task = region_tasks.get(task_id)
            if not task:
                raise HTTPException(status_code=404, detail="Region task not found")
            return task

        @app.post("/region_tasks/{task_id}")
        async def update_region_task_from_worker(task_id: str, payload: dict) -> dict:
            task = region_tasks.get(task_id)
            if not task:
                raise HTTPException(status_code=404, detail="Region task not found")

            if task.get("status") in {"success", "error"}:
                return {"status": "ignored"}

            progress = payload.get("progress", task.get("progress", 0))
            try:
                progress = int(progress)
            except Exception:
                progress = task.get("progress", 0)

            update_region_task(
                task_id,
                status=payload.get("status", "running"),
                progress=max(0, min(99, progress)),
                stage=payload.get("stage", task.get("stage", "running")),
                message=payload.get("message", task.get("message", "正在处理区域")),
                detail=payload.get("detail", task.get("detail", {})),
            )
            return {"status": "ok"}
        
        @app.get("/health")
        async def health_check() -> dict:
            return {"status": "healthy", "server_count": len(pool.servers)}
        
        @app.post("/{ufs}/save_thumbnail")
        async def save_thumbnail(ufs: str) -> dict:
            """
            仅保存缩略图到磁盘，不返回图片。
            ufs: 文件完整 MD5 的前 24 位
            """
            server = pool.get_server(ufs)
            if server is None or server._service is None:
                return {"status": "error", "message": f"Image not found for ufs: {ufs}"}
            try:
                level_map, clean_dims = server._extract_level_pyramid()
                thumbnail_level = level_map[-1]
                level_width, level_height = clean_dims[-1]
                scale = min(1.0, 512 / max(level_width, level_height))
                thumb_width = max(1, round(level_width * scale))
                thumb_height = max(1, round(level_height * scale))
                thumbnail = Image.new("RGB", (thumb_width, thumb_height), (0, 0, 0))
                for tile_y in range((level_height + self.TILE_SIZE - 1) // self.TILE_SIZE):
                    for tile_x in range((level_width + self.TILE_SIZE - 1) // self.TILE_SIZE):
                        tile_bytes = server._service.image.get_tile(thumbnail_level, tile_x, tile_y)
                        with Image.open(BytesIO(tile_bytes)) as tile:
                            src_width = min(self.TILE_SIZE, level_width - tile_x * self.TILE_SIZE)
                            src_height = min(self.TILE_SIZE, level_height - tile_y * self.TILE_SIZE)
                            left = round(tile_x * self.TILE_SIZE * scale)
                            top = round(tile_y * self.TILE_SIZE * scale)
                            right = min(thumb_width, round((tile_x * self.TILE_SIZE + src_width) * scale))
                            bottom = min(thumb_height, round((tile_y * self.TILE_SIZE + src_height) * scale))
                            if right > left and bottom > top:
                                thumbnail.paste(tile.crop((0, 0, src_width, src_height)).resize(
                                    (right - left, bottom - top), Image.Resampling.BILINEAR
                                ), (left, top))
                thumb_path = self.THUMBS_DIR / f"{ufs}.jpg"
                temporary_path = thumb_path.with_suffix(".tmp")
                thumbnail.save(temporary_path, format="JPEG", quality=85)
                os.replace(temporary_path, thumb_path)
                return JSONResponse(
                    content={"status": "success", "message": "Thumbnail saved", "thumb_url": f"/public/thumbs/{ufs}.jpg"},
                    status_code=201
                )
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Failed to save thumbnail: {str(e)}")
            finally:
                pool.remove_server(ufs)
        
        @app.post("/cleanup")
        async def cleanup() -> dict:
            pool.cleanup_all()
            return {"status": "success", "message": "All servers cleaned up"}
        
        return app

    def _extract_level_pyramid(self) -> tuple[list[int], list[tuple[int, int]]]:
        """
        返回 (level_map, level_dimensions)
        保证同宽层级只取第一次出现，保持原顺序。
        """
        pages = self._service.image._tif_info["pages_gray"]
        seen, lvl_map, dims = set(), [], []
        for idx, (h, w) in ((p["index"], p["shape"]) for p in pages):
            if w not in seen:
                seen.add(w)
                lvl_map.append(idx)
                dims.append((w, h))
        return lvl_map, dims
    
    def get_um_per_px(self) -> float:
        """返回图片的微米-per-像素比例"""
        img = self._service.image
        return img.get_um_per_px()
    
    def _get_dimensions_in_um(self) -> tuple[float, float]:
        """返回图片的宽度和高度，单位为微米"""
        img = self._service.image
        um_per_px = img.get_um_per_px()
        w, h = (d * um_per_px for d in img.dimensions)
        return w, h
    
    def _get_real_pos(self, start_x, start_y, width, height):
        """
        将微米坐标转换为像素坐标
        """
        img = self._service.image
        um_per_px = img.get_um_per_px()
        img_width, img_height = img.dimensions
        real_start_x = int(start_x / um_per_px)
        real_width = int(width / um_per_px)
        real_height = int(height / um_per_px)
        real_start_y = img_height - int(start_y / um_per_px) - real_height
        return real_start_x, real_start_y, real_width, real_height
    
    def _get_real_pos_pts(self, pts: list[list[int]]) -> list[list[int]]:
        """
        把微米整数顶点一次性转成像素坐标(坐标系也做对应转换, 左下角为起点改为左上角为起点)
        pts: [[x, y], [x, y], ...]  微米
        return: [[x, y], [x, y], ...]  像素(整数)
        """
        img = self._service.image
        um_per_px = img.get_um_per_px()
        img_h = img.dimensions[1]
        # 向量化：整列计算
        pts = np.array(pts, dtype=float)
        px_x = pts[:, 0] / um_per_px
        px_y = img_h - pts[:, 1] / um_per_px        # Y 翻转
        return np.round(np.column_stack([px_x, px_y])).astype(int).tolist()
    
    def masks_to_geojson(self,
                     masks: List[List[List[int]]],
                     start_x: int,
                     start_y: int,
                     ) -> Dict[str, Any]:
        """
        将像素轮廓直接转成 GeoJSON，坐标 = (原图绝对像素 + 瓦片偏移) * 微米/像素
        不写入任何 properties。
        """
        um_per_px = self.get_um_per_px()
        width, height = self._get_dimensions_in_um()
        features: List[Dict[str, Any]] = []

        for inst in masks:
            if isinstance(inst[0], dict):          # dict
                ring_px = [[p['x'], p['y']] for p in inst]
            else:     
                ring_px = [[p[0], p[1]] for p in inst[0]]
            # 1. 闭合
            # if ring_px[0] != ring_px[-1]:
            #     ring_px = ring_px + [ring_px[0]]
            # print(ring_px)
            # 2. 先加偏移，再转微米
            ring_um = [
                [(x + start_x) * um_per_px, height - (y + start_y) * um_per_px]
                for x, y in ring_px
            ]

            features.append({
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [ring_um]
                }
                # properties 整个去掉
            })

        return {
            "type": "FeatureCollection",
            "features": features
        }

    def clip_geojson_to_region(self, geojson: Dict[str, Any], roi_poly_px: List[List[float]], min_area_ratio: float = 0.1) -> Dict[str, Any]:
        """Clip predicted cell contours to the submitted polygon ROI.

        Inference runs on the polygon-masked bounding rectangle, so the model can
        still emit predictions over the black exterior. Clip those predictions
        after converting them to the viewer's global micrometer coordinates.
        """
        if not roi_poly_px or len(roi_poly_px) < 3:
            return geojson

        um_per_px = self.get_um_per_px()
        _, image_height_um = self._get_dimensions_in_um()
        roi_coords_um = [
            (float(x) * um_per_px, image_height_um - float(y) * um_per_px)
            for x, y in roi_poly_px
        ]
        roi = Polygon(roi_coords_um)
        if not roi.is_valid:
            roi = roi.buffer(0)
        if roi.is_empty or roi.area <= 0:
            return {**geojson, "features": []}

        clipped_features = []
        for feature in geojson.get("features", []):
            geometry = feature.get("geometry") or {}
            rings = geometry.get("coordinates") or []
            if geometry.get("type") != "Polygon" or not rings or len(rings[0]) < 3:
                continue

            predicted = Polygon(rings[0], rings[1:])
            if not predicted.is_valid:
                predicted = predicted.buffer(0)
            if predicted.is_empty or predicted.area <= 0:
                continue

            clipped = predicted.intersection(roi)
            if clipped.is_empty:
                continue
            if clipped.geom_type == "Polygon":
                pieces = [clipped]
            else:
                pieces = [
                    part
                    for part in getattr(clipped, "geoms", [])
                    if part.geom_type == "Polygon" and part.area > 0
                ]
            if not pieces:
                continue

            # A single predicted cell remains one feature; discard tiny slivers
            # created when a prediction barely touches the region boundary.
            kept = max(pieces, key=lambda part: part.area)
            if kept.area / predicted.area < min_area_ratio:
                continue

            output_rings = [
                [[float(x), float(y)] for x, y in kept.exterior.coords]
            ]
            output_rings.extend(
                [[float(x), float(y)] for x, y in interior.coords]
                for interior in kept.interiors
            )
            clipped_feature = dict(feature)
            clipped_feature["geometry"] = {
                "type": "Polygon",
                "coordinates": output_rings,
            }
            clipped_features.append(clipped_feature)

        print(
            f"[clip_geojson_to_region] polygon ROI: "
            f"{len(geojson.get('features', []))} -> {len(clipped_features)} instances"
        )
        return {**geojson, "features": clipped_features}

    def filter_masks_by_poly(self, inference_result: dict, poly: list, offset_x: float, offset_y: float):
        """
        只保留重心在 poly 多边形内的实例
        inference_result: {'masks': [[[[x,y],...], ...]], ...}
        poly:      [[x1,y1], [x2,y2], ...]  已 int 微米
        """
        new_masks = []
        cents_x, cents_y = [], []
        for inst in inference_result["masks"]:
            shell = np.array(inst[0], dtype=float)      # 外环
            cx, cy = shell.mean(axis=0)                 # 重心
            cents_x.append(cx + offset_x)
            cents_y.append(cy + offset_y)
        mask = contains(poly, np.array(cents_x), np.array(cents_y))
        new_masks = [inst for flag, inst in zip(mask, inference_result["masks"]) if flag]
        before = len(inference_result["masks"])
        after = len(new_masks)
        print(f"[filter_masks_by_poly] 过滤前实例数: {before}, 过滤后: {after}, 保留率: {after/before:.1%}")

        inference_result["masks"] = new_masks
        return inference_result
    
    def filter_masks_by_poly_all(self, inference_result: dict, poly: list, offset_x: float, offset_y: float):
        """
        只保留重心在 poly 多边形内的实例
        inference_result: {'content': [[{'x': 157.0, 'y': 147.0}, {..}], [...]...],
                            'labels': ['1红点', '2红点', ...]}
        poly:      [[x1,y1], [x2,y2], ...]  已 int 微米
        """
        new_masks = []
        cents_x, cents_y = [], []
        labels = inference_result["labels"]
        for inst in inference_result["content"]:
            print(inst)
            shell = np.array(inst[0], dtype=float)      # 外环
            cx, cy = shell.mean(axis=0)                 # 重心
            cents_x.append(cx + offset_x)
            cents_y.append(cy + offset_y)
        mask = contains(poly, np.array(cents_x), np.array(cents_y))
        new_masks = [inst for flag, inst in zip(mask, inference_result["masks"]) if flag]
        before = len(inference_result["masks"])
        after = len(new_masks)
        print(f"[filter_masks_by_poly] 过滤前实例数: {before}, 过滤后: {after}, 保留率: {after/before:.1%}")

        inference_result["content"] = new_masks
        return inference_result
        
    
# -------------- 程序入口 --------------
if __name__ == "__main__":
    @atexit.register
    def global_cleanup():
        logger.info("🧹 Performing global cleanup...")
        ServerPool().cleanup_all()
        ImageServiceManager.close_all()
    
    server = QptiffServer.__new__(QptiffServer)
    server.ufs = "placeholder"  # 设置占位符
    server.file_path = None
    server._service = None
    server._make_blank_tile()
    server.start(port=7001)
