# image_service.py
import openslide
from PIL import Image
from io import BytesIO
from typing import Tuple, List
from pathlib import Path
import numpy as np
from .QPTiffBase import QPTiffBase


class QPTiffImage():
    def __init__(self, image_path: str, tile_size: int = 512):
        self.image_path = Path(image_path)
        if not self.image_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")
        self._slide = openslide.OpenSlide(str(self.image_path))
        self._tile_size = tile_size
        

    # property 一个装饰器, 可以让方向像属性一样被访问, 不需要括号
    @property
    def dimensions(self) -> Tuple[int, int]:
        return self._slide.dimensions

    @property
    def level_count(self) -> int:
        print('level_count =', self._slide.level_count)
        return self._slide.level_count
    
    @property
    def level_dimensions(self) -> List[Tuple[int, int]]:
        # 关键：返回 OpenSlide 的真实每层尺寸，避免用 // 2^L 粗算
        print(list(self._slide.level_dimensions))
        return list(self._slide.level_dimensions)
    
    def downsample(self, level):
        return self._slide.level_downsamples[level]

    def get_tile(self, level: int, x: int, y: int) -> bytes:
        if level >= self.level_count or level < 0:
            raise ValueError("Level not available")

        # 使用 OpenSlide 的实际层级尺寸
        level_w, level_h = self._slide.level_dimensions[level]
        # print(f'level = {level}, level_w = {level_w}, level_h = {level_h}')
        
        # 计算当前层级的瓦片数量
        max_x = (level_w + self._tile_size - 1) // self._tile_size
        max_y = (level_h + self._tile_size - 1) // self._tile_size
        # print(f'maxx = {max_x}, maxy = {max_y}')

        # 越界检查
        if x < 0 or y < 0 or x >= max_x or y >= max_y:
            raise ValueError("Tile out of bounds")

        downsample = self.downsample(level)
        # 计算区域坐标 - 关键修改：直接使用 x, y 计算，不再做坐标转换
        region_x = x * self._tile_size * downsample
        region_y = y * self._tile_size * downsample
        # print(f'x = {x}, y = {y}, region_x = {region_x}, region_y = {region_y}')
        
        # 读取瓦片区域
        tile_img = self._slide.read_region(
            (int(region_x), int(region_y)),
            level,
            (self._tile_size, self._tile_size)
        )
        # 转换为 RGB/JPEG - 针对荧光图像优化
        if tile_img.mode == "RGBA":
            # RGBA模式：使用黑色背景合成
            bg = Image.new("RGB", tile_img.size, (0, 0, 0))
            bg.paste(tile_img, mask=tile_img.split()[-1])
            tile_img = bg
        elif tile_img.mode == "LA":
            # LA模式（亮度+透明度）：转换为灰度RGB
            tile_img = tile_img.convert("L").convert("RGB")
        elif tile_img.mode == "I" or tile_img.mode == "I;16":
            # 16位灰度图像：归一化到8位并转换为RGB
            import numpy as np
            arr = np.array(tile_img)
            if arr.dtype == np.uint16:
                # 16位转8位
                arr = (arr / 256).astype(np.uint8)
            elif arr.dtype == np.int32 or arr.dtype == np.float32:
                # 归一化到0-255
                arr = (arr - arr.min()) / (arr.max() - arr.min()) * 255
                arr = arr.astype(np.uint8)
            tile_img = Image.fromarray(arr).convert("RGB")
        elif tile_img.mode != "RGB":
            # 其他模式直接转换为RGB
            tile_img = tile_img.convert("RGB")

        buf = BytesIO()
        tile_img.save(buf, format="JPEG", quality=85, optimize=True)
        return buf.getvalue()
    
    def get_rgb_tile(self, level: int, x: int, y: int, channel_order: str = "BGR") -> bytes:
        """
        同时读取 level、level+1、level+2 三张灰度瓦片，
        拼成 RGB 图像后返回 JPEG 字节流。
        """
        print("进入RGB")
        if level < 0 or level + 2 >= self.level_count:
            raise ValueError("level / level+1 / level+2 超出范围")

        # 三个层级
        levels = (level, level + 1, level + 2)

        # 统一使用 level 的尺寸做边界判断（因为三张子图尺寸一样）
        level_w, level_h = self._slide.level_dimensions[level]
        max_x = (level_w + self._tile_size - 1) // self._tile_size
        max_y = (level_h + self._tile_size - 1) // self._tile_size
        print(f'x = {x}, y = {y}, max_x = {max_x}, max_y = {max_y}')
        if x < 0 or y < 0 or x >= max_x or y >= max_y:
            raise ValueError("Tile out of bounds")
        # 读取三张瓦片
        tiles = []
        # ds = self.downsample(level) # 这三个level大小都是一样的
        for lvl in levels:
            ds = self.downsample(lvl)
            print(f'level{lvl}, ds={ds}')
            region_x = int(x * self._tile_size * ds)
            region_y = int(y * self._tile_size * ds)

            tile_img = self._slide.read_region(
                (region_x, region_y),
                lvl,
                (self._tile_size, self._tile_size)
            ).convert("L")  # 先转单通道灰度

            tiles.append(np.array(tile_img))

        # 按指定顺序拼 RGB
        if channel_order.upper() == "BGR":
            rgb = np.stack([tiles[2], tiles[1], tiles[0]], axis=-1)
        else:  # RGB
            rgb = np.stack(tiles, axis=-1)

        rgb_img = Image.fromarray(rgb.astype(np.uint8), mode="RGB")

        # 转 JPEG 字节流
        buf = BytesIO()
        rgb_img.save(buf, format="JPEG", quality=85, optimize=True)
        return buf.getvalue()

    def close(self):
        if self._slide:
            self._slide.close()