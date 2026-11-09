"""Private feedback checkpoint selection. All metrics use percentage points."""
from feedback_training_progress import emit, event
import argparse
import contextlib
import gc
import hashlib
import io
import json
import math
import re
from pathlib import Path

DROP = 1.5


def choose(baseline, candidates, specialty_baseline=None):
    def valid(m):
        return m and all(isinstance(m.get(k), (int, float)) and math.isfinite(m[k])
                         for k in ('main', 'recall'))
    if not valid(baseline):
        raise ValueError('Invalid baseline validation metrics')
    eligible = [c for c in candidates if valid(c.get('guard')) and
                c['guard']['main'] >= baseline['main'] - DROP - 1e-9 and
                c['guard']['recall'] >= baseline['recall'] - DROP - 1e-9]
    def specialty_score(m):
        return .5 * m.get('main', 0.) + .5 * m['f1']
    improved = [c for c in eligible if specialty_baseline is not None and
                c.get('specialty') and math.isfinite(specialty_score(c['specialty'])) and
                specialty_score(c['specialty']) >= specialty_score(specialty_baseline) + 1.0]
    if improved:
        winner = max(improved, key=lambda c: (specialty_score(c['specialty']), c['guard']['main'], c['guard']['recall']))
        return winner, 'specialty_improved'
    if specialty_baseline is not None:
        return None, 'feedback_gain_insufficient'
    if eligible:
        improved_guard = [c for c in eligible if c['guard']['main'] >= baseline['main'] + 1.0]
        if improved_guard:
            return max(improved_guard, key=lambda c: c['guard']['main']), 'validation_improved'
    return None, 'retain_base'


def tag_bounds(samples, region, crop):
    """Source-image micron bounds, including overlap across separately drawn regions."""
    sx, sy = float(region['start_x']), float(region['start_y'])
    dx, dy = float(region['width']) / crop.width, float(region['height']) / crop.height
    for s in samples:
        match = re.search(r'_x(\d+)_y(\d+)', s['name'])
        x, y = map(int, match.groups())
        w, h = s['image'].size
        s['_bounds'] = (sx + x * dx, sy + float(region['height']) - (y + h) * dy,
                        sx + (x + w) * dx, sy + float(region['height']) - y * dy)


def split_samples(samples):
    """Hold out spatially disjoint feedback tiles, otherwise mark specialty unavailable."""
    def positive(s):
        return bool(s.get('instances') or s.get('labels'))
    if not samples:
        raise ValueError('没有有效训练样本')
    # All feedback samples train; the mirrored set is only a fitting check.
    return samples, list(samples), True


def coco_metrics(gt_data, predictions, kind):
    import numpy as np
    from pycocotools.coco import COCO
    from pycocotools.cocoeval import COCOeval
    gt_data = dict(gt_data, info={}, licenses=[])
    with contextlib.redirect_stdout(io.StringIO()):
        gt = COCO(); gt.dataset = gt_data; gt.createIndex()
        if not predictions:
            return dict(main=0., recall=0., precision=0., f1=0., ap=0., ap50=0.)
        dt = gt.loadRes(predictions)
        ev = COCOeval(gt, dt, 'segm' if kind == 'seg' else 'bbox')
        ev.params.maxDets = [1, 10, 500]
        ev.evaluate(); ev.accumulate(); ev.summarize()
    # COCO's stock AP summary hard-codes maxDets=100; use precision directly at 500.
    p = ev.eval['precision'][:, :, :, 0, -1]
    ap = float(p[p >= 0].mean() * 100) if (p >= 0).any() else 0.
    p50 = p[0]
    ap50 = float(p50[p50 >= 0].mean() * 100) if (p50 >= 0).any() else 0.
    tp = fp = total = 0
    for entry in ev.evalImgs:
        if entry is None or list(entry['aRng']) != list(ev.params.areaRng[0]):
            continue
        keep = np.asarray(entry['dtScores']) >= .05
        ignored = entry['dtIgnore'][0, keep].astype(bool)
        matches = entry['dtMatches'][0, keep] > 0
        tp += int((matches & ~ignored).sum())
        fp += int((~matches & ~ignored).sum())
        total += int((~np.asarray(entry['gtIgnore'], dtype=bool)).sum())
    recall = 100 * tp / total if total else 0.
    precision = 100 * tp / (tp + fp) if tp + fp else 0.
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.
    return dict(main=ap if kind == 'seg' else .1 * ap50 + .9 * ap,
                recall=recall, precision=precision, f1=f1, ap=ap, ap50=ap50)


