from detectron2.layers import ShapeSpec
from detectron2.modeling.poolers import ROIPooler
from detectron2.modeling.roi_heads.box_head import build_box_head
from detectron2.modeling.roi_heads.fast_rcnn import FastRCNNOutputLayers

from ..vgd_amodal_mask_head import build_vgd_amodal_mask_head
from ..vgd_coarse_mask_head import build_vgd_coarse_mask_head
from ..vgd_invisible_mask_head import build_vgd_invisible_mask_head
from ..vgd_visible_mask_head import build_vgd_visible_mask_head


def init_box_head_cfg(cfg, input_shape):
    in_features = cfg.MODEL.ROI_HEADS.IN_FEATURES
    pooler_resolution = cfg.MODEL.ROI_BOX_HEAD.POOLER_RESOLUTION
    pooler_scales = tuple(1.0 / input_shape[k].stride for k in in_features)
    sampling_ratio = cfg.MODEL.ROI_BOX_HEAD.POOLER_SAMPLING_RATIO
    pooler_type = cfg.MODEL.ROI_BOX_HEAD.POOLER_TYPE

    in_channels = [input_shape[f].channels for f in in_features]
    assert len(set(in_channels)) == 1, in_channels
    in_channels = in_channels[0]

    box_pooler = ROIPooler(
        output_size=pooler_resolution,
        scales=pooler_scales,
        sampling_ratio=sampling_ratio,
        pooler_type=pooler_type,
    )
    box_head = build_box_head(
        cfg, ShapeSpec(channels=in_channels, height=pooler_resolution, width=pooler_resolution)
    )
    box_predictor = FastRCNNOutputLayers(cfg, box_head.output_shape)
    return {
        "box_in_features": in_features,
        "box_pooler": box_pooler,
        "box_head": box_head,
        "box_predictor": box_predictor,
    }


def init_coarse_mask_head_cfg(cfg, input_shape):
    if not cfg.MODEL.MASK_ON:
        return {}
    if not hasattr(cfg.MODEL, "ROI_VGD_COARSE_MASK_HEAD"):
        return {}
    if hasattr(cfg.MODEL.ROI_VGD_COARSE_MASK_HEAD, "ENABLED") and (
        not getattr(cfg.MODEL.ROI_VGD_COARSE_MASK_HEAD, "ENABLED")
    ):
        return {}

    in_features = cfg.MODEL.ROI_HEADS.IN_FEATURES
    pooler_resolution = cfg.MODEL.ROI_VGD_COARSE_MASK_HEAD.POOLER_RESOLUTION
    pooler_scales = tuple(1.0 / input_shape[k].stride for k in in_features)
    sampling_ratio = cfg.MODEL.ROI_VGD_COARSE_MASK_HEAD.POOLER_SAMPLING_RATIO
    pooler_type = cfg.MODEL.ROI_VGD_COARSE_MASK_HEAD.POOLER_TYPE

    in_channels = [input_shape[f].channels for f in in_features][0]

    ret = {"vgd_coarse_mask_in_features": in_features}
    ret["vgd_coarse_mask_pooler"] = (
        ROIPooler(
            output_size=pooler_resolution,
            scales=pooler_scales,
            sampling_ratio=sampling_ratio,
            pooler_type=pooler_type,
        )
        if pooler_type
        else None
    )
    ret["vgd_coarse_mask_pooler_type"] = str(pooler_type)
    if pooler_type:
        shape = ShapeSpec(channels=in_channels, width=pooler_resolution, height=pooler_resolution)
    else:
        shape = {f: input_shape[f] for f in in_features}
    ret["vgd_coarse_mask_head"] = build_vgd_coarse_mask_head(cfg, shape)
    return ret


