# Copyright (c) Facebook, Inc. and its affiliates. All Rights Reserved
import fvcore.nn.weight_init as weight_init
import torch
from torch import nn
from torch.nn import functional as F
from torchvision.utils import make_grid

from detectron2.layers import Conv2d, ConvTranspose2d, ShapeSpec, cat, get_norm
from detectron2.utils.events import get_event_storage
from detectron2.modeling.roi_heads.mask_head import ROI_MASK_HEAD_REGISTRY, BaseMaskRCNNHead
from detectron2.utils.registry import Registry
from .roi_sdf_utils import gather_mask_targets
from .vgd_parameter_efficient import apply_vgd_feature_update


ROI_MASK_HEAD_REGISTRY = Registry("ROI_MASK_HEAD")
ROI_MASK_HEAD_REGISTRY.__doc__ = """
Registry for mask heads, which predicts instance masks given
per-region features.

The registered object will be called with `obj(cfg, input_shape)`.
"""


def vgd_visible_mask_rcnn_loss(pred_mask_logits, instances, vis_period=0):
    """
    Compute the mask prediction loss defined in the Mask R-CNN paper.

    Args:
        pred_mask_logits (Tensor): A tensor of shape (B, C, Hmask, Wmask) or (B, 1, Hmask, Wmask)
            for class-specific or class-agnostic, where B is the total number of predicted masks
            in all images, C is the number of foreground classes, and Hmask, Wmask are the height
            and width of the mask predictions. The values are logits.
        instances (list[Instances]): A list of N Instances, where N is the number of images
            in the batch. These instances are in 1:1
            correspondence with the pred_mask_logits. The ground-truth labels (class, box, mask,
            ...) associated with each instance are stored in fields.
        vis_period (int): the period (in steps) to dump visualization.

    Returns:
        mask_loss (Tensor): A scalar tensor containing the loss.
    """
    assert torch.isfinite(pred_mask_logits).all(), \
    f"visible head logits NaN/Inf! max={pred_mask_logits.max()} min={pred_mask_logits.min()}"
    cls_agnostic_mask = pred_mask_logits.size(1) == 1
    total_num_masks = pred_mask_logits.size(0)
    mask_side_len = pred_mask_logits.size(2)
    assert pred_mask_logits.size(2) == pred_mask_logits.size(3), "Mask prediction must be square!"

    gt_classes = []
    for instances_per_image in instances:
        if len(instances_per_image) == 0:
            continue
        if not cls_agnostic_mask:
            gt_classes_per_image = instances_per_image.gt_classes.to(dtype=torch.int64)
            gt_classes.append(gt_classes_per_image)

    gt_visible_masks = gather_mask_targets(
        instances, "gt_visible_masks", mask_side_len, pred_mask_logits.device, fill_missing=False
    )
    if gt_visible_masks is None or gt_visible_masks.numel() == 0:
        return pred_mask_logits.sum() * 0

    if cls_agnostic_mask:
        pred_mask_logits = pred_mask_logits[:, 0]
    else:
        indices = torch.arange(total_num_masks)
        gt_classes = cat(gt_classes, dim=0)
        pred_mask_logits = pred_mask_logits[indices, gt_classes]

    if gt_visible_masks.dtype == torch.bool:
        gt_visible_masks_bool = gt_visible_masks
    else:
        # Here we allow gt_masks to be float as well (depend on the implementation of rasterize())
        gt_visible_masks_bool = gt_visible_masks > 0.5
    
    gt_visible_masks = gt_visible_masks.to(dtype=torch.float32)

    # Log the training accuracy (using gt classes and 0.5 threshold)
    mask_incorrect = (pred_mask_logits > 0.0) != gt_visible_masks_bool
    mask_accuracy = 1 - (mask_incorrect.sum().item() / max(mask_incorrect.numel(), 1.0))
    num_positive = gt_visible_masks_bool.sum().item()
    false_positive = (mask_incorrect & ~gt_visible_masks_bool).sum().item() / max(
        gt_visible_masks_bool.numel() - num_positive, 1.0
    )
    false_negative = (mask_incorrect & gt_visible_masks_bool).sum().item() / max(num_positive, 1.0)

    storage = get_event_storage()
    storage.put_scalar("vgd_visible_mask_rcnn/accuracy", mask_accuracy)
    storage.put_scalar("vgd_visible_mask_rcnn/false_positive", false_positive)
    storage.put_scalar("vgd_visible_mask_rcnn/false_negative", false_negative)
    if vis_period > 0 and storage.iter % vis_period == 0:
        pred_masks = pred_mask_logits.sigmoid()                       # [B, H, W]
        # 左右拼接：左边预测，右边 GT
        vis_masks = torch.cat([pred_masks, gt_visible_masks], dim=2)  # [B, H, 2*W]

        vis_masks = vis_masks[:16]                                    # 取前 16 张
        vis_masks = torch.clamp(vis_masks, 0.0, 1.0)
        vis_masks = vis_masks.unsqueeze(1).expand(-1, 3, -1, -1)    # [16, 3, H, 2*W]

        grid = make_grid(vis_masks, nrow=4, padding=2, pad_value=0)

        # 只写一次，tag 里保留“Left … Right …”说明
        storage.put_image("Left: VGD visible mask prediction;   Right: visible mask GT", grid)

    mask_loss = F.binary_cross_entropy_with_logits(pred_mask_logits, gt_visible_masks, reduction="mean")
    return mask_loss


