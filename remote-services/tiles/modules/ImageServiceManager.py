from __future__ import annotations   # 放在文件第一行，整文件开启「字符串化」
from .QPTiffImage import QPTiffImage
from .QPTiffImageHybrid import QPTiffImageHybrid
from threading import Lock
from typing import Dict, Optional

class ImageServiceManager:
    # 类变量/静态变量, 所有实例共享
    _instances: Dict[str, "ImageServiceManager"] = {}
    _lock = Lock()

    def __init__(self, image_path: str, use_hybrid: bool = True, tile_size: int = 512):
        """初始化图像服务管理器"""
        self._image_path = image_path
        self._use_hybrid = use_hybrid
        self._tile_size = tile_size
        
        # 根据配置选择图像服务实现
        if use_hybrid:
            try:
                self._image = QPTiffImageHybrid(image_path, tile_size)
                print("✅ Using hybrid image service (tifffile + openslide)")
            except Exception as e:
                print(f"❌ Hybrid service failed, falling back to openslide: {e}")
                self._image = QPTiffImage(image_path, tile_size)
        else:
            self._image = QPTiffImage(image_path, tile_size)
            print("✅ Using openslide image service")
            
    @classmethod
    def get_instance(cls, image_path: str, use_hybrid: bool = True, tile_size: int = 512) -> "ImageServiceManager":
        """获取或创建指定配置的实例"""
        # 创建配置键
        config_key = f"{image_path}_{use_hybrid}_{tile_size}"
        
        with cls._lock:
            if config_key not in cls._instances:
                cls._instances[config_key] = cls(image_path, use_hybrid, tile_size)
        
        return cls._instances[config_key]
    
    @property
    def image(self) -> QPTiffImage | QPTiffImageHybrid:
        if self._image is None:
            raise RuntimeError("Image not initialized")
        return self._image

    def close(self):
        if self._image:
            self._image.close()
            
    @classmethod
    def close_all(cls):
        """关闭所有实例"""
        with cls._lock:
            for instance in cls._instances.values():
                instance.close()
            cls._instances.clear()