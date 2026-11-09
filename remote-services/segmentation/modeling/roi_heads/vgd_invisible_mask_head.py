import torch
import torch.nn as nn
import torch.nn.functional as F
from detectron2.layers import Conv2d, ConvTranspose2d, ShapeSpec, cat, get_norm
from detectron2.utils.events import get_event_storage
from detectron2.modeling.roi_heads.mask_head import ROI_MASK_HEAD_REGISTRY, BaseMaskRCNNHead
from torchvision.utils import make_grid
from .roi_sdf_utils import gather_mask_targets
from .vgd_parameter_efficient import apply_vgd_feature_update

def vgd_invisible_mask_rcnn_loss(pred_mask_logits, instances, vis_period=200, use_focal_loss=False, focal_alpha=0.25, focal_gamma=2.0):
    """
    计算 invisible mask 的 BCE 损失，并记录准确率、FP、FN与可视化。
    pred_mask_logits: [B, 1, H, W] 或 [B, C, H, W]
    """
    assert torch.isfinite(pred_mask_logits).all(), \
        f"invisible head logits NaN/Inf! max={pred_mask_logits.max()} min={pred_mask_logits.min()}"

    cls_agnostic_mask = pred_mask_logits.size(1) == 1
    total_num_masks = pred_mask_logits.size(0)
    mask_side_len = pred_mask_logits.size(2)
    assert pred_mask_logits.size(2) == pred_mask_logits.size(3), "Mask prediction must be square!"

    gt_classes = []
    device = pred_mask_logits.device

    for instances_per_image in instances:
        if len(instances_per_image) == 0:
            continue

        if not cls_agnostic_mask:
            gt_classes_per_image = instances_per_image.gt_classes.to(dtype=torch.int64)
            gt_classes.append(gt_classes_per_image)

    gt_invisible_masks = gather_mask_targets(
        instances, "gt_invisible_masks", mask_side_len, device, fill_missing=True
    )
    if gt_invisible_masks is None or gt_invisible_masks.numel() == 0:
        return pred_mask_logits.sum() * 0

    if cls_agnostic_mask:
        pred_mask_logits = pred_mask_logits[:, 0]
    else:
        indices = torch.arange(total_num_masks, device=device)
        gt_classes = cat(gt_classes, dim=0)
        pred_mask_logits = pred_mask_logits[indices, gt_classes]

    # 计算准确率等指标
    if gt_invisible_masks.dtype == torch.bool:
        gt_invisible_masks_bool = gt_invisible_masks
    else:
        gt_invisible_masks_bool = gt_invisible_masks > 0.5
    gt_invisible_masks = gt_invisible_masks.to(dtype=torch.float32)

    pred_masks_bool = (pred_mask_logits > 0.0)
    mask_incorrect = pred_masks_bool != gt_invisible_masks_bool
    mask_accuracy = 1 - (mask_incorrect.sum().item() / max(mask_incorrect.numel(), 1.0))
    num_positive = gt_invisible_masks_bool.sum().item()
    false_positive = (mask_incorrect & ~gt_invisible_masks_bool).sum().item() / max(
        gt_invisible_masks_bool.numel() - num_positive, 1.0
    )
    false_negative = (mask_incorrect & gt_invisible_masks_bool).sum().item() / max(num_positive, 1.0)

    storage = get_event_storage()
    storage.put_scalar("vgd_invisible_mask_rcnn/accuracy", mask_accuracy)
    storage.put_scalar("vgd_invisible_mask_rcnn/false_positive", false_positive)
    storage.put_scalar("vgd_invisible_mask_rcnn/false_negative", false_negative)

    if vis_period > 0 and storage.iter % vis_period == 0:
        pred_masks = pred_mask_logits.sigmoid()                       # [B, H, W]
        vis_masks = torch.cat([pred_masks, gt_invisible_masks], dim=2)  # [B, H, 2*W]
        vis_masks = torch.clamp(vis_masks[:16], 0.0, 1.0)
        vis_masks = vis_masks.unsqueeze(1).expand(-1, 3, -1, -1)      # [16, 3, H, 2*W]
        grid = make_grid(vis_masks, nrow=4, padding=2, pad_value=0)
        storage.put_image("Left: VGD invisible mask prediction;   Right: invisible mask GT", grid)
    bce_loss = F.binary_cross_entropy_with_logits(pred_mask_logits, gt_invisible_masks, reduction="none")
    if use_focal_loss:
        prob = pred_mask_logits.sigmoid()
        p_t = prob * gt_invisible_masks + (1.0 - prob) * (1.0 - gt_invisible_masks)
        alpha_factor = focal_alpha * gt_invisible_masks + (1.0 - focal_alpha) * (1.0 - gt_invisible_masks)
        focal_weight = alpha_factor * (1.0 - p_t) ** focal_gamma
        mask_loss = (focal_weight * bce_loss).mean()
    else:
        mask_loss = bce_loss.mean()
    return mask_loss


