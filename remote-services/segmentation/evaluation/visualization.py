import os

import cv2
import numpy as np
import torch
from detectron2.data import DatasetCatalog, MetadataCatalog
from detectron2.engine import DefaultPredictor
from detectron2.modeling.postprocessing import detector_postprocess
from detectron2.structures import Instances
from detectron2.utils.visualizer import ColorMode, Visualizer

from evaluation.vis_utils import (
    EdgeConsistencyFilter,
    class_agnostic_nms_instances,
    draw_axis_aligned_boxes_with_scores,
    get_rpn_instances,
    make_boxes_only_instances,
    pad_row_to_width,
)


def _overlay_roi_prob_masks(image_bgr, instances_cpu, field_name, color_bgr, alpha=0.45):
    """Overlay per-instance ROI probability masks on the image using predicted boxes."""
    out = image_bgr.copy()
    if (instances_cpu is None) or (len(instances_cpu) == 0):
        return out
    if (not instances_cpu.has(field_name)) or (not instances_cpu.has("pred_boxes")):
        return out

    boxes = instances_cpu.pred_boxes.tensor.numpy().astype(np.int32)
    masks = instances_cpu.get(field_name).numpy()
    if masks.ndim == 4 and masks.shape[1] == 1:
        masks = masks[:, 0]
    if masks.ndim != 3:
        return out

    n = min(len(boxes), masks.shape[0])
    for k in range(n):
        x1, y1, x2, y2 = boxes[k]
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(out.shape[1] - 1, x2)
        y2 = min(out.shape[0] - 1, y2)
        if x2 <= x1 or y2 <= y1:
            continue

        m = masks[k].astype(np.float32)
        m = cv2.resize(m, (x2 - x1, y2 - y1), interpolation=cv2.INTER_LINEAR)
        m = np.clip(m, 0.0, 1.0)
        m3 = m[..., None]

        roi = out[y1:y2, x1:x2, :].astype(np.float32)
        color = np.array(color_bgr, dtype=np.float32).reshape(1, 1, 3)
        blend = roi * (1.0 - alpha * m3) + color * (alpha * m3)
        out[y1:y2, x1:x2, :] = np.clip(blend, 0.0, 255.0).astype(np.uint8)

    return out


def _pick_primary_mask_field(instances_cpu):
    for field in ["pred_amodal_masks", "pred_masks", "pred_visible_masks"]:
        if instances_cpu.has(field):
            return field
    return None


def _overlay_heatmap(image_bgr, heatmap, alpha=0.55, colormap=cv2.COLORMAP_JET):
    out = image_bgr.copy()
    if heatmap is None:
        return out
    if heatmap.max() <= 1e-6:
        return out
    heat = heatmap.astype(np.float32)
    heat = heat / max(float(heat.max()), 1e-6)
    heat_u8 = np.clip(heat * 255.0, 0.0, 255.0).astype(np.uint8)
    heat_color = cv2.applyColorMap(heat_u8, colormap)
    blended = out.astype(np.float32) * (1.0 - alpha) + heat_color.astype(np.float32) * alpha
    return np.clip(blended, 0.0, 255.0).astype(np.uint8)


def _robust_normalize_heatmap(heatmap, eps=1e-6):
    if heatmap is None:
        return None
    h = np.clip(heatmap.astype(np.float32), 0.0, None)
    if h.max() <= eps:
        return h
    hi = float(np.percentile(h, 99.0))
    if hi <= eps:
        hi = float(h.max())
    h = np.clip(h / max(hi, eps), 0.0, 1.0)
    return h.astype(np.float32)


def _denoise_probability_heatmap(heatmap, prob_floor=0.20, min_area=40):
    """
    Suppress low-confidence noise and tiny isolated blobs in probability heatmaps.
    """
    if heatmap is None:
        return None
    h = np.clip(heatmap.astype(np.float32), 0.0, 1.0)
    if h.max() <= 1e-6:
        return h

    # 1) drop weak responses
    h = np.where(h >= float(prob_floor), h, 0.0).astype(np.float32)
    if h.max() <= 1e-6:
        return h

    # 2) remove tiny connected components (speckles/outliers)
    bin_mask = (h > 0).astype(np.uint8)
    n_labels, labels, stats, _ = cv2.connectedComponentsWithStats(bin_mask, connectivity=8)
    keep = np.zeros_like(bin_mask)
    for k in range(1, n_labels):
        area = int(stats[k, cv2.CC_STAT_AREA])
        if area >= int(min_area):
            keep[labels == k] = 1
    h = h * keep.astype(np.float32)
    return h


def _enhance_heatmap_contrast(heatmap, fg_floor=0.08, gamma=0.75):
    """
    Enhance color variation in foreground regions to avoid mask-like monotone panels.
    """
    if heatmap is None:
        return None
    h = np.clip(heatmap.astype(np.float32), 0.0, 1.0)
    if h.max() <= 1e-6:
        return h

    fg = h > float(fg_floor)
    if np.any(fg):
        lo = float(np.percentile(h[fg], 5.0))
        hi = float(np.percentile(h[fg], 99.0))
        if hi > lo + 1e-6:
            h = np.clip((h - lo) / (hi - lo), 0.0, 1.0)

    h = np.power(h, float(gamma))
    blur = cv2.GaussianBlur(h, (0, 0), 1.1)
    h = np.clip(1.20 * h - 0.20 * blur, 0.0, 1.0)
    return h.astype(np.float32)