def init_visible_mask_head_cfg(cfg, input_shape):
    if not hasattr(cfg.MODEL, "ROI_VGD_VISIBLE_MASK_HEAD"):
        return {}
    if hasattr(cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD, "ENABLED") and (
        not getattr(cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD, "ENABLED")
    ):
        return {}

    in_features = cfg.MODEL.ROI_HEADS.IN_FEATURES
    pooler_resolution = cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.POOLER_RESOLUTION
    pooler_scales = tuple(1.0 / input_shape[k].stride for k in in_features)
    sampling_ratio = cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.POOLER_SAMPLING_RATIO
    pooler_type = cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.POOLER_TYPE

    in_channels = [input_shape[f].channels for f in in_features][0]
    ret = {"vgd_visible_mask_in_features": in_features}
    ret["vgd_visible_mask_pooler"] = (
        ROIPooler(
            output_size=pooler_resolution,
            scales=pooler_scales,
            sampling_ratio=sampling_ratio,
            pooler_type=pooler_type,
        )
        if pooler_type
        else None
    )
    ret["vgd_visible_mask_pooler_type"] = str(pooler_type)
    if pooler_type:
        shape = ShapeSpec(channels=in_channels, width=pooler_resolution, height=pooler_resolution)
    else:
        shape = {f: input_shape[f] for f in in_features}
    ret["vgd_visible_mask_head"] = build_vgd_visible_mask_head(cfg, shape)
    return ret


def init_vgd_roi_condition_cfg(cfg, input_shape):
    """Build the ROI feature source used by VAE/invisible branches.

    This pooler is intentionally independent from the visible mask head.  A
    visible mask ablation must not remove the ROI features needed to predict
    the SDF condition.
    """
    vae_cfg = getattr(cfg.MODEL, "ROI_VGD_VAE", None)
    invisible_cfg = getattr(cfg.MODEL, "ROI_VGD_INVISIBLE_MASK_HEAD", None)
    visible_cfg = getattr(cfg.MODEL, "ROI_VGD_VISIBLE_MASK_HEAD", None)

    vae_enabled = (
        bool(getattr(vae_cfg, "ENABLED", True))
        if vae_cfg is not None
        else True
    )
    invisible_enabled = (
        bool(getattr(invisible_cfg, "ENABLED", True))
        if invisible_cfg is not None
        else True
    )
    if not (vae_enabled or invisible_enabled):
        return {}

    in_features = cfg.MODEL.ROI_HEADS.IN_FEATURES
    fallback_resolution = (
        int(getattr(visible_cfg, "POOLER_RESOLUTION", 14))
        if visible_cfg is not None
        else 14
    )
    pooler_resolution = int(
        getattr(vae_cfg, "POOLER_RESOLUTION", fallback_resolution)
        if vae_cfg is not None
        else fallback_resolution
    )
    pooler_sampling_ratio = int(
        getattr(vae_cfg, "POOLER_SAMPLING_RATIO", 0)
        if vae_cfg is not None
        else 0
    )
    pooler_type = str(
        getattr(
            vae_cfg,
            "POOLER_TYPE",
            getattr(visible_cfg, "POOLER_TYPE", "ROIAlignV2")
            if visible_cfg is not None
            else "ROIAlignV2",
        )
        if vae_cfg is not None
        else getattr(visible_cfg, "POOLER_TYPE", "ROIAlignV2")
        if visible_cfg is not None
        else "ROIAlignV2"
    )

    in_channels = [input_shape[f].channels for f in in_features]
    assert len(set(in_channels)) == 1, in_channels
    in_channels = int(in_channels[0])
    pooler_scales = tuple(1.0 / input_shape[k].stride for k in in_features)
    pooler = (
        ROIPooler(
            output_size=pooler_resolution,
            scales=pooler_scales,
            sampling_ratio=pooler_sampling_ratio,
            pooler_type=pooler_type,
        )
        if pooler_type
        else None
    )
    return {
        "vgd_roi_in_features": in_features,
        "vgd_roi_pooler": pooler,
        "vgd_roi_pooler_type": pooler_type,
        "vgd_roi_c": in_channels,
        "vgd_roi_grid_K": pooler_resolution,
    }


