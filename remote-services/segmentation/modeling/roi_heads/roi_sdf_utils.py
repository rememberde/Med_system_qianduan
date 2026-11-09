import torch
import numpy as np
from scipy.ndimage import distance_transform_edt
import cv2
from detectron2.layers import ROIAlignRotated
from detectron2.structures import BitMasks

class SDFMixingStrategy:
    def __init__(self, enabled: bool, start_iter: int, end_iter: int, mixing_mode: str = "linear"):
        self.enabled = enabled
        self.start_iter = start_iter
        self.end_iter = end_iter
        self.mixing_mode = mixing_mode
        
    def get_mixing_ratio(self, current_iter: int) -> float:
        if not self.enabled:
            return 0.0
        
        if current_iter < self.start_iter:
            return 0.0
        elif current_iter >= self.end_iter:
            return 1.0
        else:
            progress = (current_iter - self.start_iter) / (self.end_iter - self.start_iter)
            
            if self.mixing_mode == "linear":
                return progress
            elif self.mixing_mode == "cosine":
                return 0.5 * (1 - torch.cos(torch.tensor(progress * 3.14159265359))).item()
            elif self.mixing_mode == "sigmoid":
                return 1 / (1 + torch.exp(-10 * (progress - 0.5))).item()
            else:
                return progress
    
    def mix_sdf(self, gt_sdf: torch.Tensor, pred_sdf: torch.Tensor, current_iter: int) -> torch.Tensor:
        ratio = self.get_mixing_ratio(current_iter)
        return ratio * pred_sdf + (1 - ratio) * gt_sdf

def _sdf_on_grid_from_mask(mask_kk: np.ndarray, r_trunc: float = 16.0) -> np.ndarray:
    """
    在 K×K 网格上的二值掩膜上计算截断 SDF，并归一化到 [-1,1]
    """
    m = mask_kk.astype(bool)
    inside = distance_transform_edt(m)
    outside = distance_transform_edt(~m)
    # sdf = np.clip(inside - outside, -r_trunc, r_trunc) / float(r_trunc)
    sdf = inside - outside
    return sdf.astype(np.float32)


def _get_boxes_tensor(instances):
    if instances.has("proposal_boxes"):
        return instances.proposal_boxes.tensor
    if instances.has("pred_boxes"):
        return instances.pred_boxes.tensor
    return instances.gt_boxes.tensor


def _normalize_rotated_tensor(rot: torch.Tensor) -> torch.Tensor:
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


def _decode_rotated_rect(rect_n: torch.Tensor, boxes: torch.Tensor) -> torch.Tensor:
    if rect_n.numel() == 0 or boxes.numel() == 0:
        return boxes.new_zeros((0, 5))
    x0 = boxes[:, 0]
    y0 = boxes[:, 1]
    x1 = boxes[:, 2]
    y1 = boxes[:, 3]
    widths = (x1 - x0).clamp(min=1e-6)
    heights = (y1 - y0).clamp(min=1e-6)
    cx_n, cy_n, w_n, h_n, angle_n = torch.unbind(rect_n, dim=1)
    cx = x0 + cx_n * widths
    cy = y0 + cy_n * heights
    w = w_n.clamp(min=1e-6) * widths
    h = h_n.clamp(min=1e-6) * heights
    angle = angle_n * 90.0
    rot = torch.stack([cx, cy, w, h, angle], dim=1)
    return _normalize_rotated_tensor(rot)


def _mask_field_to_full_image_tensor(instances, mask_field: str, device: torch.device):
    if not instances.has(mask_field):
        return None
    gt_masks = getattr(instances, mask_field)
    if hasattr(gt_masks, "tensor") and getattr(gt_masks.tensor, "dim", lambda: 0)() == 3:
        return gt_masks.tensor.to(device=device, dtype=torch.float32)
    if hasattr(gt_masks, "polygons") and hasattr(instances, "image_size"):
        h_img, w_img = instances.image_size
        return BitMasks.from_polygon_masks(gt_masks, h_img, w_img).tensor.to(
            device=device, dtype=torch.float32
        )
    return None


@torch.no_grad()
def crop_mask_targets_per_image(instances, mask_field: str, mask_size: int):
    if len(instances) == 0 or not instances.has(mask_field):
        return None

    boxes = _get_boxes_tensor(instances)
    device = boxes.device
    use_rotated = instances.has("gt_rotated_rect")

    if use_rotated:
        full_masks = _mask_field_to_full_image_tensor(instances, mask_field, device=device)
        if full_masks is not None:
            rotated = _decode_rotated_rect(instances.get("gt_rotated_rect"), boxes)
            batch_inds = torch.arange(len(instances), device=device, dtype=rotated.dtype).unsqueeze(1)
            rois = torch.cat([batch_inds, rotated], dim=1)
            pooler = ROIAlignRotated((mask_size, mask_size), 1.0, 0)
            return pooler(full_masks.unsqueeze(1), rois).squeeze(1)

    masks = getattr(instances, mask_field).crop_and_resize(boxes, mask_size)
    return masks.to(device=device)