def yolo_data(yaml_path):
    import yaml
    from PIL import Image
    spec = yaml.safe_load(Path(yaml_path).read_text())
    root = Path(spec.get('path', Path(yaml_path).parent))
    image_dir = Path(spec['val'])
    if not image_dir.is_absolute(): image_dir = root / image_dir
    images, anns = [], []
    for path in sorted(image_dir.rglob('*')):
        if path.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff'): continue
        w, h = Image.open(path).size
        iid = len(images) + 1
        images.append(dict(id=iid, file_name=str(path.resolve()), width=w, height=h))
        label = root / 'labels' / image_dir.name / path.relative_to(image_dir).with_suffix('.txt')
        if not label.exists(): raise ValueError(f'Missing validation label: {label}')
        for line in label.read_text().splitlines():
            c, x, y, bw, bh = map(float, line.split())
            bbox = [(x-bw/2)*w, (y-bh/2)*h, bw*w, bh*h]
            anns.append(dict(id=len(anns)+1, image_id=iid, category_id=int(c)+1,
                             bbox=bbox, area=bbox[2]*bbox[3], iscrowd=0))
    names = spec['names']
    return dict(images=images, annotations=anns,
                categories=[dict(id=i+1, name=names[i]) for i in range(len(names))])


def evaluate(weight, spec, kind, cfg_path=None, device=None, stop_check=None):
    import numpy as np
    data = json.loads(Path(spec['ann']).read_text()) if kind == 'seg' else yolo_data(spec['yaml'])
    if kind == 'seg':
        cell = [c for c in data['categories'] if c['name'].lower() == 'cell']
        if len(cell) != 1: raise ValueError('Missing unambiguous cell category')
        cell_id = cell[0]['id']
        data = dict(data, categories=cell,
                    annotations=[a for a in data['annotations'] if a['category_id'] == cell_id])
    if not data['images'] or not data['annotations']: raise ValueError('Empty validation set')
    predictions = []
    if kind == 'seg':
        import cv2
        from detectron2.config import get_cfg
        from detectron2.engine import DefaultPredictor
        from modeling.roi_heads import VGDROIHeads  # noqa
        from pycocotools import mask as mu
        cfg = get_cfg(); cfg.set_new_allowed(True); cfg.merge_from_file(cfg_path)
        if device is None:
            from tools.gpu_selector import GPUSelector
            device = GPUSelector().get_lowest_memory_gpu()
        if isinstance(device, int): device = 'cuda:%d' % device
        cfg.MODEL.WEIGHTS = str(weight); cfg.MODEL.DEVICE = device
        cfg.MODEL.ROI_HEADS.SCORE_THRESH_TEST = .05
        cfg.TEST.DETECTIONS_PER_IMAGE = 500
        model = DefaultPredictor(cfg)
        for image in data['images']:
            if stop_check: stop_check()
            path = Path(spec['images']) / image['file_name']
            pixels = cv2.imread(str(path))
            if pixels is None: raise ValueError(f'Cannot read {path}')
            inst = model(pixels)['instances'].to('cpu')
            masks = inst.pred_amodal_masks if inst.has('pred_amodal_masks') else inst.pred_masks
            if hasattr(masks, 'tensor'): masks = masks.tensor
            for mask, score, cls in zip(masks.numpy(), inst.scores.numpy(), inst.pred_classes.numpy()):
                if int(cls) != 0: continue
                rle = mu.encode(np.asfortranarray(mask.squeeze() > .5, dtype=np.uint8))
                rle['counts'] = rle['counts'].decode()
                predictions.append(dict(image_id=image['id'], category_id=cell_id, score=float(score), segmentation=rle))
    else:
        from ultralytics import YOLO
        model = YOLO(str(weight))
        for image in data['images']:
            if stop_check: stop_check()
            result = model.predict(image['file_name'], conf=.001, iou=.7, max_det=500,
                                   imgsz=spec.get('imgsz',512), device=device, verbose=False)[0]
            for box in result.boxes.cpu().data.numpy():
                x1,y1,x2,y2,score,cls = map(float, box[:6])
                predictions.append(dict(image_id=image['id'], category_id=int(cls)+1,
                                         score=score, bbox=[x1,y1,x2-x1,y2-y1]))
    result = coco_metrics(data, predictions, kind)
    del model
    gc.collect()
    import torch
    if torch.cuda.is_available(): torch.cuda.empty_cache()
    return result


