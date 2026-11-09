#!/usr/bin/env python
import argparse
import json
import os
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np


def _load_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _find_image_record(coco: Dict[str, Any], image_path: str) -> Dict[str, Any]:
    target_name = os.path.basename(image_path)
    for img in coco.get("images", []):
        if img.get("file_name") == target_name:
            return img
    raise ValueError(f"Cannot find image record by file name: {target_name}")


def _first_annotation_for_image(coco: Dict[str, Any], image_id: int) -> Dict[str, Any]:
    anns = [ann for ann in coco.get("annotations", []) if ann.get("image_id") == image_id]
    if not anns:
        raise ValueError(f"No annotations found for image_id={image_id}")
    # Keep original order in annotation file. The first one is treated as the first target.
    return anns[0]


def _poly_to_mask(poly: List[float], h: int, w: int) -> np.ndarray:
    if len(poly) < 6 or len(poly) % 2 != 0:
        return np.zeros((h, w), dtype=np.uint8)
    pts = np.asarray(poly, dtype=np.float32).reshape(-1, 2)
    pts = np.round(pts).astype(np.int32)
    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillPoly(mask, [pts], 1)
    return mask


def _decode_uncompressed_rle(counts: List[int], h: int, w: int) -> np.ndarray:
    # COCO uncompressed RLE is run-length over flattened mask in Fortran order.
    flat = np.zeros(h * w, dtype=np.uint8)
    idx = 0
    val = 0
    for c in counts:
        if c < 0:
            raise ValueError("Invalid RLE count < 0")
        if val == 1:
            end = min(idx + c, h * w)
            flat[idx:end] = 1
        idx += c
        if idx >= h * w:
            break
        val = 1 - val
    return flat.reshape((h, w), order="F")


def _decode_rle_dict(rle: Dict[str, Any], h: int, w: int) -> np.ndarray:
    # Try pycocotools first for both compressed and uncompressed RLE.
    try:
        from pycocotools import mask as mask_utils  # type: ignore

        m = mask_utils.decode(rle)
        if m.ndim == 3:
            m = m[:, :, 0]
        return (m > 0).astype(np.uint8)
    except Exception:
        counts = rle.get("counts", None)
        if isinstance(counts, list):
            return _decode_uncompressed_rle(counts, h, w)
        raise ValueError("Failed to decode compressed RLE: pycocotools is required")


def _ann_to_mask(ann_mask: Any, h: int, w: int) -> np.ndarray:
    if ann_mask is None:
        return np.zeros((h, w), dtype=np.uint8)

    if isinstance(ann_mask, list):
        # Polygon format: list of polygons; each polygon is [x1,y1,...]
        if len(ann_mask) == 0:
            return np.zeros((h, w), dtype=np.uint8)
        mask = np.zeros((h, w), dtype=np.uint8)
        for poly in ann_mask:
            if isinstance(poly, list):
                mask = np.maximum(mask, _poly_to_mask(poly, h, w))
        return mask

    if isinstance(ann_mask, dict):
        return _decode_rle_dict(ann_mask, h, w)

    return np.zeros((h, w), dtype=np.uint8)


def _signed_distance(mask: np.ndarray) -> np.ndarray:
    m = (mask > 0).astype(np.uint8)
    if m.max() == 0:
        return np.zeros_like(m, dtype=np.float32)
    inside = cv2.distanceTransform(m, cv2.DIST_L2, 5)
    outside = cv2.distanceTransform(1 - m, cv2.DIST_L2, 5)
    return inside.astype(np.float32) - outside.astype(np.float32)


def _mask_overlay(img_bgr: np.ndarray, mask: np.ndarray, color_bgr: Tuple[int, int, int], alpha: float = 0.45) -> np.ndarray:
    out = img_bgr.copy().astype(np.float32)
    m = (mask > 0).astype(np.float32)[..., None]
    color = np.asarray(color_bgr, dtype=np.float32).reshape(1, 1, 3)
    out = out * (1.0 - alpha * m) + color * (alpha * m)
    return np.clip(out, 0.0, 255.0).astype(np.uint8)


