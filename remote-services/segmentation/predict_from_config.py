#!/usr/bin/env python
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List

import cv2
import torch

project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)

from detectron2.config import get_cfg
from detectron2.data import MetadataCatalog
from detectron2.engine import DefaultPredictor
from detectron2.utils.visualizer import ColorMode, Visualizer

# Import custom ROI heads for registry side effects.
from modeling.roi_heads import VGDROIHeads  # noqa: F401


IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run inference with a Detectron2 yaml config + model weights on one image or a folder."
    )
    parser.add_argument(
        "--config-file",
        type=str,
        default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/projects/VGDoNet/configs/ablations/sweeps/6cell_all.yaml",
        help="Path to yaml config file.",
    )
    parser.add_argument(
        "--model-weights",
        type=str,
        default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/projects/VGDoNet/weights/my/cell/model_best_map_68.4684.pth",
        help="Path to model weights (.pth).",
    )
    parser.add_argument(
        "--input",
        type=str,
        default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/cell/test/isbi_485.png",
        help="Input image path or image folder path.",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="./output/predict_results",
        help="Output directory for visualization images and JSON results.",
    )
    parser.add_argument(
        "--score-threshold",
        type=float,
        default=0.05,
        help="Score threshold for test-time filtering.",
    )
    parser.add_argument(
        "--device",
        type=str,
        default="cpu",
        choices=["auto", "cpu", "cuda"],
        help="Inference device. 'auto' uses cuda if available, otherwise cpu.",
    )
    parser.add_argument(
        "--save-vis",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Save visualization images.",
    )
    parser.add_argument(
        "--recursive",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Recursively search images when --input is a directory.",
    )
    return parser.parse_args()


def collect_images(input_path: str, recursive: bool) -> List[str]:
    p = Path(input_path).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"Input path not found: {p}")

    if p.is_file():
        if p.suffix.lower() not in IMAGE_EXTS:
            raise ValueError(f"Input file is not a supported image: {p}")
        return [str(p)]

    globber = p.rglob("*") if recursive else p.glob("*")
    images = sorted(str(x) for x in globber if x.is_file() and x.suffix.lower() in IMAGE_EXTS)
    if not images:
        raise ValueError(f"No images found in folder: {p}")
    return images


def setup_cfg(args: argparse.Namespace):
    cfg = get_cfg()
    cfg.set_new_allowed(True)
    cfg.merge_from_file(args.config_file)
    cfg.MODEL.WEIGHTS = args.model_weights

    cfg.MODEL.ROI_HEADS.SCORE_THRESH_TEST = args.score_threshold
    if hasattr(cfg.MODEL, "RETINANET"):
        cfg.MODEL.RETINANET.SCORE_THRESH_TEST = args.score_threshold
    if hasattr(cfg.MODEL, "PANOPTIC_FPN") and hasattr(cfg.MODEL.PANOPTIC_FPN, "COMBINE"):
        cfg.MODEL.PANOPTIC_FPN.COMBINE.INSTANCES_CONFIDENCE_THRESH = args.score_threshold

    if args.device == "auto":
        cfg.MODEL.DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
    else:
        cfg.MODEL.DEVICE = args.device

    cfg.freeze()
    return cfg


def _to_xywh_xyxy(box_xyxy: List[float]) -> List[float]:
    x1, y1, x2, y2 = [float(v) for v in box_xyxy]
    return [x1, y1, max(0.0, x2 - x1), max(0.0, y2 - y1)]


def instances_to_list(instances) -> List[Dict]:
    out: List[Dict] = []
    n = len(instances)
    if n == 0:
        return out

    boxes = instances.pred_boxes.tensor.tolist() if instances.has("pred_boxes") else []
    scores = instances.scores.tolist() if instances.has("scores") else [0.0] * n
    classes = instances.pred_classes.tolist() if instances.has("pred_classes") else [-1] * n

    for i in range(n):
        box_xyxy = boxes[i] if i < len(boxes) else [0.0, 0.0, 0.0, 0.0]
        out.append(
            {
                "category_id": int(classes[i]),
                "score": float(scores[i]),
                "bbox_xyxy": [float(v) for v in box_xyxy],
                "bbox": _to_xywh_xyxy(box_xyxy),
            }
        )
    return out


def main() -> None:
    args = parse_args()

    cfg = setup_cfg(args)
    predictor = DefaultPredictor(cfg)

    dataset_name = cfg.DATASETS.TEST[0] if len(cfg.DATASETS.TEST) > 0 else "__unused"
    metadata = MetadataCatalog.get(dataset_name)

    image_paths = collect_images(args.input, args.recursive)

    output_dir = Path(args.output_dir).expanduser().resolve()
    vis_dir = output_dir / "vis"
    output_dir.mkdir(parents=True, exist_ok=True)
    if args.save_vis:
        vis_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for idx, image_path in enumerate(image_paths):
        image = cv2.imread(image_path)
        if image is None:
            print(f"[Skip] failed to read image: {image_path}")
            continue

        outputs = predictor(image)
        instances = outputs["instances"].to("cpu") if "instances" in outputs else None

        rec = {
            "index": idx,
            "file_name": image_path,
            "height": int(image.shape[0]),
            "width": int(image.shape[1]),
            "predictions": instances_to_list(instances) if instances is not None else [],
        }
        results.append(rec)

        if args.save_vis:
            if instances is not None:
                vis = Visualizer(image[:, :, ::-1], metadata=metadata, instance_mode=ColorMode.IMAGE)
                vis_output = vis.draw_instance_predictions(instances)
                vis_img = vis_output.get_image()[:, :, ::-1]
            else:
                vis_img = image

            out_name = Path(image_path).name
            out_path = vis_dir / out_name
            cv2.imwrite(str(out_path), vis_img)

        print(f"[Done] {idx + 1}/{len(image_paths)} {image_path}")

    summary = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "config_file": str(Path(args.config_file).expanduser().resolve()),
        "model_weights": str(Path(args.model_weights).expanduser().resolve()),
        "input": str(Path(args.input).expanduser().resolve()),
        "output_dir": str(output_dir),
        "score_threshold": float(args.score_threshold),
        "device": cfg.MODEL.DEVICE,
        "num_images": len(results),
        "results": results,
    }

    summary_path = output_dir / "predictions.json"
    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2)

    print(f"[Done] predictions json: {summary_path}")
    if args.save_vis:
        print(f"[Done] visualization dir: {vis_dir}")


if __name__ == "__main__":
    main()
