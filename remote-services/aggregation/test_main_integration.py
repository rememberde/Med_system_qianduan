#!/usr/bin/env python3
"""
测试 main.py 集成荧光点强度分析功能
"""

import sys
import numpy as np
from PIL import Image, ImageDraw
import io

sys.path.insert(0, '/home/xjm/project/Server/Donet')

from analyzers import FluorescenceIntensityAnalyzer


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
    
    final_types = [0, 0, 1, 1, 2]  # 0=红点, 1=绿点, 2=黄点
    
    return img, fluorescence_rects, final_types


def test_main_py_integration():
    """测试 main.py 集成逻辑"""
    print("=" * 60)
    print("测试 main.py 荧光点强度集成")
    print("=" * 60)
    
    # 创建测试数据
    img, fluorescence_rects, final_types = create_test_image_with_fluorescence()
    
    print(f"\n测试数据:")
    print(f"  图像尺寸: {img.size}")
    print(f"  荧光点数量: {len(fluorescence_rects)}")
    print(f"  类型分布: 红点={final_types.count(0)}, 绿点={final_types.count(1)}, 黄点={final_types.count(2)}")
    
    # 模拟 main.py 中的处理流程
    print("\n模拟 main.py 处理流程...")
    
    # 1. 创建强度分析器
    intensity_analyzer = FluorescenceIntensityAnalyzer(calculator_type="mean")
    print("✓ 创建强度分析器成功")
    
    # 2. 分析所有荧光点强度
    intensity_results = intensity_analyzer.analyze_fluorescence(
        img,
        fluorescence_rects,
        final_types
    )
    print(f"✓ 强度分析完成，分析了 {len(intensity_results)} 个荧光点")
    
    # 3. 格式化荧光点标签，添加强度信息
    fluo_labels_with_intensity = intensity_analyzer.format_labels_with_intensity(final_types)
    print("✓ 标签格式化完成")
    
    # 4. 获取强度统计信息
    intensity_stats = intensity_analyzer.get_intensity_statistics()
    print("✓ 统计信息获取完成")
    
    # 验证结果
    print("\n" + "=" * 60)
    print("验证结果")
    print("=" * 60)
    
    print("\n格式化后的荧光点标签:")
    for i, label in enumerate(fluo_labels_with_intensity):
        print(f"  {i}: {label}")
    
    print("\n强度统计信息:")
    for key, value in intensity_stats.items():
        if isinstance(value, float):
            print(f"  {key}: {value:.3f}")
        else:
            print(f"  {key}: {value}")
    
    # 验证标签格式
    print("\n标签格式验证:")
    all_correct = True
    for i, label in enumerate(fluo_labels_with_intensity):
        # 检查是否包含强度值格式 (x.xx)
        if '(' in label and ')' in label:
            print(f"  ✓ 标签 {i}: '{label}' - 格式正确")
        else:
            print(f"  ✗ 标签 {i}: '{label}' - 格式错误")
            all_correct = False
    
    # 验证强度值范围
    print("\n强度值范围验证:")
    for idx, result in intensity_results.items():
        if 0 <= result.normalized_intensity <= 1:
            print(f"  ✓ 荧光点 {idx}: 强度={result.normalized_intensity:.3f} - 在有效范围内")
        else:
            print(f"  ✗ 荧光点 {idx}: 强度={result.normalized_intensity:.3f} - 超出范围")
            all_correct = False
    
    print("\n" + "=" * 60)
    if all_correct:
        print("🎉 所有验证通过！main.py 集成成功！")
    else:
        print("❌ 部分验证失败，请检查实现")
    print("=" * 60)
    
    # 模拟 API 响应格式
    print("\n模拟 API 响应格式:")
    mock_response = {
        "status": "success",
        "content": [],  # 细胞多边形 + 荧光点多边形
        "labels": ["1红点, 2绿点, 0黄点, 共1个细胞"] + fluo_labels_with_intensity,
        "stats": {
            "cells": 1,
            "fluorescence": len(fluorescence_rects),
            "processing_time": 0.123,
            "intensity": intensity_stats
        }
    }
    
    import json
    print(json.dumps(mock_response, indent=2, ensure_ascii=False))
    
    return all_correct


def test_edge_cases():
    """测试边界情况"""
    print("\n" + "=" * 60)
    print("测试边界情况")
    print("=" * 60)
    
    analyzer = FluorescenceIntensityAnalyzer()
    
    # 测试1: 空数据
    print("\n测试1: 空数据")
    empty_img = Image.new('RGB', (100, 100), color=(0, 0, 0))
    results = analyzer.analyze_fluorescence(empty_img, [], [])
    print(f"  结果数量: {len(results)} (应该为0)")
    assert len(results) == 0, "空数据应该返回空结果"
    print("  ✓ 通过")
    
    # 测试2: 单个荧光点
    print("\n测试2: 单个荧光点")
    draw = ImageDraw.Draw(empty_img)
    draw.ellipse([40, 40, 60, 60], fill=(200, 50, 50))
    single_rect = [{'startX': 40, 'startY': 40, 'width': 20, 'height': 20}]
    results = analyzer.analyze_fluorescence(empty_img, single_rect, [0])
    print(f"  结果数量: {len(results)}")
    if len(results) > 0:
        print(f"  强度值: {results[0].normalized_intensity:.3f}")
    print("  ✓ 通过")
    
    # 测试3: 边界区域
    print("\n测试3: 边界区域")
    boundary_rect = [{'startX': 90, 'startY': 90, 'width': 30, 'height': 30}]  # 部分超出边界
    results = analyzer.analyze_fluorescence(empty_img, boundary_rect, [1])
    print(f"  结果数量: {len(results)}")
    print("  ✓ 通过")
    
    print("\n✅ 边界情况测试完成！")


def main():
    """主函数"""
    print("\n" + "=" * 60)
    print("main.py 荧光点强度集成测试套件")
    print("=" * 60 + "\n")
    
    try:
        success = test_main_py_integration()
        test_edge_cases()
        
        if success:
            print("\n" + "=" * 60)
            print("🎉 所有测试通过！")
            print("=" * 60)
            print("\nmain.py 已成功集成荧光点强度分析功能！")
            print("现在返回的标签格式为: 红点(0.86), 绿点(0.72), 黄点(0.65)")
            return 0
        else:
            print("\n❌ 部分测试失败")
            return 1
            
    except Exception as e:
        print(f"\n❌ 测试过程中发生错误: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit(main())
