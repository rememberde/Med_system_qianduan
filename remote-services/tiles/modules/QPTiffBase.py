from abc import ABC, abstractmethod
from pathlib import Path
from typing import Tuple, List
import openslide

class QPTiffBase(ABC):
    """所有 QPTIFF 实现都要继承它：统一拿尺寸 / 关句柄 / 空图"""
    TILE_SIZE   = 512          # 类常量：一处改，处处改
    BLANK_COLOR = (0, 0, 0)    # 缺省黑边
    JPEG_QUALITY = 85          # 统一画质

    def __init__(self, image_path: str, tile_size: int | None = None) -> None:
        self.image_path = Path(image_path)
        if not self.image_path.exists():
            raise FileNotFoundError(image_path)
        self._slide = openslide.OpenSlide(str(self.image_path))
        self._tile_size = tile_size if tile_size is not None else self.TILE_SIZE

    # ---------- 公共属性 ----------
    @property
    def dimensions(self) -> Tuple[int, int]:
        return self._slide.dimensions

    @property
    def level_count(self) -> int:
        return self._slide.level_count

    @property
    def level_dimensions(self) -> List[Tuple[int, int]]:
        return list(self._slide.level_dimensions)

    def downsample(self, level: int) -> float:
        return self._slide.level_downsamples[level]

    # ---------- 公共工具 ----------
    @abstractmethod
    def get_tile(self, level: int, x: int, y: int) -> bytes:
        """子类必须实现：返回 JPEG 字节"""

    def close(self) -> None:
        if self._slide:
            self._slide.close()
            self._slide = None