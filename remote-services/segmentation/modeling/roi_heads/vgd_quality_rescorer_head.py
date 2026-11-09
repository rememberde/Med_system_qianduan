import torch
from torch import nn
from torch.nn import functional as F
from detectron2.layers import Conv2d
from .roi_sdf_utils import gather_mask_targets


def _gather_gt_masks(instances, gt_field, mask_side_len, device):
    return gather_mask_targets(instances, gt_field, mask_side_len, device, fill_missing=True)


def _mask_iou_targets(mask_probs, instances, gt_field):
    if mask_probs.numel() == 0:
        return mask_probs.new_zeros((0,))
    mask_side_len = mask_probs.shape[-1]
    gt_masks = _gather_gt_masks(instances, gt_field, mask_side_len, mask_probs.device)
    if gt_masks is None or gt_masks.numel() == 0:
        return mask_probs.new_zeros((0,))
    pred = (mask_probs[:, 0] > 0.5).to(dtype=gt_masks.dtype)
    gt = (gt_masks > 0.5).to(dtype=gt_masks.dtype)
    inter = (pred * gt).flatten(1).sum(dim=1)
    union = pred.flatten(1).sum(dim=1) + gt.flatten(1).sum(dim=1) - inter + 1e-6
    return inter / union


def _gather_instance_sdf(instances, field: str, mask_side_len: int, device: torch.device):
    all_sdf = []
    for inst in instances:
        n = len(inst)
        if n == 0:
            continue
        if not inst.has(field):
            return None
        sdf_i = inst.get(field)
        if sdf_i is None:
            return None
        if sdf_i.dim() == 2:
            sdf_i = sdf_i.unsqueeze(0)
        if sdf_i.shape[0] != n:
            return None
        all_sdf.append(sdf_i)
    if len(all_sdf) == 0:
        return None
    sdf = torch.cat(all_sdf, dim=0).to(device=device, dtype=torch.float32)
    if sdf.shape[-1] != mask_side_len or sdf.shape[-2] != mask_side_len:
        sdf = F.interpolate(sdf.unsqueeze(1), size=(mask_side_len, mask_side_len), mode="bilinear", align_corners=False).squeeze(1)
    return sdf


def _mask_sdf_targets(
    mask_probs: torch.Tensor,
    sdf_maps: torch.Tensor,
    sdf_pred_maps: torch.Tensor = None,
    sdf_scale: float = 4.0,
    mode: str = "soft_inside",
) -> torch.Tensor:
    if mask_probs.numel() == 0 or sdf_maps is None or sdf_maps.numel() == 0:
        return mask_probs.new_zeros((0,))
    mode = str(mode).lower()
    if mode == "sign_iou":
        if sdf_pred_maps is None or sdf_pred_maps.numel() == 0:
            return mask_probs.new_zeros((0,))
        if sdf_pred_maps.dim() == 4:
            sdf_pred_maps = sdf_pred_maps[:, 0]
        if sdf_maps.dim() == 4:
            sdf_maps = sdf_maps[:, 0]
        if sdf_pred_maps.shape[-2:] != sdf_maps.shape[-2:]:
            sdf_pred_maps = F.interpolate(
                sdf_pred_maps.unsqueeze(1),
                size=sdf_maps.shape[-2:],
                mode="bilinear",
                align_corners=False,
            ).squeeze(1)
        pred_in = (sdf_pred_maps >= 0.0).to(dtype=mask_probs.dtype)
        gt_in = (sdf_maps >= 0.0).to(dtype=mask_probs.dtype)
        inter = (pred_in * gt_in).flatten(1).sum(dim=1)
        union = pred_in.flatten(1).sum(dim=1) + gt_in.flatten(1).sum(dim=1) - inter + 1e-6
        return (inter / union).clamp(0.0, 1.0)

    pred_soft = mask_probs[:, 0].clamp(0.0, 1.0)
    scale = max(float(sdf_scale), 1e-6)
    sdf_norm = sdf_maps / scale
    gt_inside = (sdf_maps >= 0.0).to(dtype=pred_soft.dtype)
    dist_w = torch.exp(-sdf_norm.abs())
    err = (pred_soft - gt_inside).abs() * dist_w
    denom = dist_w.flatten(1).sum(dim=1).clamp(min=1e-6)
    score = 1.0 - err.flatten(1).sum(dim=1) / denom
    return score.clamp(0.0, 1.0)


