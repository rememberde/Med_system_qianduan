from detectron2.modeling.roi_heads import ROIHeads, ROI_HEADS_REGISTRY, select_foreground_proposals
from torchvision.utils import make_grid
from .vgd_mini_conv_head import VGDMiniConvHead
from .roi_sdf_utils import (
    attach_gt_sdf_per_image,
    SDFMixingStrategy,
    gather_mask_targets,
)
from .vgd_vae import VGDVAE  
from .vgd_amodal_mask_head import vgd_amodal_mask_rcnn_inference
from .vgd_quality_rescorer_head import VGDSDFAwareQualityRescorer
from .vgd_cbam import CBAM
from .vgd_ema import EMA
from detectron2.config import configurable
from detectron2.layers import batched_nms
from detectron2.modeling.poolers import ROIPooler
from torch import nn
import torch
import torch.nn.functional as F
import cv2
import numpy as np
from typing import Dict, List, Optional, Tuple
from detectron2.structures import Boxes, ImageList, Instances
import inspect
from detectron2.utils.events import get_event_storage
import time
from .vgd_utils import (
    amodal_union_prob as _amodal_union_prob,
)
from .vgd.geometry import (
    get_mask_pooler_boxes as _get_mask_pooler_boxes_impl,
)
from .vgd.losses import (
    loss_amodal_consistency_from_logits as _loss_amodal_consistency_from_logits_impl,
)
from .vgd.config_builder import (
    build_vgd_roi_heads_from_config,
    init_box_head_cfg,
    init_coarse_mask_head_cfg,
    init_visible_mask_head_cfg,
    init_amodal_mask_head_cfg,
    init_invisible_mask_head_cfg,
)


class MultiTaskUncertaintyLoss(nn.Module):
    def __init__(
        self,
        task_names: List[str],
        quality_aware_enabled: bool = False,
        quality_gamma_init: float = 0.0,
        prior_reg_weight: float = 0.0,
        prior_init: float = 0.0,
    ):
        super().__init__()
        self.task_names = list(task_names)
        self.log_sigma_sq = nn.Parameter(torch.zeros(len(self.task_names)))
        self.quality_aware_enabled = bool(quality_aware_enabled)
        self.prior_reg_weight = float(prior_reg_weight)
        self.prior_init = float(prior_init)
        self.quality_gamma = nn.Parameter(
            torch.full((len(self.task_names),), float(quality_gamma_init))
        )

    def forward(self, losses: Dict[str, torch.Tensor], quality_signal: Optional[torch.Tensor] = None) -> torch.Tensor:
        total = None
        clamp_min = -5.0
        clamp_max = 5.0
        eps = 1e-6
        prior_total = None

        if quality_signal is not None and torch.is_tensor(quality_signal):
            quality_signal = quality_signal.detach().to(dtype=self.log_sigma_sq.dtype, device=self.log_sigma_sq.device)
            quality_signal = quality_signal.clamp(0.0, 1.0)
        else:
            quality_signal = None

        for idx, name in enumerate(self.task_names):
            if name not in losses:
                continue
            loss_val = losses[name]
            if not torch.is_tensor(loss_val):
                continue
            if not torch.isfinite(loss_val):
                continue
            if loss_val.abs() < eps:
                continue
            log_sigma_sq = self.log_sigma_sq[idx]
            if self.quality_aware_enabled and quality_signal is not None:
                # Low-quality batches increase uncertainty (smaller weights) adaptively per task.
                gamma_pos = F.softplus(self.quality_gamma[idx]) + 1e-6
                log_sigma_sq = log_sigma_sq + gamma_pos * (1.0 - quality_signal)
            log_sigma_sq = torch.clamp(log_sigma_sq, min=clamp_min, max=clamp_max)
            weight = torch.exp(-log_sigma_sq)
            reg = log_sigma_sq
            term = weight * loss_val + reg
            if not torch.isfinite(term):
                continue
            if total is None:
                total = term
            else:
                total = total + term
            if self.prior_reg_weight > 0.0:
                prior_term = (self.log_sigma_sq[idx] - self.prior_init) ** 2
                if prior_total is None:
                    prior_total = prior_term
                else:
                    prior_total = prior_total + prior_term
        if total is None:
            total = torch.zeros((), device=next(self.parameters()).device)
        if prior_total is not None:
            total = total + self.prior_reg_weight * prior_total
        return total


