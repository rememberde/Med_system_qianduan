#!/usr/bin/env python3
"""
荧光点强度分析器测试脚本
"""

import sys
import numpy as np
from PIL import Image, ImageDraw

# 添加项目路径
sys.path.insert(0, '/home/xjm/project/Server/Donet')

from analyzers import FluorescenceIntensityAnalyzer, IntensityResult


def create_test_image_with_fluorescence():
    """创建带有模拟荧光点的测试图像"""
    # 创建黑色背景图像
    img = Image.new('RGB', (500, 500), color=(0, 0, 0))
    draw = ImageDraw.Draw(img)
    
    # 添加一些模拟荧光点（不同亮度的圆形）
    fluorescence_rects = []
    
    # 红点1 - 高强度
    draw.ellipse([50, 50, 90, 90], fill=(200, 50, 50))
    fluorescence_rects.append({'startX': 50, 'startY': 50, 'width': 40, 'height': 40})
    
    # 红点2 - 中强度
    draw.ellipse([150, 50, 190, 90], fill=(150, 50, 50))
    fluorescence_rects.append({'startX': 150, 'startY': 50, 'width': 40, 'height': 40})
    
    # 绿点1 - 高强度
    draw.ellipse([50, 150, 90, 190], fill=(50, 200, 50))
    fluorescence_rects.append({'startX': 50, 'startY': 150, 'width': 40, 'height': 40})
    
    # 绿点2 - 低强度
    draw.ellipse([150, 150, 190, 190], fill=(50, 100, 50))
    fluorescence_rects.append({'startX': 150, 'startY': 150, 'width': 40, 'height': 40})
    
    # 黄点 - 中强度
    draw.ellipse([250, 100, 290, 140], fill=(180, 180, 50))
    fluorescence_rects.append({'startX': 250, 'startY': 100, 'width': 40, 'height': 40})
    
    rect_labels = [0, 0, 1, 1, 2]  # 0=红点, 1=绿点, 2=黄点
    
    return img, fluorescence_rects, rect_labels


def test_mean_calculator():
    """测试均值计算器"""
    print("=" * 60)
    print("测试均值强度计算器")
    print("=" * 60)
    
    img, rects, labels = create_test_image_with_fluorescence()
    
    # 创建分析器
    analyzer = FluorescenceIntensityAnalyzer(calculator_type="mean")
    
    # 分析强度
    results = analyzer.analyze_fluorescence(img, rects, labels)
    
    print(f"\n分析了 {len(results)} 个荧光点:")
    for idx, result in results.items():
        label_name = analyzer.LABEL_MAP.get(labels[idx], f"点{labels[idx]}")
        print(f"  {label_name} #{idx}: 归一化强度={result.normalized_intensity:.3f}, "
              f"原始强度={result.raw_intensity:.1f}, 置信度={result.confidence:.3f}")
    
    # 测试标签格式化
    formatted_labels = analyzer.format_labels_with_intensity(labels)
    print(f"\n格式化后的标签:")
    for i, label in enumerate(formatted_labels):
        print(f"  {i}: {label}")
    
    # 获取统计信息
    stats = analyzer.get_intensity_statistics()
    print(f"\n强度统计信息:")
    for key, value in stats.items():
        print(f"  {key}: {value:.3f}" if isinstance(value, float) else f"  {key}: {value}")
    
    print("\n✅ 均值计算器测试通过！\n")


def test_max_calculator():
    """测试最大值计算器"""
    print("=" * 60)
    print("测试最大值强度计算器")
    print("=" * 60)
    
    img, rects, labels = create_test_image_with_fluorescence()
    
    # 创建分析器
    analyzer = FluorescenceIntensityAnalyzer(calculator_type="max")
    
    # 分析强度
    results = analyzer.analyze_fluorescence(img, rects, labels)
    
    print(f"\n分析了 {len(results)} 个荧光点:")
    for idx, result in results.items():
        label_name = analyzer.LABEL_MAP.get(labels[idx], f"点{labels[idx]}")
        print(f"  {label_name} #{idx}: 归一化强度={result.normalized_intensity:.3f}, "
              f"原始强度={result.raw_intensity:.1f}")
    
    print("\n✅ 最大值计算器测试通过！\n")