def _build_mask_heatmap(instances_cpu, mask_field, image_shape, aggregate="max"):
    if (instances_cpu is None) or (len(instances_cpu) == 0):
        return np.zeros(image_shape[:2], dtype=np.float32)
    if (not instances_cpu.has(mask_field)) or (not instances_cpu.has("pred_boxes")):
        return np.zeros(image_shape[:2], dtype=np.float32)

    h_img, w_img = image_shape[:2]
    boxes = instances_cpu.pred_boxes.tensor.numpy().astype(np.int32)
    masks = instances_cpu.get(mask_field).numpy()
    if masks.ndim == 4 and masks.shape[1] == 1:
        masks = masks[:, 0]
    if masks.ndim != 3:
        return np.zeros(image_shape[:2], dtype=np.float32)

    heat = np.zeros((h_img, w_img), dtype=np.float32)
    n = min(len(boxes), masks.shape[0])

    agg = str(aggregate).lower()
    if masks.shape[-2:] == (h_img, w_img):
        for k in range(n):
            m = np.clip(masks[k].astype(np.float32), 0.0, 1.0)
            if agg == "sum":
                heat = heat + m
            else:
                heat = np.maximum(heat, m)
        return heat

    for k in range(n):
        x1, y1, x2, y2 = boxes[k]
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(w_img - 1, x2)
        y2 = min(h_img - 1, y2)
        if x2 <= x1 or y2 <= y1:
            continue
        m = masks[k].astype(np.float32)
        m = cv2.resize(m, (x2 - x1, y2 - y1), interpolation=cv2.INTER_LINEAR)
        m = np.clip(m, 0.0, 1.0)
        if agg == "sum":
            heat[y1:y2, x1:x2] = heat[y1:y2, x1:x2] + m
        else:
            heat[y1:y2, x1:x2] = np.maximum(heat[y1:y2, x1:x2], m)
    return heat


def _build_quality_heatmap(instances_cpu, mask_field, image_shape):
    if (instances_cpu is None) or (len(instances_cpu) == 0):
        return np.zeros(image_shape[:2], dtype=np.float32)
    if (not instances_cpu.has(mask_field)) or (not instances_cpu.has("pred_boxes")):
        return np.zeros(image_shape[:2], dtype=np.float32)

    score_field = None
    for field in ["pred_quality_scores", "pred_quality_iou_scores", "scores"]:
        if instances_cpu.has(field):
            score_field = field
            break
    if score_field is None:
        return np.zeros(image_shape[:2], dtype=np.float32)

    h_img, w_img = image_shape[:2]
    boxes = instances_cpu.pred_boxes.tensor.numpy().astype(np.int32)
    masks = instances_cpu.get(mask_field).numpy()
    scores = instances_cpu.get(score_field).numpy().astype(np.float32)
    if masks.ndim == 4 and masks.shape[1] == 1:
        masks = masks[:, 0]
    if masks.ndim != 3:
        return np.zeros(image_shape[:2], dtype=np.float32)

    heat = np.zeros((h_img, w_img), dtype=np.float32)
    n = min(len(boxes), masks.shape[0], scores.shape[0])

    if masks.shape[-2:] == (h_img, w_img):
        for k in range(n):
            m = np.clip(masks[k].astype(np.float32), 0.0, 1.0)
            heat = np.maximum(heat, m * float(scores[k]))
        return heat

    for k in range(n):
        x1, y1, x2, y2 = boxes[k]
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(w_img - 1, x2)
        y2 = min(h_img - 1, y2)
        if x2 <= x1 or y2 <= y1:
            continue
        m = masks[k].astype(np.float32)
        m = cv2.resize(m, (x2 - x1, y2 - y1), interpolation=cv2.INTER_LINEAR)
        m = np.clip(m, 0.0, 1.0)
        heat[y1:y2, x1:x2] = np.maximum(heat[y1:y2, x1:x2], m * float(scores[k]))
    return heat


def _build_roi_feature_heatmap(instances_cpu, feature_field, image_shape, smooth_ksize=31, smooth_sigma=0):
    if (instances_cpu is None) or (len(instances_cpu) == 0):
        return np.zeros(image_shape[:2], dtype=np.float32)
    if (not instances_cpu.has(feature_field)) or (not instances_cpu.has("pred_boxes")):
        return np.zeros(image_shape[:2], dtype=np.float32)

    h_img, w_img = image_shape[:2]
    boxes = instances_cpu.pred_boxes.tensor.numpy().astype(np.int32)
    feats = instances_cpu.get(feature_field).numpy()
    if feats.ndim != 4:
        return np.zeros(image_shape[:2], dtype=np.float32)

    heat = np.zeros((h_img, w_img), dtype=np.float32)
    n = min(len(boxes), feats.shape[0])
    for k in range(n):
        x1, y1, x2, y2 = boxes[k]
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(w_img - 1, x2)
        y2 = min(h_img - 1, y2)
        if x2 <= x1 or y2 <= y1:
            continue
        f = feats[k].astype(np.float32)
        f = f.mean(axis=0)
        f = cv2.resize(f, (x2 - x1, y2 - y1), interpolation=cv2.INTER_LINEAR)
        f = f - float(f.min())
        denom = float(f.max()) if float(f.max()) > 1e-6 else 1.0
        f = f / denom
        heat[y1:y2, x1:x2] = np.maximum(heat[y1:y2, x1:x2], f)
    # Smooth to obtain a global-looking map instead of sparse ROI patches.
    if smooth_ksize and smooth_ksize > 1:
        k = int(smooth_ksize)
        if k % 2 == 0:
            k += 1
        heat = cv2.GaussianBlur(heat, (k, k), smooth_sigma)
    heat = heat - float(heat.min())
    denom = float(heat.max()) if float(heat.max()) > 1e-6 else 1.0
    return (heat / denom).astype(np.float32)