def vgd_invisible_mask_rcnn_inference(pred_mask_logits, pred_instances):
    """
    推理：将 logits 转为概率并写入 pred_invisible_masks 字段。
    """
    cls_agnostic_mask = pred_mask_logits.size(1) == 1
    if cls_agnostic_mask:
        mask_probs_pred = pred_mask_logits.sigmoid()
    else:
        num_masks = pred_mask_logits.shape[0]
        class_pred = cat([i.pred_classes for i in pred_instances])
        indices = torch.arange(num_masks, device=class_pred.device)
        mask_probs_pred = pred_mask_logits[indices, class_pred][:, None].sigmoid()

    num_boxes_per_image = [len(i) for i in pred_instances]
    mask_probs_pred = mask_probs_pred.split(num_boxes_per_image, dim=0)
    for prob, instances in zip(mask_probs_pred, pred_instances):
        instances.set("pred_invisible_masks", prob)


@ROI_MASK_HEAD_REGISTRY.register()
class VGDInvisibleMaskRCNNConvUpsampleHead(BaseMaskRCNNHead):
    """
    使用卷积 + 反卷积的不可见掩码头。输入为已融合的特征 x（例如 cond_feat + sdf_feat）。
    """

    def __init__(self, cfg, input_shape: ShapeSpec):
        super().__init__(cfg, input_shape)
        self.vis_period = cfg.VIS_PERIOD

        # fmt: off
        num_classes       = cfg.MODEL.ROI_HEADS.NUM_CLASSES
        conv_dims         = getattr(cfg.MODEL, "ROI_VGD_INVISIBLE_MASK_HEAD", None)
        conv_dims         = (conv_dims.CONV_DIM if conv_dims and hasattr(conv_dims, "CONV_DIM")
                             else cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.CONV_DIM)
        self.norm         = (conv_dims.NORM if hasattr(conv_dims, "NORM")
                             else cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.NORM)
        num_conv          = (conv_dims.NUM_CONV if hasattr(conv_dims, "NUM_CONV")
                             else cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.NUM_CONV)
        input_channels    = input_shape.channels  # 期望 512 = 256(cond) + 256(sdf)
        cls_agnostic_mask = (conv_dims.CLS_AGNOSTIC_MASK if hasattr(conv_dims, "CLS_AGNOSTIC_MASK")
                             else True)
        invisible_cfg = getattr(cfg.MODEL, "ROI_VGD_INVISIBLE_MASK_HEAD", None)
        if invisible_cfg is not None:
            self.use_focal_loss = bool(getattr(invisible_cfg, "FOCAL_LOSS_ENABLED", False))
            self.focal_alpha = float(getattr(invisible_cfg, "FOCAL_LOSS_ALPHA", 0.25))
            self.focal_gamma = float(getattr(invisible_cfg, "FOCAL_LOSS_GAMMA", 2.0))
        else:
            self.use_focal_loss = False
            self.focal_alpha = 0.25
            self.focal_gamma = 2.0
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
            self.add_module("vgd_invisible_mask_fcn{}".format(k + 1), conv)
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

        # 初始化
        for layer in self.conv_norm_relus + [self.deconv]:
            from fvcore.nn import weight_init as _weight_init
            _weight_init.c2_msra_fill(layer)
        nn.init.normal_(self.predictor.weight, std=0.001)
        if self.predictor.bias is not None:
            nn.init.constant_(self.predictor.bias, 0)

    def layers(self, x):
        for layer in self.conv_norm_relus:
            x = layer(x)
        deconv_out = apply_vgd_feature_update(self, F.relu(self.deconv(x)))
        pred = self.predictor(deconv_out)
        return pred, x

    def forward(self, x, instances, vis_period=None):
        """
        x: 已融合的输入特征（如 cond_feat + sdf_feat）
        instances: GT/预测实例容器
        """
        pred_logits, _ = self.layers(x)
        if self.training:
            period = vis_period if vis_period is not None else self.vis_period
            return {
                "loss_vgd_invisible_mask": vgd_invisible_mask_rcnn_loss(
                    pred_logits,
                    instances,
                    period,
                    self.use_focal_loss,
                    self.focal_alpha,
                    self.focal_gamma,
                )
            }, None, None
        else:
            vgd_invisible_mask_rcnn_inference(pred_logits, instances)
            return instances, None, None


def build_vgd_invisible_mask_head(cfg, input_shape):
    """
    Build a mask head defined by `cfg.MODEL.ROI_VGD_INVISIBLE_MASK_HEAD.NAME` if provided,
    else fallback to VGDInvisibleMaskRCNNConvUpsampleHead.
    """
    name = (getattr(getattr(cfg.MODEL, "ROI_VGD_INVISIBLE_MASK_HEAD", object()), "NAME", None)
            or "VGDInvisibleMaskRCNNConvUpsampleHead")
    return ROI_MASK_HEAD_REGISTRY.get(name)(cfg, input_shape)