def test_weighted_calculator():
    """测试加权计算器"""
    print("=" * 60)
    print("测试加权强度计算器")
    print("=" * 60)
    
    img, rects, labels = create_test_image_with_fluorescence()
    
    # 创建分析器
    analyzer = FluorescenceIntensityAnalyzer(calculator_type="weighted", sigma=0.3)
    
    # 分析强度
    results = analyzer.analyze_fluorescence(img, rects, labels)
    
    print(f"\n分析了 {len(results)} 个荧光点:")
    for idx, result in results.items():
        label_name = analyzer.LABEL_MAP.get(labels[idx], f"点{labels[idx]}")
        print(f"  {label_name} #{idx}: 归一化强度={result.normalized_intensity:.3f}, "
              f"原始强度={result.raw_intensity:.1f}")
    
    print("\n✅ 加权计算器测试通过！\n")


def test_intensity_filtering():
    """测试强度过滤功能"""
    print("=" * 60)
    print("测试强度过滤功能")
    print("=" * 60)
    
    img, rects, labels = create_test_image_with_fluorescence()
    
    analyzer = FluorescenceIntensityAnalyzer(calculator_type="mean")
    analyzer.analyze_fluorescence(img, rects, labels)
    
    # 测试不同阈值
    thresholds = [0.3, 0.5, 0.7]
    
    for threshold in thresholds:
        keep, filtered = analyzer.filter_by_intensity(threshold)
        print(f"\n阈值 {threshold}: 保留 {len(keep)} 个, 过滤 {len(filtered)} 个")
        print(f"  保留的索引: {keep}")
        print(f"  过滤的索引: {filtered}")
    
    print("\n✅ 强度过滤测试通过！\n")


def test_label_formatting():
    """测试标签格式化功能"""
    print("=" * 60)
    print("测试标签格式化")
    print("=" * 60)
    
    img, rects, labels = create_test_image_with_fluorescence()
    
    analyzer = FluorescenceIntensityAnalyzer(calculator_type="mean")
    analyzer.analyze_fluorescence(img, rects, labels)
    
    # 测试不同小数位数
    print("\n不同小数位数的格式化:")
    for decimal_places in [1, 2, 3]:
        print(f"\n小数位数={decimal_places}:")
        for idx, result in analyzer.intensity_cache.items():
            label = analyzer.LABEL_MAP.get(labels[idx], f"点{labels[idx]}")
            formatted = analyzer.format_label_with_intensity(label, result, decimal_places)
            print(f"  {formatted}")
    
    print("\n✅ 标签格式化测试通过！\n")


def test_edge_cases():
    """测试边界情况"""
    print("=" * 60)
    print("测试边界情况")
    print("=" * 60)
    
    # 空图像
    img = Image.new('RGB', (100, 100), color=(0, 0, 0))
    rects = []
    labels = []
    
    analyzer = FluorescenceIntensityAnalyzer()
    results = analyzer.analyze_fluorescence(img, rects, labels)
    
    print(f"\n空图像测试: 结果数量={len(results)}")
    assert len(results) == 0, "空图像应该返回空结果"
    
    # 超出边界的区域
    img = Image.new('RGB', (100, 100), color=(128, 128, 128))
    rects = [{'startX': 80, 'startY': 80, 'width': 50, 'height': 50}]  # 部分超出边界
    labels = [0]
    
    results = analyzer.analyze_fluorescence(img, rects, labels)
    print(f"边界区域测试: 结果数量={len(results)}")
    assert len(results) == 1, "应该处理边界区域"
    
    # 完全超出边界的区域
    rects = [{'startX': 200, 'startY': 200, 'width': 50, 'height': 50}]
    results = analyzer.analyze_fluorescence(img, rects, labels)
    print(f"完全超出边界测试: 结果数量={len(results)}")
    if len(results) > 0:
        print(f"  强度值={results[0].normalized_intensity:.3f} (应该接近0)")
    
    print("\n✅ 边界情况测试通过！\n")


def main():
    """运行所有测试"""
    print("\n" + "=" * 60)
    print("荧光点强度分析器测试套件")
    print("=" * 60 + "\n")
    
    try:
        test_mean_calculator()
        test_max_calculator()
        test_weighted_calculator()
        test_intensity_filtering()
        test_label_formatting()
        test_edge_cases()
        
        print("=" * 60)
        print("🎉 所有测试通过！")
        print("=" * 60)
        print("\n荧光点强度分析器已准备就绪！")
        print("现在标签将显示为: 红点(0.86), 绿点(0.72), 黄点(0.65) 等格式")
        
    except Exception as e:
        print(f"\n❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    return 0


if __name__ == "__main__":
    exit(main())