def _build_branch_cam_like_heatmap(
    instances_cpu,
    mask_field,
    feature_field,
    image_shape,
    feature_weight=0.70,
):
    """
    Build a CAM-like branch heatmap:
    heat = (1-w) * prob + w * (prob * feature_energy)
    This keeps region semantics while adding intra-region variation.
    """
    prob_heat = _build_mask_heatmap(instances_cpu, mask_field, image_shape, aggregate="sum")
    prob_heat = _robust_normalize_heatmap(prob_heat)

    if (instances_cpu is None) or (len(instances_cpu) == 0):
        return prob_heat
    if (not instances_cpu.has(feature_field)) or (not instances_cpu.has("pred_boxes")):
        return prob_heat

    h_img, w_img = image_shape[:2]
    boxes = instances_cpu.pred_boxes.tensor.numpy().astype(np.int32)
    feats = instances_cpu.get(feature_field).numpy()
    if feats.ndim != 4:
        return prob_heat

    feat_heat = np.zeros((h_img, w_img), dtype=np.float32)
    n = min(len(boxes), feats.shape[0])
    for k in range(n):
        x1, y1, x2, y2 = boxes[k]
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(w_img - 1, x2)
        y2 = min(h_img - 1, y2)
        if x2 <= x1 or y2 <= y1:
            continue

        f = feats[k].astype(np.float32)  # [C, H, W]
        # channel energy map keeps more texture than simple mask probability
        e = np.mean(np.abs(f), axis=0)
        e = cv2.resize(e, (x2 - x1, y2 - y1), interpolation=cv2.INTER_LINEAR)
        e = e - float(e.min())
        e_den = float(e.max()) if float(e.max()) > 1e-6 else 1.0
        e = e / e_den
        feat_heat[y1:y2, x1:x2] = np.maximum(feat_heat[y1:y2, x1:x2], e)

    feat_heat = _robust_normalize_heatmap(feat_heat)
    w = float(np.clip(feature_weight, 0.0, 1.0))
    cam_like = (1.0 - w) * prob_heat + w * (prob_heat * feat_heat)
    cam_like = _robust_normalize_heatmap(cam_like)
    cam_like = _enhance_heatmap_contrast(cam_like, fg_floor=0.05, gamma=0.70)
    return cam_like


def _extract_global_feature_heatmap(predictor, original_image_bgr):
    model = predictor.model
    image_in = original_image_bgr
    if predictor.input_format == "RGB":
        image_in = image_in[:, :, ::-1]

    height, width = image_in.shape[:2]
    image = predictor.aug.get_transform(image_in).apply_image(image_in)
    image = torch.as_tensor(image.astype("float32").transpose(2, 0, 1)).to(model.device)
    inputs = [{"image": image, "height": height, "width": width}]

    images = model.preprocess_image(inputs)
    features = model.backbone(images.tensor)
    if not isinstance(features, dict) or len(features) == 0:
        return np.zeros((height, width), dtype=np.float32)

    # Fuse a few highest-resolution features for a smoother global heatmap.
    candidates = []
    for k, v in features.items():
        if v is None or v.numel() == 0:
            continue
        h, w = v.shape[-2], v.shape[-1]
        area = int(h) * int(w)
        candidates.append((area, k, v))

    if not candidates:
        return np.zeros((height, width), dtype=np.float32)

    candidates.sort(key=lambda x: x[0], reverse=True)
    top_feats = candidates[:3]

    fused = np.zeros((height, width), dtype=np.float32)
    weight = 1.0 / max(len(top_feats), 1)
    for _, _, feat in top_feats:
        fmap = feat.mean(dim=1, keepdim=False)[0].detach().float().cpu().numpy()
        fmap = cv2.resize(fmap, (width, height), interpolation=cv2.INTER_LINEAR)
        fmap = fmap - float(fmap.min())
        denom = float(fmap.max()) if float(fmap.max()) > 1e-6 else 1.0
        fmap = fmap / denom
        fused = fused + (weight * fmap.astype(np.float32))

    fused = fused - float(fused.min())
    denom = float(fused.max()) if float(fused.max()) > 1e-6 else 1.0
    return (fused / denom).astype(np.float32)


