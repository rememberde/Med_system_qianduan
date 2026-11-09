import cv2
import numpy as np
import torch
from detectron2.layers import batched_nms
from detectron2.structures import Boxes, Instances


class EdgeConsistencyFilter:
    def __init__(self, iou_low=0.9, edge_hard=0.1, edge_band=5):
        self.iou_low = iou_low
        self.edge_hard = edge_hard
        self.edge_band = edge_band

    def _binary_boundary(self, m):
        if m.dtype != np.uint8:
            m = (m > 0).astype(np.uint8)
        k = np.ones((3, 3), np.uint8)
        e = cv2.morphologyEx(m, cv2.MORPH_GRADIENT, k)
        return (e > 0).astype(np.uint8)

    def _edge_iou(self, a, b):
        a = self._binary_boundary(a)
        b = self._binary_boundary(b)
        inter = np.logical_and(a, b).sum()
        union = np.logical_or(a, b).sum()
        if union == 0:
            return 0.0
        return float(inter) / float(union)

    def _stickiness(self, e):
        h, w = e.shape
        yy, xx = np.indices((h, w))
        near = (xx < self.edge_band) | (xx >= w - self.edge_band) | (yy < self.edge_band) | (yy >= h - self.edge_band)
        total = (e > 0).sum()
        if total == 0:
            return 0.0
        return float(np.logical_and(e > 0, near).sum()) / float(total)

    def filter(self, instances: Instances):
        if not instances.has("pred_boxes"):
            return instances
        if not instances.has("pred_masks"):
            return instances
        has_sdf = instances.has("pred_sdf")
        masks = instances.pred_masks
        keep = []
        for idx in range(len(instances)):
            if hasattr(masks, "tensor"):
                m = masks.tensor[idx].numpy().astype(np.uint8)
            else:
                m = masks[idx].numpy().astype(np.uint8)
            if has_sdf:
                s = instances.get("pred_sdf")[idx].numpy()
                p = 1.0 / (1.0 + np.exp(-10.0 * s))
                p = (p >= 0.5).astype(np.uint8)
                p = cv2.resize(p, (m.shape[1], m.shape[0]), interpolation=cv2.INTER_NEAREST)
                biou = self._edge_iou(m, p)
                estick = self._stickiness(self._binary_boundary(p))
                bad = (biou < self.iou_low) and (estick > self.edge_hard)
                keep.append(not bad)
            else:
                keep.append(True)
        if len(keep) == 0:
            return instances
        keep = np.array(keep, dtype=bool)
        if keep.sum() == 0:
            if instances.has("scores") and len(instances) > 0:
                scores = instances.scores.numpy()
                top = int(np.argmax(scores))
                sel = np.zeros_like(keep)
                sel[top] = True
                return instances[sel]
            return instances
        return instances[keep]


def class_agnostic_nms_instances(
    instances: Instances, nms_thresh: float, max_dets: int = None
) -> Instances:
    if instances is None or len(instances) == 0:
        return instances
    if (not instances.has("pred_boxes")) or (not instances.has("scores")):
        return instances

    boxes = instances.pred_boxes.tensor
    scores = instances.scores
    cls = torch.zeros((len(instances),), dtype=torch.int64, device=boxes.device)
    keep = batched_nms(boxes, scores, cls, max(float(nms_thresh), 0.0))
    if max_dets is not None and len(keep) > int(max_dets):
        keep = keep[: int(max_dets)]
    return instances[keep]


def make_boxes_only_instances(instances: Instances) -> Instances:
    image_size = instances.image_size
    out = Instances(image_size)
    if instances.has("pred_boxes"):
        out.set("pred_boxes", instances.pred_boxes)
    if instances.has("scores"):
        out.set("scores", instances.scores)
    if instances.has("pred_classes"):
        out.set("pred_classes", instances.pred_classes)
    return out


