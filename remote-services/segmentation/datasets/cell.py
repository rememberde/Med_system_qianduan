import os
from detectron2.data.datasets import register_coco_instances
import detectron2.data as data
from detectron2.evaluation import COCOEvaluator

ROOT = os.path.join(os.path.dirname(__file__), "../../../datasets/cell")

def register_cell(train_ann_file=None, val_ann_file=None, train_img_dir=None, val_img_dir=None):
    """
    Register the cell dataset.
    
    Args:
        train_ann_file: Path to training annotations file
        val_ann_file: Path to validation annotations file
        train_img_dir: Path to training images directory (if None, use default path)
        val_img_dir: Path to validation images directory (if None, use default path)
    """
    if train_ann_file is None:
        train_ann_file = os.path.join(ROOT, "annotations/isbi_train.json")
    if val_ann_file is None:
        val_ann_file = os.path.join(ROOT, "annotations/isbi_val.json")
    if train_img_dir is None:
        train_img_dir = os.path.join(ROOT, "train")
    if val_img_dir is None:
        val_img_dir = os.path.join(ROOT, "val")
    
    register_coco_instances(
        "cell_train",
        {},
        train_ann_file,
        train_img_dir,
    )
    register_coco_instances(
        "cell_val",
        {},
        val_ann_file,
        val_img_dir,
    )

    # 元数据
    # data.MetadataCatalog.get("cell_train").thing_classes = ["Cell", "Nuclei"]
    # data.MetadataCatalog.get("cell_val").thing_classes = ["Cell", "Nuclei"]
    
    # 设置评估器元数据
    data.MetadataCatalog.get("cell_val").evaluator_type = "coco"


def register_test_dataset(test_ann_file=None, test_img_dir=None):
    """
    Register the cell test dataset.
    
    Args:
        test_ann_file: Path to test annotations file
        test_img_dir: Path to test images directory
    """
    if test_ann_file is None:
        test_ann_file = os.path.join(ROOT, "annotations/isbi_test.json")
    if test_img_dir is None:
        test_img_dir = os.path.join(ROOT, "test")
    
    register_coco_instances(
        "cell_test",
        {},
        test_ann_file,
        test_img_dir,
    )
    
    # 元数据
    # data.MetadataCatalog.get("cell_test").thing_classes = ["Cell", "Nuclei"]
    
    # 设置评估器元数据
    data.MetadataCatalog.get("cell_test").evaluator_type = "coco"