def _render_segmentation_mask_only(image_bgr, instances_cpu, mask_field, alpha=0.50):
    """Render segmentation overlays only (no boxes/text) from ROI probability masks."""
    out = image_bgr.copy()
    if mask_field is None or len(instances_cpu) == 0:
        return out
    if (not instances_cpu.has(mask_field)) or (not instances_cpu.has("pred_boxes")):
        return out

    boxes = instances_cpu.pred_boxes.tensor.numpy().astype(np.int32)
    masks = instances_cpu.get(mask_field).numpy()
    if masks.ndim == 4 and masks.shape[1] == 1:
        masks = masks[:, 0]
    if masks.ndim != 3:
        return out

    h_img, w_img = out.shape[:2]
    n = min(len(boxes), masks.shape[0])
    colors = np.random.RandomState(0).randint(64, 256, size=(n, 3), dtype=np.uint8)

    # Case A: full-image masks (e.g., pred_amodal_masks after detector_postprocess).
    if masks.shape[-2:] == (h_img, w_img):
        for k in range(n):
            m = np.clip(masks[k].astype(np.float32), 0.0, 1.0)
            if m.max() <= 1e-6:
                continue
            m3 = m[..., None]
            color = colors[k].astype(np.float32).reshape(1, 1, 3)
            out_f = out.astype(np.float32)
            out_f = out_f * (1.0 - alpha * m3) + color * (alpha * m3)
            out = np.clip(out_f, 0.0, 255.0).astype(np.uint8)
        return out

    # Case B: ROI-sized masks that need to be pasted back by boxes.
    for k in range(n):
        x1, y1, x2, y2 = boxes[k]
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(out.shape[1] - 1, x2)
        y2 = min(out.shape[0] - 1, y2)
        if x2 <= x1 or y2 <= y1:
            continue

        m = masks[k].astype(np.float32)
        m = cv2.resize(m, (x2 - x1, y2 - y1), interpolation=cv2.INTER_LINEAR)
        m = np.clip(m, 0.0, 1.0)
        m3 = m[..., None]

        roi = out[y1:y2, x1:x2, :].astype(np.float32)
        color = colors[k].astype(np.float32).reshape(1, 1, 3)
        blend = roi * (1.0 - alpha * m3) + color * (alpha * m3)
        out[y1:y2, x1:x2, :] = np.clip(blend, 0.0, 255.0).astype(np.uint8)
    return out


def _render_segmentation_with_boxes(image_bgr, instances_cpu, mask_field, alpha=0.50):
    """Render segmentation overlays and detection boxes (no class text)."""
    out = _render_segmentation_mask_only(image_bgr, instances_cpu, mask_field, alpha=alpha)
    if (instances_cpu is None) or (len(instances_cpu) == 0) or (not instances_cpu.has("pred_boxes")):
        return out
    boxes = instances_cpu.pred_boxes.tensor.numpy().astype(np.int32)
    for k in range(len(boxes)):
        x1, y1, x2, y2 = boxes[k]
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(out.shape[1] - 1, x2)
        y2 = min(out.shape[0] - 1, y2)
        if x2 <= x1 or y2 <= y1:
            continue
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 0, 255), 1)
    return out