def init_amodal_mask_head_cfg(cfg, input_shape):
    if not cfg.MODEL.MASK_ON:
        return {}
    if not hasattr(cfg.MODEL, "ROI_VGD_AMODAL_MASK_HEAD"):
        return {}
    if hasattr(cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD, "ENABLED") and (
        not getattr(cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD, "ENABLED")
    ):
        return {}

    in_features = cfg.MODEL.ROI_HEADS.IN_FEATURES
    pooler_resolution = cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD.POOLER_RESOLUTION
    pooler_scales = tuple(1.0 / input_shape[k].stride for k in in_features)
    sampling_ratio = cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD.POOLER_SAMPLING_RATIO
    pooler_type = cfg.MODEL.ROI_VGD_AMODAL_MASK_HEAD.POOLER_TYPE

    amodal_fusion_c = 256
    use_sdf = True
    use_coarse = True
    if hasattr(cfg.MODEL, "ROI_VGD_AMODAL_FUSION"):
        f = cfg.MODEL.ROI_VGD_AMODAL_FUSION
        use_sdf = bool(getattr(f, "USE_SDF", True))
        use_coarse = bool(getattr(f, "USE_COARSE", True))
    # Keep SDF channels in the amodal head even when USE_SDF is False.
    # This allows feeding zeroed SDF features while preserving shape.
    n_feats = 1 + int(use_coarse)
    if n_feats == 0:
        use_sdf, use_coarse = True, True
        n_feats = 2
    in_ch = int(amodal_fusion_c * n_feats)

    ret = {"vgd_amodal_mask_in_features": in_features}
    ret["vgd_amodal_mask_pooler"] = (
        ROIPooler(
            output_size=pooler_resolution,
            scales=pooler_scales,
            sampling_ratio=sampling_ratio,
            pooler_type=pooler_type,
        )
        if pooler_type
        else None
    )
    ret["vgd_amodal_mask_pooler_type"] = str(pooler_type)

    shape = ShapeSpec(channels=in_ch, width=pooler_resolution, height=pooler_resolution)
    ret["vgd_amodal_mask_head"] = build_vgd_amodal_mask_head(cfg, shape)
    ret["amodal_use_sdf"] = use_sdf
    ret["amodal_use_coarse"] = use_coarse
    return ret


def init_invisible_mask_head_cfg(cfg, input_shape):
    del input_shape
    if not hasattr(cfg.MODEL, "ROI_VGD_INVISIBLE_MASK_HEAD"):
        return {}
    if hasattr(cfg.MODEL.ROI_VGD_INVISIBLE_MASK_HEAD, "ENABLED") and (
        not getattr(cfg.MODEL.ROI_VGD_INVISIBLE_MASK_HEAD, "ENABLED")
    ):
        return {}

    if hasattr(cfg.MODEL.ROI_VGD_INVISIBLE_MASK_HEAD, "POOLER_RESOLUTION"):
        K = int(getattr(cfg.MODEL.ROI_VGD_INVISIBLE_MASK_HEAD, "POOLER_RESOLUTION"))
    elif hasattr(cfg.MODEL, "ROI_VGD_VISIBLE_MASK_HEAD"):
        K = int(getattr(cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD, "POOLER_RESOLUTION"))
    else:
        K = 14

    shape = ShapeSpec(channels=512, width=K, height=K)
    return {"vgd_invisible_mask_head": build_vgd_invisible_mask_head(cfg, shape)}