@ROI_HEADS_REGISTRY.register()
class VGDROIHeads(ROIHeads):
    @configurable
    def __init__(self, 
            *,
            box_in_features: List[str],
            box_pooler: ROIPooler,
            box_head: nn.Module,
            box_predictor: nn.Module,
            vgd_coarse_mask_in_features: Optional[List[str]] = None,
            vgd_coarse_mask_pooler: Optional[ROIPooler] = None,
            vgd_coarse_mask_head: Optional[nn.Module] = None,
            vgd_coarse_mask_pooler_type: Optional[str] = None,
            vgd_visible_mask_in_features: Optional[List[str]] = None,
            vgd_visible_mask_pooler: Optional[ROIPooler] = None,
            vgd_visible_mask_head: Optional[nn.Module] = None,
            vgd_visible_mask_pooler_type: Optional[str] = None,
            vgd_roi_in_features: Optional[List[str]] = None,
            vgd_roi_pooler: Optional[ROIPooler] = None,
            vgd_roi_pooler_type: Optional[str] = None,
            vgd_roi_c: Optional[int] = None,
            vgd_roi_grid_K: Optional[int] = None,
            vgd_amodal_mask_in_features: Optional[List[str]] = None,
            vgd_amodal_mask_pooler: Optional[ROIPooler] = None,
            vgd_amodal_mask_head: Optional[nn.Module] = None,
            vgd_amodal_mask_pooler_type: Optional[str] = None,
            vgd_visible_c: Optional[int] = None,
            roi_grid_K: Optional[int] = None,
            vis_period=0,          
            train_on_pred_boxes: bool = False,
            sdf_mixing_enabled: bool = False,
            sdf_mixing_start_iter: int = 10000,
            sdf_mixing_end_iter: int = 50000,
            sdf_mixing_mode: str = "linear",
            vgd_coarse_cbam_enabled: bool = False,
            vgd_coarse_cbam_in_channels: int = 256,
            vgd_coarse_cbam_ratio: int = 16,
            vgd_coarse_cbam_kernel_size: int = 7,
            vgd_coarse_ema_enabled: bool = False,
            vgd_coarse_ema_in_channels: int = 256,
            vgd_coarse_ema_factor: int = 32,
            vgd_invisible_mask_head: Optional[nn.Module] = None,
            vgd_vae_enabled: bool = True,
            vgd_coarse_enabled: bool = True,
            vgd_visible_enabled: bool = True,
            vgd_invisible_enabled: bool = True,
            vgd_amodal_enabled: bool = True,
            vgd_coarse_inner_fusion_enabled: bool = True,
            vgd_coarse_to_invisible_fusion_enabled: bool = False,
            sdf_rec_reduction: str = "mean",
            sdf_detach_for_mask_heads: bool = False,
            amodal_union_inference: bool = False,
            amodal_consistency_enabled: bool = False,
            amodal_consistency_w_visible: float = 0.0,
            amodal_consistency_w_invisible: float = 0.0,
            amodal_use_sdf: bool = True,
            amodal_use_coarse: bool = True,
            vgd_quality_rescorer_enabled: bool = False,
            vgd_quality_rescorer_loss_weight: float = 1.0,
            vgd_quality_rescorer_thresh: float = 0.5,
            vgd_quality_rescorer_min_thresh: float = 0.0,
            vgd_quality_rescorer_raw_score_after_filter: bool = False,
            vgd_quality_rescorer_mask_type: str = "amodal",
            vgd_quality_rescorer_conv_dim: int = 8,
            vgd_quality_rescorer_sdf_scale: float = 4.0,
            vgd_quality_rescorer_sdf_target_mode: str = "soft_inside",
            vgd_quality_rescorer_iou_loss_weight: float = 1.0,
            vgd_quality_rescorer_sdf_loss_weight: float = 1.0,
            vgd_quality_rescorer_negative_loss_weight: float = 0.2,
            vgd_quality_rescorer_negative_iou_thresh: float = 0.5,
            vgd_quality_rescorer_negative_bg_ratio: float = 1.0,
            vgd_quality_rescorer_hard_negative_ratio: float = 0.5,
            vgd_quality_rescorer_hard_negative_iou_floor: float = 0.1,
            vgd_quality_rescorer_zero_iou_ratio: float = 0.0,
            vgd_quality_rescorer_zero_iou_eps: float = 1e-3,
            vgd_quality_rescorer_post_nms_enabled: bool = True,
            vgd_quality_rescorer_post_nms_thresh: float = 0.5,
            vgd_quality_rescorer_post_nms_class_agnostic: bool = False,
            vgd_quality_rescorer_quality_fuse_mode: str = "blend",
            vgd_quality_rescorer_quality_fuse_alpha: float = 0.5,
            vgd_quality_rescorer_quality_fuse_power: float = 1.0,
            vgd_quality_rescorer_fuse_mode: str = "blend",
            vgd_quality_rescorer_fuse_alpha: float = 0.35,
            vgd_quality_rescorer_fuse_power: float = 1.0,
            vgd_quality_rescorer_rescue_topk: int = 0,
            vgd_multi_task_quality_aware_enabled: bool = False,
            vgd_multi_task_quality_gamma_init: float = 0.0,
            vgd_multi_task_prior_reg_weight: float = 0.0,
            vgd_multi_task_prior_init: float = 0.0,
            **kwargs
        ):
        roiheads_param_keys = set(inspect.signature(ROIHeads.__init__).parameters.keys())
        roiheads_param_keys.discard("self")
        base_kwargs = {k: v for k, v in kwargs.items() if k in roiheads_param_keys}
        super().__init__(**base_kwargs)
        self.in_features = self.box_in_features = box_in_features
        self.box_pooler = box_pooler
        self.box_head = box_head
        self.box_predictor = box_predictor

        self.vgd_coarse_enabled = bool(vgd_coarse_enabled)
        self.vgd_visible_enabled = bool(vgd_visible_enabled)
        self.vgd_vae_enabled = bool(vgd_vae_enabled)
        self.vgd_invisible_enabled = bool(vgd_invisible_enabled)
        self.vgd_amodal_enabled = bool(vgd_amodal_enabled)
        self.sdf_rec_reduction = str(sdf_rec_reduction).lower()
        if self.sdf_rec_reduction not in {"mean", "sum"}:
            raise ValueError(f"Unsupported SDF reconstruction reduction: {self.sdf_rec_reduction}")
        self.sdf_detach_for_mask_heads = bool(sdf_detach_for_mask_heads)
        self.vgd_coarse_inner_fusion_enabled = bool(vgd_coarse_inner_fusion_enabled)
        self.vgd_coarse_to_invisible_fusion_enabled = bool(vgd_coarse_to_invisible_fusion_enabled)

        self.vgd_coarse_mask_on = (vgd_coarse_mask_in_features is not None) and self.vgd_coarse_enabled
        if self.vgd_coarse_mask_on:
            self.vgd_coarse_mask_in_features = vgd_coarse_mask_in_features
            self.vgd_coarse_mask_pooler = vgd_coarse_mask_pooler
            self.vgd_coarse_mask_head = vgd_coarse_mask_head
            self.vgd_coarse_mask_pooler_type = vgd_coarse_mask_pooler_type or ""
            
            self.vgd_coarse_ema_enabled = bool(vgd_coarse_ema_enabled)
            if self.vgd_coarse_ema_enabled and self.vgd_coarse_mask_pooler is not None:
                ema_factor = self._resolve_ema_factor(int(vgd_coarse_ema_in_channels), int(vgd_coarse_ema_factor))
                self.vgd_coarse_ema = EMA(int(vgd_coarse_ema_in_channels), factor=ema_factor)
            else:
                self.vgd_coarse_ema = None

            self.vgd_coarse_cbam_enabled = bool(vgd_coarse_cbam_enabled) and (not self.vgd_coarse_ema_enabled)
            if self.vgd_coarse_cbam_enabled and self.vgd_coarse_mask_pooler is not None:
                self.vgd_coarse_cbam = CBAM(vgd_coarse_cbam_in_channels, vgd_coarse_cbam_ratio, vgd_coarse_cbam_kernel_size)
            else:
                self.vgd_coarse_cbam = None

        self.vgd_roi_in_features = vgd_roi_in_features
        self.vgd_roi_pooler = vgd_roi_pooler
        self.vgd_roi_pooler_type = vgd_roi_pooler_type or ""
        self._roi_c = int(vgd_roi_c) if vgd_roi_c is not None else (
            int(vgd_visible_c) if vgd_visible_c is not None else 256
        )

        self.vgd_visible_mask_in_features = None
        self.vgd_visible_mask_pooler = None
        self.vgd_visible_mask_head = None
        self.vgd_visible_mask_pooler_type = ""
        self.vgd_visible_mask_on = (vgd_visible_mask_in_features is not None) and self.vgd_visible_enabled
        if self.vgd_visible_mask_on:
            self.vgd_visible_mask_in_features = vgd_visible_mask_in_features
            self.vgd_visible_mask_pooler = vgd_visible_mask_pooler
            self.vgd_visible_mask_head = vgd_visible_mask_head
            self.vgd_visible_mask_pooler_type = vgd_visible_mask_pooler_type or ""

        # 新增：Amodal head 注册与开关
        self.vgd_amodal_mask_on = (vgd_amodal_mask_in_features is not None) and self.vgd_amodal_enabled
        if self.vgd_amodal_mask_on:
            self.vgd_amodal_mask_in_features = vgd_amodal_mask_in_features
            self.vgd_amodal_mask_pooler = vgd_amodal_mask_pooler
            self.vgd_amodal_mask_head = vgd_amodal_mask_head
            self.vgd_amodal_mask_pooler_type = vgd_amodal_mask_pooler_type or ""
        else:
            self.vgd_amodal_mask_in_features = None
            self.vgd_amodal_mask_pooler = None
            self.vgd_amodal_mask_head = None
            self.vgd_amodal_mask_pooler_type = ""

        # 记录 VGD ROI 条件特征的网格大小与通道数（用于预先构建子模块）
        self._roi_grid_K = (
            int(roi_grid_K)
            if roi_grid_K is not None
            else (
                int(vgd_roi_grid_K)
                if vgd_roi_grid_K is not None
                else 14
            )
        )
        self._visible_c = int(vgd_visible_c) if vgd_visible_c is not None else self._roi_c
        self.vgd_vae = None
        if self.vgd_vae_enabled and (self._roi_c is not None):
            self.vgd_vae = VGDVAE(c_cond=self._roi_c, dz=32, sdf_out_size=(self._roi_grid_K, self._roi_grid_K))

        # 注册不可见头（输入特征为 cond_proj(256) + sdf_proj(256) = 512 通道）
        self.vgd_invisible_mask_head = vgd_invisible_mask_head if self.vgd_invisible_enabled else None

        self.vgd_quality_rescorer_enabled = bool(vgd_quality_rescorer_enabled)
        self.vgd_quality_rescorer_loss_weight = float(vgd_quality_rescorer_loss_weight)
        # `vgd_quality_rescorer_thresh` is the final score threshold after cls * mask fusion.
        self.vgd_quality_rescorer_thresh = float(vgd_quality_rescorer_thresh)
        # Optional floor on raw mask score to reject poor masks even with high cls scores.
        self.vgd_quality_rescorer_min_thresh = float(vgd_quality_rescorer_min_thresh)
        # Optional filter-only mode: keep QAR filtering, but restore raw cls scores for ranking.
        self.vgd_quality_rescorer_raw_score_after_filter = bool(
            vgd_quality_rescorer_raw_score_after_filter
        )
        self.vgd_quality_rescorer_mask_type = str(vgd_quality_rescorer_mask_type)
        self.vgd_quality_rescorer_fuse_mode = str(vgd_quality_rescorer_fuse_mode).lower()
        self.vgd_quality_rescorer_fuse_alpha = float(vgd_quality_rescorer_fuse_alpha)
        self.vgd_quality_rescorer_fuse_power = float(vgd_quality_rescorer_fuse_power)
        self.vgd_quality_rescorer_rescue_topk = int(vgd_quality_rescorer_rescue_topk)
        self.vgd_quality_rescorer_negative_iou_thresh = float(vgd_quality_rescorer_negative_iou_thresh)
        self.vgd_quality_rescorer_negative_bg_ratio = float(vgd_quality_rescorer_negative_bg_ratio)
        self.vgd_quality_rescorer_hard_negative_ratio = float(vgd_quality_rescorer_hard_negative_ratio)
        self.vgd_quality_rescorer_hard_negative_iou_floor = float(vgd_quality_rescorer_hard_negative_iou_floor)
        self.vgd_quality_rescorer_zero_iou_ratio = float(vgd_quality_rescorer_zero_iou_ratio)
        self.vgd_quality_rescorer_zero_iou_eps = float(vgd_quality_rescorer_zero_iou_eps)
        self.vgd_quality_rescorer_post_nms_enabled = bool(vgd_quality_rescorer_post_nms_enabled)
        self.vgd_quality_rescorer_post_nms_thresh = float(vgd_quality_rescorer_post_nms_thresh)
        self.vgd_quality_rescorer_post_nms_class_agnostic = bool(
            vgd_quality_rescorer_post_nms_class_agnostic
        )
        self.vgd_quality_rescorer_sdf_scale = float(vgd_quality_rescorer_sdf_scale)
        self.vgd_quality_rescorer_sdf_target_mode = str(vgd_quality_rescorer_sdf_target_mode).lower()
        self.vgd_quality_rescorer_head = (
            VGDSDFAwareQualityRescorer(
                conv_dim=int(vgd_quality_rescorer_conv_dim),
            sdf_scale=float(vgd_quality_rescorer_sdf_scale),
            sdf_target_mode=str(vgd_quality_rescorer_sdf_target_mode),
                iou_loss_weight=float(vgd_quality_rescorer_iou_loss_weight),
                sdf_loss_weight=float(vgd_quality_rescorer_sdf_loss_weight),
                negative_loss_weight=float(vgd_quality_rescorer_negative_loss_weight),
                roi_feat_dim=int(self._roi_c) if self._roi_c is not None else 0,
                quality_fuse_mode=str(vgd_quality_rescorer_quality_fuse_mode),
                quality_fuse_alpha=float(vgd_quality_rescorer_quality_fuse_alpha),
                quality_fuse_power=float(vgd_quality_rescorer_quality_fuse_power),
            )
            if self.vgd_quality_rescorer_enabled
            else None
        )

        self.train_on_pred_boxes = train_on_pred_boxes
        # 修正：SDF 混合策略构造参数
        self.sdf_mixing_strategy = SDFMixingStrategy(
            enabled=sdf_mixing_enabled,
            start_iter=sdf_mixing_start_iter,
            end_iter=sdf_mixing_end_iter,
            mixing_mode=sdf_mixing_mode
        )
        self.amodal_use_sdf = bool(amodal_use_sdf)
        self.amodal_use_coarse = bool(amodal_use_coarse)
        # Projections are only needed when corresponding branches are enabled.
        self.cond_proj = None
        self.sdf_proj = None
        self.visible_mask_proj = None
        self.coarse_proj = None
        if self.vgd_invisible_enabled:
            self.cond_proj = VGDMiniConvHead(in_channels=self._roi_c)
            self.sdf_proj = VGDMiniConvHead(in_channels=1)
        if self.vgd_amodal_enabled and self.sdf_proj is None:
            self.sdf_proj = VGDMiniConvHead(in_channels=1)
        if self.vgd_visible_mask_on and self.vgd_coarse_inner_fusion_enabled:
            self.visible_mask_proj = VGDMiniConvHead(in_channels=512)
        if (self.vgd_invisible_enabled and self.vgd_coarse_inner_fusion_enabled) or (
            self.vgd_amodal_enabled and self.amodal_use_coarse
        ):
            self.coarse_proj = VGDMiniConvHead(in_channels=self._roi_c)

        # Optional: make invisible branch actually influence final amodal result
        self.amodal_union_inference = bool(amodal_union_inference)
        self.amodal_consistency_enabled = bool(amodal_consistency_enabled)
        self.amodal_consistency_w_visible = float(amodal_consistency_w_visible)
        self.amodal_consistency_w_invisible = float(amodal_consistency_w_invisible)
        self.vis_period = int(vis_period)
        self.use_multi_task_loss = bool(kwargs.get("vgd_multi_task_enabled", False))
        self.vgd_multi_task_quality_aware_enabled = bool(vgd_multi_task_quality_aware_enabled)
        self.vgd_multi_task_quality_gamma_init = float(vgd_multi_task_quality_gamma_init)
        self.vgd_multi_task_prior_reg_weight = float(vgd_multi_task_prior_reg_weight)
        self.vgd_multi_task_prior_init = float(vgd_multi_task_prior_init)
        if self.use_multi_task_loss:
            self.multi_task_loss = MultiTaskUncertaintyLoss(
                [
                    "loss_cls",
                    "loss_box_reg",
                    "loss_vgd_coarse_mask",
                    "loss_vgd_visible_mask",
                    "loss_vgd_invisible_mask",
                    "loss_vgd_amodal_mask",
                    "loss_vgd_quality_rescorer_iou",
                    "loss_vgd_quality_rescorer_sdf",
                    "loss_sdf_rec",
                ],
                quality_aware_enabled=self.vgd_multi_task_quality_aware_enabled,
                quality_gamma_init=self.vgd_multi_task_quality_gamma_init,
                prior_reg_weight=self.vgd_multi_task_prior_reg_weight,
                prior_init=self.vgd_multi_task_prior_init,
            )
        else:
            self.multi_task_loss = None

    @staticmethod
    def _resolve_ema_factor(in_channels: int, requested_factor: int) -> int:
        requested_factor = int(max(1, requested_factor))
        if in_channels % requested_factor == 0:
            return requested_factor
        for f in range(min(in_channels, requested_factor), 0, -1):
            if in_channels % f == 0:
                return f
        return 1
    
    def _get_roi_grid_size(self) -> int:
        """获取ROI网格大小K，统一处理不同mask head的配置"""
        return self._roi_grid_K

    def _detach_sdf_for_mask_heads(self, sdf: torch.Tensor) -> torch.Tensor:
        if self.training and self.sdf_detach_for_mask_heads:
            return sdf.detach()
        return sdf

    def _needs_roi_condition_features(self) -> bool:
        """Whether downstream VGD components need pooled ROI conditions."""
        return (
            self.vgd_visible_mask_on
            or (self.vgd_vae_enabled and self.vgd_vae is not None)
            or (
                self.vgd_invisible_enabled
                and self.vgd_invisible_mask_head is not None
            )
        )

    def _get_mask_pooler_boxes(
        self, instances: List[Instances], pooler_type: str, training: bool
    ):
        return _get_mask_pooler_boxes_impl(
            instances=instances,
            pooler_type=pooler_type,
            training=training,
            device=next(self.parameters()).device,
        )

    @staticmethod
    def _pair_iou_per_box(boxes1: torch.Tensor, boxes2: torch.Tensor) -> torch.Tensor:
        if boxes1.numel() == 0:
            return boxes1.new_zeros((0,))
        x1 = torch.max(boxes1[:, 0], boxes2[:, 0])
        y1 = torch.max(boxes1[:, 1], boxes2[:, 1])
        x2 = torch.min(boxes1[:, 2], boxes2[:, 2])
        y2 = torch.min(boxes1[:, 3], boxes2[:, 3])
        inter_w = (x2 - x1).clamp(min=0.0)
        inter_h = (y2 - y1).clamp(min=0.0)
        inter = inter_w * inter_h
        area1 = (boxes1[:, 2] - boxes1[:, 0]).clamp(min=0.0) * (boxes1[:, 3] - boxes1[:, 1]).clamp(min=0.0)
        area2 = (boxes2[:, 2] - boxes2[:, 0]).clamp(min=0.0) * (boxes2[:, 3] - boxes2[:, 1]).clamp(min=0.0)
        return inter / (area1 + area2 - inter + 1e-6)

    def _select_quality_negative_proposals(
        self,
        proposals: List[Instances],
        fg_instances: List[Instances],
    ) -> List[Instances]:
        out = []
        iou_thresh = float(self.vgd_quality_rescorer_negative_iou_thresh)
        bg_ratio = max(float(self.vgd_quality_rescorer_negative_bg_ratio), 0.0)
        hard_ratio = min(max(float(self.vgd_quality_rescorer_hard_negative_ratio), 0.0), 1.0)
        hard_iou_floor = min(max(float(self.vgd_quality_rescorer_hard_negative_iou_floor), 0.0), iou_thresh)
        zero_iou_ratio = min(max(float(self.vgd_quality_rescorer_zero_iou_ratio), 0.0), 1.0)
        zero_iou_eps = max(float(self.vgd_quality_rescorer_zero_iou_eps), 0.0)
        for per_img, fg_per_img in zip(proposals, fg_instances):
            if len(per_img) == 0 or (not per_img.has("gt_classes")):
                out.append(per_img[:0])
                continue

            gt_classes = per_img.gt_classes
            bg_mask = (gt_classes == self.num_classes)
            ious = None

            if per_img.has("proposal_boxes") and per_img.has("gt_boxes"):
                ious = self._pair_iou_per_box(per_img.proposal_boxes.tensor, per_img.gt_boxes.tensor)
                bg_mask = bg_mask & (ious < iou_thresh)

            bg_idx = torch.nonzero(bg_mask, as_tuple=False).squeeze(1)
            if bg_idx.numel() == 0:
                out.append(per_img[:0])
                continue

            if bg_ratio > 0.0:
                fg_n = int(len(fg_per_img))
                max_bg = int(max(1, round(bg_ratio * max(fg_n, 1))))
                if bg_idx.numel() > max_bg:
                    # Hard negatives: high objectness and/or close to positive IoU threshold.
                    hardness = torch.zeros((bg_idx.numel(),), device=bg_idx.device, dtype=torch.float32)
                    if per_img.has("objectness_logits"):
                        obj = per_img.objectness_logits[bg_idx].to(dtype=torch.float32).sigmoid()
                        hardness = hardness + 0.6 * obj
                    if ious is not None:
                        close_iou = (ious[bg_idx] / max(iou_thresh, 1e-6)).clamp(0.0, 1.0)
                        hardness = hardness + 0.4 * close_iou

                    selected_mask = torch.zeros(bg_idx.numel(), device=bg_idx.device, dtype=torch.bool)

                    # Force a portion of pure background negatives (IoU ~= 0) to stabilize low-quality supervision.
                    if (ious is not None) and zero_iou_ratio > 0.0:
                        zero_pool = torch.nonzero(ious[bg_idx] <= zero_iou_eps, as_tuple=False).squeeze(1)
                        zero_k = min(int(round(max_bg * zero_iou_ratio)), zero_pool.numel())
                        if zero_k > 0:
                            zero_scores = hardness[zero_pool]
                            top_zero = torch.topk(zero_scores, k=zero_k, largest=True, sorted=False).indices
                            zero_pick = zero_pool[top_zero]
                            selected_mask[zero_pick] = True

                    hard_mask = ~selected_mask
                    if ious is not None:
                        hard_mask = hard_mask & (ious[bg_idx] >= hard_iou_floor)
                    hard_candidates = torch.nonzero(hard_mask, as_tuple=False).squeeze(1)
                    if hard_candidates.numel() == 0:
                        hard_candidates = torch.nonzero(~selected_mask, as_tuple=False).squeeze(1)

                    hard_k_budget = max_bg - int(selected_mask.sum().item())
                    hard_k = int(round(hard_k_budget * hard_ratio))
                    hard_k = min(hard_k_budget, max(0, hard_k), hard_candidates.numel())
                    if hard_k > 0:
                        hard_scores = hardness[hard_candidates]
                        top_hard = torch.topk(hard_scores, k=hard_k, largest=True, sorted=False).indices
                        hard_pick = hard_candidates[top_hard]
                        selected_mask[hard_pick] = True

                    rem_k = max_bg - int(selected_mask.sum().item())
                    if rem_k > 0:
                        rem_pool = torch.nonzero(~selected_mask, as_tuple=False).squeeze(1)
                        if rem_pool.numel() > rem_k:
                            perm = torch.randperm(rem_pool.numel(), device=bg_idx.device)[:rem_k]
                            rem_pool = rem_pool[perm]
                        selected_mask[rem_pool] = True

                    picked = torch.nonzero(selected_mask, as_tuple=False).squeeze(1)
                    if picked.numel() > max_bg:
                        picked = picked[:max_bg]
                    if picked.numel() > 0:
                        bg_idx = bg_idx[picked]

            out.append(per_img[bg_idx])
        return out

    def _predict_coarse_mask_probs_for_instances(
        self,
        features: Dict[str, torch.Tensor],
        instances: List[Instances],
    ) -> Optional[torch.Tensor]:
        if (not self.vgd_coarse_mask_on) or (self.vgd_coarse_mask_pooler is None):
            return None
        if sum(len(x) for x in instances) == 0:
            return None

        mask_feats = [features[f] for f in self.vgd_coarse_mask_in_features]
        boxes = self._get_mask_pooler_boxes(
            instances, self.vgd_coarse_mask_pooler_type, training=self.training
        )
        mask_feats = self.vgd_coarse_mask_pooler(mask_feats, boxes)

        if self.vgd_coarse_ema_enabled and self.vgd_coarse_ema is not None:
            mask_feats = self.vgd_coarse_ema(mask_feats)
        elif self.vgd_coarse_cbam_enabled and self.vgd_coarse_cbam is not None:
            mask_feats = self.vgd_coarse_cbam(mask_feats)

        logits, _ = self.vgd_coarse_mask_head.layers(mask_feats)
        probs = logits.sigmoid()
        if probs.shape[1] > 1:
            # Background proposals have no foreground class id; use the strongest foreground mask channel.
            probs = probs.amax(dim=1, keepdim=True)
        return probs

    def _log_quality_negative_samples_tb(
        self,
        neg_bg_instances: List[Instances],
        bg_mask_probs: torch.Tensor,
        bg_preds: Optional[Dict[str, torch.Tensor]] = None,
        tag_prefix: str = "quality_neg",
        split_by_iou: bool = True,
        split_mode: str = "neg",
    ) -> None:
        if (not self.training) or self.vis_period <= 0:
            return
        try:
            storage = get_event_storage()
            if storage.iter % self.vis_period != 0:
                return
        except Exception:
            return

        if bg_mask_probs is None or bg_mask_probs.numel() == 0:
            return

        iou_list = []
        cls_list = []
        for inst in neg_bg_instances:
            n = len(inst)
            if n == 0:
                continue
            if inst.has("proposal_boxes") and inst.has("gt_boxes"):
                iou_i = self._pair_iou_per_box(inst.proposal_boxes.tensor, inst.gt_boxes.tensor)
            else:
                iou_i = bg_mask_probs.new_zeros((n,))
            iou_list.append(iou_i.to(device=bg_mask_probs.device, dtype=torch.float32))
            if inst.has("gt_classes"):
                cls_list.append(inst.gt_classes.to(device=bg_mask_probs.device))

        if len(iou_list) == 0:
            return
        neg_ious = torch.cat(iou_list, dim=0)
        total = min(bg_mask_probs.shape[0], neg_ious.shape[0])
        if total <= 0:
            return

        probs = bg_mask_probs[:total]
        neg_ious = neg_ious[:total]
        pred_iou = None
        pred_sdf = None
        pred_qual = None
        if bg_preds is not None:
            if "iou" in bg_preds:
                pred_iou = bg_preds["iou"][:total].detach().clamp(0.0, 1.0)
            if "sdf" in bg_preds:
                pred_sdf = bg_preds["sdf"][:total].detach().clamp(0.0, 1.0)
            if "quality" in bg_preds:
                pred_qual = bg_preds["quality"][:total].detach().clamp(0.0, 1.0)
        gt_masks = gather_mask_targets(
            neg_bg_instances,
            "gt_masks",
            probs.shape[-1],
            probs.device,
            fill_missing=True,
        )
        if gt_masks is not None and gt_masks.numel() > 0:
            gt_masks = gt_masks[:total].unsqueeze(1).to(dtype=probs.dtype).clamp(0.0, 1.0)
        else:
            gt_masks = probs.new_zeros(probs.shape)

        # Build training-aligned labels for panel display: IoU target and SDF-quality target.
        pred_bin = (probs[:, 0] > 0.5).to(dtype=probs.dtype)
        gt_bin = (gt_masks[:, 0] > 0.5).to(dtype=probs.dtype)
        inter = (pred_bin * gt_bin).flatten(1).sum(dim=1)
        union = pred_bin.flatten(1).sum(dim=1) + gt_bin.flatten(1).sum(dim=1) - inter + 1e-6
        iou_targets = (inter / union).clamp(0.0, 1.0)

        sdf_target_maps = None
        sdf_chunks = []
        has_sdf = True
        for inst in neg_bg_instances:
            n = len(inst)
            if n == 0:
                continue
            if not inst.has("gt_sdf"):
                has_sdf = False
                break
            sdf_i = inst.get("gt_sdf")
            if sdf_i is None:
                has_sdf = False
                break
            if sdf_i.dim() == 2:
                sdf_i = sdf_i.unsqueeze(0)
            if sdf_i.shape[0] != n:
                has_sdf = False
                break
            sdf_chunks.append(sdf_i)
        if has_sdf and len(sdf_chunks) > 0:
            sdf_target_maps = torch.cat(sdf_chunks, dim=0).to(device=probs.device, dtype=probs.dtype)
            sdf_target_maps = sdf_target_maps[:total]
            if sdf_target_maps.shape[-2:] != probs.shape[-2:]:
                sdf_target_maps = F.interpolate(
                    sdf_target_maps.unsqueeze(1),
                    size=probs.shape[-2:],
                    mode="bilinear",
                    align_corners=False,
                ).squeeze(1)

        sdf_pred_maps = None
        pred_sdf_chunks = []
        has_pred_sdf = True
        for inst in neg_bg_instances:
            n = len(inst)
            if n == 0:
                continue
            if not inst.has("pred_sdf"):
                has_pred_sdf = False
                break
            sdf_i = inst.get("pred_sdf")
            if sdf_i is None:
                has_pred_sdf = False
                break
            if sdf_i.dim() == 2:
                sdf_i = sdf_i.unsqueeze(0)
            if sdf_i.shape[0] != n:
                has_pred_sdf = False
                break
            pred_sdf_chunks.append(sdf_i)
        if has_pred_sdf and len(pred_sdf_chunks) > 0:
            sdf_pred_maps = torch.cat(pred_sdf_chunks, dim=0).to(device=probs.device, dtype=probs.dtype)
            sdf_pred_maps = sdf_pred_maps[:total]
            if sdf_pred_maps.shape[-2:] != probs.shape[-2:]:
                sdf_pred_maps = F.interpolate(
                    sdf_pred_maps.unsqueeze(1),
                    size=probs.shape[-2:],
                    mode="bilinear",
                    align_corners=False,
                ).squeeze(1)

        sdf_targets = None
        if sdf_target_maps is not None and sdf_target_maps.numel() > 0:
            if self.vgd_quality_rescorer_sdf_target_mode == "sign_iou" and sdf_pred_maps is not None:
                pred_inside = (sdf_pred_maps >= 0.0).to(dtype=probs.dtype)
                gt_inside = (sdf_target_maps >= 0.0).to(dtype=probs.dtype)
                inter = (pred_inside * gt_inside).flatten(1).sum(dim=1)
                union = pred_inside.flatten(1).sum(dim=1) + gt_inside.flatten(1).sum(dim=1) - inter + 1e-6
                sdf_targets = (inter / union).clamp(0.0, 1.0)
            else:
                pred_soft = probs[:, 0].clamp(0.0, 1.0)
                sdf_scale = max(float(self.vgd_quality_rescorer_sdf_scale), 1e-6)
                sdf_norm = sdf_target_maps / sdf_scale
                gt_inside = (sdf_target_maps >= 0.0).to(dtype=pred_soft.dtype)
                dist_w = torch.exp(-sdf_norm.abs())
                err = (pred_soft - gt_inside).abs() * dist_w
                denom = dist_w.flatten(1).sum(dim=1).clamp(min=1e-6)
                sdf_targets = (1.0 - err.flatten(1).sum(dim=1) / denom).clamp(0.0, 1.0)

        zero_eps = max(float(self.vgd_quality_rescorer_zero_iou_eps), 0.0)
        hard_floor = max(float(self.vgd_quality_rescorer_hard_negative_iou_floor), 0.0)
        iou_thresh = float(self.vgd_quality_rescorer_negative_iou_thresh)

        split_mode = str(split_mode).lower()
        if split_by_iou:
            if split_mode == "pos":
                pos_mid_floor = max(iou_thresh, 0.5)
                pos_high_floor = max(pos_mid_floor, 0.75)
                cat_masks = {
                    "high": neg_ious >= pos_high_floor,
                    "mid": (neg_ious >= pos_mid_floor) & (neg_ious < pos_high_floor),
                    "low": neg_ious < pos_mid_floor,
                }
            else:
                cat_masks = {
                    "zero": neg_ious <= zero_eps,
                    "hard": (neg_ious >= hard_floor) & (neg_ious < iou_thresh),
                    "mid": (neg_ious > zero_eps) & (neg_ious < hard_floor),
                }
        else:
            cat_masks = {"all": torch.ones_like(neg_ious, dtype=torch.bool)}

        storage.put_scalar(f"{tag_prefix}/total", float(total))
        storage.put_scalar(f"{tag_prefix}/iou_mean", float(neg_ious.mean().item()))
        if len(cls_list) > 0:
            cls_all = torch.cat(cls_list, dim=0)[:total]
            fg_leak_count = int((cls_all != self.num_classes).sum().item())
            storage.put_scalar(f"{tag_prefix}/fg_leak_count", float(fg_leak_count))
            storage.put_scalar(f"{tag_prefix}/fg_leak_ratio", float(fg_leak_count / max(total, 1)))

        max_show = 16
        for name, m in cat_masks.items():
            idx = torch.nonzero(m, as_tuple=False).squeeze(1)
            count = int(idx.numel())
            storage.put_scalar(f"{tag_prefix}/{name}_count", float(count))
            if count == 0:
                continue
            storage.put_scalar(f"{tag_prefix}/{name}_iou_mean", float(neg_ious[idx].mean().item()))

            if count > max_show:
                perm = torch.randperm(count, device=idx.device)[:max_show]
                idx = idx[perm]

            p = probs[idx].detach().clamp(0.0, 1.0)
            p_bin = (p > 0.5).to(dtype=p.dtype)
            p_gt = gt_masks[idx].detach().clamp(0.0, 1.0)
            panel_w = max(120, int(p.shape[3] * 3))
            score_panel = p.new_zeros((p.shape[0], 1, p.shape[2], panel_w))
            if pred_iou is not None and pred_sdf is not None:
                score_np = np.zeros((p.shape[0], p.shape[2], panel_w), dtype=np.uint8)
                iou_t_vals = iou_targets[idx].detach().cpu().numpy().tolist()
                iou_vals = pred_iou[idx].detach().cpu().numpy().tolist()
                sdf_t_vals = (
                    sdf_targets[idx].detach().cpu().numpy().tolist()
                    if sdf_targets is not None
                    else [float("nan")] * p.shape[0]
                )
                sdf_vals = pred_sdf[idx].detach().cpu().numpy().tolist()
                qual_vals = (
                    pred_qual[idx].detach().cpu().numpy().tolist()
                    if pred_qual is not None
                    else [float("nan")] * p.shape[0]
                )
                for j in range(p.shape[0]):
                    cv2.putText(
                        score_np[j],
                        f"IoU y/p:{iou_t_vals[j]:.3f}/{iou_vals[j]:.3f}",
                        (2, max(10, p.shape[2] // 4)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.28,
                        255,
                        1,
                        cv2.LINE_AA,
                    )
                    cv2.putText(
                        score_np[j],
                        f"SDF y/p:{sdf_t_vals[j]:.3f}/{sdf_vals[j]:.3f}",
                        (2, max(20, p.shape[2] // 4 + 10)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.28,
                        255,
                        1,
                        cv2.LINE_AA,
                    )
                    cv2.putText(
                        score_np[j],
                        f"Q:{qual_vals[j]:.3f}",
                        (2, max(30, p.shape[2] // 4 + 20)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.28,
                        255,
                        1,
                        cv2.LINE_AA,
                    )
                score_panel = torch.from_numpy(score_np).to(device=p.device, dtype=p.dtype).unsqueeze(1) / 255.0

            vis = torch.cat([p, p_bin, p_gt, score_panel], dim=3)  # Left: prob, Mid: binary, Right: GT, Score panel
            vis = vis.expand(-1, 3, -1, -1)
            grid = make_grid(vis, nrow=4, padding=2, pad_value=0)
            storage.put_image(f"{tag_prefix}/{name}_samples L=prob M=bin R=gt Score=IoU(y/p),SDF(y/p),Q", grid)

    def _get_quality_rescorer_roi_feats(
        self,
        instances: List[Instances],
        features: Optional[Dict[str, torch.Tensor]] = None,
    ) -> Optional[torch.Tensor]:
        total = sum(len(inst) for inst in instances)
        if total == 0:
            return None

        all_have_field = True
        gathered = []
        target_k = int(self._get_roi_grid_size())
        for inst in instances:
            n = len(inst)
            if n == 0:
                continue
            roi = None
            if inst.has("vgd_roi_features"):
                roi = inst.get("vgd_roi_features")
            elif inst.has("vgd_visible_roi_features"):
                roi = inst.get("vgd_visible_roi_features")
            if roi is None:
                all_have_field = False
                break
            if roi is None or roi.shape[0] != n:
                all_have_field = False
                break
            if roi.dim() == 4:
                if roi.shape[-2:] != (target_k, target_k):
                    roi = F.interpolate(roi, size=(target_k, target_k), mode="bilinear", align_corners=False)
            elif roi.dim() == 2:
                roi = roi.unsqueeze(-1).unsqueeze(-1).expand(-1, -1, target_k, target_k)
            else:
                all_have_field = False
                break
            gathered.append(roi)
        if all_have_field and len(gathered) > 0:
            return torch.cat(gathered, dim=0)

        roi_pooler = self.vgd_roi_pooler
        roi_in_features = self.vgd_roi_in_features
        roi_pooler_type = self.vgd_roi_pooler_type
        if roi_pooler is None or roi_in_features is None:
            roi_pooler = self.vgd_visible_mask_pooler
            roi_in_features = self.vgd_visible_mask_in_features
            roi_pooler_type = self.vgd_visible_mask_pooler_type
        if (
            (features is not None)
            and (roi_pooler is not None)
            and (roi_in_features is not None)
        ):
            roi_features = [features[f] for f in roi_in_features]
            boxes = self._get_mask_pooler_boxes(
                instances, roi_pooler_type, training=self.training
            )
            pooled = roi_pooler(roi_features, boxes)
            if pooled.shape[-2:] != (target_k, target_k):
                pooled = F.interpolate(pooled, size=(target_k, target_k), mode="bilinear", align_corners=False)
            return pooled

        if self._roi_c is not None and self._roi_c > 0:
            return torch.zeros((total, int(self._roi_c), target_k, target_k), device=next(self.parameters()).device)
        return None

    def _apply_quality_rescorer(
        self, instances: List[Instances], features: Optional[Dict[str, torch.Tensor]] = None
    ) -> List[Instances]:
        if (self.vgd_quality_rescorer_head is None) or (not self.vgd_quality_rescorer_enabled):
            return instances
        
        # Determine which field to score based on what's enabled
        if self.vgd_amodal_mask_on:
            field = "pred_amodal_masks"
        elif self.vgd_coarse_mask_on:
            field = "pred_masks"
        else:
            return instances

        masks = []
        sdfs = []
        counts = []
        has_field = []
        roi_feats = []
        roi_all = self._get_quality_rescorer_roi_feats(instances, features=features)
        roi_splits = roi_all.split([len(inst) for inst in instances], dim=0) if roi_all is not None else None
        for inst in instances:
            n = len(inst)
            idx = len(has_field)
            if n == 0 or (not inst.has(field)):
                has_field.append(False)
                continue
            has_field.append(True)
            masks.append(getattr(inst, field))
            counts.append(n)
            if roi_splits is not None:
                roi_feats.append(roi_splits[idx])
            if inst.has("pred_sdf"):
                sdf_i = inst.get("pred_sdf")
                if sdf_i is not None and sdf_i.shape[0] == n:
                    sdfs.append(sdf_i)
                else:
                    h = masks[-1].shape[-2]
                    w = masks[-1].shape[-1]
                    sdfs.append(masks[-1].new_zeros((n, h, w)))
            else:
                h = masks[-1].shape[-2]
                w = masks[-1].shape[-1]
                sdfs.append(masks[-1].new_zeros((n, h, w)))
        if len(masks) == 0:
            return instances
        mask_probs = torch.cat(masks, dim=0)
        if mask_probs.dim() == 3:
            mask_probs = mask_probs.unsqueeze(1)
        sdf_maps = torch.cat(sdfs, dim=0) if len(sdfs) > 0 else None
        roi_tensor = torch.cat(roi_feats, dim=0) if len(roi_feats) > 0 else None
        score_outputs = self.vgd_quality_rescorer_head(
            mask_probs, sdf_maps=sdf_maps, roi_feats=roi_tensor, return_components=True
        )
        quality_splits = score_outputs["quality"].split(counts, dim=0)
        iou_splits = score_outputs["iou"].split(counts, dim=0)
        sdf_splits = score_outputs["sdf"].split(counts, dim=0)
        split_idx = 0
        filtered = []
        for inst, has in zip(instances, has_field):
            n = len(inst)
            if n == 0:
                filtered.append(inst)
                continue
            if has:
                s = quality_splits[split_idx].view(-1)
                s_iou = iou_splits[split_idx].view(-1)
                s_sdf = sdf_splits[split_idx].view(-1)
                split_idx += 1
                cls_scores = inst.scores
                
                fused_scores = cls_scores * s
                inst.scores = fused_scores
                inst.set("pred_quality_scores", s)
                inst.set("pred_quality_iou_scores", s_iou)
                inst.set("pred_quality_sdf_scores", s_sdf)
                inst.set("pred_cls_scores", cls_scores)
                inst.set("pred_cls_scores_raw", cls_scores)
                keep = inst.scores >= self.vgd_quality_rescorer_thresh
                if self.vgd_quality_rescorer_min_thresh > 0.0:
                    keep = keep & (s >= self.vgd_quality_rescorer_min_thresh)
                if self.vgd_quality_rescorer_rescue_topk > 0 and n > 0:
                    k = min(self.vgd_quality_rescorer_rescue_topk, n)
                    topk_idx = torch.topk(cls_scores, k=k, dim=0, largest=True, sorted=False).indices
                    keep[topk_idx] = True
                inst = inst[keep]
                if self.vgd_quality_rescorer_raw_score_after_filter:
                    inst.scores = cls_scores[keep]
                # Suppress duplicates after rescoring using the updated final scores.
                if (
                    self.vgd_quality_rescorer_post_nms_enabled
                    and len(inst) > 0
                    and inst.has("pred_boxes")
                    and inst.has("scores")
                ):
                    if self.vgd_quality_rescorer_post_nms_class_agnostic:
                        cls_for_nms = torch.zeros((len(inst),), dtype=torch.int64, device=inst.scores.device)
                    elif inst.has("pred_classes"):
                        cls_for_nms = inst.pred_classes
                    else:
                        cls_for_nms = torch.zeros((len(inst),), dtype=torch.int64, device=inst.scores.device)
                    keep_nms = batched_nms(
                        inst.pred_boxes.tensor,
                        inst.scores,
                        cls_for_nms,
                        max(self.vgd_quality_rescorer_post_nms_thresh, 0.0),
                    )
                    inst = inst[keep_nms]
            filtered.append(inst)
        return filtered
    
    @classmethod
    def from_config(cls, cfg, input_shape):
        ret = super().from_config(cfg)
        return build_vgd_roi_heads_from_config(cls, cfg, input_shape, ret)
    
    @classmethod
    def _init_box_head(cls, cfg, input_shape):
        return init_box_head_cfg(cfg, input_shape)
    
    @classmethod
    def _init_coarse_mask_head(cls, cfg, input_shape):
        return init_coarse_mask_head_cfg(cfg, input_shape)
    
    @classmethod
    def _init_visible_mask_head(cls, cfg, input_shape):
        return init_visible_mask_head_cfg(cfg, input_shape)
    
    @classmethod
    def _init_amodal_mask_head(cls, cfg, input_shape):
        return init_amodal_mask_head_cfg(cfg, input_shape)
    
    @classmethod
    def _init_invisible_mask_head(cls, cfg, input_shape):
        return init_invisible_mask_head_cfg(cfg, input_shape)
    
    def _forward_gnn_wrapper(self, features: Dict[str, torch.Tensor], instances: List[Instances]):
        """
        生成供 VAE/invisible/amodal 使用的 ROI 条件特征与频率分解。

        The condition ROI pooler is independent from the visible mask head.
        When it is not configured, the visible branch's cached ROI features
        remain a backward-compatible fallback.
        """
        roi_pooler = self.vgd_roi_pooler
        roi_in_features = self.vgd_roi_in_features
        roi_pooler_type = self.vgd_roi_pooler_type
        if roi_pooler is None or roi_in_features is None:
            roi_pooler = self.vgd_visible_mask_pooler
            roi_in_features = self.vgd_visible_mask_in_features
            roi_pooler_type = self.vgd_visible_mask_pooler_type
        if roi_pooler is None or roi_in_features is None:
            raise RuntimeError("No ROI feature source is configured for VGD condition features")

        assert self._roi_c is not None, "Missing ROI feature channels (vgd_roi_c)"
        if sum(len(inst) for inst in instances) == 0:
            K = self._get_roi_grid_size()
            C = int(self._roi_c)
            empty = torch.zeros((0, C, K, K), device=next(self.parameters()).device)
            for instance in instances:
                instance.set("vgd_roi_features", empty)
                instance.set("vgd_gnn_fused", empty)
                instance.set("vgd_lowfreq_fp", empty)
                instance.set("vgd_roi_residual", empty)
            return empty

        # Prefer the dedicated ROI source. This keeps VAE/invisible inputs
        # independent from whether the visible mask head is enabled.
        if self.vgd_roi_pooler is not None and self.vgd_roi_in_features is not None:
            roi_features = [features[f] for f in self.vgd_roi_in_features]
            boxes = self._get_mask_pooler_boxes(
                instances, self.vgd_roi_pooler_type, training=self.training
            )
            pooled_features = self.vgd_roi_pooler(roi_features, boxes)
        elif all(
            (len(inst) == 0)
            or inst.has("vgd_roi_features")
            or inst.has("vgd_visible_roi_features")
            for inst in instances
        ):
            cached_features = []
            for inst in instances:
                if len(inst) == 0:
                    continue
                if inst.has("vgd_roi_features"):
                    cached_features.append(inst.get("vgd_roi_features"))
                else:
                    cached_features.append(inst.get("vgd_visible_roi_features"))
            pooled_features = torch.cat(cached_features, dim=0)
        else:
            roi_features = [features[f] for f in roi_in_features]
            boxes = self._get_mask_pooler_boxes(
                instances, roi_pooler_type, training=self.training
            )
            pooled_features = roi_pooler(roi_features, boxes)
        if pooled_features.shape[0] == 0:
            for instance in instances:
                empty = pooled_features.new_zeros(
                    (0, pooled_features.shape[1], pooled_features.shape[2], pooled_features.shape[3])
                )
                instance.set("vgd_roi_features", empty)
                instance.set("vgd_gnn_fused", empty)
                instance.set("vgd_lowfreq_fp", empty)
                instance.set("vgd_roi_residual", empty)
            return pooled_features
        K = pooled_features.shape[-1]
        fp_1x1 = F.adaptive_avg_pool2d(pooled_features, output_size=1)                # [N,C,1,1]
        fp = F.interpolate(fp_1x1, size=(K, K), mode='bilinear', align_corners=False)  # [N,C,K,K]
        residual = pooled_features - fp
        fused = pooled_features
        
        lens = [len(instance) for instance in instances]
        for instance, cond, lf, res in zip(instances, fused.split(lens, dim=0), fp.split(lens, dim=0), residual.split(lens, dim=0)):
            instance.set('vgd_roi_features', cond)
            instance.set('vgd_gnn_fused', cond)          # ROI 条件特征（兼容旧字段名）
            instance.set('vgd_lowfreq_fp', lf)           # 低频指纹
            instance.set('vgd_roi_residual', res)   # 高频残差
        return fused
    
    def forward(
        self,
        images: ImageList,
        features: Dict[str, torch.Tensor],
        proposals: List[Instances],
        targets: Optional[List[Instances]] = None,
    ) -> Tuple[List[Instances], Dict[str, torch.Tensor]]:
        """
        See :class:`ROIHeads.forward`.
        """
        del images
        if self.training:
            assert targets, "'targets' argument is required during training"
            proposals = self.label_and_sample_proposals(proposals, targets)
            for p in proposals:
                p.set("rpn_boxes", Boxes(p.proposal_boxes.tensor.clone()))
        del targets

        if self.training:
            storage = get_event_storage()
            if torch.cuda.is_available(): torch.cuda.synchronize()
            t0 = time.perf_counter()
            losses = self._forward_box(features, proposals)
            if torch.cuda.is_available(): torch.cuda.synchronize()
            storage.put_scalar("timing/box", time.perf_counter() - t0)
            vgd_coarse_inner_feature = None
            vgd_coarse_logits = None
            fg_instances, _ = select_foreground_proposals(proposals, self.num_classes)
            neg_bg_instances = self._select_quality_negative_proposals(proposals, fg_instances)
            if self.vgd_coarse_mask_on:
                if torch.cuda.is_available(): torch.cuda.synchronize()
                t1 = time.perf_counter()
                vgd_coarse_mask_losses, vgd_coarse_inner_feature, vgd_coarse_logits = self._forward_vgd_coarse_mask(features, proposals)
                if torch.cuda.is_available(): torch.cuda.synchronize()
                storage.put_scalar("timing/coarse", time.perf_counter() - t1)
                losses.update(vgd_coarse_mask_losses)

            if self.vgd_visible_mask_on:
                # Control whether coarse_inner_feature is fused into visible branch
                coarse_for_visible = vgd_coarse_inner_feature if self.vgd_coarse_inner_fusion_enabled else None
                if torch.cuda.is_available(): torch.cuda.synchronize()
                t2 = time.perf_counter()
                vgd_visible_mask_losses, vgd_visible_inner_feature, ave_pooled = self._forward_vgd_visible_mask(
                    features, fg_instances, coarse_for_visible, instances_are_fg=True
                )
                if torch.cuda.is_available(): torch.cuda.synchronize()
                storage.put_scalar("timing/visible", time.perf_counter() - t2)
                losses.update(vgd_visible_mask_losses)

            # Ensure cond/residual fields exist when downstream needs them
            if self._needs_roi_condition_features():
                if torch.cuda.is_available(): torch.cuda.synchronize()
                t3 = time.perf_counter()
                _ = self._forward_gnn_wrapper(features, fg_instances)
                if torch.cuda.is_available(): torch.cuda.synchronize()
                storage.put_scalar("timing/gnn", time.perf_counter() - t3)
            else:
                # Fallback: write zero placeholders to avoid KeyError
                K = self._get_roi_grid_size()
                C = int(self._roi_c) if self._roi_c is not None else 256
                for inst in fg_instances:
                    n = len(inst)
                    inst.set("vgd_gnn_fused", torch.zeros((n, C, K, K), device=next(self.parameters()).device))
                    inst.set("vgd_roi_residual", torch.zeros((n, C, K, K), device=next(self.parameters()).device))
                    inst.set("vgd_lowfreq_fp", torch.zeros((n, C, K, K), device=next(self.parameters()).device))
            
            # Ensure gt_sdf exists for VAE or Amodal branches
            if self.vgd_vae_enabled or self.vgd_amodal_mask_on:
                K = self._get_roi_grid_size()
                for inst in fg_instances:
                    attach_gt_sdf_per_image(inst, K=K, r_trunc=16.0)
                    if len(inst) == 0 and not inst.has("gt_sdf"):
                        inst.set("gt_sdf", next(self.parameters()).new_zeros((0, K, K)))

            # 使用新的VAE训练方法
            if self.vgd_vae_enabled and (self.vgd_vae is not None):
                if torch.cuda.is_available(): torch.cuda.synchronize()
                t4 = time.perf_counter()
                vae_losses = self._forward_vgd_vae_train(fg_instances, vis_period=200)
                if torch.cuda.is_available(): torch.cuda.synchronize()
                storage.put_scalar("timing/vae_train", time.perf_counter() - t4)
                losses.update(vae_losses)
            else:
                # Still create pred_sdf placeholder (used by invisible/amodal)
                K = self._get_roi_grid_size()
                for inst in fg_instances:
                    inst.set("pred_sdf", torch.zeros((len(inst), K, K), device=next(self.parameters()).device))

            # 新增：不可见头训练（修正解包与更新）
            if self.vgd_invisible_enabled and (self.vgd_invisible_mask_head is not None):
                if torch.cuda.is_available(): torch.cuda.synchronize()
                t5 = time.perf_counter()
                coarse_for_invisible = (
                    vgd_coarse_inner_feature if self.vgd_coarse_to_invisible_fusion_enabled else None
                )
                inv_losses, _, _ = self._forward_vgd_invisible_mask(
                    fg_instances, vis_period=200, coarse_inner_feature=coarse_for_invisible
                )
                if torch.cuda.is_available(): torch.cuda.synchronize()
                storage.put_scalar("timing/invisible", time.perf_counter() - t5)
                losses.update(inv_losses)
            else:
                losses.setdefault("loss_vgd_invisible_mask", torch.zeros((), device=next(self.parameters()).device))

            amodal_logits = None
            if self.vgd_amodal_mask_on:
                if torch.cuda.is_available(): torch.cuda.synchronize()
                t6 = time.perf_counter()
                vgd_amodal_mask_losses, amodal_logits = self._forward_vgd_amodal_mask(
                    features, fg_instances, vgd_coarse_inner_feature
                )
                if torch.cuda.is_available(): torch.cuda.synchronize()
                storage.put_scalar("timing/amodal", time.perf_counter() - t6)
                losses.update(vgd_amodal_mask_losses)
            else:
                losses.setdefault("loss_vgd_amodal_mask", torch.zeros((), device=next(self.parameters()).device))

            if self.vgd_quality_rescorer_enabled and (self.vgd_quality_rescorer_head is not None):
                # We collect dicts of losses from each head call
                all_rescorer_losses = []
                fg_roi_feats = self._get_quality_rescorer_roi_feats(fg_instances, features=features)
                fg_vis_mask_probs = None
                fg_vis_gt_field = "gt_masks"

                # 1. Check Amodal scoring
                if self.vgd_amodal_mask_on and amodal_logits is not None:
                    if amodal_logits.shape[1] > 1:
                        indices = torch.arange(len(amodal_logits), device=amodal_logits.device)
                        gt_classes = torch.cat([x.gt_classes for x in fg_instances])
                        mask_probs = amodal_logits[indices, gt_classes][:, None].sigmoid()
                    else:
                        mask_probs = amodal_logits.sigmoid()
                    
                    gt_field = getattr(self.vgd_amodal_mask_head, "gt_field", "gt_masks") if self.vgd_amodal_mask_head is not None else "gt_masks"
                    if fg_vis_mask_probs is None:
                        fg_vis_mask_probs = mask_probs.detach()
                        fg_vis_gt_field = gt_field
                    all_rescorer_losses.append(
                        self.vgd_quality_rescorer_head.loss(
                            mask_probs, fg_instances, gt_field, roi_feats=fg_roi_feats
                        )
                    )
                
                # 2. Check Coarse scoring
                if self.vgd_coarse_mask_on and vgd_coarse_logits is not None:
                    if vgd_coarse_logits.shape[1] > 1:
                        indices = torch.arange(len(vgd_coarse_logits), device=vgd_coarse_logits.device)
                        gt_classes = torch.cat([x.gt_classes for x in fg_instances])
                        mask_probs = vgd_coarse_logits[indices, gt_classes][:, None].sigmoid()
                    else:
                        mask_probs = vgd_coarse_logits.sigmoid()
                    if fg_vis_mask_probs is None:
                        fg_vis_mask_probs = mask_probs.detach()
                        fg_vis_gt_field = "gt_masks"
                        
                    all_rescorer_losses.append(
                        self.vgd_quality_rescorer_head.loss(
                            mask_probs, fg_instances, "gt_masks", roi_feats=fg_roi_feats
                        )
                    )

                if fg_vis_mask_probs is not None and fg_vis_mask_probs.numel() > 0:
                    with torch.no_grad():
                        K_fg = int(fg_vis_mask_probs.shape[-1])
                        fg_sdf_list = []
                        for inst in fg_instances:
                            n_fg = len(inst)
                            if n_fg == 0:
                                continue
                            if inst.has("pred_sdf"):
                                sdf_i = inst.get("pred_sdf")
                                if sdf_i is not None and sdf_i.shape[0] == n_fg:
                                    fg_sdf_list.append(sdf_i)
                                    continue
                            fg_sdf_list.append(fg_vis_mask_probs.new_zeros((n_fg, K_fg, K_fg)))
                        fg_sdf = torch.cat(fg_sdf_list, dim=0) if len(fg_sdf_list) > 0 else None
                        fg_preds = self.vgd_quality_rescorer_head(
                            fg_vis_mask_probs,
                            sdf_maps=fg_sdf,
                            roi_feats=fg_roi_feats,
                            return_components=True,
                        )
                        self._log_quality_negative_samples_tb(
                            fg_instances,
                            fg_vis_mask_probs,
                            bg_preds=fg_preds,
                            tag_prefix="quality_pos",
                            split_by_iou=True,
                            split_mode="pos",
                        )

                if len(all_rescorer_losses) > 0:
                    # Merge multiple head calls by averaging matched loss keys
                    merged = {}
                    for loss_dict in all_rescorer_losses:
                        for k, v in loss_dict.items():
                            merged[k] = merged.get(k, []) + [v]
                    for k, v_list in merged.items():
                        losses[k] = torch.stack(v_list).mean() * self.vgd_quality_rescorer_loss_weight
                else:
                    losses["loss_vgd_quality_rescorer_iou"] = torch.zeros((), device=next(self.parameters()).device)
                    losses["loss_vgd_quality_rescorer_sdf"] = torch.zeros((), device=next(self.parameters()).device)

                # Explicit negatives: background proposals (Box IoU < thresh) should get low quality scores.
                if self.vgd_quality_rescorer_head.negative_loss_weight > 0.0:
                    bg_mask_probs = self._predict_coarse_mask_probs_for_instances(features, neg_bg_instances)
                    if bg_mask_probs is not None and bg_mask_probs.numel() > 0:
                        bg_roi_feats = self._get_quality_rescorer_roi_feats(neg_bg_instances, features=features)

                        # Build per-negative SDF input/target instead of forcing all negatives to zero labels.
                        K_bg = int(bg_mask_probs.shape[-1])
                        for inst in neg_bg_instances:
                            if len(inst) == 0:
                                continue
                            attach_gt_sdf_per_image(inst, K=K_bg, r_trunc=16.0)

                        if (
                            self.vgd_vae_enabled
                            and (self.vgd_vae is not None)
                            and sum(len(x) for x in neg_bg_instances) > 0
                        ):
                            with torch.no_grad():
                                _ = self._forward_gnn_wrapper(features, neg_bg_instances)
                                cond_bg = torch.cat([inst.get("vgd_gnn_fused") for inst in neg_bg_instances if len(inst) > 0], dim=0)
                                vae_out_bg = self.vgd_vae.forward_infer(cond_bg, sample=False)
                                sdf_pred_bg = vae_out_bg["sdf_pred"].squeeze(1).detach()
                                offset_bg = 0
                                for inst in neg_bg_instances:
                                    n_bg = len(inst)
                                    if n_bg == 0:
                                        inst.set("pred_sdf", sdf_pred_bg.new_zeros((0, K_bg, K_bg)))
                                        continue
                                    inst.set("pred_sdf", sdf_pred_bg[offset_bg:offset_bg + n_bg])
                                    offset_bg += n_bg

                        bg_sdf_list = []
                        for inst in neg_bg_instances:
                            n_bg = len(inst)
                            if n_bg == 0:
                                continue
                            if inst.has("pred_sdf"):
                                sdf_i = inst.get("pred_sdf")
                                if sdf_i is not None and sdf_i.shape[0] == n_bg:
                                    bg_sdf_list.append(sdf_i)
                                    continue
                            bg_sdf_list.append(bg_mask_probs.new_zeros((n_bg, K_bg, K_bg)))
                        bg_sdf = torch.cat(bg_sdf_list, dim=0) if len(bg_sdf_list) > 0 else None

                        bg_preds = self.vgd_quality_rescorer_head(
                            bg_mask_probs.detach(),
                            sdf_maps=bg_sdf,
                            roi_feats=bg_roi_feats,
                            return_components=True,
                        )
                        self._log_quality_negative_samples_tb(neg_bg_instances, bg_mask_probs, bg_preds=bg_preds)

                        neg_w = self.vgd_quality_rescorer_head.negative_loss_weight
                        neg_loss_dict = self.vgd_quality_rescorer_head.loss(
                            bg_mask_probs.detach(),
                            neg_bg_instances,
                            "gt_masks",
                            sdf_maps=bg_sdf.detach() if bg_sdf is not None else None,
                            roi_feats=bg_roi_feats,
                        )
                        if "loss_vgd_quality_rescorer_iou" in neg_loss_dict:
                            losses["loss_vgd_quality_rescorer_iou"] = losses.get("loss_vgd_quality_rescorer_iou", 0.0) + (
                                self.vgd_quality_rescorer_loss_weight * neg_w * neg_loss_dict["loss_vgd_quality_rescorer_iou"]
                            )
                        if "loss_vgd_quality_rescorer_sdf" in neg_loss_dict:
                            losses["loss_vgd_quality_rescorer_sdf"] = losses.get("loss_vgd_quality_rescorer_sdf", 0.0) + (
                                self.vgd_quality_rescorer_loss_weight * neg_w * neg_loss_dict["loss_vgd_quality_rescorer_sdf"]
                            )

            # Optional: consistency losses to tie amodal prediction to visible/invisible GT
            if self.amodal_consistency_enabled and (
                self.amodal_consistency_w_visible > 0.0 or self.amodal_consistency_w_invisible > 0.0
            ):
                if torch.cuda.is_available(): torch.cuda.synchronize()
                t7 = time.perf_counter()
                cons_losses = self._loss_amodal_consistency_from_logits(fg_instances, amodal_logits)
                if torch.cuda.is_available(): torch.cuda.synchronize()
                storage.put_scalar("timing/consistency", time.perf_counter() - t7)
                losses.update(cons_losses)
            try:
                storage = get_event_storage()
                t = getattr(storage, "iter", 0)
                warmup_iters = 2000
                scale = min(1.0, 0.1 + 0.9 * (t / max(warmup_iters, 1)))
                for k in list(losses.keys()):
                    if k.startswith("loss_vgd_") and torch.isfinite(losses[k]):
                        losses[k] = losses[k] * scale
            except Exception:
                pass
            if self.multi_task_loss is not None and self.use_multi_task_loss:
                quality_signal = None
                if self.vgd_multi_task_quality_aware_enabled:
                    q_terms = []
                    for q_key in ("loss_vgd_quality_rescorer_iou", "loss_vgd_quality_rescorer_sdf"):
                        if q_key in losses and torch.is_tensor(losses[q_key]) and torch.isfinite(losses[q_key]):
                            q_terms.append(losses[q_key].detach().clamp(min=0.0))
                    if len(q_terms) > 0:
                        q_proxy_loss = torch.stack(q_terms).mean()
                        quality_signal = torch.exp(-q_proxy_loss).clamp(0.0, 1.0)
                multi_task_total = self.multi_task_loss(losses, quality_signal=quality_signal)
                staged_loss_names = getattr(
                    self,
                    "_record_dp_staged_loss_names",
                    frozenset(),
                )
                for name in self.multi_task_loss.task_names:
                    if name in losses and name not in staged_loss_names:
                        losses[name] = losses[name].detach()
                losses["loss_vgd_multi_task"] = multi_task_total
            for inst in fg_instances:
                if inst.has("vgd_roi_features"):
                    inst.remove("vgd_roi_features")
                if inst.has("vgd_visible_roi_features"):
                    inst.remove("vgd_visible_roi_features")
            return proposals, losses
        else:
            pred_instances = self._forward_box(features, proposals)
            vgd_coarse_inner_feature = None
            if self.vgd_coarse_mask_on or self.vgd_visible_mask_on:
                pred_instances, vgd_coarse_inner_feature = self.forward_with_given_boxes(features, pred_instances)

            if self._needs_roi_condition_features():
                _ = self._forward_gnn_wrapper(features, pred_instances)
            else:
                K = self._get_roi_grid_size()
                C = int(self._roi_c) if self._roi_c is not None else 256
                for inst in pred_instances:
                    n = len(inst)
                    inst.set("vgd_gnn_fused", torch.zeros((n, C, K, K), device=next(self.parameters()).device))
                    inst.set("vgd_roi_residual", torch.zeros((n, C, K, K), device=next(self.parameters()).device))
                    inst.set("vgd_lowfreq_fp", torch.zeros((n, C, K, K), device=next(self.parameters()).device))

            # 使用新的VAE推理方法
            if self.vgd_vae_enabled and (self.vgd_vae is not None):
                pred_instances = self._forward_vgd_vae_infer(pred_instances)
            else:
                K = self._get_roi_grid_size()
                for inst in pred_instances:
                    inst.set("pred_sdf", torch.zeros((len(inst), K, K), device=next(self.parameters()).device))

            # 新增：不可见头推理
            if self.vgd_invisible_enabled and (self.vgd_invisible_mask_head is not None):
                coarse_for_invisible = (
                    vgd_coarse_inner_feature if self.vgd_coarse_to_invisible_fusion_enabled else None
                )
                pred_instances, _, _ = self._forward_vgd_invisible_mask(
                    pred_instances, vis_period=0, coarse_inner_feature=coarse_for_invisible
                )

            if self.vgd_amodal_mask_on:
                pred_instances, _ = self._forward_vgd_amodal_mask(features, pred_instances, vgd_coarse_inner_feature)

            # Optional: replace amodal prediction with union(visible, invisible)
            if self.amodal_union_inference:
                self._inference_amodal_union(pred_instances)
            if self.vgd_quality_rescorer_enabled and (self.vgd_quality_rescorer_head is not None):
                pred_instances = self._apply_quality_rescorer(pred_instances, features=features)
            for inst in pred_instances:
                if len(inst) == 0: continue
                boxes = inst.pred_boxes
                image_size = inst.image_size  # (H, W) of the image seen by the model
    
            for inst in pred_instances:
                if inst.has("vgd_gnn_fused"): inst.remove("vgd_gnn_fused")
                if inst.has("vgd_lowfreq_fp"): inst.remove("vgd_lowfreq_fp")
                if inst.has("vgd_roi_residual"): inst.remove("vgd_roi_residual")
                if inst.has("vgd_roi_features"): inst.remove("vgd_roi_features")
                if inst.has("vgd_visible_roi_features"): inst.remove("vgd_visible_roi_features")
            return pred_instances, {}

    def _loss_amodal_consistency_from_logits(
        self, instances: List[Instances], amodal_logits: Optional[torch.Tensor]
    ) -> Dict[str, torch.Tensor]:
        return _loss_amodal_consistency_from_logits_impl(
            instances=instances,
            amodal_logits=amodal_logits,
            K=self._get_roi_grid_size(),
            device=next(self.parameters()).device,
            w_visible=self.amodal_consistency_w_visible,
            w_invisible=self.amodal_consistency_w_invisible,
        )

    def _inference_amodal_union(self, instances: List[Instances]) -> None:
        """In inference, set pred_amodal_masks = union(pred_visible_masks, pred_invisible_masks) when available."""
        for inst in instances:
            if len(inst) == 0:
                continue
            if not (inst.has("pred_visible_masks") and inst.has("pred_invisible_masks")):
                continue
            v = inst.get("pred_visible_masks")
            i = inst.get("pred_invisible_masks")
            if v is None or i is None:
                continue
            # Both are probability maps (N,1,H,W)
            if v.shape != i.shape:
                continue
            inst.set("pred_amodal_masks", _amodal_union_prob(v, i))

    def forward_with_given_boxes(
        self, features: Dict[str, torch.Tensor], instances: List[Instances]
    ) -> Tuple[List[Instances], torch.Tensor]:
        """
        Use the given boxes in `instances` to produce other (non-box) per-ROI outputs.

        This is useful for downstream tasks where a box is known, but need to obtain
        other attributes (outputs of other heads).
        Test-time augmentation also uses this.

        Args:
            features: same as in `forward()`
            instances (list[Instances]): instances to predict other outputs. Expect the keys
                "pred_boxes" and "pred_classes" to exist.

        Returns:
            list[Instances]:
                the same `Instances` objects, with extra
                fields such as `pred_masks` or `pred_keypoints`.
            torch.Tensor:
                coarse_inner_feature from coarse mask head
        """
        assert not self.training
        assert instances[0].has("pred_boxes") and instances[0].has("pred_classes")

        vgd_coarse_inner_feature = None
        if self.vgd_coarse_mask_on:
            instances, vgd_coarse_inner_feature, _ = self._forward_vgd_coarse_mask(features, instances)
        if self.vgd_visible_mask_on:
            coarse_for_visible = vgd_coarse_inner_feature if self.vgd_coarse_inner_fusion_enabled else None
            instances, _, ave_pooled = self._forward_vgd_visible_mask(features, instances, coarse_for_visible)
        return instances, vgd_coarse_inner_feature

    def _forward_box(self, features: Dict[str, torch.Tensor], proposals: List[Instances]):
        """
        Forward logic of the box prediction branch. If `self.train_on_pred_boxes is True`,
            the function puts predicted boxes in the `proposal_boxes` field of `proposals` argument.

        Args:
            features (dict[str, Tensor): mapping from feature map names to tensor.
                Same as in :meth:`ROIHeads.forward`.
            proposals (list[Instances]): the per-image object proposals with
                their matching ground truth.
                Each has fields "proposal_boxes", and "objectness_logits",
                "gt_classes", "gt_boxes".

        Returns:
            In training, a dict of losses.
            In inference, a list of `Instances`, the predicted instances.
        """
        features = [features[f] for f in self.box_in_features]
        box_features = self.box_pooler(features, [x.proposal_boxes for x in proposals])
        box_features = self.box_head(box_features)
        predictions = self.box_predictor(box_features)

        if self.training:
            losses = self.box_predictor.losses(predictions, proposals)
            del box_features
            # proposals is modified in-place below, so losses must be computed first.
            if self.train_on_pred_boxes:
                with torch.no_grad():
                    pred_boxes = self.box_predictor.predict_boxes_for_gt_classes(
                        predictions, proposals
                    )
                    for proposals_per_image, pred_boxes_per_image in zip(proposals, pred_boxes):
                        proposals_per_image.proposal_boxes = Boxes(pred_boxes_per_image)
            return losses
        else:
            pred_instances, _ = self.box_predictor.inference(predictions, proposals)
            return pred_instances

    def _forward_vgd_coarse_mask(self, features: Dict[str, torch.Tensor], instances: List[Instances]):
        """
        Forward logic of the mask prediction branch.

        Args:
            features (dict[str, Tensor]): mapping from feature map names to tensor.
                Same as in :meth:`ROIHeads.forward`.
            instances (list[Instances]): the per-image instances to train/predict masks.
                In training, they can be the proposals.
                In inference, they can be the boxes predicted by R-CNN box head.

        Returns:
            In training, a dict of losses.
            In inference, update `instances` with new fields "pred_masks" and return it.
        """
        if not self.vgd_coarse_mask_on:
            if self.training: return {}, None, None
            else: return instances, None, None

        if self.training:
            instances, _ = select_foreground_proposals(instances, self.num_classes)

        if self.vgd_coarse_mask_pooler is not None:
            features = [features[f] for f in self.vgd_coarse_mask_in_features]
            boxes = self._get_mask_pooler_boxes(
                instances, self.vgd_coarse_mask_pooler_type, training=self.training
            )
            features = self.vgd_coarse_mask_pooler(features, boxes)
            
            if self.vgd_coarse_ema_enabled and self.vgd_coarse_ema is not None:
                features = self.vgd_coarse_ema(features)
            elif self.vgd_coarse_cbam_enabled and self.vgd_coarse_cbam is not None:
                features = self.vgd_coarse_cbam(features)
        else:
            features = {f: features[f] for f in self.vgd_coarse_mask_in_features}
        vgd_coarse_mask, vgd_coarse_inner_feature, coarse_logits = self.vgd_coarse_mask_head(features, instances)
        return vgd_coarse_mask, vgd_coarse_inner_feature, coarse_logits

    def _forward_vgd_visible_mask(
        self,
        features: Dict[str, torch.Tensor],
        instances: List[Instances],
        coarse_inner_feature: torch.Tensor = None,
        instances_are_fg: bool = False,
    ):
        """
        Forward logic of the visible mask prediction branch.

        Args:
            features (dict[str, Tensor]): mapping from feature map names to tensor.
                Same as in :meth:`ROIHeads.forward`.
            instances (list[Instances]): the per-image instances to train/predict masks.
                In training, they can be the proposals.
                In inference, they can be the boxes predicted by R-CNN box head.
            coarse_inner_feature (Tensor): coarse head 的内层特征，用于与 ROI Align 特征拼接

        Returns:
            In training, a dict of losses.
            In inference, update `instances` with new fields "pred_visible_masks" and return it.
        """
        if not self.vgd_visible_mask_on:
            if self.training: return {}, None, None
            else: return instances, None, None

        if self.training and (not instances_are_fg):
            # head is only trained on positive proposals.
            instances, _ = select_foreground_proposals(instances, self.num_classes)

        if self.vgd_visible_mask_pooler is not None:
            features = [features[f] for f in self.vgd_visible_mask_in_features]
            boxes = self._get_mask_pooler_boxes(
                instances, self.vgd_visible_mask_pooler_type, training=self.training
            )
            features = self.vgd_visible_mask_pooler(features, boxes)
            lens = [len(inst) for inst in instances]
            for inst, feat in zip(instances, features.split(lens, dim=0)):
                inst.set("vgd_roi_features", feat)
                inst.set("vgd_visible_roi_features", feat)
            
            # 如果提供了 coarse_inner_feature，则与 ROI Align 特征拼接后经过 visible_mask_proj 映射
            if coarse_inner_feature is not None and self.visible_mask_proj is not None:
                features = self.visible_mask_proj(torch.cat([coarse_inner_feature, features], dim=1))
        else:
            features = {f: features[f] for f in self.vgd_visible_mask_in_features}

        # Keep visible-branch fused ROI features for test-time heatmap visualization.
        if (not self.training) and torch.is_tensor(features):
            lens = [len(inst) for inst in instances]
            for inst, feat in zip(instances, features.split(lens, dim=0)):
                inst.set("pred_visible_fused", feat)
        return self.vgd_visible_mask_head(features, instances)
    
    def _forward_vgd_amodal_mask(self, features: Dict[str, torch.Tensor], instances: List[Instances], coarse_inner_feature: torch.Tensor = None):
        # 若未开启 amodal head，直接返回
        if not self.vgd_amodal_mask_on:
            if self.training:
                return {"loss_vgd_amodal_mask": torch.zeros((), device=next(self.parameters()).device)}, None
            else:
                return instances, None

        if self.training:
            instances, _ = select_foreground_proposals(instances, self.num_classes)
        K = self._get_roi_grid_size()

        if sum(len(x) for x in instances) == 0:
            if self.training:
                return {"loss_vgd_amodal_mask": torch.zeros((), device=next(self.parameters()).device)}, None
            else: return instances, None

        cond = torch.cat([inst.get("vgd_gnn_fused") for inst in instances], dim=0)

        if self.training:
            gt_sdf = torch.cat([inst.get("gt_sdf") for inst in instances], dim=0).unsqueeze(1)
            
            if self.sdf_mixing_strategy.enabled:
                storage = get_event_storage()
                current_iter = storage.iter
                vae_out = self.vgd_vae.forward_infer(cond, sample=False)
                pred_sdf = self._detach_sdf_for_mask_heads(vae_out["sdf_pred"])
                sdf = self.sdf_mixing_strategy.mix_sdf(gt_sdf, pred_sdf, current_iter)
            else: sdf = gt_sdf
        else:
            sdf = self._detach_sdf_for_mask_heads(
                torch.cat([inst.get("pred_sdf") for inst in instances], dim=0).unsqueeze(1)
            )

        # 若 coarse_inner_feature 为空，使用零张量占位，保证维度一致
        if coarse_inner_feature is None:
            coarse_inner_feature = cond.new_zeros(cond.shape[0], self._roi_c, K, K)

        feats = []
        if self.amodal_use_sdf:
            feats.append(self.sdf_proj(sdf))
        else:
            # Keep SDF branch present but zeroed when disabled.
            feats.append(self.sdf_proj(torch.zeros_like(sdf)))
        if self.amodal_use_coarse:
            feats.append(self.coarse_proj(coarse_inner_feature))
        if len(feats) == 0:
            feats.append(self.sdf_proj(sdf))
        x = torch.cat(feats, dim=1)

        if self.training:
            pred_logits, _ = self.vgd_amodal_mask_head.layers(x)
            loss_dict, _ = self.vgd_amodal_mask_head(x, instances)
            return loss_dict, pred_logits

        pred_logits, _ = self.vgd_amodal_mask_head.layers(x)
        for inst, feat in zip(instances, x.split([len(i) for i in instances], dim=0)):
            inst.set("pred_amodal_fused", feat)
        vgd_amodal_mask_rcnn_inference(pred_logits, instances)
        return instances, None

    def _forward_vgd_invisible_mask(
        self,
        instances: List[Instances],
        vis_period: int = 0,
        coarse_inner_feature: Optional[torch.Tensor] = None,
    ):
        """
        使用 cond_proj 与 sdf_proj 生成输入，调用不可见头。
        训练返回 (losses, None, None)；推理在 instances 中写入 pred_invisible_masks。
        """
        if self.vgd_invisible_mask_head is None:
            if self.training:
                return {"loss_vgd_invisible_mask": torch.zeros((), device=next(self.parameters()).device)}, None, None
            else:
                return instances, None, None

        # 前景筛选（训练）
        work_instances = instances
        if self.training:
            work_instances, _ = select_foreground_proposals(instances, self.num_classes)

        if sum(len(x) for x in work_instances) == 0:
            if self.training:
                return {"loss_vgd_invisible_mask": torch.zeros((), device=next(self.parameters()).device)}, None, None
            else:
                return instances, None, None

        # 组装输入特征：cond + sdf
        cond = torch.cat([inst.get("vgd_gnn_fused") for inst in work_instances], dim=0)        # [N,C,K,K]
        # 训练时用 VAE 的预测 SDF；推理时也用 pred_sdf
        sdf = torch.cat([inst.get("pred_sdf") for inst in work_instances], dim=0)              # [N,K,K]
        sdf = self._detach_sdf_for_mask_heads(sdf)
        cond_feat = self.cond_proj(cond)                                                       # [N,256,K,K]
        sdf_feat  = self.sdf_proj(sdf.unsqueeze(1))                                            # [N,256,K,K]

        if coarse_inner_feature is not None:
            if coarse_inner_feature.shape[0] == cond_feat.shape[0]:
                cond_feat = cond_feat + self.coarse_proj(coarse_inner_feature)

        x = torch.cat([cond_feat, sdf_feat], dim=1)                                            # [N,512,K,K]

        # Keep invisible-branch fused ROI features for test-time heatmap visualization.
        if not self.training:
            lens = [len(inst) for inst in work_instances]
            for inst, feat in zip(work_instances, x.split(lens, dim=0)):
                inst.set("pred_invisible_fused", feat)

        if self.training:
            return self.vgd_invisible_mask_head(x, work_instances, vis_period)
        else:
            return self.vgd_invisible_mask_head(x, work_instances, vis_period)

    def _forward_vgd_vae_train(self, instances, vis_period=0):
        """
        Forward logic of the VAE branch during training.

        Args:
            instances (list[Instances]): the per-image instances to train VAE.
            vis_period (int): the period (in steps) to dump visualization.

        Returns:
            dict: a dict of losses from VAE and invisible mask prediction.
        """
        losses = {}
        K = self._get_roi_grid_size()
        
        # 收集条件特征和真实SDF
        nonempty_instances = [inst for inst in instances if len(inst) > 0]
        if not nonempty_instances:
            reference = next(self.vgd_vae.parameters())
            for inst in instances:
                inst.set("pred_sdf", reference.new_zeros((0, K, K)))
            zero = sum(parameter.sum() * 0.0 for parameter in self.vgd_vae.parameters())
            return {"loss_sdf_rec": zero, "loss_sdf_kl": zero}
        cond = torch.cat([inst.get('vgd_gnn_fused') for inst in nonempty_instances], dim=0)
        sdf_gt = torch.cat([inst.get('gt_sdf') for inst in nonempty_instances], dim=0).unsqueeze(1)
        
        # VAE训练
        vae_out = self.vgd_vae.forward_train(
            sdf_gt,
            cond,
            beta_kl=0.1,
            lambda_rec=1.0,
            rec_loss="l1",
            huber_delta=1.0,
            reduction=self.sdf_rec_reduction,
        )
        losses["loss_sdf_rec"] = vae_out["loss_rec"]
        losses["loss_sdf_kl"]  = vae_out["loss_kl"]

        # 保存 SDF 预测到 instances（供不可见头使用）
        sdf_pred = vae_out["sdf_pred"]  # [N,1,K,K]
        if sdf_pred.numel() > 0:
            K = sdf_pred.shape[-1]
            offset = 0
            lens = [len(inst) for inst in instances]
            for inst, n in zip(instances, lens):
                if n == 0:
                    inst.set("pred_sdf", sdf_pred.new_zeros((0, K, K)))
                    continue
                sdf_i = sdf_pred[offset:offset+n].squeeze(1)  # [n_i,K,K]
                inst.set("pred_sdf", sdf_i)
                offset += n

            # 可视化（预测 vs GT）
            storage = get_event_storage()
            if vis_period > 0 and storage.iter % vis_period == 0:
                sdf_vis_pred = torch.clamp(torch.sigmoid(10.0 * sdf_pred[:16]), 0.0, 1.0)  # [B,1,K,K]
                sdf_vis_gt   = torch.clamp(torch.sigmoid(10.0 * sdf_gt[:16]),   0.0, 1.0)  # [B,1,K,K]
                vis_sdfs = torch.cat([sdf_vis_pred, sdf_vis_gt], dim=3)                   # [B,1,K,2K]
                vis_sdfs = vis_sdfs.expand(-1, 3, -1, -1)
                grid = make_grid(vis_sdfs, nrow=4, padding=2, pad_value=0)
                storage.put_image("VAE SDF: Left=pred, Right=GT", grid)

        return losses

    def _forward_vgd_vae_infer(self, instances):
        """
        Forward logic of the VAE branch during inference.

        Args:
            instances (list[Instances]): the per-image instances to predict VAE outputs.

        Returns:
            list[Instances]: the same `Instances` objects, with extra fields such as `pred_sdf` and `pred_invisible_masks`.
        """
        K = self._get_roi_grid_size()
        lens = [len(inst) for inst in instances]
        N = sum(lens)
        
        if N == 0:
            return instances
        
        # 收集条件特征
        cond = torch.cat([inst.get('vgd_gnn_fused') for inst in instances], dim=0)  # [N,C,K,K]
        
        # VAE推理
        vae_out = self.vgd_vae.forward_infer(cond, sample=False)
        sdf_pred = vae_out["sdf_pred"]  # [N,1,K,K]
        
        # 保存SDF预测结果
        offset = 0
        for inst, n in zip(instances, lens):
            if n == 0:
                inst.set("pred_sdf", cond.new_zeros((0, K, K)))
                continue
            sdf_i = sdf_pred[offset:offset+n].squeeze(1)  # [n_i,K,K]
            inst.set("pred_sdf", sdf_i)
            offset += n

        # 不再使用“complete - visible”的差值法，这里的不可见预测交由不可见头完成
        return instances