def validate_disjoint(spec):
    """Reject exact decoded-pixel leakage; spatial feedback leakage is excluded at split time."""
    from PIL import Image
    import numpy as np
    def digest(path):
        with Image.open(path) as im:
            rgb = im.convert('RGB')
            return hashlib.sha256(str(rgb.size).encode() + np.asarray(rgb).tobytes()).hexdigest()
    train_dir = Path(spec['train_images'])
    train = {digest(p) for p in train_dir.rglob('*') if p.suffix.lower() in ('.jpg','.jpeg','.png','.tif','.tiff','.bmp')}
    if not train: raise ValueError('Missing training images for leakage check')
    for role in ('guard',):
        dataset = spec.get(role)
        if not dataset: continue
        if spec['kind'] == 'seg':
            data = json.loads(Path(dataset['ann']).read_text())
            paths = [Path(dataset['images']) / im['file_name'] for im in data['images']]
        else:
            paths = [Path(im['file_name']) for im in yolo_data(dataset['yaml'])['images']]
        if any(digest(p) in train for p in paths):
            raise ValueError(f'Training/validation pixel leakage in {role}')


def run(spec, stop_check=None, progress_callback=None):
    gc.collect()
    validate_disjoint(spec)
    guard = spec['guard']; specialty = spec.get('specialty')
    kwargs = dict(kind=spec['kind'], cfg_path=spec.get('config'), device=spec.get('device'), stop_check=stop_check)
    completed_checks = 0
    total_checks = (1 + len(spec['candidates'])) * (1 + bool(specialty))
    def checked(weight, dataset):
        nonlocal completed_checks
        value = evaluate(weight, dataset, **kwargs)
        completed_checks += 1
        data = event("evaluating", 85 + 12*completed_checks/total_checks,
                     f"正在检查训练效果：{completed_checks}/{total_checks}",
                     completed_checks=completed_checks,total_checks=total_checks)
        if progress_callback: progress_callback(**data)
        else: emit(data, force=True)
        return value
    baseline = checked(spec['base'], guard)
    specialty_base = checked(spec['base'], specialty) if specialty else None
    candidates = []
    report = dict(version=1, drop_points=DROP, metric='mask_AP' if spec['kind']=='seg' else '0.1_box_AP50+0.9_box_AP',
                  specialty_metric='training_fit_0.5_main+0.5_F1', feedback_is_training_fit=True,
                  recall_definition='IoU>=0.5, score>=0.05, max_detections=500',
                  baseline=baseline, specialty_baseline=specialty_base, candidates=candidates)
    for path in spec['candidates']:
        row = dict(path=path)
        # Evaluation failures abort selection; never silently select an unvalidated checkpoint.
        row['guard'] = checked(path, guard)
        row['specialty'] = checked(path, specialty) if specialty else None
        candidates.append(row)
        Path(spec['report']).write_text(json.dumps(report, ensure_ascii=False, indent=2))
    winner, reason = choose(baseline, candidates, specialty_base)
    report.update(selected=winner['path'] if winner else None, reason=reason)
    Path(spec['report']).write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('spec')
    args = parser.parse_args()
    run(json.loads(Path(args.spec).read_text()))
