import torch
from torchvision.utils import make_grid
from detectron2.layers import cat
from detectron2.modeling.roi_heads.mask_head import (
    MaskRCNNConvUpsampleHead, ROI_MASK_HEAD_REGISTRY
)
from detectron2.modeling.roi_heads.mask_head import mask_rcnn_inference as vgd_coarse_mask_rcnn_inference

from typing import List
from detectron2.structures import Instances
from torch.nn import functional as F
from detectron2.utils.events import get_event_storage
from .roi_sdf_utils import gather_mask_targets
from .vgd_parameter_efficient import apply_vgd_feature_update


def vgd_coarse_mask_rcnn_loss(pred_mask_logits, instances, vis_period=0):
    cls_agnostic_mask = pred_mask_logits.size(1) == 1
    total_num_masks = pred_mask_logits.size(0)
    mask_side_len = pred_mask_logits.size(2)
    assert pred_mask_logits.size(2) == pred_mask_logits.size(3), "Mask prediction must be square!"

    gt_classes = []
    for instances_per_image in instances:
        if len(instances_per_image) == 0:
            continue
        if not cls_agnostic_mask:
            gt_classes.append(instances_per_image.gt_classes.to(dtype=torch.int64))

    gt_masks = gather_mask_targets(
        instances, "gt_masks", mask_side_len, pred_mask_logits.device, fill_missing=False
    )
    if gt_masks is None or gt_masks.numel() == 0:
        return pred_mask_logits.sum() * 0

    if cls_agnostic_mask:
        pred_mask_logits = pred_mask_logits[:, 0]
    else:
        indices = torch.arange(total_num_masks, device=pred_mask_logits.device)
        gt_classes = cat(gt_classes, dim=0)
        pred_mask_logits = pred_mask_logits[indices, gt_classes]

    gt_masks_bool = gt_masks if gt_masks.dtype == torch.bool else (gt_masks > 0.5)
    gt_masks = gt_masks.to(dtype=torch.float32)

    mask_incorrect = (pred_mask_logits > 0.0) != gt_masks_bool
    mask_accuracy = 1 - (mask_incorrect.sum().item() / max(mask_incorrect.numel(), 1.0))
    num_positive = gt_masks_bool.sum().item()
    false_positive = (mask_incorrect & ~gt_masks_bool).sum().item() / max(
        gt_masks_bool.numel() - num_positive, 1.0
    )
    false_negative = (mask_incorrect & gt_masks_bool).sum().item() / max(num_positive, 1.0)

    storage = get_event_storage()
    storage.put_scalar("mask_rcnn/accuracy", mask_accuracy)
    storage.put_scalar("mask_rcnn/false_positive", false_positive)
    storage.put_scalar("mask_rcnn/false_negative", false_negative)
    if vis_period > 0 and storage.iter % vis_period == 0:
        pred_masks = pred_mask_logits.sigmoid()
        vis_masks = torch.cat([pred_masks, gt_masks], dim=2)
        vis_masks = torch.clamp(vis_masks[:16], 0.0, 1.0)
        vis_masks = vis_masks.unsqueeze(1).expand(-1, 3, -1, -1)
        grid = make_grid(vis_masks, nrow=4, padding=2, pad_value=0)
        storage.put_image("Left: VGD coarse mask prediction;   Right: mask GT", grid)

    return F.binary_cross_entropy_with_logits(pred_mask_logits, gt_masks, reduction="mean")

@ROI_MASK_HEAD_REGISTRY.register()
class VGDCoarseMaskRCNNConvUpsampleHead(MaskRCNNConvUpsampleHead):
    """
    仅多返回反卷积前的特征图，其余行为与父类完全一致
    """
    def forward(self, x, instances: List[Instances]):
        """
        Returns:
            In training: (dict of losses, inner_feature, logits)
            In inference: (updated instances, inner_feature, logits)
        """
        logits, inner_feature = self.layers(x)
        if self.training:
            return {"loss_vgd_coarse_mask": vgd_coarse_mask_rcnn_loss(logits, instances, self.vis_period) * self.loss_weight}, inner_feature, logits
        else:
            vgd_coarse_mask_rcnn_inference(logits, instances)
            return instances, inner_feature, logits

    def layers(self, x):
        for layer in self.conv_norm_relus:
            x = layer(x)
        deconv_out = apply_vgd_feature_update(self, F.relu(self.deconv(x)))
        return self.predictor(deconv_out), x
    
def build_vgd_coarse_mask_head(cfg, input_shape):
    """
    Build a mask head defined by `cfg.MODEL.ROI_VGD_COARSE_MASK_HEAD.NAME`.
    """
    name = cfg.MODEL.ROI_VGD_COARSE_MASK_HEAD.NAME
    return ROI_MASK_HEAD_REGISTRY.get(name)(cfg, input_shape)