def get_rpn_instances(predictor, im: np.ndarray, topk: int = 1000, score_thresh: float = 0.5, nms_thresh: float = 0.7) -> Instances:
    """Get RPN proposals mapped back to original image coordinates."""
    from detectron2.layers import nms

    model = predictor.model
    with torch.no_grad():
        height, width = im.shape[:2]
        tfm = predictor.aug.get_transform(im)
        image = tfm.apply_image(im)
        image = torch.as_tensor(image.astype("float32").transpose(2, 0, 1))
        inputs = [{"image": image, "height": height, "width": width}]

        images = model.preprocess_image(inputs)
        features = model.backbone(images.tensor)
        proposals, _ = model.proposal_generator(images, features, None)

        prop = proposals[0].to("cpu")
        boxes_scaled = prop.proposal_boxes.tensor
        boxes_orig = tfm.inverse().apply_box(boxes_scaled.numpy())
        boxes_orig = torch.from_numpy(boxes_orig)

        scores = torch.sigmoid(prop.objectness_logits)

        keep_idx = nms(boxes_orig, scores, nms_thresh)
        boxes_orig = boxes_orig[keep_idx]
        scores = scores[keep_idx]

        keep_mask = scores > score_thresh
        boxes_orig = boxes_orig[keep_mask]
        scores = scores[keep_mask]

        if len(boxes_orig) > topk:
            _, idx = scores.topk(topk)
            boxes_orig = boxes_orig[idx]
            scores = scores[idx]

        inst = Instances((height, width))
        inst.pred_boxes = Boxes(boxes_orig)
        inst.scores = scores
        return inst


def pad_row_to_width(img: np.ndarray, target_w: int) -> np.ndarray:
    """Pad image on the right so rows can be safely vconcat'ed."""
    cur_w = img.shape[1]
    if cur_w == target_w:
        return img
    if cur_w > target_w:
        return img[:, :target_w]
    pad_w = target_w - cur_w
    pad = np.zeros((img.shape[0], pad_w, img.shape[2]), dtype=img.dtype)
    return cv2.hconcat([img, pad])


def draw_axis_aligned_boxes_with_scores(image: np.ndarray, instances: Instances) -> np.ndarray:
    out = image.copy()
    if not instances.has("pred_boxes"):
        return out

    boxes_np = instances.pred_boxes.tensor.numpy().astype(np.int32)
    scores_np = instances.scores.numpy() if instances.has("scores") else None
    
    # 获取额外的分数信息
    iou_scores = instances.pred_quality_iou_scores.numpy() if instances.has("pred_quality_iou_scores") else None
    sdf_scores = instances.pred_quality_sdf_scores.numpy() if instances.has("pred_quality_sdf_scores") else None
    quality_scores = instances.pred_quality_scores.numpy() if instances.has("pred_quality_scores") else None
    cls_scores = None
    if instances.has("pred_cls_scores_raw"):
        cls_scores = instances.pred_cls_scores_raw.numpy()
    elif instances.has("pred_cls_scores"):
        cls_scores = instances.pred_cls_scores.numpy()

    for bi, b in enumerate(boxes_np):
        x1, y1, x2, y2 = b.tolist()
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(out.shape[1] - 1, x2)
        y2 = min(out.shape[0] - 1, y2)
        if x2 <= x1 or y2 <= y1:
            continue
            
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 0, 255), 2)
        
        # 构建显示文本
        lines = []
        if scores_np is not None:
            lines.append(f"Final:{scores_np[bi]:.3f}")
        
        # 优先显示融合前 cls 分数，仅在缺失时回退到 final 分数。
        c_score = cls_scores[bi] if cls_scores is not None else (scores_np[bi] if scores_np is not None else 0.0)
        lines.append(f"Cls:{c_score:.3f}")
        
        if iou_scores is not None:
            lines.append(f"IoU:{iou_scores[bi]:.3f}")
        if sdf_scores is not None:
            lines.append(f"SDF:{sdf_scores[bi]:.3f}")
        if quality_scores is not None:
            lines.append(f"Qual:{quality_scores[bi]:.3f}")

        # 逐行向下绘制，确保不会挤在一起
        line_height = 10
        start_y = y1 + line_height if y1 + line_height < out.shape[0] else y1
        
        for i, text in enumerate(lines):
            # 如果框上方空间不够，就往框内画
            y_pos = y1 - 4 - (len(lines) - 1 - i) * line_height
            if y_pos < 10: # 空间不足，改为从 y1 开始向下排列
                y_pos = y1 + 12 + i * line_height
            
            cv2.putText(
                out,
                text,
                (x1 + 2, y_pos),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.32, # 稍微缩小字体以适应小框
                (0, 255, 0) if "Final" in text else (0, 0, 255), 
                1,
                cv2.LINE_AA,
            )
    return out