def build_vgd_roi_heads_from_config(cls, cfg, input_shape, ret):
    ret["train_on_pred_boxes"] = cfg.MODEL.ROI_BOX_HEAD.TRAIN_ON_PRED_BOXES
    ret.update(cls._init_box_head(cfg, input_shape))
    ret.update(cls._init_coarse_mask_head(cfg, input_shape))
    ret.update(cls._init_visible_mask_head(cfg, input_shape))
    ret.update(init_vgd_roi_condition_cfg(cfg, input_shape))
    ret.update(cls._init_amodal_mask_head(cfg, input_shape))
    ret.update(cls._init_invisible_mask_head(cfg, input_shape))

    ret["vgd_coarse_enabled"] = bool(getattr(getattr(cfg.MODEL, "ROI_VGD_COARSE_MASK_HEAD", object()), "ENABLED", True))
    ret["vgd_visible_enabled"] = bool(getattr(getattr(cfg.MODEL, "ROI_VGD_VISIBLE_MASK_HEAD", object()), "ENABLED", True))
    ret["vgd_invisible_enabled"] = bool(getattr(getattr(cfg.MODEL, "ROI_VGD_INVISIBLE_MASK_HEAD", object()), "ENABLED", True))
    ret["vgd_amodal_enabled"] = bool(getattr(getattr(cfg.MODEL, "ROI_VGD_AMODAL_MASK_HEAD", object()), "ENABLED", True))
    vae_cfg = getattr(cfg.MODEL, "ROI_VGD_VAE", object())
    ret["vgd_vae_enabled"] = bool(getattr(vae_cfg, "ENABLED", True))
    ret["sdf_rec_reduction"] = str(getattr(vae_cfg, "REC_REDUCTION", "mean")).lower()
    ret["sdf_detach_for_mask_heads"] = bool(
        getattr(vae_cfg, "DETACH_SDF_FOR_MASK_HEADS", False)
    )
    ret["vgd_coarse_inner_fusion_enabled"] = bool(getattr(getattr(cfg.MODEL, "ROI_VGD_FUSION", object()), "COARSE_INNER_TO_VISIBLE", True))
    ret["vgd_coarse_to_invisible_fusion_enabled"] = bool(getattr(getattr(cfg.MODEL, "ROI_VGD_FUSION", object()), "COARSE_INNER_TO_INVISIBLE", False))

    if hasattr(cfg.MODEL, "ROI_VGD_SDF_QUALITY_RESCORER"):
        m = cfg.MODEL.ROI_VGD_SDF_QUALITY_RESCORER
    elif hasattr(cfg.MODEL, "ROI_VGD_MASK_SCORE"):
        # Backward compatibility for older configs.
        m = cfg.MODEL.ROI_VGD_MASK_SCORE
    else:
        m = None

    if m is not None:
        ret["vgd_quality_rescorer_enabled"] = bool(getattr(m, "ENABLED", False))
        ret["vgd_quality_rescorer_loss_weight"] = float(getattr(m, "LOSS_WEIGHT", 1.0))
        ret["vgd_quality_rescorer_thresh"] = float(
            getattr(m, "QUALITY_SCORE_THRESH", getattr(m, "SCORE_THRESH_TEST", 0.5))
        )
        ret["vgd_quality_rescorer_min_thresh"] = float(
            getattr(
                m,
                "MIN_QUALITY_THRESH",
                getattr(m, "MIN_QUALITY_THRESH_TEST", getattr(m, "MIN_MASK_SCORE_THRESH_TEST", 0.0)),
            )
        )
        ret["vgd_quality_rescorer_raw_score_after_filter"] = bool(
            getattr(m, "RAW_SCORE_AFTER_FILTER", False)
        )
        ret["vgd_quality_rescorer_mask_type"] = str(getattr(m, "MASK_TYPE", "amodal"))
        ret["vgd_quality_rescorer_conv_dim"] = int(getattr(m, "CONV_DIM", 8))
        ret["vgd_quality_rescorer_sdf_scale"] = float(getattr(m, "SDF_SCALE", 4.0))
        ret["vgd_quality_rescorer_sdf_target_mode"] = str(getattr(m, "SDF_TARGET_MODE", "soft_inside"))
        ret["vgd_quality_rescorer_iou_loss_weight"] = float(getattr(m, "IOU_LOSS_WEIGHT", 1.0))
        ret["vgd_quality_rescorer_sdf_loss_weight"] = float(getattr(m, "SDF_LOSS_WEIGHT", 1.0))
        ret["vgd_quality_rescorer_negative_loss_weight"] = float(getattr(m, "NEGATIVE_LOSS_WEIGHT", 0.2))
        ret["vgd_quality_rescorer_negative_iou_thresh"] = float(getattr(m, "NEGATIVE_IOU_THRESH", 0.5))
        ret["vgd_quality_rescorer_negative_bg_ratio"] = float(getattr(m, "NEGATIVE_BG_RATIO", 1.0))
        ret["vgd_quality_rescorer_hard_negative_ratio"] = float(getattr(m, "HARD_NEGATIVE_RATIO", 0.5))
        ret["vgd_quality_rescorer_hard_negative_iou_floor"] = float(getattr(m, "HARD_NEGATIVE_IOU_FLOOR", 0.1))
        ret["vgd_quality_rescorer_zero_iou_ratio"] = float(getattr(m, "ZERO_IOU_RATIO", 0.0))
        ret["vgd_quality_rescorer_zero_iou_eps"] = float(getattr(m, "ZERO_IOU_EPS", 1e-3))
        ret["vgd_quality_rescorer_post_nms_enabled"] = bool(getattr(m, "POST_NMS_ENABLED", True))
        ret["vgd_quality_rescorer_post_nms_thresh"] = float(
            getattr(m, "POST_NMS_THRESH", getattr(cfg.MODEL.ROI_HEADS, "NMS_THRESH_TEST", 0.5))
        )
        ret["vgd_quality_rescorer_post_nms_class_agnostic"] = bool(
            getattr(m, "POST_NMS_CLASS_AGNOSTIC", False)
        )
        ret["vgd_quality_rescorer_quality_fuse_mode"] = str(getattr(m, "QUALITY_FUSE_MODE", "blend"))
        ret["vgd_quality_rescorer_quality_fuse_alpha"] = float(getattr(m, "QUALITY_FUSE_ALPHA", 0.5))
        ret["vgd_quality_rescorer_quality_fuse_power"] = float(getattr(m, "QUALITY_FUSE_POWER", 1.0))
        ret["vgd_quality_rescorer_fuse_mode"] = str(getattr(m, "FUSE_MODE", "blend"))
        ret["vgd_quality_rescorer_fuse_alpha"] = float(getattr(m, "FUSE_ALPHA", 0.35))
        ret["vgd_quality_rescorer_fuse_power"] = float(getattr(m, "FUSE_POWER", 1.0))
        ret["vgd_quality_rescorer_rescue_topk"] = int(getattr(m, "RESCUE_TOPK", 0))
    else:
        ret["vgd_quality_rescorer_enabled"] = False
        ret["vgd_quality_rescorer_loss_weight"] = 1.0
        ret["vgd_quality_rescorer_thresh"] = 0.5
        ret["vgd_quality_rescorer_min_thresh"] = 0.0
        ret["vgd_quality_rescorer_raw_score_after_filter"] = False
        ret["vgd_quality_rescorer_mask_type"] = "amodal"
        ret["vgd_quality_rescorer_conv_dim"] = 8
        ret["vgd_quality_rescorer_sdf_scale"] = 4.0
        ret["vgd_quality_rescorer_sdf_target_mode"] = "soft_inside"
        ret["vgd_quality_rescorer_iou_loss_weight"] = 1.0
        ret["vgd_quality_rescorer_sdf_loss_weight"] = 1.0
        ret["vgd_quality_rescorer_negative_loss_weight"] = 0.2
        ret["vgd_quality_rescorer_negative_iou_thresh"] = 0.5
        ret["vgd_quality_rescorer_negative_bg_ratio"] = 1.0
        ret["vgd_quality_rescorer_hard_negative_ratio"] = 0.5
        ret["vgd_quality_rescorer_hard_negative_iou_floor"] = 0.1
        ret["vgd_quality_rescorer_zero_iou_ratio"] = 0.0
        ret["vgd_quality_rescorer_zero_iou_eps"] = 1e-3
        ret["vgd_quality_rescorer_post_nms_enabled"] = True
        ret["vgd_quality_rescorer_post_nms_thresh"] = float(getattr(cfg.MODEL.ROI_HEADS, "NMS_THRESH_TEST", 0.5))
        ret["vgd_quality_rescorer_post_nms_class_agnostic"] = False
        ret["vgd_quality_rescorer_quality_fuse_mode"] = "blend"
        ret["vgd_quality_rescorer_quality_fuse_alpha"] = 0.5
        ret["vgd_quality_rescorer_quality_fuse_power"] = 1.0
        ret["vgd_quality_rescorer_fuse_mode"] = "blend"
        ret["vgd_quality_rescorer_fuse_alpha"] = 0.35
        ret["vgd_quality_rescorer_fuse_power"] = 1.0
        ret["vgd_quality_rescorer_rescue_topk"] = 0

    if hasattr(cfg.MODEL, "ROI_VGD_VISIBLE_MASK_HEAD"):
        vis_in_features = cfg.MODEL.ROI_HEADS.IN_FEATURES
        visible_c = [input_shape[f].channels for f in vis_in_features][0]
        K = cfg.MODEL.ROI_VGD_VISIBLE_MASK_HEAD.POOLER_RESOLUTION
        ret["vgd_visible_c"] = int(visible_c)
        ret["roi_grid_K"] = int(K if isinstance(K, int) else K)
    else:
        ret["vgd_visible_c"] = None
        ret["roi_grid_K"] = None

    if not ret["vgd_visible_enabled"] and ret.get("vgd_roi_grid_K") is not None:
        ret["roi_grid_K"] = int(ret["vgd_roi_grid_K"])

    if hasattr(cfg.MODEL, "ROI_VGD_SDF_MIXING"):
        ret["sdf_mixing_enabled"] = bool(getattr(cfg.MODEL.ROI_VGD_SDF_MIXING, "ENABLED", False))
        ret["sdf_mixing_start_iter"] = int(getattr(cfg.MODEL.ROI_VGD_SDF_MIXING, "START_ITER", 10000))
        ret["sdf_mixing_end_iter"] = int(getattr(cfg.MODEL.ROI_VGD_SDF_MIXING, "END_ITER", 50000))
        ret["sdf_mixing_mode"] = str(getattr(cfg.MODEL.ROI_VGD_SDF_MIXING, "MIXING_MODE", "linear"))
    else:
        ret["sdf_mixing_enabled"] = False
        ret["sdf_mixing_start_iter"] = 10000
        ret["sdf_mixing_end_iter"] = 50000
        ret["sdf_mixing_mode"] = "linear"

    if hasattr(cfg.MODEL, "ROI_VGD_EMA"):
        ret["vgd_coarse_ema_enabled"] = bool(getattr(cfg.MODEL.ROI_VGD_EMA, "ENABLED", False))
        ret["vgd_coarse_ema_factor"] = int(getattr(cfg.MODEL.ROI_VGD_EMA, "FACTOR", 32))
        if ret["vgd_coarse_ema_enabled"] and "vgd_coarse_mask_in_features" in ret:
            coarse_in_features = ret["vgd_coarse_mask_in_features"]
            coarse_in_channels = [input_shape[f].channels for f in coarse_in_features][0]
            ret["vgd_coarse_ema_in_channels"] = int(coarse_in_channels)
    else:
        ret["vgd_coarse_ema_enabled"] = False
        ret["vgd_coarse_ema_factor"] = 32
        ret["vgd_coarse_ema_in_channels"] = 256

    if hasattr(cfg.MODEL, "ROI_VGD_CBAM"):
        ret["vgd_coarse_cbam_enabled"] = bool(getattr(cfg.MODEL.ROI_VGD_CBAM, "ENABLED", False))
        ret["vgd_coarse_cbam_ratio"] = int(getattr(cfg.MODEL.ROI_VGD_CBAM, "RATIO", 16))
        ret["vgd_coarse_cbam_kernel_size"] = int(getattr(cfg.MODEL.ROI_VGD_CBAM, "KERNEL_SIZE", 7))
        if ret["vgd_coarse_cbam_enabled"] and "vgd_coarse_mask_in_features" in ret:
            coarse_in_features = ret["vgd_coarse_mask_in_features"]
            coarse_in_channels = [input_shape[f].channels for f in coarse_in_features][0]
            ret["vgd_coarse_cbam_in_channels"] = int(coarse_in_channels)
    else:
        ret["vgd_coarse_cbam_enabled"] = False
        ret["vgd_coarse_cbam_ratio"] = 16
        ret["vgd_coarse_cbam_kernel_size"] = 7
        ret["vgd_coarse_cbam_in_channels"] = 256

    if ret["vgd_coarse_ema_enabled"]:
        ret["vgd_coarse_cbam_enabled"] = False

    if hasattr(cfg.MODEL, "ROI_VGD_MULTI_TASK"):
        mt = cfg.MODEL.ROI_VGD_MULTI_TASK
        ret["vgd_multi_task_enabled"] = bool(getattr(mt, "ENABLED", False))
        ret["vgd_multi_task_quality_aware_enabled"] = bool(getattr(mt, "QUALITY_AWARE_ENABLED", False))
        ret["vgd_multi_task_quality_gamma_init"] = float(getattr(mt, "QUALITY_GAMMA_INIT", 0.0))
        ret["vgd_multi_task_prior_reg_weight"] = float(getattr(mt, "PRIOR_REG_WEIGHT", 0.0))
        ret["vgd_multi_task_prior_init"] = float(getattr(mt, "PRIOR_INIT", 0.0))
    else:
        ret["vgd_multi_task_enabled"] = False
        ret["vgd_multi_task_quality_aware_enabled"] = False
        ret["vgd_multi_task_quality_gamma_init"] = 0.0
        ret["vgd_multi_task_prior_reg_weight"] = 0.0
        ret["vgd_multi_task_prior_init"] = 0.0

    if hasattr(cfg.MODEL, "ROI_VGD_AMODAL_CONSISTENCY"):
        c = cfg.MODEL.ROI_VGD_AMODAL_CONSISTENCY
        ret["amodal_union_inference"] = bool(getattr(c, "UNION_INFERENCE", False))
        ret["amodal_consistency_enabled"] = bool(getattr(c, "ENABLED", False))
        ret["amodal_consistency_w_visible"] = float(getattr(c, "W_VISIBLE", 0.0))
        ret["amodal_consistency_w_invisible"] = float(getattr(c, "W_INVISIBLE", 0.0))
    else:
        ret["amodal_union_inference"] = False
        ret["amodal_consistency_enabled"] = False
        ret["amodal_consistency_w_visible"] = 0.0
        ret["amodal_consistency_w_invisible"] = 0.0

    if hasattr(cfg.MODEL, "ROI_VGD_AMODAL_FUSION"):
        f = cfg.MODEL.ROI_VGD_AMODAL_FUSION
        ret["amodal_use_sdf"] = bool(getattr(f, "USE_SDF", True))
        ret["amodal_use_coarse"] = bool(getattr(f, "USE_COARSE", True))
    else:
        ret["amodal_use_sdf"] = True
        ret["amodal_use_coarse"] = True

    ret["vis_period"] = int(getattr(cfg, "VIS_PERIOD", 0))
    return ret
