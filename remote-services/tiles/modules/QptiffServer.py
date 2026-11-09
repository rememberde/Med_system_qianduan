from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response, JSONResponse
from PIL import Image
from io import BytesIO
from schemas.schemas import RegionRequest
import time
from modules.ImageServiceManager import ImageServiceManager


class QptiffServer:
    """
    把"打开文件 + 提供瓦片 + 提供 info"这三件事包在一个类里。
    对外只暴露 start() 方法，其余全是内部细节。
    """

    # -------------- 类常量 --------------
    TILE_SIZE: int = 512
    BLANK_JPEG: bytes  # 后面在 __init__ 里生成
    BASE_DIR: str = r"/home/xjm/share/upload"
    THUMBS_DIR = Path("/home/xjm/share/upload/thumbs")
    REAGIONS_DIR = Path("/home/xjm/share/upload/reagions")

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
            保存指定区域到文件
            ufs: 文件完整 MD5 的前 24 位
            region: 区域坐标和尺寸
            """
            
            server = pool.get_server(ufs)
            if server is None or server._service is None:
                return {"status": "error", "message": f"Image not found for ufs: {ufs}"}
            try:
                server._service.image.save_region(
                    region.level,
                    region.start_x,
                    region.start_y,
                    region.width,
                    region.height,
                    self.REAGIONS_DIR / f"{ufs}_{region.level}_{region.start_x}_{region.start_y}_{region.width}_{region.height}.jpg"
                )
                return {"status": "success", "message": "Region saved"}
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Failed to save region: {str(e)}")
            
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
                tile_bytes = server._service.image.get_tile(thumbnail_level, 0, 0)
                thumb_path = self.THUMBS_DIR / f"{ufs}.jpg"
                with open(thumb_path, "wb") as f:
                    f.write(tile_bytes)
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
    
    def _get_dimensions_in_um(self) -> tuple[float, float]:
        """返回图片的宽度和高度，单位为微米"""
        img = self._service.image
        um_per_px = img.get_um_per_px()
        w, h = (d * um_per_px for d in img.dimensions)
        return w, h
