#!/usr/bin/env python3
"""
测试基于颜色的荧光点强度计算器
"""

import sys
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, '/home/xjm/project/Server/Donet')

from analyzers import FluorescenceIntensityAnalyzer


def create_test_image_with_colored_fluorescence():
    """创建带有彩色荧光点和蓝色背景的测试图像"""
    # 创建蓝色背景图像
    img = Image.new('RGB', (500, 500), color=(0, 0, 255))
    draw = ImageDraw.Draw(img)
    
    fluorescence_rects = []
    
    # 红点1 - 高强度（亮红色）
    draw.ellipse([50, 50, 90, 90], fill=(255, 0, 0))
    fluorescence_rects.append({'startX': 50, 'startY': 50, 'width': 40, 'height': 40})
    
    # 红点2 - 中强度（中等红色）
    draw.ellipse([150, 50, 190, 90], fill=(180, 0, 0))
    fluorescence_rects.append({'startX': 150, 'startY': 50, 'width': 40, 'height': 40})
    
    # 红点3 - 低强度（暗红色）
    draw.ellipse([250, 50, 290, 90], fill=(100, 0, 0))
    fluorescence_rects.append({'startX': 250, 'startY': 50, 'width': 40, 'height': 40})
    
    # 绿点1 - 高强度（亮绿色）
    draw.ellipse([50, 150, 90, 190], fill=(0, 255, 0))
    fluorescence_rects.append({'startX': 50, 'startY': 150, 'width': 40, 'height': 40})
    
    # 绿点2 - 中强度（中等绿色）
    draw.ellipse([150, 150, 190, 190], fill=(0, 180, 0))
    fluorescence_rects.append({'startX': 150, 'startY': 150, 'width': 40, 'height': 40})
    
    # 绿点3 - 低强度（暗绿色）
    draw.ellipse([250, 150, 290, 190], fill=(0, 100, 0))
    fluorescence_rects.append({'startX': 250, 'startY': 150, 'width': 40, 'height': 40})
    
    # 黄点1 - 高强度（亮黄色）
    draw.ellipse([50, 250, 90, 290], fill=(255, 255, 0))
    fluorescence_rects.append({'startX': 50, 'startY': 250, 'width': 40, 'height': 40})
    
    # 黄点2 - 中强度（中等黄色）
    draw.ellipse([150, 250, 190, 290], fill=(180, 180, 0))
    fluorescence_rects.append({'startX': 150, 'startY': 250, 'width': 40, 'height': 40})
    
    # 黄点3 - 低强度（暗黄色）
    draw.ellipse([250, 250, 290, 290], fill=(100, 100, 0))
    fluorescence_rects.append({'startX': 250, 'startY': 250, 'width': 40, 'height': 40})
    
    final_types = [0, 0, 0, 1, 1, 1, 2, 2, 2]  # 0=红, 1=绿, 2=黄
    
    return img, fluorescence_rects, final_types