class VGDSDFAwareQualityRescorer(nn.Module):
    def __init__(
        self,
        conv_dim: int = 8,
        sdf_scale: float = 4.0,
        iou_loss_weight: float = 1.0,
        sdf_loss_weight: float = 1.0,
        negative_loss_weight: float = 0.2,
        roi_feat_dim: int = 0,
        sdf_target_mode: str = "soft_inside",
        quality_fuse_mode: str = "blend",
        quality_fuse_alpha: float = 0.5,
        quality_fuse_power: float = 1.0,
    ):
        super().__init__()
        self.sdf_scale = float(sdf_scale)
        self.iou_loss_weight = float(iou_loss_weight)
        self.sdf_loss_weight = float(sdf_loss_weight)
        self.negative_loss_weight = float(negative_loss_weight)
        self.roi_feat_dim = max(0, int(roi_feat_dim))
        self.sdf_target_mode = str(sdf_target_mode).lower()
        self.quality_fuse_mode = str(quality_fuse_mode).lower()
        self.quality_fuse_alpha = float(quality_fuse_alpha)
        self.quality_fuse_power = float(quality_fuse_power)
        # Keep spatial structure for quality prediction, similar to mask scoring heads.
        self.conv = Conv2d(2, conv_dim, kernel_size=3, stride=1, padding=1, activation=F.relu)
        self.roi_proj = Conv2d(self.roi_feat_dim, conv_dim, kernel_size=1, stride=1, padding=0, activation=F.relu) if self.roi_feat_dim > 0 else None
        fuse_in_dim = conv_dim * 2 if self.roi_proj is not None else conv_dim
        self.fuse_conv1 = Conv2d(fuse_in_dim, conv_dim, kernel_size=3, stride=1, padding=1, activation=F.relu)
        self.fuse_conv2 = Conv2d(conv_dim, conv_dim, kernel_size=3, stride=1, padding=1, activation=F.relu)
        self.spatial_pool_size = 4
        head_in_dim = conv_dim * self.spatial_pool_size * self.spatial_pool_size
        self.fc_iou = nn.Linear(head_in_dim, 1)
        self.fc_sdf = nn.Linear(head_in_dim, 1)
        nn.init.normal_(self.fc_iou.weight, std=0.01)
        nn.init.normal_(self.fc_sdf.weight, std=0.01)
        nn.init.constant_(self.fc_iou.bias, 0)
        nn.init.constant_(self.fc_sdf.bias, 0)
        if self.roi_proj is not None:
            nn.init.normal_(self.roi_proj.weight, std=0.01)
            nn.init.constant_(self.roi_proj.bias, 0)

    def _load_from_state_dict(self, state_dict, prefix, local_metadata, strict, missing_keys, unexpected_keys, error_msgs):
        # Backward compatibility: old checkpoints stored a single `fc` head.
        old_w_key = prefix + "fc.weight"
        old_b_key = prefix + "fc.bias"
        new_w_key = prefix + "fc_iou.weight"
        new_b_key = prefix + "fc_iou.bias"
        if (new_w_key not in state_dict) and (old_w_key in state_dict):
            state_dict[new_w_key] = state_dict.pop(old_w_key)
        if (new_b_key not in state_dict) and (old_b_key in state_dict):
            state_dict[new_b_key] = state_dict.pop(old_b_key)
        # Backward compatibility for changed FC input dims after introducing ROI feature branch.
        for k, layer in (
            (prefix + "fc_iou.weight", self.fc_iou),
            (prefix + "fc_sdf.weight", self.fc_sdf),
        ):
            if k in state_dict:
                loaded_w = state_dict[k]
                expected_w = layer.weight
                if loaded_w.shape != expected_w.shape:
                    patched = expected_w.detach().clone()
                    rows = min(patched.shape[0], loaded_w.shape[0])
                    cols = min(patched.shape[1], loaded_w.shape[1])
                    patched[:rows, :cols] = loaded_w[:rows, :cols]
                    state_dict[k] = patched
        super()._load_from_state_dict(
            state_dict,
            prefix,
            local_metadata,
            strict,
            missing_keys,
            unexpected_keys,
            error_msgs,
        )

    def _prepare_sdf(self, mask_probs: torch.Tensor, sdf_maps: torch.Tensor = None) -> torch.Tensor:
        if sdf_maps is None:
            return mask_probs.new_zeros((mask_probs.shape[0], 1, mask_probs.shape[2], mask_probs.shape[3]))
        if sdf_maps.dim() == 3:
            sdf_maps = sdf_maps.unsqueeze(1)
        if sdf_maps.shape[-2:] != mask_probs.shape[-2:]:
            sdf_maps = F.interpolate(sdf_maps, size=mask_probs.shape[-2:], mode="bilinear", align_corners=False)
        return torch.tanh(sdf_maps / max(self.sdf_scale, 1e-6))

    def _fuse_quality_scores(self, iou_scores: torch.Tensor, sdf_scores: torch.Tensor) -> torch.Tensor:
        iou_scores = iou_scores.clamp(0.0, 1.0)
        sdf_scores = sdf_scores.clamp(0.0, 1.0)
        # Keep quality definition simple and interpretable during debugging.
        fused = iou_scores * sdf_scores
        # fused = sdf_scores
        # fused = torch.sqrt(iou_scores * sdf_scores)
        # fused = (iou_scores + sdf_scores) / 2.0
        # fused = 2.0 * (iou_scores * sdf_scores) / (iou_scores + sdf_scores + 1e-6)
        # fused = torch.min(iou_scores, sdf_scores)
        return fused.clamp(0.0, 1.0)
        # return torch.ones_like(iou_scores)

    def _prepare_roi_features(
        self,
        roi_feats: torch.Tensor,
        n: int,
        h: int,
        w: int,
        device: torch.device,
        dtype: torch.dtype,
    ):
        if self.roi_proj is None:
            return None
        if roi_feats is None:
            return torch.zeros((n, self.roi_feat_dim, h, w), device=device, dtype=dtype)
        if roi_feats.dim() == 2:
            roi_feats = roi_feats.unsqueeze(-1).unsqueeze(-1)
        elif roi_feats.dim() == 3:
            roi_feats = roi_feats.unsqueeze(1)
        if roi_feats.dim() != 4:
            return torch.zeros((n, self.roi_feat_dim, h, w), device=device, dtype=dtype)
        if roi_feats.shape[0] != n:
            if roi_feats.shape[0] == 0:
                return torch.zeros((n, self.roi_feat_dim, h, w), device=device, dtype=dtype)
            repeat = (n + roi_feats.shape[0] - 1) // roi_feats.shape[0]
            roi_feats = roi_feats.repeat(repeat, 1, 1, 1)[:n]
        roi_feats = roi_feats.to(device=device, dtype=dtype)
        c = roi_feats.shape[1]
        if c < self.roi_feat_dim:
            pad = roi_feats.new_zeros((n, self.roi_feat_dim - c, roi_feats.shape[2], roi_feats.shape[3]))
            roi_feats = torch.cat([roi_feats, pad], dim=1)
        elif c > self.roi_feat_dim:
            roi_feats = roi_feats[:, : self.roi_feat_dim]
        if roi_feats.shape[-2:] != (h, w):
            roi_feats = F.interpolate(roi_feats, size=(h, w), mode="bilinear", align_corners=False)
        return roi_feats

    def forward(
        self,
        mask_probs: torch.Tensor,
        sdf_maps: torch.Tensor = None,
        roi_feats: torch.Tensor = None,
        return_components: bool = False,
    ):
        sdf_maps = self._prepare_sdf(mask_probs, sdf_maps=sdf_maps)
        x = self.conv(torch.cat([mask_probs, sdf_maps], dim=1))
        if self.roi_proj is not None:
            roi_map = self._prepare_roi_features(
                roi_feats,
                n=x.shape[0],
                h=x.shape[2],
                w=x.shape[3],
                device=x.device,
                dtype=x.dtype,
            )
            roi_emb = self.roi_proj(roi_map)
            x = torch.cat([x, roi_emb], dim=1)
        x = self.fuse_conv1(x)
        x = self.fuse_conv2(x)
        x = F.adaptive_avg_pool2d(x, (self.spatial_pool_size, self.spatial_pool_size)).flatten(1)
        iou_scores = torch.sigmoid(self.fc_iou(x)).flatten(0)
        sdf_scores = torch.sigmoid(self.fc_sdf(x)).flatten(0)
        quality_scores = self._fuse_quality_scores(iou_scores, sdf_scores)
        if return_components:
            return {"quality": quality_scores, "iou": iou_scores, "sdf": sdf_scores}
        return quality_scores

    def loss(
        self,
        mask_probs: torch.Tensor,
        instances,
        gt_field: str,
        sdf_maps: torch.Tensor = None,
        roi_feats: torch.Tensor = None,
    ):
        if mask_probs.numel() == 0:
            return {"loss_vgd_quality_rescorer_iou": mask_probs.sum() * 0.0}
        iou_targets = _mask_iou_targets(mask_probs, instances, gt_field)
        if iou_targets.numel() == 0:
            return {"loss_vgd_quality_rescorer_iou": mask_probs.sum() * 0.0}

        mask_side_len = mask_probs.shape[-1]
        # Prefer predicted SDF as model input to reduce train/inference mismatch.
        sdf_input_maps = sdf_maps
        if sdf_input_maps is None:
            sdf_input_maps = _gather_instance_sdf(instances, "pred_sdf", mask_side_len, mask_probs.device)
            if sdf_input_maps is None:
                sdf_input_maps = _gather_instance_sdf(instances, "gt_sdf", mask_side_len, mask_probs.device)

        # Supervise SDF quality against GT when available.
        sdf_target_maps = _gather_instance_sdf(instances, "gt_sdf", mask_side_len, mask_probs.device)
        if sdf_target_maps is None:
            sdf_target_maps = sdf_input_maps

        preds = self.forward(
            mask_probs, sdf_maps=sdf_input_maps, roi_feats=roi_feats, return_components=True
        )
        loss_iou = F.mse_loss(preds["iou"], iou_targets, reduction="mean")
        
        losses = {"loss_vgd_quality_rescorer_iou": self.iou_loss_weight * loss_iou}
        if sdf_target_maps is not None and sdf_target_maps.numel() > 0:
            sdf_targets = _mask_sdf_targets(
                mask_probs,
                sdf_target_maps,
                sdf_pred_maps=sdf_input_maps,
                sdf_scale=self.sdf_scale,
                mode=self.sdf_target_mode,
            )
            if sdf_targets.numel() > 0:
                loss_sdf = F.mse_loss(preds["sdf"], sdf_targets, reduction="mean")
                losses["loss_vgd_quality_rescorer_sdf"] = self.sdf_loss_weight * loss_sdf
        return losses


# Backward-compatible alias for older checkpoints/import paths.
VGDMaskScoreHead = VGDSDFAwareQualityRescorer
