from typing import List

import cv2
import numpy as np
import torch

from detectron2.structures import Boxes, Instances, RotatedBoxes


def rot_rect_to_mask_on_grid(params: np.ndarray, K: int) -> np.ndarray:
    cx_n, cy_n, w_n, h_n, angle_n = [float(x) for x in params.tolist()]
    if w_n <= 0.0 or h_n <= 0.0:
        return np.zeros((K, K), dtype=np.float32)
    cx = cx_n * K
    cy = cy_n * K
    w = max(w_n * K, 1.0)
    h = max(h_n * K, 1.0)
    angle = angle_n * 90.0
    rect = ((cx, cy), (w, h), angle)
    box = cv2.boxPoints(rect)
    mask = np.zeros((K, K), dtype=np.uint8)
    cv2.fillPoly(mask, [box.astype(np.int32)], 1)
    return mask.astype(np.float32)


def boxes_to_rotated(boxes: Boxes) -> RotatedBoxes:
    t = boxes.tensor
    if t.numel() == 0:
        return RotatedBoxes(t.new_zeros((0, 5)))
    cx = (t[:, 0] + t[:, 2]) * 0.5
    cy = (t[:, 1] + t[:, 3]) * 0.5
    w = (t[:, 2] - t[:, 0]).clamp(min=1e-6)
    h = (t[:, 3] - t[:, 1]).clamp(min=1e-6)
    angle = t.new_zeros((t.shape[0],))
    rot = torch.stack([cx, cy, w, h, angle], dim=1)
    return RotatedBoxes(rot)


def normalize_rotated_tensor(rot: torch.Tensor) -> torch.Tensor:
    if rot.numel() == 0:
        return rot
    cx, cy, w, h, angle = rot.unbind(dim=1)
    swap = w < h
    w2 = torch.where(swap, h, w)
    h2 = torch.where(swap, w, h)
    angle2 = torch.where(swap, angle + 90.0, angle)
    angle2 = torch.where(angle2 >= 90.0, angle2 - 180.0, angle2)
    angle2 = torch.where(angle2 < -90.0, angle2 + 180.0, angle2)
    return torch.stack([cx, cy, w2, h2, angle2], dim=1)


def decode_rotated_rect(rect_n: torch.Tensor, base_boxes: Boxes) -> torch.Tensor:
    t = base_boxes.tensor
    if t.numel() == 0 or rect_n.numel() == 0:
        return t.new_zeros((0, 5))
    x0 = t[:, 0]
    y0 = t[:, 1]
    x1 = t[:, 2]
    y1 = t[:, 3]
    widths = (x1 - x0).clamp(min=1e-6)
    heights = (y1 - y0).clamp(min=1e-6)
    cx_n, cy_n, w_n, h_n, angle_n = torch.unbind(rect_n, dim=1)
    cx = x0 + cx_n * widths
    cy = y0 + cy_n * heights
    w = w_n.clamp(min=1e-6) * widths
    h = h_n.clamp(min=1e-6) * heights
    angle = angle_n * 90.0
    rot = torch.stack([cx, cy, w, h, angle], dim=1)
    return normalize_rotated_tensor(rot)


def get_mask_pooler_boxes(
    instances: List[Instances],
    pooler_type: str,
    training: bool,
    device: torch.device,
):
    if pooler_type != "ROIAlignRotated":
        return [x.proposal_boxes if training else x.pred_boxes for x in instances]

    rotated = []
    for inst in instances:
        n = len(inst)
        if n == 0:
            rotated.append(RotatedBoxes(torch.zeros((0, 5), device=device)))
            continue
        if training:
            if inst.has("gt_rotated_rect"):
                base = inst.proposal_boxes if inst.has("proposal_boxes") else inst.gt_boxes
                rot = decode_rotated_rect(inst.get("gt_rotated_rect"), base)
                rotated.append(RotatedBoxes(rot))
            else:
                base = inst.proposal_boxes if inst.has("proposal_boxes") else inst.gt_boxes
                rotated.append(boxes_to_rotated(base))
        else:
            if inst.has("pred_boxes_rotated"):
                rot = normalize_rotated_tensor(inst.pred_boxes_rotated.tensor)
                rotated.append(RotatedBoxes(rot))
            elif inst.has("pred_rotated_rect"):
                rot = normalize_rotated_tensor(inst.pred_rotated_rect)
                rotated.append(RotatedBoxes(rot))
            else:
                rotated.append(boxes_to_rotated(inst.pred_boxes))
    return rotated
