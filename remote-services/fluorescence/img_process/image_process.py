from typing import List
from PIL import Image, ImageEnhance
class ImageProcessor:
    """图像处理器 - 处理图像的通道过滤和增强"""
    
    @staticmethod
    def rgb_filter(img: Image.Image, channels_to_remove: List[str]) -> Image.Image:
        """移除指定颜色通道并增强亮度"""
        if img.mode == 'RGBA':
            r, g, b, a = img.split()
        elif img.mode == 'RGB':
            r, g, b = img.split()
        else:
            raise ValueError(f"不支持的图像模式: {img.mode}")
        
        cnt = 0
        if 'red' in channels_to_remove:
            r = Image.new('L', img.size)
            cnt += 1
        if 'green' in channels_to_remove:
            g = Image.new('L', img.size)
            cnt += 1
        if 'blue' in channels_to_remove:
            b = Image.new('L', img.size)
            cnt += 1
        
        filtered_img = Image.merge('RGB', (r, g, b))
        
        if cnt >= 2:
            gray_img = filtered_img.convert('L')
            enhancer = ImageEnhance.Brightness(gray_img)
            return enhancer.enhance(8)
        
        return filtered_img
