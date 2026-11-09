#!/usr/bin/env python
"""
这个脚本用于计算训练所需的迭代次数，以达到指定的epoch数。
使用方法:
python calculate_epochs.py --dataset-path /path/to/your/dataset --epochs 100 --batch-size 2
"""

import os
import json
import argparse

def count_images_in_coco_json(json_file):
    """计算COCO格式JSON文件中的图像数量"""
    with open(json_file, 'r') as f:
        data = json.load(f)
    return len(data['images'])

def main():
    parser = argparse.ArgumentParser(description='计算训练所需的迭代次数')
    parser.add_argument('--dataset-path', type=str, 
                        default="../../../datasets/cell",
                        help='数据集路径')
    parser.add_argument('--epochs', type=int, default=100,
                        help='训练的epoch数')
    parser.add_argument('--batch-size', type=int, default=2,
                        help='每批次的图像数量')
    
    args = parser.parse_args()
    
    # 获取训练数据集的JSON文件路径
    train_json = os.path.join(args.dataset_path, "annotations/isbi_train.json")
    
    if not os.path.exists(train_json):
        print(f"错误: 找不到训练数据集的JSON文件 {train_json}")
        return
    
    # 计算训练集中的图像数量
    num_images = count_images_in_coco_json(train_json)
    
    # 计算每个epoch需要的迭代次数
    iters_per_epoch = max(1, num_images // args.batch_size)
    
    # 计算总迭代次数
    total_iters = iters_per_epoch * args.epochs
    
    # 计算学习率衰减点
    step1 = int(total_iters * 0.7)
    step2 = int(total_iters * 0.9)
    
    print(f"数据集路径: {args.dataset_path}")
    print(f"训练集图像数量: {num_images}")
    print(f"批次大小: {args.batch_size}")
    print(f"每个epoch的迭代次数: {iters_per_epoch}")
    print(f"训练{args.epochs}个epoch的总迭代次数: {total_iters}")
    print(f"建议的SOLVER配置:")
    print(f"  MAX_ITER: {total_iters}")
    print(f"  IMS_PER_BATCH: {args.batch_size}")
    print(f"  STEPS: ({step1}, {step2})")
    print(f"  CHECKPOINT_PERIOD: {iters_per_epoch}")

if __name__ == "__main__":
    main()