# 首批背景负样本（2026-10-17）

## 已准备的数据

A5000 上的新目录：
`/home/xjm/cdut/project/VGDoNet/detectron2-0.6/projects/VGDoNet/experiments/cell_only_bg16_20261017`。

- `train.json`：32 张原正样本图 + 16 张新增背景图，1508 个原有细胞标注。
- `val.json`：沿用原有 8 张验证图，345 个标注；未加入这批背景。
- `images/positives/`：指向原始正样本的符号链接；没有搬移或覆盖原图。
- `images/negatives/`：16 张原始 512×512 JPEG 小块。
- `cell_only_bg16.yaml`：继承现有单细胞 QAR/QA-ATML 配置，以单细胞最佳检查点初始化；训练集改用新增数据集，设置 `DATALOADER.FILTER_EMPTY_ANNOTATIONS: False`。
- `negative_manifest.json`：来源、坐标、图片 SHA256、亮度统计、筛选记录及原标注文件摘要。
- `selected_review_brightness_x8.jpg`：本批选中样本的增亮复核图，仅用于查看，不参与训练。
- `compatibility_checks.json`：数据加载和损失/梯度兼容性测试结果。

负样本是 COCO `images` 中存在、`annotations` 中无实例的图片；没有添加“background”实例类别，也没有伪造背景框或掩膜。

## 来源及筛选

来源为此前出现误检的原始 QPTIFF，匿名源组标识 `0c48bcaac315e392b351beb9`。使用原始 level-0、512×512 非重叠小块，无 W/L、无训练图像亮度增强；保留实际采集噪声，不使用人工全零图。

42 个候选经过暗背景统计筛选，再查看 8 倍亮度预览，剔除明显补黑/边界块。最终取 16 张：蓝通道均值 <8、99 分位 <20、蓝通道 >30 的像素占比 <0.0001，RGB 非零像素比例 >0.99。以上阈值用于候选筛选，不能代替病理标注；已做程序筛选和视觉检查，未记录医生逐图复核。

本批均来自一个源切片，全部只用于训练，没有将同源背景拆入验证集。后续背景误检率应使用另外来源、经过人工复核的背景验证样本评估。现有 8 图划分仍沿用旧实验，本次未重新审定其病例来源独立性。

## 为使负样本真正可训练所做的兼容修复

除了关闭新配置的空标注过滤，实际测试还发现并修复了 A5000 训练代码的空样本问题：

1. 给空前景实例补齐空 `gt_sdf`；VAE 在整批无前景时返回可反向传播的零重建/KL 损失，并保留空 `pred_sdf`。
2. 不可见分支在无前景时保持 `(losses, None, None)` 返回结构。
3. 质量评分分支对没有 GT 掩膜的背景候选补齐零掩膜目标，不丢弃行，保持预测/监督数量与顺序一致。
4. 负样本质量损失累加允许前景分支没有对应损失键。

修改文件仅限 A5000 项目：
`modeling/roi_heads/vgd_roi_heads.py`、`modeling/roi_heads/vgd_quality_rescorer_head.py`。

原文件备份：

- `vgd_roi_heads.py.before_background_negatives_20261017_095538`
- `vgd_quality_rescorer_head.py.before_background_negatives_20261017_095811`

本地补丁及前后源码快照位于 `.p40_training_audit/`；补丁为 `background_training_compatibility.patch`。未同步到线上 P40，未改变其推理行为。

## 验证与当前状态

- 原有 train.json、val.json 摘要核对无变化。
- 加载器实际读取 48 张训练图片，32 张有标注、16 张零实例；16 张负样本经过 DatasetMapper 后实例数均为零。
- 使用现有单细胞最佳权重，在空闲 GPU 1 测试全背景、正负混合、负样本在前、全正样本四种批次。
- 四种批次的损失与反向传播梯度均有限；分类、RPN 在背景图上仍产生训练信号。
- 没有创建优化器、没有执行优化器更新、没有写入新权重、没有启动正式训练。此次只完成数据补充与可训练性检查，尚不能宣称误检率已经下降。
