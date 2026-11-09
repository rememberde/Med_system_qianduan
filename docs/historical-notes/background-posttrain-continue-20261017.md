# 背景负样本第二轮后训练（2026-10-17）

## 完成情况

从第一轮 600 步末次权重继续，新增 600 步，累计后训练 1200 步。训练结束并完成阈值 0.05 的离线对照，线上 P40 模型未修改。

数据仍为 32 张有标注训练图 + 16 张背景图，8 张有标注验证图不变。本轮没有加入额外训练图片。6 张背景评估小块仍没有加入训练，但与训练背景来自同一张大切片，不构成独立病例评估。

参数：初始化为第一轮 `model_final.pth`，重新建立优化器；批量 2，基础学习率 1e-5，20 步预热，400/550 步衰减，冻结 ResNet 骨干，每 100 步验证、200 步保存检查点，最多 600 步。随机种子 4399，物理 GPU 1。

本轮配置：
`/home/xjm/cdut/project/VGDoNet/detectron2-0.6/projects/VGDoNet/experiments/cell_only_bg16_20261017/posttrain_continue600.yaml`。

## 结果

| 阶段/权重 | 8 图 amodal AP | 阈值 0.05 的 6 块背景候选总数 |
|---|---:|---:|
| 首轮开始前的单细胞初始化权重 | 46.3870 | 591 |
| 累计后训练 600 步末次 | 46.1133 | 155 |
| 第二轮验证 AP 最佳，累计约 700 步 | 46.0471 | 146 |
| 第二轮末次，累计后训练 1200 步 | 45.9475 | 138 |

与第一轮末次相比，本轮末次背景候选从 155 降为 138，进一步减少约 11.0%；验证 AP 减少约 0.17 点。两个含细胞的小块在阈值 0.05 下仍分别有 46 和 44 个候选，这不等同于每个细胞的召回率或轮廓质量保持不变。

结论：当前数据上的额外续训收益明显小于首轮，且验证指标没有提升。不建议据此继续无限延长同一批数据的训练；后续优先增加不同切片来源的难背景负样本及暗弱细胞正样本，并补充独立背景验证。

以上对照的初始化模型均为 A5000 的单细胞模型，不是当前线上双类别旧模型。背景候选数量变化不等同于整体误检率变化，未做跨病例临床效能判断。

## 权重和复现记录

输出目录：
`/home/xjm/cdut/project/VGDoNet/detectron2-0.6/projects/VGDoNet/output/2026/10/17/train/cell_only_bg16_posttrain_02`。

- `model_final.pth`：累计后训练 1200 步的末次权重。
- `model_best_map_46.0471.pth`：本轮第 100 步、验证 AP 最佳权重。
- `posttrain_comparison_005.json`：原始逐图、逐阈值对照。
- `completion_summary.json`：权重 SHA256、文件大小、对比摘要。
- `metrics.json`、`launcher.log`：训练和验证记录。
- `launch_record.json`、`source_sha256.json`、`source_snapshot/`：启动参数、代码摘要和关键源码/配置快照。

本地 `.p40_training_audit/` 保存 `launch_continue.py`、`evaluate_continue.py`、`wait_and_evaluate_continue.py`，以及 `posttrain_continue_comparison_005.json` 和 `posttrain_continue_completion_summary.json`。第一轮所有权重与报告继续保留。
