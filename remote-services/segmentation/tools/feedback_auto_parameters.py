"""Conservative feedback presets, based on actual training split, never validation counts."""
import hashlib
import json
import math
from pathlib import Path


def training_summary(dataset, kind):
    from PIL import Image
    dataset = Path(dataset)
    hashes = set()
    counts = []
    classes = {}
    if kind == 'seg':
        data = json.loads((dataset / 'annotations/train.json').read_text())
        per_image = {}
        for ann in data['annotations']:
            per_image[ann['image_id']] = per_image.get(ann['image_id'], 0) + 1
            key = str(ann['category_id'])
            classes[key] = classes.get(key, 0) + 1
        entries = [(dataset / 'train' / im['file_name'], per_image.get(im['id'], 0)) for im in data['images']]
    elif kind == 'yolo':
        entries = []
        for path in sorted((dataset / 'images/train').glob('*')):
            if path.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff'): continue
            labels = (dataset / 'labels/train' / path.with_suffix('.txt').name).read_text().splitlines()
            labels = [line for line in labels if line.strip()]
            for line in labels:
                key = line.split()[0]
                classes[key] = classes.get(key, 0) + 1
            entries.append((path, len(labels)))
    else:
        raise ValueError('Unknown feedback model kind')
    for path, count in entries:
        with Image.open(path) as image:
            rgb = image.convert('RGB')
            hashes.add(hashlib.sha256(str(rgb.size).encode() + rgb.tobytes()).hexdigest())
        counts.append(count)
    if not counts or not sum(counts): raise ValueError('No positive training samples')
    return dict(train_images=len(counts), unique_train_images=len(hashes),
                annotations=sum(counts), positive_images=sum(c > 0 for c in counts),
                background_images=sum(c == 0 for c in counts), class_counts=classes)


def plan(kind, summary, batch):
    n = int(summary['unique_train_images']); annotations = int(summary['annotations'])
    if n < 1 or annotations < 1 or batch < 1: raise ValueError('Invalid training size')
    tier = 2 if n >= 24 and annotations >= 1000 else 1 if n >= 8 and annotations >= 200 else 0
    steps = max(1, math.ceil(summary['train_images'] / batch))
    if kind == 'seg':
        budget = (180, 360, 600)[tier]
        epochs = min(60, max(8, math.ceil(budget / steps)))
        iterations = min(1200, epochs * steps)
        patience = min(50, max(12, math.ceil(0.6 * iterations / steps)))
        return dict(version=2, mode='automatic', tier=tier, kind=kind, summary=summary,
                    batch=batch, steps_per_epoch=steps, epochs=epochs,
                    lr0=(5e-5, 7.5e-5, 1e-4)[tier], patience=patience,
                    max_iter=iterations, patience_iters=min(iterations, max(10, patience*steps)),
                    eval_period=max(1, min(30, math.ceil(iterations/8))),
                    trainable_scope='heads')
    if kind != 'yolo': raise ValueError('Unknown feedback model kind')
    epochs = max(8, min((40, 50, 60)[tier], max(8, 1600 // steps)))
    # Small validation sets and missing colour classes use the more conservative tier.
    if len([v for v in summary.get('class_counts', {}).values() if v > 0]) < 3:
        tier = min(tier, 1)
        epochs = min(epochs, 50)
    return dict(version=2, mode='automatic', tier=tier, kind=kind, summary=summary,
                batch=batch, steps_per_epoch=steps, epochs=epochs,
                lr0=(2e-4, 3e-4, 4e-4)[tier], patience=max(12, math.ceil(epochs*0.6)),
                freeze=10, optimizer='AdamW')


import math


def apply_overrides(result, overrides):
    if overrides is None: overrides = {}
    if not isinstance(overrides, dict): raise ValueError('训练参数格式不正确')
    limits = {'epochs': (1, 300), 'lr0': (0.00001, 0.1), 'patience': (1, 50)}
    values = {}
    for key, value in overrides.items():
        if key not in limits: raise ValueError('不支持的训练参数')
        if isinstance(value, bool): raise ValueError('训练参数必须为数值')
        number = float(value)
        if not math.isfinite(number) or not limits[key][0] <= number <= limits[key][1]:
            raise ValueError('训练参数超出允许范围')
        if key != 'lr0' and int(number) != number: raise ValueError('轮数和早停必须为整数')
        values[key] = number if key == 'lr0' else int(number)
    result = dict(result, overrides=values)
    result.update(values)
    if values: result['mode'] = 'automatic_with_overrides'
    if result['kind'] == 'seg':
        steps = result['steps_per_epoch']
        if 'epochs' in values: result['max_iter'] = result['epochs'] * steps
        if 'epochs' in values and 'patience' not in values:
            result['patience'] = min(50, max(1, math.ceil(0.6 * result['epochs'])))
        result['patience_iters'] = min(result['max_iter'], result['patience'] * steps)
        result['eval_period'] = max(1, min(max(1, result['max_iter']//5), max(1, result['patience_iters']//2)))
    if result['kind'] == 'yolo' and 'epochs' in values and 'patience' not in values:
        result['patience'] = max(1, math.ceil(result['epochs'] * 0.6))
    return result


def configure(dataset, kind, batch, job_dir, overrides=None):
    result = apply_overrides(plan(kind, training_summary(dataset, kind), batch), overrides)
    (Path(job_dir) / 'auto_parameters.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result
