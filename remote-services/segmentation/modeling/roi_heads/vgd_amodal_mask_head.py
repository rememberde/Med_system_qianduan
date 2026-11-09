# Copyright (c) Facebook, Inc. and its affiliates. All Rights Reserved
import fvcore.nn.weight_init as weight_init
import torch
from torch import nn
from torch.nn import functional as F

from detectron2.layers import Conv2d, ConvTranspose2d, ShapeSpec, cat, get_norm
from detectron2.utils.events import get_event_storage
from torchvision.utils import make_grid
from detectron2.modeling.roi_heads.mask_head import BaseMaskRCNNHead
from detectron2.utils.registry import Registry
from .vgd_mini_conv_head import VGDMiniConvHead
from .roi_sdf_utils import gather_mask_targets
from .vgd_parameter_efficient import apply_vgd_feature_update

ROI_MASK_HEAD_REGISTRY = Registry("ROI_MASK_HEAD")
ROI_MASK_HEAD_REGISTRY.__doc__ = """
Registry for mask heads, which predicts instance masks given
per-region features.

The registered object will be called with `obj(cfg, input_shape)`.
"""


def vgd_amodal_mask_rcnn_loss(pred_mask_logits, instances, vis_period=0, gt_field: str = "gt_masks"):
    """
    Args:
        pred_mask_logits: [B, 1, H, W] logits
        instances: list[Instances]
        gt_field: 先跑通流程用。默认用 gt_masks 当 proxy。
                  以后你有真正 amodal GT，可改成 "gt_amodal_masks" 等。
    """
    assert torch.isfinite(pred_mask_logits).all(), \
    f"amodal head logits NaN/Inf! max={pred_mask_logits.max()} min={pred_mask_logits.min()}"
    cls_agnostic_mask = pred_mask_logits.size(1) == 1
    total_num_masks = pred_mask_logits.size(0)

    mask_side_len = pred_mask_logits.size(2)
    assert pred_mask_logits.size(2) == pred_mask_logits.size(3), "Mask prediction must be square!"

    gt_classes = []
    for instances_per_image in instances:
        if len(instances_per_image) == 0:
            continue
        assert instances_per_image.has(gt_field), f"Missing GT field '{gt_field}' for amodal mask training."
        if not cls_agnostic_mask:
            gt_classes_per_image = instances_per_image.gt_classes.to(dtype=torch.int64)
            gt_classes.append(gt_classes_per_image)

    gt_masks = gather_mask_targets(
        instances, gt_field, mask_side_len, pred_mask_logits.device, fill_missing=False
    )
    if gt_masks is None or gt_masks.numel() == 0:
        return pred_mask_logits.sum() * 0

    gt_masks = gt_masks.to(dtype=torch.float32)  # [B,H,W]

    if cls_agnostic_mask:
        pred_mask_logits = pred_mask_logits[:, 0]
    else:
        indices = torch.arange(total_num_masks)
        gt_classes = cat(gt_classes, dim=0)
        pred_mask_logits = pred_mask_logits[indices, gt_classes]

    if gt_masks.dtype == torch.bool:
        gt_masks_bool = gt_masks
    else:
        gt_masks_bool = gt_masks > 0.5

    gt_masks = gt_masks.to(dtype=torch.float32)

    # Log the training accuracy (using gt classes and 0.5 threshold)
    mask_incorrect = (pred_mask_logits > 0.0) != gt_masks_bool
    mask_accuracy = 1 - (mask_incorrect.sum().item() / max(mask_incorrect.numel(), 1.0))
    num_positive = gt_masks_bool.sum().item()
    false_positive = (mask_incorrect & ~gt_masks_bool).sum().item() / max(
        gt_masks_bool.numel() - num_positive, 1.0
    )
    false_negative = (mask_incorrect & gt_masks_bool).sum().item() / max(num_positive, 1.0)

    storage = get_event_storage()
    storage.put_scalar("vgd_amodal_mask_rcnn/accuracy", mask_accuracy)
    storage.put_scalar("vgd_amodal_mask_rcnn/false_positive", false_positive)
    storage.put_scalar("vgd_amodal_mask_rcnn/false_negative", false_negative)

    if vis_period > 0 and storage.iter % vis_period == 0:
        pred_masks = pred_mask_logits.sigmoid()                       # [B, H, W]
        # 左右拼接：左边预测，右边 GT
        vis_masks = torch.cat([pred_masks, gt_masks], dim=2)  # [B, H, 2*W]

        vis_masks = vis_masks[:16]                                    # 取前 16 张
        vis_masks = torch.clamp(vis_masks, 0.0, 1.0)
        vis_masks = vis_masks.unsqueeze(1).expand(-1, 3, -1, -1)    # [16, 3, H, 2*W]

        grid = make_grid(vis_masks, nrow=4, padding=2, pad_value=0)

        # 只写一次，tag 里保留“Left … Right …”说明
        storage.put_image("Left: VGD amodal mask prediction;   Right: amodal mask GT", grid)

    mask_loss = F.binary_cross_entropy_with_logits(pred_mask_logits, gt_masks, reduction="mean")
    return mask_loss


