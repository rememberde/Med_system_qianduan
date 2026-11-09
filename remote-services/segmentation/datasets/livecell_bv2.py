import os
from detectron2.data.datasets import register_coco_instances
import detectron2.data as data

ROOT = os.path.join(os.path.dirname(__file__), "../../../datasets/livecell/bv2")
ANN_DIR = os.path.join(ROOT, "annotations")


def _ann_path(split: str, processed: bool = True) -> str:
    suffix = "_visinv" if processed else ""
    return os.path.join(ANN_DIR, f"bv2_{split}{suffix}.json")


def register_livecell_bv2(
    train_ann_file=None,
    val_ann_file=None,
    train_img_dir=None,
    val_img_dir=None,
    processed=True,
):
    """Register LIVECell BV-2 train/val splits for Detectron2."""
    if train_ann_file is None:
        train_ann_file = _ann_path("train", processed=processed)
    if val_ann_file is None:
        val_ann_file = _ann_path("val", processed=processed)
    if train_img_dir is None:
        train_img_dir = os.path.join(ROOT, "train")
    if val_img_dir is None:
        val_img_dir = os.path.join(ROOT, "val")

    register_coco_instances(
        "livecell_bv2_train",
        {},
        train_ann_file,
        train_img_dir,
    )
    register_coco_instances(
        "livecell_bv2_val",
        {},
        val_ann_file,
        val_img_dir,
    )
    data.MetadataCatalog.get("livecell_bv2_val").evaluator_type = "coco"


def register_livecell_bv2_test(test_ann_file=None, test_img_dir=None, processed=True):
    """Register LIVECell BV-2 test split for Detectron2."""
    if test_ann_file is None:
        test_ann_file = _ann_path("test", processed=processed)
    if test_img_dir is None:
        test_img_dir = os.path.join(ROOT, "test")

    register_coco_instances(
        "livecell_bv2_test",
        {},
        test_ann_file,
        test_img_dir,
    )
    data.MetadataCatalog.get("livecell_bv2_test").evaluator_type = "coco"