@torch.no_grad()
def gather_mask_targets(instances_list, mask_field: str, mask_size: int, device: torch.device, fill_missing: bool = False):
    gt_masks = []
    for instances in instances_list:
        if len(instances) == 0:
            continue
        masks = crop_mask_targets_per_image(instances, mask_field, mask_size)
        if masks is None:
            if fill_missing:
                masks = torch.zeros((len(instances), mask_size, mask_size), device=device, dtype=torch.float32)
            else:
                continue
        gt_masks.append(masks.to(device=device, dtype=torch.float32))
    if len(gt_masks) == 0:
        return None
    return torch.cat(gt_masks, dim=0)

@torch.no_grad()
def attach_gt_sdf_per_image(instances, K: int = 14, r_trunc: float = 16.0):
    """
    对单张图的 Instances 现场生成并挂载 ROI 级 SDF（与分割监督对齐的 ROI K×K 网格）
    训练：通常是 proposals；若 train_on_pred_boxes=True 则是 pred_boxes
    推理：一般不需要 GT SDF
    """
    if len(instances) == 0 or not instances.has("gt_masks"):
        return instances

    boxes = _get_boxes_tensor(instances)
    masks_kk = crop_mask_targets_per_image(instances, "gt_masks", K)
    if masks_kk is None:
        instances.set("gt_sdf", torch.zeros((0, K, K), dtype=torch.float32, device=boxes.device))
        return instances
    masks_bin = (masks_kk > 0.5).cpu().numpy()

    sdfs = [ _sdf_on_grid_from_mask(m, r_trunc=r_trunc) for m in masks_bin ]
    if len(sdfs) == 0:
        instances.set("gt_sdf", torch.zeros((0, K, K), dtype=torch.float32, device=boxes.device))
        return instances

    sdfs = torch.from_numpy(np.stack(sdfs, axis=0)).to(boxes.device)  
    instances.set("gt_sdf", sdfs)  
    return instances

@torch.no_grad()
def attach_gt_min_area_rect_per_image(instances, K: int = 14):
    if len(instances) == 0 or not instances.has("gt_masks"):
        return instances

    boxes = _get_boxes_tensor(instances)

    # Prefer computing angle in image coordinates to avoid aspect distortion from square resize.
    masks_bin_full = None
    gt_masks = instances.gt_masks
    if hasattr(gt_masks, "tensor") and getattr(gt_masks.tensor, "dim", lambda: 0)() == 3:
        masks_bin_full = gt_masks.tensor.detach().to(device=torch.device("cpu")).numpy().astype(np.uint8)
    elif hasattr(gt_masks, "polygons") and hasattr(instances, "image_size"):
        h_img, w_img = instances.image_size
        masks_bin_full = BitMasks.from_polygon_masks(gt_masks, h_img, w_img).tensor.numpy().astype(np.uint8)
    else:
        masks_kk = gt_masks.crop_and_resize(boxes, K)
        masks_bin = (masks_kk > 0.5).cpu().numpy().astype(np.uint8)

    rects = []
    for i in range(len(instances)):
        if masks_bin_full is not None:
            m = masks_bin_full[i]
        else:
            m = masks_bin[i]
        ys, xs = np.where(m > 0)
        if xs.size == 0 or ys.size == 0:
            rects.append([0.5, 0.5, 0.0, 0.0, 0.0])
            continue
        pts = np.stack([xs, ys], axis=1).astype(np.float32)
        cxcy, wh, angle = cv2.minAreaRect(pts)
        cx, cy = cxcy
        w, h = wh
        # Normalize to a stable convention: w >= h and angle in [-90, 90)
        # OpenCV returns angle in [-90, 0). When w < h, swap and rotate by +90.
        if w < h:
            w, h = h, w
            angle = angle + 90.0
        if angle >= 90.0:
            angle -= 180.0
        if angle < -90.0:
            angle += 180.0
        # Normalize relative to the proposal box in image coordinates.
        x0, y0, x1, y1 = boxes[i].tolist()
        bw = max(float(x1 - x0), 1e-6)
        bh = max(float(y1 - y0), 1e-6)
        cx_n = (float(cx) - float(x0)) / bw
        cy_n = (float(cy) - float(y0)) / bh
        w_n = float(w) / bw
        h_n = float(h) / bh
        angle_n = float(angle) / 90.0
        rects.append([cx_n, cy_n, w_n, h_n, angle_n])

    rects = torch.tensor(rects, dtype=torch.float32, device=boxes.device)
    instances.set("gt_rotated_rect", rects)
    return instances