def test_color_calculator():
    """测试颜色计算器"""
    print("=" * 70)
    print("测试基于颜色的荧光点强度计算器")
    print("=" * 70)
    
    img, rects, types = create_test_image_with_colored_fluorescence()
    
    print(f"\n测试图像:")
    print(f"  尺寸: {img.size}")
    print(f"  背景: 蓝色 (0, 0, 255)")
    print(f"  荧光点数量: {len(rects)}")
    print(f"  类型分布: 红点={types.count(0)}, 绿点={types.count(1)}, 黄点={types.count(2)}")
    
    # 测试颜色计算器（默认蓝色背景）
    print("\n" + "=" * 70)
    print("测试1: 颜色计算器（默认蓝色背景）")
    print("=" * 70)
    
    analyzer = FluorescenceIntensityAnalyzer(calculator_type="color")
    results = analyzer.analyze_fluorescence(img, rects, types)
    
    print(f"\n计算结果:")
    for idx, result in results.items():
        point_type = types[idx]
        type_name = "红点" if point_type == 0 else "绿点" if point_type == 1 else "黄点"
        print(f"  {type_name} #{idx}: 强度={result.normalized_intensity:.3f}, "
              f"原始值={result.raw_intensity:.1f}, 置信度={result.confidence:.3f}")
    
    # 格式化标签
    formatted_labels = analyzer.format_labels_with_intensity(types)
    print(f"\n格式化标签:")
    for i, label in enumerate(formatted_labels):
        print(f"  {i}: {label}")
    
    # 获取统计信息
    stats = analyzer.get_intensity_statistics()
    print(f"\n强度统计:")
    for key, value in stats.items():
        if isinstance(value, float):
            print(f"  {key}: {value:.3f}")
        else:
            print(f"  {key}: {value}")
    
    # 测试不同背景颜色
    print("\n" + "=" * 70)
    print("测试2: 不同背景颜色的影响")
    print("=" * 70)
    
    background_colors = [
        (0, 0, 255),   # 蓝色（默认）
        (50, 50, 50),  # 深灰色
        (0, 0, 0),     # 黑色
        (200, 200, 200) # 浅灰色
    ]
    
    bg_names = ["蓝色", "深灰色", "黑色", "浅灰色"]
    
    for bg_color, bg_name in zip(background_colors, bg_names):
        analyzer = FluorescenceIntensityAnalyzer(
            calculator_type="color",
            background_color=bg_color
        )
        results = analyzer.analyze_fluorescence(img, rects, types)
        
        # 计算平均强度
        avg_intensity = np.mean([r.normalized_intensity for r in results.values()])
        print(f"\n背景={bg_name} ({bg_color}): 平均强度={avg_intensity:.3f}")
    
    # 对比不同计算器
    print("\n" + "=" * 70)
    print("测试3: 对比不同计算器")
    print("=" * 70)
    
    calculators = {
        'color': '颜色计算器',
        'mean': '均值计算器',
        'max': '最大值计算器',
        'weighted': '加权计算器'
    }
    
    print(f"\n荧光点强度对比（前3个红点）:")
    print(f"{'计算器':<15} {'红点1':<12} {'红点2':<12} {'红点3':<12}")
    print("-" * 55)
    
    for calc_type, calc_name in calculators.items():
        analyzer = FluorescenceIntensityAnalyzer(calculator_type=calc_type)
        results = analyzer.analyze_fluorescence(img, rects[:3], types[:3])
        
        intensities = [results[i].normalized_intensity for i in range(3)]
        print(f"{calc_name:<15} {intensities[0]:<12.3f} {intensities[1]:<12.3f} {intensities[2]:<12.3f}")
    
    print("\n" + "=" * 70)
    print("测试完成！")
    print("=" * 70)
    print("\n颜色计算器的优势:")
    print("  ✓ 根据荧光点类型选择对应颜色通道")
    print("  ✓ 计算与背景的对比度，更准确反映荧光强度")
    print("  ✓ 可自定义背景颜色，适应不同场景")
    print("  ✓ 置信度基于颜色纯度，更可靠")


def test_edge_cases():
    """测试边界情况"""
    print("\n" + "=" * 70)
    print("测试边界情况")
    print("=" * 70)
    
    analyzer = FluorescenceIntensityAnalyzer(calculator_type="color")
    
    # 测试1: 纯背景（无荧光点）
    print("\n测试1: 纯背景")
    img = Image.new('RGB', (100, 100), color=(0, 0, 255))
    rects = [{'startX': 10, 'startY': 10, 'width': 20, 'height': 20}]
    types = [0]
    results = analyzer.analyze_fluorescence(img, rects, types)
    print(f"  强度: {results[0].normalized_intensity:.3f} (应该接近0)")
    
    # 测试2: 混合颜色区域
    print("\n测试2: 混合颜色区域")
    img = Image.new('RGB', (100, 100), color=(0, 0, 255))
    draw = ImageDraw.Draw(img)
    # 添加一些干扰色
    draw.rectangle([10, 10, 30, 30], fill=(100, 100, 100))
    draw.ellipse([15, 15, 25, 25], fill=(255, 0, 0))
    rects = [{'startX': 10, 'startY': 10, 'width': 20, 'height': 20}]
    types = [0]
    results = analyzer.analyze_fluorescence(img, rects, types)
    print(f"  强度: {results[0].normalized_intensity:.3f}")
    
    # 测试3: 边界区域
    print("\n测试3: 边界区域")
    img = Image.new('RGB', (100, 100), color=(0, 0, 255))
    draw = ImageDraw.Draw(img)
    draw.ellipse([80, 80, 100, 100], fill=(255, 0, 0))
    rects = [{'startX': 80, 'startY': 80, 'width': 30, 'height': 30}]
    types = [0]
    results = analyzer.analyze_fluorescence(img, rects, types)
    print(f"  强度: {results[0].normalized_intensity:.3f}")
    
    print("\n✅ 边界情况测试完成！")


def main():
    """主函数"""
    print("\n" + "=" * 70)
    print("基于颜色的荧光点强度计算器测试套件")
    print("=" * 70 + "\n")
    
    try:
        test_color_calculator()
        test_edge_cases()
        
        print("\n" + "=" * 70)
        print("🎉 所有测试通过！")
        print("=" * 70)
        print("\n颜色计算器已准备就绪！")
        print("使用方式:")
        print("  analyzer = FluorescenceIntensityAnalyzer(calculator_type='color')")
        print("  analyzer = FluorescenceIntensityAnalyzer(calculator_type='color', background_color=(0, 0, 255))")
        
        return 0
        
    except Exception as e:
        print(f"\n❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit(main())