def _sdf_overlay(img_bgr: np.ndarray, sdf: np.ndarray, alpha: float = 0.45) -> np.ndarray:
    out = img_bgr.copy().astype(np.float32)
    if sdf.size == 0:
        return img_bgr.copy()

    abs_q = float(np.percentile(np.abs(sdf), 97.0))
    trunc = max(abs_q, 1e-6)
    s_clip = np.clip(sdf / trunc, -1.0, 1.0)
    # Non-linear stretch to make sign/magnitude differences more salient.
    s_strong = np.tanh(3.5 * s_clip)
    s_norm = (s_strong + 1.0) * 0.5
    heat = np.clip(s_norm * 255.0, 0.0, 255.0).astype(np.uint8)
    heat_color = cv2.applyColorMap(heat, cv2.COLORMAP_JET).astype(np.float32)

    # Visualize all inside-cell region (sdf >= 0) and only 8 pixels outside.
    band = (sdf >= -8.0).astype(np.float32)
    alpha_map = (0.35 + 0.65 * np.abs(s_strong)) * band
    alpha_map = np.clip(alpha_map, 0.0, 1.0)[..., None]

    out = out * (1.0 - alpha * alpha_map) + heat_color * (alpha * alpha_map)
    out_u8 = np.clip(out, 0.0, 255.0).astype(np.uint8)

    # Highlight zero-level set to make object boundary obvious.
    boundary = (np.abs(sdf) <= max(1.0, 0.01 * trunc)).astype(np.uint8)
    out_u8[boundary > 0] = np.array([255, 255, 255], dtype=np.uint8)
    return out_u8


def _draw_bbox(img: np.ndarray, bbox_xywh: Optional[List[float]]) -> np.ndarray:
    out = img.copy()
    if bbox_xywh is None or len(bbox_xywh) != 4:
        return out
    x, y, w, h = bbox_xywh
    x1, y1 = int(round(x)), int(round(y))
    x2, y2 = int(round(x + w)), int(round(y + h))
    cv2.rectangle(out, (x1, y1), (x2, y2), (0, 0, 255), 1)
    return out


def _put_title(img: np.ndarray, title: str) -> np.ndarray:
    out = img.copy()
    cv2.putText(out, title, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2, cv2.LINE_AA)
    cv2.putText(out, title, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (20, 20, 20), 1, cv2.LINE_AA)
    return out


def visualize_first_object(
    ann_file: str,
    image_file: str,
    output_file: str,
) -> str:
    coco = _load_json(ann_file)
    img_rec = _find_image_record(coco, image_file)
    ann = _first_annotation_for_image(coco, int(img_rec["id"]))

    img = cv2.imread(image_file, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Failed to read image: {image_file}")
    h, w = img.shape[:2]

    seg_mask = _ann_to_mask(ann.get("segmentation"), h, w)

    # Fallback policy:
    # 1) visible_mask exists -> use it
    # 2) otherwise use segmentation as visible
    vis_src = ann.get("visible_mask", ann.get("segmentation"))
    vis_mask = _ann_to_mask(vis_src, h, w)

    # 1) invisible_mask exists -> use it
    # 2) otherwise use empty mask
    inv_src = ann.get("invisible_mask", None)
    inv_mask = _ann_to_mask(inv_src, h, w)

    # Online SDF generation from segmentation GT (same supervision source as training gt_sdf)
    sdf = _signed_distance(seg_mask)

    p0 = _mask_overlay(img, seg_mask, (0, 165, 255), alpha=0.45)
    p1 = _mask_overlay(img, vis_mask, (60, 220, 60), alpha=0.45)
    p2 = _mask_overlay(img, inv_mask, (60, 60, 240), alpha=0.45)
    p3 = _sdf_overlay(img, sdf, alpha=0.80)

    # Add spacing between images
    spacing = 5
    canvas_h = h
    canvas_w = (w + spacing) * 5 - spacing
    grid = np.zeros((canvas_h, canvas_w, 3), dtype=np.uint8)

    imgs = [img, p0, p1, p2, p3]
    for i, im in enumerate(imgs):
        start_x = i * (w + spacing)
        grid[:, start_x : start_x + w] = im

    os.makedirs(os.path.dirname(output_file), exist_ok=True)
    cv2.imwrite(output_file, grid)

    print("Visualization saved:", output_file)
    print("Image:", img_rec.get("file_name"))
    print("Image ID:", img_rec.get("id"))
    print("Annotation ID:", ann.get("id"))
    print("Category ID:", ann.get("category_id"))
    print("Has visible_mask:", "visible_mask" in ann)
    print("Has invisible_mask:", "invisible_mask" in ann)

    return output_file


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Visualize first GT object of one image: segmentation/visible/invisible/SDF"
    )
    parser.add_argument(
        "--ann-file",
        type=str,
        default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/cell/annotations/isbi_train.json",
        help="Path to COCO-style annotation JSON",
    )
    parser.add_argument(
        "--img-file",
        type=str,
        default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/cell/train/isbi_2.png",
        help="Path to image file",
    )
    parser.add_argument(
        "--output-file",
        type=str,
        default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/projects/VGDoNet/output/gt_label_visualizations/isbi_136_first_obj_visual_gt.jpg",
        help="Path to output visualization image",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    visualize_first_object(
        ann_file=args.ann_file,
        image_file=args.img_file,
        output_file=args.output_file,
    )


if __name__ == "__main__":
    main()