def draw_rotated_boxes_with_fallback(image: np.ndarray, instances: Instances, angle_sign: float = -1.0):
    """
    Draw rotated boxes from pred_boxes_rotated.
    If all boxes are outside image (coordinate mismatch), fallback to
    axis-aligned pred_boxes centers/sizes with predicted angle.
    """
    out = image.copy()
    stats = {
        "total": 0,
        "drawn": 0,
        "skip_small": 0,
        "skip_outside": 0,
        "fallback_drawn": 0,
    }

    if not instances.has("pred_boxes_rotated"):
        return out, stats

    def _vis_angle(a: float) -> float:
        # Different codebases use opposite signs for rotation (image y-axis points downward).
        # Keep visualization configurable so we can match the training target convention.
        v = float(angle_sign) * float(a)
        while v > 180.0:
            v -= 360.0
        while v <= -180.0:
            v += 360.0
        return v

    rot_np = instances.pred_boxes_rotated.tensor.numpy()  # [N,5] -> cx,cy,w,h,angle(deg)
    stats["total"] = int(len(rot_np))
    h_img, w_img = out.shape[:2]

    for r in rot_np:
        cx, cy, w, h, a = [float(x) for x in r.tolist()]
        if w <= 1e-3 or h <= 1e-3:
            stats["skip_small"] += 1
            continue
        rect = ((cx, cy), (w, h), _vis_angle(a))
        pts_f = cv2.boxPoints(rect)
        x_min = float(pts_f[:, 0].min())
        y_min = float(pts_f[:, 1].min())
        x_max = float(pts_f[:, 0].max())
        y_max = float(pts_f[:, 1].max())
        if x_max < 0 or y_max < 0 or x_min >= w_img or y_min >= h_img:
            stats["skip_outside"] += 1
            continue
        pts = np.round(pts_f).astype(np.int32)
        pts[:, 0] = np.clip(pts[:, 0], 0, w_img - 1)
        pts[:, 1] = np.clip(pts[:, 1], 0, h_img - 1)
        cv2.polylines(out, [pts], isClosed=True, color=(0, 255, 255), thickness=2)
        stats["drawn"] += 1

    # Fallback for coordinate mismatch
    if stats["drawn"] == 0 and stats["skip_outside"] > 0 and instances.has("pred_boxes"):
        aabb_np = instances.pred_boxes.tensor.numpy()
        n = min(len(aabb_np), len(rot_np))
        for idx in range(n):
            x1, y1, x2, y2 = [float(x) for x in aabb_np[idx].tolist()]
            w = max(x2 - x1, 1.0)
            h = max(y2 - y1, 1.0)
            cx = x1 + 0.5 * w
            cy = y1 + 0.5 * h
            angle = _vis_angle(float(rot_np[idx, 4]))
            rect = ((cx, cy), (w, h), angle)
            pts = np.round(cv2.boxPoints(rect)).astype(np.int32)
            pts[:, 0] = np.clip(pts[:, 0], 0, w_img - 1)
            pts[:, 1] = np.clip(pts[:, 1], 0, h_img - 1)
            cv2.polylines(out, [pts], isClosed=True, color=(0, 255, 255), thickness=2)
            stats["fallback_drawn"] += 1

    return out, stats
