"""
荧光点强度分析器
用于计算荧光点的强度值并提供标签格式化功能
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Dict, Tuple, Optional, Union, Any
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import cv2
import os
from datetime import datetime


@dataclass
class IntensityResult:
    raw_intensity: float          # 原始强度值
    normalized_intensity: float   # 归一化强度值 (0-1)
    confidence: float             # 置信度
    details: Optional[Dict[str, Any]] = None
    
    def __str__(self) -> str:
        return f"Intensity(raw={self.raw_intensity:.2f}, norm={self.normalized_intensity:.2f})"


class BaseIntensityCalculator(ABC):
    """强度计算基类"""
    
    @abstractmethod
    def calculate(self, image: np.ndarray, region: Dict) -> IntensityResult:
        """
        计算指定区域的荧光强度
        
        Args:
            image: 图像数组 (H, W, C)
            region: 荧光点区域信息 {'startX': int, 'startY': int, 'width': int, 'height': int}
            
        Returns:
            IntensityResult: 强度计算结果
        """
        pass


class MeanIntensityCalculator(BaseIntensityCalculator):
    """基于平均值的强度计算器"""
    
    def __init__(self, use_gaussian: bool = True, kernel_size: int = 5):
        """
        初始化计算器
        
        Args:
            use_gaussian: 是否使用高斯模糊预处理
            kernel_size: 高斯核大小
        """
        self.use_gaussian = use_gaussian
        
        self.kernel_size = kernel_size
    
    def calculate(self, image: np.ndarray, region: Dict) -> IntensityResult:
        """计算区域的平均强度"""
        # 提取区域
        x1 = int(region['startX'])
        y1 = int(region['startY'])
        x2 = x1 + int(region['width'])
        y2 = y1 + int(region['height'])
        
        # 确保坐标在图像范围内
        h, w = image.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        
        if x2 <= x1 or y2 <= y1:
            return IntensityResult(0.0, 0.0, 0.0)
        
        # 提取ROI
        roi = image[y1:y2, x1:x2]
        
        # 转换为灰度图
        if len(roi.shape) == 3: gray_roi = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
        else: gray_roi = roi
        
        # 可选：高斯模糊去噪
        if self.use_gaussian:
            gray_roi = cv2.GaussianBlur(gray_roi, (self.kernel_size, self.kernel_size), 0)
        
        # 计算平均强度
        raw_intensity = float(np.mean(gray_roi))
        
        # 归一化到0-1范围
        normalized_intensity = raw_intensity / 255.0
        
        # 计算置信度（基于标准差，标准差越小置信度越高）
        std = np.std(gray_roi)
        confidence = max(0.0, 1.0 - (std / 128.0))
        
        return IntensityResult(raw_intensity, normalized_intensity, confidence)


class MaxIntensityCalculator(BaseIntensityCalculator):
    """基于最大值的强度计算器"""
    
    def calculate(self, image: np.ndarray, region: Dict) -> IntensityResult:
        """计算区域的最大强度"""
        x1 = int(region['startX'])
        y1 = int(region['startY'])
        x2 = x1 + int(region['width'])
        y2 = y1 + int(region['height'])
        
        h, w = image.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        
        if x2 <= x1 or y2 <= y1:
            return IntensityResult(0.0, 0.0, 0.0)
        
        roi = image[y1:y2, x1:x2]
        
        if len(roi.shape) == 3:
            gray_roi = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
        else:
            gray_roi = roi
        
        raw_intensity = float(np.max(gray_roi))
        normalized_intensity = raw_intensity / 255.0
        
        # 置信度基于最大值的显著性
        mean_val = np.mean(gray_roi)
        if mean_val > 0:
            ratio = raw_intensity / mean_val
            confidence = min(1.0, (ratio - 1.0) / 2.0)
        else:
            confidence = 0.0
        
        return IntensityResult(raw_intensity, normalized_intensity, confidence)


class WeightedIntensityCalculator(BaseIntensityCalculator):
    """基于中心加权的强度计算器"""
    
    def __init__(self, sigma: float = 0.5):
        """
        初始化
        
        Args:
            sigma: 高斯分布的标准差（相对于区域大小）
        """
        self.sigma = sigma
    
    def calculate(self, image: np.ndarray, region: Dict) -> IntensityResult:
        """计算中心加权的平均强度"""
        x1 = int(region['startX'])
        y1 = int(region['startY'])
        x2 = x1 + int(region['width'])
        y2 = y1 + int(region['height'])
        
        h, w = image.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        
        if x2 <= x1 or y2 <= y1:
            return IntensityResult(0.0, 0.0, 0.0)
        
        roi = image[y1:y2, x1:x2]
        
        if len(roi.shape) == 3:
            gray_roi = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
        else:
            gray_roi = roi
        
        # 创建中心权重掩码
        roi_h, roi_w = gray_roi.shape
        y_indices, x_indices = np.ogrid[:roi_h, :roi_w]
        
        center_y, center_x = roi_h / 2, roi_w / 2
        sigma_y = roi_h * self.sigma
        sigma_x = roi_w * self.sigma
        
        # 2D高斯权重
        weight = np.exp(-((x_indices - center_x)**2 / (2 * sigma_x**2) + 
                         (y_indices - center_y)**2 / (2 * sigma_y**2)))
        
        # 加权平均
        weighted_sum = np.sum(gray_roi * weight)
        weight_sum = np.sum(weight)
        
        if weight_sum > 0:
            raw_intensity = float(weighted_sum / weight_sum)
        else:
            raw_intensity = 0.0
        
        normalized_intensity = raw_intensity / 255.0
        confidence = normalized_intensity  # 使用归一化强度作为置信度
        
        return IntensityResult(raw_intensity, normalized_intensity, confidence)


class ColorBasedIntensityCalculator(BaseIntensityCalculator):
    """
    基于颜色信息的强度计算器
    根据荧光点类型（红/绿/黄）计算对应颜色通道的强度
    背景假设为蓝色，计算目标颜色与背景的对比度
    """
    
    def __init__(
        self,
        background_color: Tuple[int, int, int] = (0, 0, 255),
        threshold: int = 25,
        area_alpha: float = 0.6,
        mode: str = "simple_trim",
        percentile: int = 90,
        use_border_baseline: bool = True,
        trim_ratio: float = 0.9
    ):
        self.background_color = np.array(background_color, dtype=np.float32)
        self.threshold = float(threshold)
        self.area_alpha = float(np.clip(area_alpha, 0.0, 1.0))
        self.mode = str(mode)
        self.percentile = int(np.clip(percentile, 50, 99))
        self.use_border_baseline = bool(use_border_baseline)
        self.trim_ratio = float(np.clip(trim_ratio, 0.0, 0.5))
    
    def calculate(self, image: np.ndarray, region: Dict) -> IntensityResult:
        x1 = int(region['startX'])
        y1 = int(region['startY'])
        x2 = x1 + int(region['width'])
        y2 = y1 + int(region['height'])
        
        h, w = image.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        
        if x2 <= x1 or y2 <= y1:
            return IntensityResult(0.0, 0.0, 0.0)
        
        roi = image[y1:y2, x1:x2]
        
        if len(roi.shape) != 3 or roi.shape[2] != 3:
            return IntensityResult(0.0, 0.0, 0.0)
        
        point_type = region.get('type', 0)
        
        if point_type == 0:
            channel_idx = 0
        elif point_type == 1:
            channel_idx = 1
        elif point_type == 2:
            channel_idx = None
        else:
            channel_idx = None
        
        if self.mode == "simple_trim":
            if channel_idx is not None:
                ch = roi[:, :, channel_idx].astype(np.float32)
                q = float(np.percentile(ch, self.trim_ratio * 100.0))
                mask = ch > q
                if np.any(mask):
                    m = float(np.mean(ch[mask]))
                    area_ratio = float(np.count_nonzero(mask)) / float(ch.size)
                else:
                    m = float(np.mean(ch))
                    area_ratio = 0.0
                raw_intensity = m
                normalized_intensity = m / 255.0
                confidence = float(np.clip(area_ratio, 0.0, 1.0))
                details = {
                    'point_type': int(point_type),
                    'channel_idx': int(channel_idx),
                    'trim_ratio': float(self.trim_ratio),
                    'q_value': float(q),
                    'area_ratio': float(area_ratio)
                }
                return IntensityResult(raw_intensity, normalized_intensity, confidence, details)
            else:
                r = roi[:, :, 0].astype(np.float32)
                g = roi[:, :, 1].astype(np.float32)
                v = np.minimum(r, g)
                q = float(np.percentile(v, self.trim_ratio * 100.0))
                mask = v > q
                if np.any(mask):
                    m = float(np.mean(v[mask]))
                    area_ratio = float(np.count_nonzero(mask)) / float(v.size)
                else:
                    m = float(np.mean(v))
                    area_ratio = 0.0
                raw_intensity = m
                normalized_intensity = m / 255.0
                confidence = float(np.clip(area_ratio, 0.0, 1.0))
                details = {
                    'point_type': int(point_type),
                    'channel_idx': None,
                    'trim_ratio': float(self.trim_ratio),
                    'q_value': float(q),
                    'area_ratio': float(area_ratio)
                }
                return IntensityResult(raw_intensity, normalized_intensity, confidence, details)
        
        if self.mode == "simple":
            if channel_idx is not None:
                ch = roi[:, :, channel_idx].astype(np.float32)
                if self.use_border_baseline:
                    top = ch[0, :]
                    bottom = ch[-1, :]
                    left = ch[:, 0]
                    right = ch[:, -1]
                    border_vals = np.concatenate([top, bottom, left, right], axis=0)
                    baseline = float(np.median(border_vals))
                else:
                    baseline = float(self.background_color[channel_idx])
                p = float(np.percentile(ch, self.percentile))
                denom = max(1.0, 255.0 - baseline)
                normalized_intensity = max(0.0, (p - baseline) / denom)
                raw_intensity = p
                mask = ch > (baseline + self.threshold)
                area_ratio = float(np.count_nonzero(mask)) / float(ch.size)
                confidence = float(np.clip(area_ratio, 0.0, 1.0))
                details = {
                    'point_type': int(point_type),
                    'channel_idx': int(channel_idx),
                    'baseline': float(baseline),
                    'percentile': int(self.percentile),
                    'p_value': float(p),
                    'area_ratio': float(area_ratio)
                }
                return IntensityResult(raw_intensity, normalized_intensity, confidence, details)
            else:
                r = roi[:, :, 0].astype(np.float32)
                g = roi[:, :, 1].astype(np.float32)
                if self.use_border_baseline:
                    def border_med(x):
                        return float(np.median(np.concatenate([x[0,:], x[-1,:], x[:,0], x[:,-1]], axis=0)))
                    r_base = border_med(r)
                    g_base = border_med(g)
                else:
                    r_base = float(self.background_color[0])
                    g_base = float(self.background_color[1])
                v = np.minimum(r, g)
                base = float(min(r_base, g_base))
                p = float(np.percentile(v, self.percentile))
                denom = max(1.0, 255.0 - base)
                normalized_intensity = max(0.0, (p - base) / denom)
                raw_intensity = p
                mask = np.logical_and(r > (r_base + self.threshold), g > (g_base + self.threshold))
                area_ratio = float(np.count_nonzero(mask)) / float(v.size)
                confidence = float(np.clip(area_ratio, 0.0, 1.0))
                details = {
                    'point_type': int(point_type),
                    'channel_idx': None,
                    'r_base': float(r_base),
                    'g_base': float(g_base),
                    'percentile': int(self.percentile),
                    'p_value': float(p),
                    'area_ratio': float(area_ratio)
                }
                return IntensityResult(raw_intensity, normalized_intensity, confidence, details)
        
        if channel_idx is not None:
            ch = roi[:, :, channel_idx].astype(np.float32)
            baseline = float(self.background_color[channel_idx])
            diff = ch - baseline
            mask = diff > self.threshold
            if np.any(mask):
                masked_mean = float(np.mean(ch[mask]))
                area_ratio = float(np.count_nonzero(mask)) / float(ch.size)
            else:
                masked_mean = float(np.mean(ch))
                area_ratio = 0.0
            raw_intensity = masked_mean
            denom = max(1.0, 255.0 - baseline)
            norm_mean = max(0.0, (masked_mean - baseline) / denom)
            details = {
                'point_type': int(point_type),
                'channel_idx': int(channel_idx),
                'baseline': float(baseline),
                'threshold': float(self.threshold),
                'masked_mean': float(masked_mean),
                'area_ratio': float(area_ratio),
                'norm_mean': float(norm_mean)
            }
        else:
            r = roi[:, :, 0].astype(np.float32)
            g = roi[:, :, 1].astype(np.float32)
            r_base = float(self.background_color[0])
            g_base = float(self.background_color[1])
            r_diff = r - r_base
            g_diff = g - g_base
            r_mask = r_diff > self.threshold
            g_mask = g_diff > self.threshold
            mask = np.logical_and(r_mask, g_mask)
            if np.any(mask):
                rg_mean = float(np.mean((r[mask] + g[mask]) * 0.5))
                area_ratio = float(np.count_nonzero(mask)) / float(r.size)
            else:
                rg_mean = float((np.mean(r) + np.mean(g)) * 0.5)
                area_ratio = 0.0
            raw_intensity = rg_mean
            r_denom = max(1.0, 255.0 - r_base)
            g_denom = max(1.0, 255.0 - g_base)
            r_norm = max(0.0, (rg_mean - r_base) / r_denom)
            g_norm = max(0.0, (rg_mean - g_base) / g_denom)
            norm_mean = float((r_norm + g_norm) * 0.5)
            details = {
                'point_type': int(point_type),
                'channel_idx': None,
                'r_base': float(r_base),
                'g_base': float(g_base),
                'threshold': float(self.threshold),
                'masked_mean': float(rg_mean),
                'area_ratio': float(area_ratio),
                'norm_mean': float(norm_mean)
            }
        
        normalized_intensity = float((1.0 - self.area_alpha) * norm_mean + self.area_alpha * (norm_mean * area_ratio))
        
        if channel_idx is not None:
            channel_values = roi[:, :, channel_idx].astype(np.float32)
            std = float(np.std(channel_values))
            normalized_std = std / 128.0
            confidence = float(np.clip(1.0 - normalized_std, 0.0, 1.0) * 0.6 + np.clip(area_ratio, 0.0, 1.0) * 0.4)
        else:
            stds = [float(np.std(roi[:, :, i].astype(np.float32))) for i in range(3)]
            avg_std = float(np.mean(stds))
            normalized_std = avg_std / 128.0
            confidence = float(np.clip(1.0 - normalized_std, 0.0, 1.0) * 0.6 + np.clip(area_ratio, 0.0, 1.0) * 0.4)
        
        return IntensityResult(raw_intensity, normalized_intensity, confidence, details)


class FluorescenceIntensityAnalyzer:
    """
    荧光点强度分析器主类
    提供完整的荧光点强度分析和标签格式化功能
    """
    
    # 标签映射
    LABEL_MAP = {
        0: "红点",
        1: "绿点",
        2: "黄点"
    }
    
    def __init__(self, calculator_type: str = "mean", enable_visualization: bool = False, vis_dir: Optional[str] = None, top_k: int = 10, enable_intensity_display: bool = False, font_path: Optional[str] = None, font_size: int = 14, **calculator_kwargs):
        self.calculator = self._create_calculator(calculator_type, **calculator_kwargs)
        self.intensity_cache: Dict[int, IntensityResult] = {}
        self.enable_visualization = bool(enable_visualization)
        self.enable_intensity_display = bool(enable_intensity_display)
        if vis_dir is None:
            project_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
            self.vis_dir = os.path.join(project_dir, 'vis')
        else:
            self.vis_dir = vis_dir
        self.top_k = int(top_k)
        self.font_size = int(font_size)
        self.font = self._load_font(font_path, self.font_size)
    
    def _create_calculator(self, calculator_type: str, **kwargs) -> BaseIntensityCalculator:
        """创建强度计算器"""
        calculators = {
            'mean': MeanIntensityCalculator,
            'max': MaxIntensityCalculator,
            'weighted': WeightedIntensityCalculator,
            'color': ColorBasedIntensityCalculator
        }
        
        calculator_class = calculators.get(calculator_type, MeanIntensityCalculator)
        return calculator_class(**kwargs)
    
    def analyze_fluorescence(
        self, 
        image: Union[np.ndarray, Image.Image], 
        fluorescence_rects: List[Dict],
        rect_labels: List[Union[str, int]]
    ) -> Dict[int, IntensityResult]:
        """
        分析所有荧光点的强度
        
        Args:
            image: 输入图像
            fluorescence_rects: 荧光点区域列表
            rect_labels: 荧光点标签列表
            
        Returns:
            Dict[int, IntensityResult]: 索引到强度结果的映射
        """
        if isinstance(image, Image.Image):
            image_array = np.array(image)
        else:
            image_array = image
        
        self.intensity_cache = {}
        
        for idx, (rect, label) in enumerate(zip(fluorescence_rects, rect_labels)):
            try:
                # 将标签类型信息添加到 rect 中，供 ColorBasedIntensityCalculator 使用
                rect_with_type = dict(rect)
                
                # 将字符串标签转换为类型索引
                if isinstance(label, str):
                    if "红点" in label:
                        point_type = 0
                    elif "绿点" in label:
                        point_type = 1
                    elif "黄点" in label:
                        point_type = 2
                    else:
                        point_type = 0
                else:
                    point_type = int(label) if label in [0, 1, 2] else 0
                
                rect_with_type['type'] = point_type
                
                intensity_result = self.calculator.calculate(image_array, rect_with_type)
                self.intensity_cache[idx] = intensity_result
            except Exception as e:
                print(f"计算荧光点 {idx} 强度时出错: {e}")
                self.intensity_cache[idx] = IntensityResult(0.0, 0.0, 0.0)
        
        if self.enable_visualization:
            try:
                self._visualize(image_array, fluorescence_rects, rect_labels)
            except Exception as _e:
                pass
        return self.intensity_cache
    
    def format_label_with_intensity(
        self, 
        base_label: str, 
        intensity: IntensityResult,
        decimal_places: int = 2
    ) -> str:
        """
        将基础标签格式化为带强度的标签
        
        Args:
            base_label: 基础标签（如"红点"）
            intensity: 强度结果
            decimal_places: 小数位数
            
        Returns:
            str: 格式化后的标签（如"红点(0.86)"）
        """
        return f"{base_label}({intensity.normalized_intensity:.{decimal_places}f})"
    
    def format_labels_with_intensity(
        self,
        rect_labels: List[Union[str, int]],
        label_map: Optional[Dict[int, str]] = None,
        force_display: Optional[bool] = None
    ) -> List[str]:
        """
        批量格式化标签，添加强度信息
        
        Args:
            rect_labels: 原始标签列表
            label_map: 标签映射字典（数字到字符串）
            
        Returns:
            List[str]: 格式化后的标签列表
        """
        if label_map is None:
            label_map = self.LABEL_MAP
        
        formatted_labels = []
        
        display_intensity = self.enable_intensity_display if force_display is None else bool(force_display)
        for idx, label in enumerate(rect_labels):
            # 转换标签为字符串
            if isinstance(label, int):
                base_label = label_map.get(label, f"点{label}")
            else:
                base_label = str(label)
            
            # 获取强度结果
            intensity = self.intensity_cache.get(idx)
            
            if intensity and display_intensity:
                formatted_label = self.format_label_with_intensity(base_label, intensity)
            else:
                formatted_label = base_label
            
            formatted_labels.append(formatted_label)
        
        return formatted_labels
    
    def get_intensity_statistics(self) -> Dict[str, float]:
        """
        获取强度统计信息
        
        Returns:
            Dict[str, float]: 统计信息字典
        """
        if not self.intensity_cache:
            return {}
        
        intensities = [r.normalized_intensity for r in self.intensity_cache.values()]
        
        return {
            'mean': float(np.mean(intensities)),
            'std': float(np.std(intensities)),
            'min': float(np.min(intensities)),
            'max': float(np.max(intensities)),
            'count': len(intensities)
        }
    
    def filter_by_intensity(
        self, 
        threshold: float = 0.1,
        rect_labels: Optional[List[Union[str, int]]] = None
    ) -> Tuple[List[int], List[int]]:
        """
        根据强度阈值过滤荧光点
        
        Args:
            threshold: 强度阈值
            rect_labels: 可选的标签列表用于分类统计
            
        Returns:
            Tuple[List[int], List[int]]: (保留的索引列表, 过滤的索引列表)
        """
        keep_indices = []
        filter_indices = []
        
        for idx, intensity in self.intensity_cache.items():
            if intensity.normalized_intensity >= threshold:
                keep_indices.append(idx)
            else:
                filter_indices.append(idx)
        
        return keep_indices, filter_indices

    def _visualize(self, image_array: np.ndarray, fluorescence_rects: List[Dict], rect_labels: List[Union[str, int]]) -> None:
        if image_array is None or len(self.intensity_cache) == 0:
            return
        if not os.path.exists(self.vis_dir):
            os.makedirs(self.vis_dir, exist_ok=True)
        if image_array.ndim == 2:
            rgb = np.stack([image_array] * 3, axis=-1).astype(np.uint8)
        else:
            rgb = image_array.astype(np.uint8)
        img = Image.fromarray(rgb)
        draw = ImageDraw.Draw(img)
        font = self.font or ImageFont.load_default()
        colors = {0: (255, 0, 0), 1: (0, 255, 0), 2: (255, 255, 0)}
        items = []
        for idx, res in self.intensity_cache.items():
            label = rect_labels[idx]
            if isinstance(label, int):
                label_name = self.LABEL_MAP.get(label, str(label))
            else:
                label_name = str(label)
            items.append((idx, label_name, res))
        items.sort(key=lambda x: x[2].normalized_intensity, reverse=True)
        show_items = items[:self.top_k]
        for idx, label_name, res in items:
            rect = fluorescence_rects[idx]
            x1 = int(rect['startX'])
            y1 = int(rect['startY'])
            x2 = x1 + int(rect['width'])
            y2 = y1 + int(rect['height'])
            base_label = rect_labels[idx]
            t = base_label if isinstance(base_label, int) else 0
            color = colors.get(t if t in [0, 1, 2] else 0, (255, 0, 0))
            draw.rectangle([x1, y1, x2, y2], outline=color, width=2)
            txt = f"{label_name}:{res.normalized_intensity:.2f}"
            ty = max(0, y1 - self.font_size - 2)
            draw.text((x1, ty), txt, fill=color, font=font)
        panel_w = max(420, img.width // 3)
        panel_h = img.height
        panel = Image.new('RGB', (panel_w, panel_h), color=(255, 255, 255))
        pdraw = ImageDraw.Draw(panel)
        y = 10
        header = "Top Results"
        pdraw.text((10, y), header, fill=(0, 0, 0), font=font)
        y += 20
        for i, (idx, label_name, res) in enumerate(show_items, start=1):
            line1 = f"{i}. {label_name} idx={idx}"
            line2 = f"强度={res.normalized_intensity:.3f} 原始={res.raw_intensity:.1f} 置信={res.confidence:.3f}"
            pdraw.text((10, y), line1, fill=(0, 0, 0), font=font)
            y += 18
            pdraw.text((10, y), line2, fill=(0, 0, 0), font=font)
            y += 18
            if res.details:
                det_parts = []
                for k in ['threshold', 'area_ratio', 'norm_mean', 'baseline', 'r_base', 'g_base']:
                    if k in res.details:
                        v = res.details[k]
                        if isinstance(v, float):
                            det_parts.append(f"{k}={v:.3f}")
                        else:
                            det_parts.append(f"{k}={v}")
                if det_parts:
                    line3 = " ".join(det_parts)
                    pdraw.text((10, y), line3, fill=(0, 0, 0), font=font)
                    y += 18
            y += 6
            if y > panel_h - 30:
                break
        combined = Image.new('RGB', (img.width + panel.width, max(img.height, panel.height)), color=(255, 255, 255))
        combined.paste(img, (0, 0))
        combined.paste(panel, (img.width, 0))
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = os.path.join(self.vis_dir, f"vis_{ts}.png")
        combined.save(out_path)

    def _load_font(self, font_path: Optional[str], font_size: int) -> Optional[ImageFont.ImageFont]:
        try_paths = []
        if font_path:
            try_paths.append(font_path)
        try_paths.extend([
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/arphic/uming.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/ttf-dejavu/DejaVuSans.ttf",
            os.path.join(os.path.dirname(__file__), "..", "fonts", "NotoSansCJK-Regular.ttc"),
        ])
        for p in try_paths:
            try:
                if os.path.exists(p):
                    return ImageFont.truetype(p, font_size)
            except Exception:
                continue
        return None