def vgd_amodal_mask_rcnn_inference(pred_mask_logits, pred_instances):
    """
    Attach predicted amodal masks to instances as 'pred_amodal_masks' (prob map).
    """
    cls_agnostic_mask = pred_mask_logits.size(1) == 1

    if cls_agnostic_mask:
        mask_probs_pred = pred_mask_logits.sigmoid()
    else:
        # Select masks corresponding to the predicted classes
        num_masks = pred_mask_logits.shape[0]
        class_pred_list = []
        for i in pred_instances:
            if i.has("pred_classes"):
                class_pred_list.append(i.pred_classes)
            elif i.has("gt_classes"):
                class_pred_list.append(i.gt_classes)
            else:
                raise AttributeError("Instances require 'pred_classes' or 'gt_classes' for mask selection")
        class_pred = cat(class_pred_list)
        indices = torch.arange(num_masks, device=class_pred.device)
        mask_probs_pred = pred_mask_logits[indices, class_pred][:, None].sigmoid()

    num_boxes_per_image = [len(i) for i in pred_instances]
    mask_probs_pred = mask_probs_pred.split(num_boxes_per_image, dim=0)
    for prob, instances in zip(mask_probs_pred, pred_instances):
        instances.pred_amodal_masks = prob


@ROI_MASK_HEAD_REGISTRY.register()
class VGDAmodalMaskRCNNHead(BaseMaskRCNNHead):
    """
    A minimal amodal mask head:
    Input x is already concatenated: [B, (Ccond + 1 + Cres), K, K]
    Output logits: [B,1,K,K]
    """
    def __init__(self, cfg, input_shape: ShapeSpec):
        super().__init__(cfg, input_shape)

        # fmt: off
        num_classes       = cfg.MODEL.ROI_HEADS.NUM_CLASSES
        conv_dims      = cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD.CONV_DIM
        self.norm      = cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD.NORM
        num_conv       = cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD.NUM_CONV
        input_channels = input_shape.channels
        cls_agnostic_mask = cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD.get("CLS_AGNOSTIC_MASK", True)
        use_skip_connection = cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD.get("USE_SKIP_CONNECTION", True)
        use_skip_connection = False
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
            self.add_module("vgd_amodal_mask_fcn{}".format(k + 1), conv)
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
        
        # 根据配置决定是否使用跳跃连接
        self.use_skip_connection = use_skip_connection
        if self.use_skip_connection:
            # 添加跳跃连接：将原始输入特征投影到256维，用于与中间特征融合
            self.skip_proj = Conv2d(input_channels, conv_dims, kernel_size=1, stride=1, padding=0, bias=False)
            # 初始化跳跃连接投影层
            nn.init.xavier_uniform_(self.skip_proj.weight)

        for layer in self.conv_norm_relus + [self.deconv]:
            weight_init.c2_msra_fill(layer)
        nn.init.normal_(self.predictor.weight, std=0.001)
        if self.predictor.bias is not None:
            nn.init.constant_(self.predictor.bias, 0)

        # optional: choose which GT field to supervise
        self.gt_field = getattr(cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD, "GT_FIELD", "gt_masks")

    def layers(self, x):
        if self.use_skip_connection:
            # 保存原始输入用于跳跃连接
            x_orig = x
        
        # 通过卷积层提取特征
        for layer in self.conv_norm_relus:
            x = layer(x)
        
        if self.use_skip_connection:
            # 跳跃连接：将原始输入特征投影后与中间特征融合
            skip_feat = self.skip_proj(x_orig)
            x = x + skip_feat
        
        # 上采样
        deconv_out = apply_vgd_feature_update(self, F.relu(self.deconv(x)))
        pred = self.predictor(deconv_out)
        return pred, x

    def forward(self, x, instances, vis_period=None):
        pred, inner = self.layers(x)
        if self.training:
            period = vis_period if vis_period is not None else self.vis_period
            return {"loss_vgd_amodal_mask": vgd_amodal_mask_rcnn_loss(pred, instances, period, gt_field=self.gt_field)}, inner
        else:
            vgd_amodal_mask_rcnn_inference(pred, instances)
            return instances, inner


def build_vgd_amodal_mask_head(cfg, input_shape):
    """
    Build an amodal mask head defined by `cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD.NAME`.
    """
    name = cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD.NAME
    return ROI_MASK_HEAD_REGISTRY.get(name)(cfg, input_shape)