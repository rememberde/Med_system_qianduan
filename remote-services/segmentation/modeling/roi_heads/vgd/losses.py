from typing import Dict, List, Optional

import numpy as np
import torch
import torch.nn.functional as F
from detectron2.structures import Instances
from detectron2.utils.events import get_event_storage
from torchvision.utils import make_grid

from ..roi_sdf_utils import gather_mask_targets
from ..vgd_utils import masked_bce_with_logits as _masked_bce_with_logits
from .geometry import rot_rect_to_mask_on_grid


def gwd_loss(pred: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    x1, y1, w1, h1, a1 = torch.unbind(pred, dim=1)
    x2, y2, w2, h2, a2 = torch.unbind(target, dim=1)

    w1 = torch.abs(w1) + 1e-6
    h1 = torch.abs(h1) + 1e-6
    w2 = torch.abs(w2) + 1e-6
    h2 = torch.abs(h2) + 1e-6

    theta1 = a1 * (np.pi / 2.0)
    theta2 = a2 * (np.pi / 2.0)

    loss_center = (x1 - x2) ** 2 + (y1 - y2) ** 2

    d_theta = theta1 - theta2
    cos_dt = torch.cos(d_theta)
    sin_dt = torch.sin(d_theta)

    term1 = (w1 * w2 * cos_dt + h1 * h2 * sin_dt) ** 2
    term2 = (w1 * h2 * sin_dt - h1 * w2 * cos_dt) ** 2

    loss_shape = (w1**2 + h1**2 + w2**2 + h2**2 - 2 * torch.sqrt(term1 + term2 + 1e-9)) / 12.0
    gwd = loss_center + loss_shape
    return torch.log1p(gwd).mean()


def loss_rotated_box(
    box_features: torch.Tensor,
    proposals: List[Instances],
    rotated_box_head: Optional[torch.nn.Module],
    vis_period: int,
    roi_grid_size: int,
) -> torch.Tensor:
    device = box_features.device
    if rotated_box_head is None:
        return torch.zeros((), device=device)

    num_per_image = [len(p) for p in proposals]
    if sum(num_per_image) == 0:
        return torch.zeros((), device=device)

    offset = 0
    feat_list = []
    target_list = []
    for inst, n in zip(proposals, num_per_image):
        if n == 0:
            continue
        feats_i = box_features[offset : offset + n]
        offset += n
        if not inst.has("gt_rotated_rect"):
            continue
        gt = inst.get("gt_rotated_rect")
        if gt.numel() == 0:
            continue
        feat_list.append(feats_i)
        target_list.append(gt.to(device=device))

    if len(target_list) == 0:
        return torch.zeros((), device=device)

    feats = torch.cat(feat_list, dim=0)
    if feats.dim() > 2:
        feats = feats.flatten(start_dim=1)
    targets = torch.cat(target_list, dim=0)
    preds = rotated_box_head(feats)

    loss_l1 = F.smooth_l1_loss(preds, targets, reduction="mean")
    loss_gwd = gwd_loss(preds, targets)
    loss = loss_l1 + 2.0 * loss_gwd

    if vis_period > 0:
        storage = get_event_storage()
        if storage.iter % vis_period == 0:
            with torch.no_grad():
                max_vis = min(16, preds.shape[0])
                preds_vis = preds[:max_vis].detach().cpu()
                targets_vis = targets[:max_vis].detach().cpu()
                pred_masks = []
                gt_masks = []
                for pv, tv in zip(preds_vis, targets_vis):
                    pm = rot_rect_to_mask_on_grid(pv, roi_grid_size)
                    gm = rot_rect_to_mask_on_grid(tv, roi_grid_size)
                    pred_masks.append(pm)
                    gt_masks.append(gm)
                if len(pred_masks) > 0:
                    pred_tensor = torch.from_numpy(np.stack(pred_masks, axis=0)).unsqueeze(1).float()
                    gt_tensor = torch.from_numpy(np.stack(gt_masks, axis=0)).unsqueeze(1).float()
                    vis = torch.cat([pred_tensor, gt_tensor], dim=3)
                    vis = vis.expand(-1, 3, -1, -1)
                    grid = make_grid(vis, nrow=4, padding=2, pad_value=0)
                    storage.put_image("VGD RotatedBox: Left=pred, Right=GT", grid)
    return loss


def loss_amodal_consistency_from_logits(
    instances: List[Instances],
    amodal_logits: Optional[torch.Tensor],
    K: int,
    device: torch.device,
    w_visible: float,
    w_invisible: float,
) -> Dict[str, torch.Tensor]:
    if amodal_logits is None or amodal_logits.numel() == 0:
        z = torch.zeros((), device=device)
        return {"loss_vgd_amodal_cons_visible": z, "loss_vgd_amodal_cons_invisible": z}

    if sum(len(x) for x in instances) == 0:
        z = torch.zeros((), device=device)
        return {"loss_vgd_amodal_cons_visible": z, "loss_vgd_amodal_cons_invisible": z}

    H = int(amodal_logits.shape[-2])
    W = int(amodal_logits.shape[-1])
    gt_vis = gather_mask_targets(instances, "gt_visible_masks", K, device, fill_missing=True)
    gt_inv = gather_mask_targets(instances, "gt_invisible_masks", K, device, fill_missing=True)

    if gt_vis is None or gt_vis.numel() == 0:
        z = torch.zeros((), device=device)
        return {"loss_vgd_amodal_cons_visible": z, "loss_vgd_amodal_cons_invisible": z}
    if gt_inv is None:
        gt_inv = torch.zeros_like(gt_vis)

    if gt_vis.shape[-2:] != (H, W):
        gt_vis = F.interpolate(gt_vis.unsqueeze(1).float(), size=(H, W), mode="nearest").squeeze(1)
        gt_inv = F.interpolate(gt_inv.unsqueeze(1).float(), size=(H, W), mode="nearest").squeeze(1)

    gt_vis_bool = gt_vis > 0.5
    gt_inv_bool = gt_inv > 0.5

    losses: Dict[str, torch.Tensor] = {}
    if w_visible > 0.0:
        l_vis = _masked_bce_with_logits(
            amodal_logits,
            torch.ones_like(amodal_logits[:, 0]),
            gt_vis_bool,
        )
        losses["loss_vgd_amodal_cons_visible"] = l_vis * w_visible
    else:
        losses["loss_vgd_amodal_cons_visible"] = torch.zeros((), device=device)

    if w_invisible > 0.0:
        l_inv = _masked_bce_with_logits(
            amodal_logits,
            torch.ones_like(amodal_logits[:, 0]),
            gt_inv_bool,
        )
        losses["loss_vgd_amodal_cons_invisible"] = l_inv * w_invisible
    else:
        losses["loss_vgd_amodal_cons_invisible"] = torch.zeros((), device=device)

    return losses
