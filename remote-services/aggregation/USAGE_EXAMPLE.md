# 荧光点强度分析功能使用说明

## 功能概述

现在系统会在返回的荧光点标签中包含强度信息，格式为：`红点(0.86)`、`绿点(0.72)`、`黄点(0.65)` 等。

## 返回结果示例

### 之前的格式
```json
{
  "labels": [
    "1红点, 2绿点, 0黄点, 共1个细胞",
    "红点",
    "绿点",
    "黄点"
  ]
}
```

### 现在的格式
```json
{
  "labels": [
    "1红点, 2绿点, 0黄点, 共1个细胞",
    "红点(0.86)",
    "绿点(0.72)",
    "黄点(0.65)"
  ],
  "stats": {
    "cells": 1,
    "fluorescence": 3,
    "processing_time": 1.23,
    "intensity": {
      "mean": 0.743,
      "std": 0.089,
      "min": 0.65,
      "max": 0.86,
      "count": 3
    }
  }
}
```

## 架构说明

### 文件结构
```
Server/Donet/
├── analyzers/                      # 新增：分析器模块
│   ├── __init__.py
│   └── fluorescence_intensity.py   # 荧光点强度分析器
├── app.py                          # 修改：集成强度分析（旧版本）
├── main.py                         # 修改：集成强度分析（新版本/高性能版本）
├── test_intensity_analyzer.py      # 新增：测试脚本
└── test_main_integration.py        # 新增：main.py集成测试
```

### 支持的服务端点

| 文件 | 端点 | 说明 |
|------|------|------|
| `app.py` | `/chromosomeDetectSupre` | 原版实现 |
| `main.py` | `/chromosomeDetectSuper` | 高性能版本（推荐） |

### 核心类说明

#### 1. `FluorescenceIntensityAnalyzer` - 主分析器类
```python
from analyzers import FluorescenceIntensityAnalyzer

# 创建分析器（支持三种计算方式）
analyzer = FluorescenceIntensityAnalyzer(calculator_type="mean")      # 均值计算
analyzer = FluorescenceIntensityAnalyzer(calculator_type="max")       # 最大值计算
analyzer = FluorescenceIntensityAnalyzer(calculator_type="weighted")  # 中心加权计算

# 分析荧光点强度
results = analyzer.analyze_fluorescence(image, fluorescence_rects, rect_labels)

# 格式化标签（自动添加强度）
formatted_labels = analyzer.format_labels_with_intensity(rect_labels)

# 获取统计信息
stats = analyzer.get_intensity_statistics()
```

#### 2. 强度计算器基类和实现
- `BaseIntensityCalculator` - 抽象基类
- `MeanIntensityCalculator` - 基于区域平均强度的计算
- `MaxIntensityCalculator` - 基于区域最大强度的计算
- `WeightedIntensityCalculator` - 基于中心加权的计算

#### 3. `IntensityResult` - 强度结果数据类
```python
@dataclass
class IntensityResult:
    raw_intensity: float          # 原始强度值 (0-255)
    normalized_intensity: float   # 归一化强度值 (0-1)
    confidence: float             # 置信度 (0-1)
```

## 配置选项

### 计算器类型选择

| 类型 | 说明 | 适用场景 |
|------|------|----------|
| `mean` | 计算区域平均强度 | 一般情况，推荐 |
| `max` | 计算区域最大强度 | 需要检测峰值 |
| `weighted` | 中心加权平均 | 荧光点在中心更亮 |

### 高级配置

```python
# 均值计算器配置
analyzer = FluorescenceIntensityAnalyzer(
    calculator_type="mean",
    use_gaussian=True,      # 使用高斯模糊去噪
    kernel_size=5           # 高斯核大小
)

# 加权计算器配置
analyzer = FluorescenceIntensityAnalyzer(
    calculator_type="weighted",
    sigma=0.5               # 高斯分布标准差
)
```

## API 响应字段

### 新增字段

在 `/chromosomeDetectSupre` 和 `/chromosomeDetectSuper` 接口的响应中新增了 `stats.intensity` 字段：

```json
{
  "stats": {
    "intensity": {
      "mean": 0.743,    // 平均强度
      "std": 0.089,     // 标准差
      "min": 0.65,      // 最小强度
      "max": 0.86,      // 最大强度
      "count": 3        // 荧光点数量
    }
  }
}
```

## 扩展功能

### 强度过滤
```python
# 过滤低强度荧光点
keep_indices, filter_indices = analyzer.filter_by_intensity(threshold=0.3)
```

### 自定义标签格式
```python
# 自定义小数位数
formatted = analyzer.format_label_with_intensity(
    base_label="红点",
    intensity=intensity_result,
    decimal_places=3  # 显示3位小数
)
# 结果: "红点(0.856)"
```

## 测试

运行测试脚本验证功能：

```bash
cd /home/xjm/project/Server/Donet

# 测试分析器核心功能
python test_intensity_analyzer.py

# 测试 main.py 集成
python test_main_integration.py

# 测试 app.py 集成
python test_intensity_analyzer.py  # 使用相同的测试逻辑
```

## 注意事项

1. **细胞标签不变**：只有荧光点标签会显示强度，细胞统计标签保持原样
2. **强度范围**：归一化强度值范围为 0-1，0 表示黑色，1 表示白色
3. **性能影响**：强度计算会增加少量处理时间，但已通过优化将影响降到最低
4. **兼容性**：完全向后兼容，不传递荧光点参数时不会报错

## 实现细节

### main.py 集成点

在 `main.py` 的 `/chromosomeDetectSuper` 端点中，强度分析集成在格式化输出阶段：

```python
# 6. 计算荧光点强度并格式化输出
logger.info("开始计算荧光点强度...")

# 转换矩形为分析器需要的格式
fluorescence_rects_for_analysis = []
for r in final_rects:
    fluorescence_rects_for_analysis.append({
        'startX': r[0],
        'startY': r[1],
        'width': r[2] - r[0],
        'height': r[3] - r[1]
    })

# 创建强度分析器
intensity_analyzer = FluorescenceIntensityAnalyzer(calculator_type="mean")

# 重新读取原始图像用于强度分析
file.seek(0)
original_img = Image.open(file)

# 分析所有荧光点强度
intensity_results = intensity_analyzer.analyze_fluorescence(
    original_img,
    fluorescence_rects_for_analysis,
    final_types
)

# 格式化荧光点标签，添加强度信息
fluo_labels_with_intensity = intensity_analyzer.format_labels_with_intensity(final_types)

# 获取强度统计信息
intensity_stats = intensity_analyzer.get_intensity_statistics()
```

### app.py 集成点

在 `app.py` 的 `/chromosomeDetectSupre` 端点中，集成逻辑类似，也是在结果格式化阶段添加强度信息。

两个文件的主要区别在于：
- `app.py`: 使用原始的荧光点处理流程
- `main.py`: 使用高性能的几何引擎（GeometryEngine）和空间索引