def vgd_visible_mask_rcnn_inference(pred_mask_logits, pred_instances):
    """
    Convert pred_mask_logits to estimated foreground probability masks while also
    extracting only the masks for the predicted classes in pred_instances. For each
    predicted box, the mask of the same class is attached to the instance by adding a
    new "pred_masks" field to pred_instances.
    """
    cls_agnostic_mask = pred_mask_logits.size(1) == 1

    if cls_agnostic_mask:
        mask_probs_pred = pred_mask_logits.sigmoid()
    else:
        # Select masks corresponding to the predicted classes
        num_masks = pred_mask_logits.shape[0]
        class_pred = cat([i.pred_classes for i in pred_instances])
        indices = torch.arange(num_masks, device=class_pred.device)
        mask_probs_pred = pred_mask_logits[indices, class_pred][:, None].sigmoid()
    # mask_probs_pred.shape: (B, 1, Hmask, Wmask)

    num_boxes_per_image = [len(i) for i in pred_instances]
    mask_probs_pred = mask_probs_pred.split(num_boxes_per_image, dim=0)

    for prob, instances in zip(mask_probs_pred, pred_instances):
        # prob: (N, 1, H, W). Squeeze channel dim and binarize to 0/1.
        # bin_mask = (prob.squeeze(1) > 0.5).to(torch.uint8)  # (N, H, W)
        # instances.pred_visible_masks = bin_mask
        instances.pred_visible_masks = prob


@ROI_MASK_HEAD_REGISTRY.register()
class VGDVisibleMaskRCNNConvUpsampleHead(BaseMaskRCNNHead):
    """
    A mask head with several conv layers, plus an upsample layer (with `ConvTranspose2d`).
    """

    def __init__(self, cfg, input_shape: ShapeSpec):
        """
        The following attributes are parsed from config:
            num_conv: the number of conv layers
            conv_dim: the dimension of the conv layers
            norm: normalization for the conv layers
        """
        super().__init__(cfg, input_shape)

        # fmt: off
        num_classes       = cfg.MODEL.ROI_HEADS.NUM_CLASSES
        conv_dims         = cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.CONV_DIM
        self.norm         = cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.NORM
        num_conv          = cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.NUM_CONV
        input_channels    = input_shape.channels
        cls_agnostic_mask = cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.CLS_AGNOSTIC_MASK
        # fmt: on

        self.conv_norm_relus = []

        for k in range(num_conv):
            conv = Conv2d(
                input_channels if k == 0 else conv_dims,
                conv_dims,
                kernel_size=3,
                stride=1,
                padding=1,
                bias=not self.norm,
                norm=get_norm(self.norm, conv_dims),
                activation=F.relu,
            )
            self.add_module("vgd_visible_mask_fcn{}".format(k + 1), conv)
            self.conv_norm_relus.append(conv)

        self.deconv = ConvTranspose2d(
            conv_dims if num_conv > 0 else input_channels,
            conv_dims,
            kernel_size=2,
            stride=2,
            padding=0,
        )

        num_mask_classes = 1 if cls_agnostic_mask else num_classes
        self.predictor = Conv2d(conv_dims, num_mask_classes, kernel_size=1, stride=1, padding=0)

        for layer in self.conv_norm_relus + [self.deconv]:
            weight_init.c2_msra_fill(layer)
            
        # use normal distribution initialization for mask prediction layer
        nn.init.normal_(self.predictor.weight, std=0.001)
        if self.predictor.bias is not None:
            nn.init.constant_(self.predictor.bias, 0)
            
    def get_mean_pooled_fingerprint(self, x):
        return F.adaptive_avg_pool2d(x, (1, 1)).flatten(1)

    def layers(self, x):
        for layer in self.conv_norm_relus:
            x = layer(x)
        deconv_out = apply_vgd_feature_update(self, F.relu(self.deconv(x)))
        pred = self.predictor(deconv_out)
        pooled = self.get_mean_pooled_fingerprint(deconv_out)
        return pred, x, pooled

    def forward(self, x, instances, vis_period=None):
        """
        Args:
            x: input region feature(s) provided by :class:`ROIHeads`.
            instances: contains the boxes & labels corresponding
                to the input features.
                Exact format is up to its caller to decide.
                Typically, this is the foreground instances in training, with
                "proposal_boxes" field and other gt annotations.
                In inference, it contains boxes that are already predicted.
            vis_period (int): the period (in steps) to dump visualization.
                If None, use self.vis_period.

        Returns:
            A dict of losses in training. The predicted "instances" in inference.
        """
        x, inner_feature, pooled = self.layers(x)
        if self.training:
            # 使用传入的 vis_period 或默认值
            period = vis_period if vis_period is not None else self.vis_period
            return {"loss_vgd_visible_mask": vgd_visible_mask_rcnn_loss(x, instances, period)}, inner_feature, pooled
        else:
            vgd_visible_mask_rcnn_inference(x, instances)
            return instances, inner_feature, pooled


def build_vgd_visible_mask_head(cfg, input_shape):
    """
    Build a mask head defined by `cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.NAME`.
    """
    name = cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.NAME
    return ROI_MASK_HEAD_REGISTRY.get(name)(cfg, input_shape)
