import os
from detectron2.data.datasets import register_coco_instances
import detectron2.data as data

def register_dataset(dataset_name, train_ann_file, val_ann_file, train_img_dir, val_img_dir, metadata=None):
    """
    通用的数据集注册函数（训练集和验证集）
    
    Args:
        dataset_name: 数据集名称（如 "cell", "ucoc"）
        train_ann_file: 训练集标注文件路径
        val_ann_file: 验证集标注文件路径
        train_img_dir: 训练集图片目录路径
        val_img_dir: 验证集图片目录路径
        metadata: 可选的元数据字典（如类别名称等）
    """
    if metadata is None:
        metadata = {}
    
    register_coco_instances(
        f"{dataset_name}_train",
        metadata,
        train_ann_file,
        train_img_dir,
    )
    register_coco_instances(
        f"{dataset_name}_val",
        metadata,
        val_ann_file,
        val_img_dir,
    )
    
    data.MetadataCatalog.get(f"{dataset_name}_val").evaluator_type = "coco"

def register_test_dataset(dataset_name, test_ann_file, test_img_dir, metadata=None):
    """
    注册测试数据集
    
    Args:
        dataset_name: 数据集名称（如 "cell", "ucoc"）
        test_ann_file: 测试集标注文件路径
        test_img_dir: 测试集图片目录路径
        metadata: 可选的元数据字典（如类别名称等）
    """
    if metadata is None:
        metadata = {}
    
    register_coco_instances(
        f"{dataset_name}_test",
        metadata,
        test_ann_file,
        test_img_dir,
    )
    
    data.MetadataCatalog.get(f"{dataset_name}_test").evaluator_type = "coco"