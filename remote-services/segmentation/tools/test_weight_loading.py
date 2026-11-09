#!/usr/bin/env python
import os
from detectron2.config import get_cfg
from detectron2.modeling import build_model
from detectron2.checkpoint import DetectionCheckpointer
from detectron2.engine import default_setup
from datasets.cell import register_cell

def test_weight_loading():
    # 注册数据集
    register_cell(
        "/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/cell/annotations/isbi_train.json",
        "/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/cell/annotations/isbi_val.json"
    )
    
    # 加载配置
    cfg = get_cfg()
    cfg.merge_from_file("configs/mask_rcnn_R_50_FPN_1x_cell.py")
    cfg.MODEL.DEVICE = "cuda"
    cfg.DATASETS.TRAIN = ("cell_train",)
    cfg.DATASETS.TEST = ("cell_val",)
    cfg.DATASET_DIR = "/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/cell"
    cfg.OUTPUT_DIR = "./output"
    
    print("配置中的权重路径:", cfg.MODEL.WEIGHTS)
    
    # 构建模型
    model = build_model(cfg)
    
    # 尝试加载权重
    checkpointer = DetectionCheckpointer(model)
    
    try:
        # 尝试加载预训练权重
        result = checkpointer.load(cfg.MODEL.WEIGHTS)
        print("权重加载结果:", result)
        print("权重加载成功！")
    except Exception as e:
        print(f"权重加载失败: {e}")
        print("将使用随机初始化...")
        
    # 检查模型参数
    total_params = sum(p.numel() for p in model.parameters())
    print(f"模型总参数数: {total_params:,}")
    
    # 检查前几个参数的数值范围（随机初始化会有较大的数值）
    for name, param in model.named_parameters():
        if "weight" in name and param.requires_grad:
            print(f"参数 {name} 的数值范围: [{param.data.min():.6f}, {param.data.max():.6f}]")
            break

if __name__ == "__main__":
    test_weight_loading()