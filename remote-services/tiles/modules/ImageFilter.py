from abc import ABC, abstractmethod
from typing import Optional, Tuple
import numpy as np
from PIL import Image


class BaseImageFilter(ABC):
    """Base abstract class for image filters"""
    
    @abstractmethod
    def apply(self, image: np.ndarray) -> np.ndarray:
        """Apply filter to image and return filtered result"""
        pass
    
    @abstractmethod
    def is_enabled(self) -> bool:
        """Check if filter is enabled"""
        pass


class WindowLevelFilter(BaseImageFilter):
    """Window/Level filter for medical image processing"""
    
    def __init__(self, window: Optional[int] = None, level: Optional[int] = None, enabled: bool = False, algorithm: str = "bounds"):
        """
        Initialize Window/Level filter
        
        Args:
            window: Window width for contrast adjustment
            level: Window center/level for brightness adjustment  
            enabled: Whether the filter is enabled
            algorithm: 'bounds' uses [level±window/2] mapping; 'center' uses ((pixel-level)/window)*255
        """
        self.window = window
        self.level = level
        self.enabled = enabled
        self.algorithm = str(algorithm)
    
    def is_enabled(self) -> bool:
        """Check if filter is enabled"""
        return self.enabled
    
    def set_parameters(self, window: Optional[int] = None, level: Optional[int] = None, enabled: Optional[bool] = None, algorithm: Optional[str] = None):
        """Update filter parameters"""
        if window is not None:
            self.window = window
        if level is not None:
            self.level = level
        if enabled is not None:
            self.enabled = enabled
        if algorithm is not None:
            self.algorithm = str(algorithm)
    
    def apply(self, image: np.ndarray) -> np.ndarray:
        """
        Apply window/level filtering to image
        
        Args:
            image: Input image as numpy array
            
        Returns:
            Filtered image as numpy array
        """
        if not self.enabled or self.window is None or self.level is None:
            return image
        
        if self.algorithm == "center":
            imgf = image.astype(np.float32)
            result = ((imgf - float(self.level)) / max(1.0, float(self.window))) * 255.0
            result = np.clip(result, 0.0, 255.0).astype(np.uint8)
            return result
        else:
            window_min = self.level - self.window // 2
            window_max = self.level + self.window // 2
            filtered_image = np.clip(image, window_min, window_max)
            if filtered_image.max() > filtered_image.min():
                filtered_image = ((filtered_image - window_min) / (window_max - window_min) * 255).astype(np.uint8)
            else:
                filtered_image = np.zeros_like(filtered_image, dtype=np.uint8)
            return filtered_image


class ColorBalanceFilter(BaseImageFilter):
    """Per-channel RGB gain filter. Values are percent, 100 keeps original."""

    def __init__(self, red: Optional[int] = 100, green: Optional[int] = 100, blue: Optional[int] = 100, enabled: bool = False):
        self.red = red
        self.green = green
        self.blue = blue
        self.enabled = enabled

    def is_enabled(self) -> bool:
        return self.enabled

    def set_parameters(self, red: Optional[int] = 100, green: Optional[int] = 100, blue: Optional[int] = 100, enabled: Optional[bool] = None):
        self.red = 100 if red is None else red
        self.green = 100 if green is None else green
        self.blue = 100 if blue is None else blue
        if enabled is not None:
            self.enabled = enabled

    def apply(self, image: np.ndarray) -> np.ndarray:
        if not self.enabled:
            return image

        result = image.astype(np.float32, copy=True)
        gains = np.array([
            float(self.red) / 100.0,
            float(self.green) / 100.0,
            float(self.blue) / 100.0,
        ], dtype=np.float32)
        if result.ndim == 3 and result.shape[2] >= 3:
            result[..., :3] *= gains
        return np.clip(result, 0.0, 255.0).astype(np.uint8)


class FilterManager:
    """Manager class for handling multiple image filters"""
    
    def __init__(self):
        self.filters = {}
        self.register_filter('window_level', WindowLevelFilter())
        self.register_filter('color_balance', ColorBalanceFilter())
    
    def register_filter(self, name: str, filter_instance: BaseImageFilter):
        """Register a new filter"""
        self.filters[name] = filter_instance
    
    def get_filter(self, name: str) -> Optional[BaseImageFilter]:
        """Get filter by name"""
        return self.filters.get(name)
    
    def apply_filters(self, image: np.ndarray, filter_configs: dict) -> np.ndarray:
        """
        Apply multiple filters to image based on configuration
        
        Args:
            image: Input image
            filter_configs: Dictionary with filter configurations
            
        Returns:
            Filtered image
        """
        result = image.copy()
        
        # Apply window/level filter if configured
        if 'window_level' in filter_configs:
            wl_config = filter_configs['window_level']
            wl_filter = self.get_filter('window_level')
            
            if wl_filter and isinstance(wl_filter, WindowLevelFilter):
                wl_filter.set_parameters(
                    window=wl_config.get('window'),
                    level=wl_config.get('level'),
                    enabled=wl_config.get('enabled', False),
                    algorithm=wl_config.get('algorithm', None)
                )
                
                if wl_filter.is_enabled():
                    result = wl_filter.apply(result)

        if 'color_balance' in filter_configs:
            color_config = filter_configs['color_balance']
            color_filter = self.get_filter('color_balance')

            if color_filter and isinstance(color_filter, ColorBalanceFilter):
                color_filter.set_parameters(
                    red=color_config.get('red', 100),
                    green=color_config.get('green', 100),
                    blue=color_config.get('blue', 100),
                    enabled=color_config.get('enabled', False),
                )

                if color_filter.is_enabled():
                    result = color_filter.apply(result)
        
        return result
    
    def create_filter_config(self, filter_enable: bool = False, 
                           filter_window: Optional[int] = None, 
                           filter_level: Optional[int] = None,
                           filter_algorithm: Optional[str] = None,
                           filter_red: Optional[int] = 100,
                           filter_green: Optional[int] = 100,
                           filter_blue: Optional[int] = 100) -> dict:
        """
        Create filter configuration from parameters
        
        Args:
            filter_enable: Whether filtering is enabled
            filter_window: Window parameter for window/level filter
            filter_level: Level parameter for window/level filter
            filter_algorithm: 'bounds' or 'center'
            
        Returns:
            Filter configuration dictionary
        """
        config = {}
        
        if filter_enable and filter_window is not None and filter_level is not None:
            config['window_level'] = {
                'enabled': True,
                'window': filter_window,
                'level': filter_level,
                'algorithm': filter_algorithm or 'bounds'
            }
            config['color_balance'] = {
                'enabled': True,
                'red': 100 if filter_red is None else filter_red,
                'green': 100 if filter_green is None else filter_green,
                'blue': 100 if filter_blue is None else filter_blue,
            }
        return config