def _draw_boxes_with_score_only(image_bgr, instances_cpu, score_field="scores", class_id=0):
    out = image_bgr.copy()
    if (instances_cpu is None) or (len(instances_cpu) == 0) or (not instances_cpu.has("pred_boxes")):
        return out
    if not instances_cpu.has("pred_classes"):
        return out
    boxes = instances_cpu.pred_boxes.tensor.numpy().astype(np.int32)
    classes = instances_cpu.pred_classes.numpy().astype(np.int32)
    if instances_cpu.has(score_field):
        scores = instances_cpu.get(score_field).numpy().astype(np.float32)
    else:
        scores = np.zeros((len(boxes),), dtype=np.float32)
    n = min(len(boxes), len(scores), len(classes))
    for k in range(n):
        if int(classes[k]) != int(class_id):
            continue
        x1, y1, x2, y2 = boxes[k]
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(out.shape[1] - 1, x2)
        y2 = min(out.shape[0] - 1, y2)
        if x2 <= x1 or y2 <= y1:
            continue
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 0, 255), 1)
        txt = f"{float(scores[k]):.3f}"
        cv2.putText(out, txt, (x1, max(12, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1, cv2.LINE_AA)
    return out


def _render_segmentation_mask_with_scores(
    image_bgr,
    instances_cpu,
    mask_field,
    score_field,
    alpha=0.55,
    class_id=0,
):
    out = image_bgr.copy()
    if mask_field is None or (instances_cpu is None) or len(instances_cpu) == 0:
        return out
    if (not instances_cpu.has(mask_field)) or (not instances_cpu.has("pred_boxes")):
        return out
    if not instances_cpu.has("pred_classes"):
        return out

    boxes = instances_cpu.pred_boxes.tensor.numpy().astype(np.int32)
    classes = instances_cpu.pred_classes.numpy().astype(np.int32)
    masks = instances_cpu.get(mask_field).numpy()
    if masks.ndim == 4 and masks.shape[1] == 1:
        masks = masks[:, 0]
    if masks.ndim != 3:
        return out
    if instances_cpu.has(score_field):
        scores = instances_cpu.get(score_field).numpy().astype(np.float32)
    else:
        scores = np.zeros((len(boxes),), dtype=np.float32)

    h_img, w_img = out.shape[:2]
    n = min(len(boxes), masks.shape[0], len(classes), len(scores))
    colors = np.random.RandomState(0).randint(64, 256, size=(n, 3), dtype=np.uint8)
    for k in range(n):
        if int(classes[k]) != int(class_id):
            continue
        x1, y1, x2, y2 = boxes[k]
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(w_img - 1, x2)
        y2 = min(h_img - 1, y2)
        if x2 <= x1 or y2 <= y1:
            continue
        m = masks[k].astype(np.float32)
        if m.shape[-2:] == (h_img, w_img):
            m = np.clip(m, 0.0, 1.0)
        else:
            m = cv2.resize(m, (x2 - x1, y2 - y1), interpolation=cv2.INTER_LINEAR)
            m = np.clip(m, 0.0, 1.0)
        if m.shape[-2:] == (h_img, w_img):
            m3 = m[..., None]
            color = colors[k].astype(np.float32).reshape(1, 1, 3)
            out_f = out.astype(np.float32)
            out_f = out_f * (1.0 - alpha * m3) + color * (alpha * m3)
            out = np.clip(out_f, 0.0, 255.0).astype(np.uint8)
        else:
            m3 = m[..., None]
            roi = out[y1:y2, x1:x2, :].astype(np.float32)
            color = colors[k].astype(np.float32).reshape(1, 1, 3)
            blend = roi * (1.0 - alpha * m3) + color * (alpha * m3)
            out[y1:y2, x1:x2, :] = np.clip(blend, 0.0, 255.0).astype(np.uint8)

        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 0, 255), 1)
        txt = f"{float(scores[k]):.3f}"
        cv2.putText(out, txt, (x1, max(12, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1, cv2.LINE_AA)
    return out


def _filter_high_cls_low_quality_instances(
    instances_cpu,
    cls_thresh=0.7,
    iou_thresh=0.3,
    sdf_thresh=0.3,
):
    """
    Keep instances that satisfy: high cls score + low quality iou + low quality sdf.
    """
    if (instances_cpu is None) or (len(instances_cpu) == 0):
        return instances_cpu
    if not (instances_cpu.has("pred_quality_iou_scores") and instances_cpu.has("pred_quality_sdf_scores")):
        return instances_cpu[:0]

    if instances_cpu.has("pred_cls_scores_raw"):
        cls_scores = instances_cpu.get("pred_cls_scores_raw")
    elif instances_cpu.has("pred_cls_scores"):
        cls_scores = instances_cpu.get("pred_cls_scores")
    elif instances_cpu.has("scores"):
        cls_scores = instances_cpu.get("scores")
    else:
        return instances_cpu[:0]

    q_iou = instances_cpu.get("pred_quality_iou_scores")
    q_sdf = instances_cpu.get("pred_quality_sdf_scores")
    keep = (cls_scores >= float(cls_thresh)) & (q_iou <= float(iou_thresh)) & (q_sdf <= float(sdf_thresh))
    return instances_cpu[keep]


@torch.no_grad()
def _predict_instances_keep_aux_fields(predictor, original_image_bgr):
    """Run model inference while preserving custom instance fields from ROI heads."""
    model = predictor.model
    image_in = original_image_bgr
    if predictor.input_format == "RGB":
        image_in = image_in[:, :, ::-1]

    height, width = image_in.shape[:2]
    image = predictor.aug.get_transform(image_in).apply_image(image_in)
    image = torch.as_tensor(image.astype("float32").transpose(2, 0, 1)).to(model.device)
    inputs = [{"image": image, "height": height, "width": width}]

    images = model.preprocess_image(inputs)
    features = model.backbone(images.tensor)
    if model.proposal_generator is not None:
        proposals, _ = model.proposal_generator(images, features, None)
    else:
        raise ValueError("Visualization requires proposal_generator to be available.")

    results, _ = model.roi_heads(images, features, proposals, None)
    assert len(results) == 1
    return detector_postprocess(results[0], height, width)


def visualize_predictions(
    cfg,
    dataset_name,
    num_samples=5,
    focus_high_cls_low_quality=False,
    focus_cls_thresh=0.7,
    focus_iou_thresh=0.3,
    focus_sdf_thresh=0.3,
    instance_index=None,
):
    """
    Visualize model predictions and save a comparison grid per image.

    Args:
        cfg: detectron2 config.
        dataset_name: registered test dataset name.
        num_samples: number of samples to visualize.
    """
    predictor = DefaultPredictor(cfg)

    metadata = MetadataCatalog.get(dataset_name)
    dataset_dicts = DatasetCatalog.get(dataset_name)

    vis_dir = os.path.join(cfg.OUTPUT_DIR, "visualizations")
    os.makedirs(vis_dir, exist_ok=True)

    print(f"正在生成 {num_samples} 个样本的可视化结果...")
    if focus_high_cls_low_quality:
        print(
            "已启用筛选：仅可视化 cls高 + iou低 + sdf低 的实例 "
            f"(cls>={focus_cls_thresh:.2f}, iou<={focus_iou_thresh:.2f}, sdf<={focus_sdf_thresh:.2f})"
        )

    saved = 0
    for src_idx, d in enumerate(dataset_dicts):
        if saved >= num_samples:
            break
        im = cv2.imread(d["file_name"])
        instances_raw = _predict_instances_keep_aux_fields(predictor, im)

        v = Visualizer(
            im[:, :, ::-1],
            metadata=metadata,
            scale=1.0,
            instance_mode=ColorMode.IMAGE_BW,
        )
        instances_cpu = instances_raw.to("cpu")
        if getattr(cfg.TEST, "POST_NMS_CLASS_AGNOSTIC", False):
            nms_thresh = float(
                getattr(cfg.TEST, "POST_NMS_THRESH", getattr(cfg.MODEL.ROI_HEADS, "NMS_THRESH_TEST", 0.5))
            )
            instances_cpu = class_agnostic_nms_instances(instances_cpu, nms_thresh)
        if focus_high_cls_low_quality:
            focus_instances = _filter_high_cls_low_quality_instances(
                instances_cpu,
                cls_thresh=focus_cls_thresh,
                iou_thresh=focus_iou_thresh,
                sdf_thresh=focus_sdf_thresh,
            )
            # Focus mode only selects which images to visualize.
            # Rendering still uses all predictions in the selected image.
            if len(focus_instances) == 0:
                continue

        instances_vis = instances_cpu
        if instance_index is not None and len(instances_vis) > 0:
            try:
                idx = int(instance_index)
            except (TypeError, ValueError):
                idx = 0
            if idx < 0 or idx >= len(instances_vis):
                idx = len(instances_vis) - 1
            instances_vis = instances_vis[idx:idx + 1]

        out_mask = v.draw_instance_predictions(instances_vis).get_image()
        out_mask_bgr = out_mask[:, :, ::-1]

        primary_mask_field = _pick_primary_mask_field(instances_vis)
        out_seg_only_bgr = _render_segmentation_mask_only(im, instances_vis, primary_mask_field, alpha=0.55)
        out_seg_box_bgr = _render_segmentation_with_boxes(im, instances_vis, primary_mask_field, alpha=0.55)

        out_sdf_bgr = im.copy()
        if instances_vis.has("pred_sdf"):
            boxes = instances_vis.pred_boxes.tensor.numpy() if instances_vis.has("pred_boxes") else None
            sdf = instances_vis.get("pred_sdf").numpy()
            if boxes is not None and len(sdf) == len(boxes):
                for k in range(len(boxes)):
                    x1, y1, x2, y2 = boxes[k].astype(np.int32)
                    x1 = max(0, x1)
                    y1 = max(0, y1)
                    x2 = min(out_sdf_bgr.shape[1] - 1, x2)
                    y2 = min(out_sdf_bgr.shape[0] - 1, y2)
                    if x2 <= x1 or y2 <= y1:
                        continue
                    s = sdf[k].astype(np.float32)
                    s = cv2.resize(s, (x2 - x1, y2 - y1), interpolation=cv2.INTER_LINEAR)

                    # Visualize signed distance directly (instead of sigmoid) to avoid saturation.
                    abs_q = float(np.percentile(np.abs(s), 95.0))
                    trunc = max(abs_q, 1e-6)
                    s_clip = np.clip(s, -trunc, trunc)
                    s_norm = (s_clip / trunc + 1.0) * 0.5
                    heat = np.clip(s_norm * 255.0, 0.0, 255.0).astype(np.uint8)
                    heat_color = cv2.applyColorMap(heat, cv2.COLORMAP_TURBO)

                    # Keep a smooth signed-distance heatmap without ring overlays.

                    # Use SDF-derived soft alpha to avoid rectangular ROI box artifacts.
                    alpha_map = 1.0 / (1.0 + np.exp(-4.0 * s))
                    alpha_map = np.clip(alpha_map, 0.0, 1.0)[..., None]

                    roi = out_sdf_bgr[y1:y2, x1:x2, :].astype(np.float32)
                    alpha = 0.45
                    blended = roi * (1.0 - alpha * alpha_map) + heat_color.astype(np.float32) * (alpha * alpha_map)
                    blended = np.clip(blended, 0.0, 255.0).astype(np.uint8)
                    out_sdf_bgr[y1:y2, x1:x2, :] = blended
                    if focus_high_cls_low_quality and instances_vis.has("pred_classes"):
                        cls_k = int(instances_vis.pred_classes[k].item()) if k < len(instances_vis.pred_classes) else -1
                        if cls_k != 0:
                            continue
                        if instances_vis.has("pred_quality_sdf_scores"):
                            sdf_scores = instances_vis.get("pred_quality_sdf_scores").numpy().astype(np.float32)
                        else:
                            sdf_scores = np.zeros((len(boxes),), dtype=np.float32)
                        if k < len(sdf_scores):
                            cv2.rectangle(out_sdf_bgr, (x1, y1), (x2, y2), (0, 0, 255), 1)
                            cv2.putText(
                                out_sdf_bgr,
                                f"{float(sdf_scores[k]):.3f}",
                                (x1, max(12, y1 - 4)),
                                cv2.FONT_HERSHEY_SIMPLEX,
                                0.45,
                                (0, 0, 255),
                                1,
                                cv2.LINE_AA,
                            )

        # Visible/Invisible mask overlays for branch-specific qualitative inspection.
        out_visible_bgr = _overlay_roi_prob_masks(
            im,
            instances_vis,
            field_name="pred_visible_masks",
            color_bgr=(60, 220, 60),
            alpha=0.50,
        )
        out_invisible_bgr = _overlay_roi_prob_masks(
            im,
            instances_vis,
            field_name="pred_invisible_masks",
            color_bgr=(60, 60, 240),
            alpha=0.50,
        )

        rpn_inst = get_rpn_instances(predictor, im, topk=200).to("cpu")
        v_rpn = Visualizer(im[:, :, ::-1], metadata=metadata, scale=1.0, instance_mode=ColorMode.IMAGE_BW)
        out_rpn_bgr = v_rpn.draw_instance_predictions(rpn_inst).get_image()[:, :, ::-1]

        # 提取并保留所有分数相关字段
        boxes_only = Instances(instances_vis.image_size)
        boxes_only.set("pred_boxes", instances_vis.pred_boxes)
        if instances_vis.has("scores"):
            boxes_only.set("scores", instances_vis.scores)
        
        # 将所有打分头的预测分数透传给可视化函数
        for field in [
            "pred_quality_iou_scores",
            "pred_quality_sdf_scores",
            "pred_quality_scores",
            "pred_cls_scores",
            "pred_cls_scores_raw",
        ]:
            if instances_vis.has(field):
                boxes_only.set(field, instances_vis.get(field))

        out_box_bgr = draw_axis_aligned_boxes_with_scores(im, boxes_only)

        edge_filter = EdgeConsistencyFilter(iou_low=1, edge_hard=0.1, edge_band=5)
        filtered = edge_filter.filter(instances_vis)
        v2 = Visualizer(im[:, :, ::-1], metadata=metadata, scale=1.0, instance_mode=ColorMode.IMAGE_BW)
        out_mask_f = v2.draw_instance_predictions(filtered).get_image()[:, :, ::-1]

        if focus_high_cls_low_quality:
            cls_field = "pred_cls_scores_raw" if instances_vis.has("pred_cls_scores_raw") else "scores"
            out_det_box_only_bgr = _draw_boxes_with_score_only(
                im,
                instances_vis,
                score_field=cls_field,
                class_id=0,
            )
            seg_score_field = "pred_quality_iou_scores" if instances_vis.has("pred_quality_iou_scores") else "scores"
            out_seg_only_bgr = _render_segmentation_mask_with_scores(
                im,
                instances_vis,
                primary_mask_field,
                seg_score_field,
                alpha=0.55,
                class_id=0,
            )
            row_top = cv2.hconcat([im, out_det_box_only_bgr, out_box_bgr, out_seg_box_bgr])
            row_bottom = cv2.hconcat([out_seg_only_bgr, out_visible_bgr, out_invisible_bgr, out_sdf_bgr])
        else:
            row_top = cv2.hconcat([im, out_rpn_bgr, out_box_bgr, out_seg_box_bgr])
            row_bottom = cv2.hconcat([out_seg_only_bgr, out_visible_bgr, out_invisible_bgr, out_sdf_bgr])

        target_w = max(row_top.shape[1], row_bottom.shape[1])
        row_top = pad_row_to_width(row_top, target_w)
        row_bottom = pad_row_to_width(row_bottom, target_w)
        if row_bottom.dtype != row_top.dtype:
            row_bottom = row_bottom.astype(row_top.dtype, copy=False)

        grid_img = cv2.vconcat([row_top, row_bottom])
        result_path = os.path.join(vis_dir, f"prediction_{saved}.jpg")
        cv2.imwrite(result_path, grid_img)
        print(f"已保存可视化结果到: {result_path}")
        saved += 1
    if focus_high_cls_low_quality and saved == 0:
        print(
            "筛选后未命中任何实例：当前阈值下不存在 cls高 + iou低 + sdf低 的目标。"
        )


def visualize_heatmap_panels(cfg, dataset_name, num_samples=10):
    """
    Visualize attention, occlusion, quality, and SDF heatmaps in a single vertical panel.

    Args:
        cfg: detectron2 config.
        dataset_name: registered test dataset name.
        num_samples: number of samples to visualize.
    """
    predictor = DefaultPredictor(cfg)

    metadata = MetadataCatalog.get(dataset_name)
    dataset_dicts = DatasetCatalog.get(dataset_name)

    vis_dir = os.path.join(cfg.OUTPUT_DIR, "visualizations_heatmap")
    os.makedirs(vis_dir, exist_ok=True)

    print(f"正在生成 {num_samples} 个样本的热力图可视化结果...")

    for i, d in enumerate(dataset_dicts[:num_samples]):
        im = cv2.imread(d["file_name"])
        instances_raw = _predict_instances_keep_aux_fields(predictor, im)

        instances_cpu = instances_raw.to("cpu")
        if getattr(cfg.TEST, "POST_NMS_CLASS_AGNOSTIC", False):
            nms_thresh = float(
                getattr(cfg.TEST, "POST_NMS_THRESH", getattr(cfg.MODEL.ROI_HEADS, "NMS_THRESH_TEST", 0.5))
            )
            instances_cpu = class_agnostic_nms_instances(instances_cpu, nms_thresh)

        primary_mask_field = _pick_primary_mask_field(instances_cpu)

        # 1) Model attention: primary mask heatmap.
        attn_heat = _build_mask_heatmap(instances_cpu, primary_mask_field, im.shape)
        attn_bgr = _overlay_heatmap(im, attn_heat, alpha=0.55, colormap=cv2.COLORMAP_JET)

        # 2) Global feature heatmap from the backbone.
        global_heat = _extract_global_feature_heatmap(predictor, im)
        global_bgr = _overlay_heatmap(im, global_heat, alpha=0.55, colormap=cv2.COLORMAP_JET)

        # 3) Amodal fusion feature heatmap.
        amodal_fuse_heat = _build_roi_feature_heatmap(instances_cpu, "pred_amodal_fused", im.shape)
        amodal_fuse_bgr = _overlay_heatmap(im, amodal_fuse_heat, alpha=0.55, colormap=cv2.COLORMAP_JET)

        # 4) Visible branch: CAM-like visualization (probability + feature energy).
        vis_mask_heat = _build_branch_cam_like_heatmap(
            instances_cpu,
            mask_field="pred_visible_masks",
            feature_field="pred_visible_fused",
            image_shape=im.shape,
            feature_weight=0.70,
        )
        vis_mask_bgr = _overlay_heatmap(im, vis_mask_heat, alpha=0.55, colormap=cv2.COLORMAP_JET)

        # 5) Invisible branch: CAM-like visualization (probability + feature energy).
        inv_mask_heat = _build_branch_cam_like_heatmap(
            instances_cpu,
            mask_field="pred_invisible_masks",
            feature_field="pred_invisible_fused",
            image_shape=im.shape,
            feature_weight=0.70,
        )
        # Invisible branch often has low-probability responses on non-occluded objects.
        # Denoise before normalization to avoid amplifying speckles.
        inv_mask_heat = _denoise_probability_heatmap(inv_mask_heat, prob_floor=0.25, min_area=50)
        inv_mask_heat = _robust_normalize_heatmap(inv_mask_heat)
        inv_mask_bgr = _overlay_heatmap(im, inv_mask_heat, alpha=0.55, colormap=cv2.COLORMAP_JET)

        # 6) Quality scores: mask-weighted quality heatmap.
        qual_heat = _build_quality_heatmap(instances_cpu, primary_mask_field, im.shape)
        qual_bgr = _overlay_heatmap(im, qual_heat, alpha=0.55, colormap=cv2.COLORMAP_JET)

        # 7) SDF prior: signed-distance overlay.
        sdf_bgr = im.copy()
        if instances_cpu.has("pred_sdf") and instances_cpu.has("pred_boxes"):
            boxes = instances_cpu.pred_boxes.tensor.numpy()
            sdf = instances_cpu.get("pred_sdf").numpy()
            if len(sdf) == len(boxes):
                h_img, w_img = sdf_bgr.shape[:2]
                heat_acc = np.zeros((h_img, w_img, 3), dtype=np.float32)
                alpha_acc = np.zeros((h_img, w_img, 1), dtype=np.float32)
                for k in range(len(boxes)):
                    x1, y1, x2, y2 = boxes[k].astype(np.int32)
                    x1 = max(0, x1)
                    y1 = max(0, y1)
                    x2 = min(w_img - 1, x2)
                    y2 = min(h_img - 1, y2)
                    if x2 <= x1 or y2 <= y1:
                        continue
                    s = sdf[k].astype(np.float32)
                    s = cv2.resize(s, (x2 - x1, y2 - y1), interpolation=cv2.INTER_LINEAR)
                    abs_q = float(np.percentile(np.abs(s), 95.0))
                    trunc = max(abs_q, 1e-6)
                    s_clip = np.clip(s, -trunc, trunc)
                    s_norm = (s_clip / trunc + 1.0) * 0.5
                    heat = np.clip(s_norm * 255.0, 0.0, 255.0).astype(np.uint8)
                    heat_color = cv2.applyColorMap(heat, cv2.COLORMAP_TURBO).astype(np.float32)
                    alpha_map = 1.0 / (1.0 + np.exp(-4.0 * s))
                    alpha_map = np.clip(alpha_map, 0.0, 1.0)[..., None]

                    heat_acc[y1:y2, x1:x2, :] += heat_color * alpha_map
                    alpha_acc[y1:y2, x1:x2, :] += alpha_map

                alpha = 0.45
                # Smooth weighted fusion to reduce harsh overlap artifacts.
                # Keep overlap slightly stronger, but avoid abrupt block-like saturation.
                heat_avg = heat_acc / np.maximum(alpha_acc, 1e-6)
                overlap = np.clip(alpha_acc - 1.0, 0.0, 2.0)
                overlap_boost = 1.0 + 0.12 * np.sqrt(overlap)
                heat_avg = np.clip(heat_avg * overlap_boost, 0.0, 255.0)

                # Saturating alpha: grows with overlap but remains smooth.
                blend_w = alpha * (1.0 - np.exp(-alpha_acc))
                blend_w = np.clip(blend_w, 0.0, 0.80)
                blend_w = cv2.GaussianBlur(blend_w, (5, 5), 0)
                heat_avg = cv2.GaussianBlur(heat_avg, (3, 3), 0)
                if blend_w.ndim == 2:
                    blend_w = blend_w[..., None]

                blended = sdf_bgr.astype(np.float32) * (1.0 - blend_w) + heat_avg * blend_w
                sdf_bgr = np.clip(blended, 0.0, 255.0).astype(np.uint8)

        panel_images = [
            im,
            attn_bgr,
            global_bgr,
            amodal_fuse_bgr,
            vis_mask_bgr,
            inv_mask_bgr,
            qual_bgr,
            sdf_bgr,
        ]
        for j, panel in enumerate(panel_images):
            result_path = os.path.join(vis_dir, f"heatmap_{i}_{j}.jpg")
            cv2.imwrite(result_path, panel)
            print(f"已保存热力图可视化结果到: {result_path}")
