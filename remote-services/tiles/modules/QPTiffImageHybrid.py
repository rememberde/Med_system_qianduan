import tifffile
import numpy as np
from PIL import Image, ImageDraw
from io import BytesIO
from typing import Optional
import zarr 
from .QPTiffBase import QPTiffBase
import cv2
import os



class QPTiffImageHybrid(QPTiffBase):
    def __init__(self, image_path: str, tile_size: int | None = None):
        super().__init__(image_path, tile_size)
        self._load_tifffile_info()
        
    def get_tile(self, level: int, x: int, y: int) -> bytes:
        """获取瓦片，优先使用tifffile，失败时使用openslide"""
        tile_bytes = self._get_tile_using_tifffile(level, x, y)
        
        if tile_bytes is None:
            raise RuntimeError(f"tifffile tile generation failed at level={level}, x={x}, y={y}")
        return tile_bytes
    
    def get_um_per_px(self) -> float | None:
        """公开 API：获取微米/像素分辨率，单位 μm/px"""
        return self._get_um_per_px()
    
    def _load_tifffile_info(self):
        """加载tifffile的基本信息"""
        try:
            with tifffile.TiffFile(str(self.image_path)) as tif:
                color, gray = self._scan_pages(tif)
                self._tif_info = {
                'num_pages': len(tif.pages),
                'pages_color': color,
                'pages_gray': gray,
            }
                    
        except Exception as e:
            print(f"Warning: Could not load tifffile info: {e}")
            self._tif_info = None

    def _get_um_per_px(self) -> float | None:
        """
        从 TIFF 文件中读取 X 方向分辨率并换算为 µm/px。
        仅支持 inch 与 cm 单位，其他情况返回 None。
        """
        try:
            with tifffile.TiffFile(str(self.image_path)) as tif:
                # 获取第一页的分辨率信息
                page = tif.pages[0]
                if hasattr(page, 'tags') and 'XResolution' in page.tags:
                    x_res = page.tags['XResolution'].value
                    if hasattr(page, 'tags') and 'ResolutionUnit' in page.tags:
                        unit = page.tags['ResolutionUnit'].value
                        
                        # 处理分辨率值（通常是一个分数）
                        if isinstance(x_res, tuple) and len(x_res) == 2:
                            res = x_res[0] / x_res[1]
                        else:
                            res = float(x_res)
                        
                        # 转换单位
                        if unit == 2:  # inch
                            return 25400 / res
                        elif unit == 3:  # centimeter
                            return 10000 / res
        except Exception as e:
            print(f"Warning: Could not read resolution: {e}")
        
        return None
    
    def _get_tile_using_tifffile(self, level: int, x: int, y: int) -> Optional[bytes]:
        """使用tifffile读取瓦片（保留颜色信息）"""
        if not self._tif_info or not self._tif_info['pages_gray']:
            return None
        try:
            tile_start_x, tile_start_y = self._calc_tile_start(x, y)
            channels = self._read_target_channels(level, tile_start_x, tile_start_y)
            rgb = self._stack_rgb(channels)
            if os.getenv("QPTIFF_TILE_DEBUG", "0").lower() in {"1", "true", "yes", "on"}:
                rgb = self._pad_to_tile_size_draw(rgb)
                return self._encode_jpeg_character(rgb, level, x, y)
            rgb = self._pad_to_tile_size(rgb)
            return self._encode_jpeg(rgb)
        
        except (KeyError, ValueError, tifffile.TiffFileError) as e:
            print(f"[WARN] 拿不到瓦片: {e}")
            return None

    def _scan_pages(self, tif: tifffile.TiffFile) -> tuple[list, list]:
        """扫描所有页，返回 (color_pages, gray_pages)"""
        color, gray = [], []
        for i, page in enumerate(tif.pages):
            try:
                info = self._extract_page_info(i, page)
                (color if info['is_color'] else gray).append(info)
            except Exception as e:
                print(f"Warning: Could not get info for page {i}: {e}")
        return color, gray
    
    def _extract_page_info(self, idx: int, page: tifffile.TiffPage) -> dict:
        """把单页信息提出来"""
        shape, dtype = page.shape, page.dtype
        is_color = len(shape) == 3 and shape[2] >= 3
        return {
            'index': idx,
            'shape': shape,
            'dtype': dtype,
            'is_color': is_color,
            'width': shape[1] if len(shape) >= 2 else shape[0],
        }
    
    def _calc_tile_start(self, x: int, y: int) -> tuple[int, int]:
        """ 1. 计算左上角坐标 """
        return x * self._tile_size, y * self._tile_size
    
    def _read_target_channels(self, level: int, start_x: int, start_y: int, width: int = None, height: int = None) -> list:
        """2. 读取指定 3 通道 """
        width = self._tile_size if width is None else width
        height = self._tile_size if height is None else height
        channels = []
        with tifffile.TiffFile(str(self.image_path)) as tif:
            base_shape = tif.pages[level].shape
            for tp in range(level, min(level + 3, len(tif.pages))):
                page = tif.pages[tp]
                if page.shape != base_shape or len(page.shape) != 2:
                    break
                ch = zarr.open(page.aszarr(), mode='r')[start_y : start_y + height, start_x : start_x + width]
                channels.append(ch)
        return channels
    
    def _stack_rgb(self, channels: list) -> np.ndarray:
        """ 3. 堆成RGB(BGR顺序) 并检查形状"""
        if any(ch.shape != channels[0].shape for ch in channels):
            print('不同通道大小不相同')
            raise ValueError('channels shape mismatch')
        if len(channels) < 3:
            channels.extend(np.zeros_like(channels[0]) for _ in range(3 - len(channels)))
        return np.stack([channels[2], channels[1], channels[0]], axis=-1)
        # return np.stack([channels[2], channels[0], channels[1]], axis=-1)        
        
    def _pad_to_tile_size(self, rgb: np.ndarray) -> np.ndarray:
        """4. 不满足tile_size时补充 """
        h, w = rgb.shape[ : 2]
        if h > self._tile_size and w > self._tile_size:
            return rgb
        padded = np.zeros((self._tile_size, self._tile_size, 3), dtype=np.uint8)
        padded[:h, :w] = rgb
        return padded
    
    def _pad_to_tile_size_draw(self, rgb: np.ndarray) -> np.ndarray:
        """
        补齐到 self._tile_size × self._tile_size，
        满足尺寸画绿线，否则画红线（右、下）。
        """
        h, w = rgb.shape[:2]
        tgt = self._tile_size

        # 先裁成不大于目标尺寸
        if h > tgt:
            rgb = rgb[:tgt]
        if w > tgt:
            rgb = rgb[:, :tgt]
        h, w = rgb.shape[:2]

        # 建黑底
        padded = np.zeros((tgt, tgt, 3), dtype=np.uint8)
        padded[:h, :w] = rgb

        # 颜色判断：是否被补齐
        needed_pad = (h < tgt) or (w < tgt)
        color = (255, 0, 0) if needed_pad else (0, 255, 0)  # 红 vs 绿
        thickness = max(1, tgt // 256)

        # 画右 + 下边界
        cv2.line(padded, (w, 0), (w, h), color, thickness)
        cv2.line(padded, (0, h), (w, h), color, thickness)

        return padded
        
    def _encode_jpeg(self, rgb: np.ndarray) -> bytes:
        """5. 编码成 JPEG """
        img = Image.fromarray(rgb.astype(np.uint8))
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=self.JPEG_QUALITY)
        return buf.getvalue()  
    
    def _encode_jpeg_character(self, rgb: np.ndarray, level: int, x: int, y: int) -> bytes:
        """6. 编码成 JPEG 字符"""
        text = f'L{level}X{x}Y{y}'
        H, W = rgb.shape[:2]
        # 选字体：0=简单，1=复杂但好看；字号按瓦片大小自适应
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = W / 256  # 256 像素瓦片≈1，512≈2
        thickness = max(1, int(font_scale * 2))
        (tw, th), _ = cv2.getTextSize(text, font, font_scale, thickness)

        # 居中坐标
        org = ((W - tw) // 2, (H + th) // 2)

        # 白字黑边：先描边再填充
        cv2.putText(rgb, text, org, font, font_scale, (0, 0, 0), thickness + 2, cv2.LINE_AA)
        cv2.putText(rgb, text, org, font, font_scale, (255, 255, 255), thickness, cv2.LINE_AA)

        # 2. 照常 JPEG 编码
        img = Image.fromarray(rgb)
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=self.JPEG_QUALITY)
        return buf.getvalue()
    
    def get_region_jpg(self, level: int, start_x: int, start_y: int, width: int, height: int, filter_config: dict = None):
        """
        根据传入的矩阵起点、宽高读取图像并保存为文件
        :param level: 金字塔级别
        :param start_x: 起点 X 坐标
        :param start_y: 起点 Y 坐标
        :param width: 区域宽度
        :param height: 区域高度
        :param filter_config: 过滤器配置字典
        :return: JPEG 二进制数据
        """
        try:
            # 读取指定区域
            channels = self._read_target_channels(level, start_x, start_y, width, height)
            rgb = self._stack_rgb(channels)
            
            # 应用过滤器（如果提供配置）
            if filter_config:
                from .ImageFilter import FilterManager
                filter_manager = FilterManager()
                rgb = filter_manager.apply_filters(rgb, filter_config)
            
            jpeg = self._encode_jpeg(rgb)
            return jpeg
        except Exception as e:
            print(f"get_region_jpg failed: {e}")
            raise   
        
    def save_choose_every_channel(self, channels: list, output_dir: str):
        """
        保存每个通道为单独的文件
        :param channels: 通道列表
        :param output_dir: 输出目录
        """
        os.makedirs(output_dir, exist_ok=True)
        for i, ch in enumerate(channels):
            ch_path = os.path.join(output_dir, f'channel_{i}.tif')
            tifffile.imwrite(ch_path, ch)
            print(f'Channel {i} saved to {ch_path}')
        
        
    def get_region_jpg_masked(
        self, level: int, start_x: int, start_y: int, width: int, height: int,
        poly_px: list[list[int]] | None = None, apply_mask: bool = False,
        filter_config: dict = None
    ) -> bytes:
        """
        矩形裁图 + 多边形外置黑
        poly_px: [[x,y], [x,y], ...]  像素坐标（绝对坐标，非相对）
        filter_config: 过滤器配置字典
        """
        # 1. 正常矩形裁图
        channels = self._read_target_channels(level, start_x, start_y, width, height)
        # self.save_choose_every_channel(channels, f'./output/channel_{level}_{start_x}_{start_y}_{width}_{height}')
        
        rgb = self._stack_rgb(channels)          # -> uint8 HWC

        if apply_mask and poly_px is not None and len(poly_px) >= 3:
            mask = Image.new('L', (width, height), 0)
            # 把绝对坐标平移到当前裁剪区域的相对坐标
            rel_poly = [(x - start_x, y - start_y) for x, y in poly_px]
            ImageDraw.Draw(mask).polygon(rel_poly, outline=255, fill=255)
            mask_np = np.array(mask, dtype=bool)
            rgb = rgb.copy()
            rgb[~mask_np] = 0

        # 应用过滤器（如果提供配置）
        if filter_config:
            from .ImageFilter import FilterManager
            filter_manager = FilterManager()
            rgb = filter_manager.apply_filters(rgb, filter_config)

        return self._encode_jpeg(rgb)
    
    def save_region(self, level: int, start_x: int, start_y: int, width: int, height: int, output_path: str, filter_config: dict = None):
        """
        根据传入的矩阵起点、宽高读取图像并保存为文件
        :param level: 金字塔级别
        :param start_x: 起点 X 坐标
        :param start_y: 起点 Y 坐标
        :param width: 区域宽度
        :param height: 区域高度
        :param output_path: 输出文件路径
        :param filter_config: 过滤器配置字典
        """
        try:
            # 读取指定区域
            channels = self._read_target_channels(level, start_x, start_y, width, height)
            rgb = self._stack_rgb(channels)
            
            # 应用过滤器（如果提供配置）
            if filter_config:
                from .ImageFilter import FilterManager
                filter_manager = FilterManager()
                rgb = filter_manager.apply_filters(rgb, filter_config)
            
            jpeg = self._encode_jpeg(rgb)
            # 保存为文件
            with open(output_path, 'wb') as f:
                f.write(jpeg)
                print(f"Region saved to {output_path}")
        except Exception as e:
            print(f"Error saving region: {e}")
            raise
