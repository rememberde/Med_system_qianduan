"""SAHI NMM/IOS grouping with spatial candidate lookup and compact mask unions.

No full-image masks and no model/dependency changes are required.
NMM mapping logic derived from SAHI 0.11.28, Copyright (c) 2020 obss,
under the MIT license in SAHI_LICENSE. The original is in sahi_nmm_core.py.
"""
import math
import time
from collections import defaultdict

import numpy as np
import torch



def _ios(a, b):
    intersection = max(0., min(a[2], b[2]) - max(a[0], b[0])) * max(0., min(a[3], b[3]) - max(a[1], b[1]))
    area = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return intersection / area if area > 0 else 0.


def _indexed_nmm(tensor, threshold, notify):
    """SAHI 0.11.28 NMM traversal; spatial lookup replaces all-box comparisons.

    Order, reverse match traversal and merge ownership follow the licensed nmm
    implementation in sahi_nmm_core.py. Only disjoint-box comparisons are skipped.
    """
    boxes = tensor[:, :4].numpy()
    grid = defaultdict(list)
    keys_by_id = []
    for i, box in enumerate(boxes):
        x1, y1, x2, y2 = box
        keys = [(int(tensor[i, 5]), x, y)
                for x in range(math.floor(x1 / 128), math.floor(x2 / 128) + 1)
                for y in range(math.floor(y1 / 128), math.floor(y2 / 128) + 1)]
        keys_by_id.append(keys)
        for key in keys:
            grid[key].append(i)
        notify('index', i + 1, len(boxes))
    output = []
    for cls in torch.unique(tensor[:, 5]):
        ids = (tensor[:, 5] == cls).nonzero().flatten()
        order = ids[tensor[ids, 4].argsort(descending=True)].tolist()
        rank = {idx: position for position, idx in enumerate(order)}
        keep_to_merge = {}
        merge_to_keep = {}
        for number, pred in enumerate(order, 1):
            neighbors = set(j for key in keys_by_id[pred] for j in grid[key])
            neighbors.discard(pred)
            indexes = np.asarray(list(neighbors), dtype=np.int64)
            if len(indexes):
                others = boxes[indexes]
                box = boxes[pred]
                width = np.maximum(0, np.minimum(others[:, 2], box[2]) - np.maximum(others[:, 0], box[0]))
                height = np.maximum(0, np.minimum(others[:, 3], box[3]) - np.maximum(others[:, 1], box[1]))
                areas = (others[:, 2]-others[:, 0]) * (others[:, 3]-others[:, 1])
                denom = np.minimum(areas, (box[2]-box[0]) * (box[3]-box[1]))
                with np.errstate(divide='ignore', invalid='ignore'):
                    ios = width * height / denom
                matches = indexes[ios >= threshold].tolist()
                matches.sort(key=rank.__getitem__, reverse=True)
            else:
                matches = []
            if pred not in merge_to_keep:
                keep_to_merge[pred] = []
                for other in matches:
                    if other not in merge_to_keep:
                        keep_to_merge[pred].append(other)
                        merge_to_keep[other] = pred
            else:
                keep = merge_to_keep[pred]
                for other in matches:
                    if other not in keep_to_merge and other not in merge_to_keep:
                        keep_to_merge[keep].append(other)
                        merge_to_keep[other] = keep
            notify('nmm', number, len(order))
        output.extend(keep_to_merge.items())
    return output


def merge_tile_duplicates(candidates, ios_threshold=0.6, progress=None):
    if not 0 < ios_threshold <= 1:
        raise ValueError('IOS threshold must be in (0, 1]')
    if not candidates:
        return []
    last_report = [0.]
    def notify(stage, done, total, force=False):
        now = time.monotonic()
        if progress and (force or now - last_report[0] >= 2):
            progress(stage, done, total)
            last_report[0] = now
    # Use the same float32 conversion and global score/tie ordering as SAHI.
    tensor = torch.tensor([[*c['box'], c['score'], c['class_id']] for c in candidates], dtype=torch.float32)
    mappings = _indexed_nmm(tensor, ios_threshold, notify)
    merged = []
    for number, (keep, others) in enumerate(mappings, 1):
        items = [candidates[keep]]
        box = list(candidates[keep]['box'])
        # SAHI NMM rechecks the current union box before merging each member.
        for index in others:
            other = candidates[index]
            if _ios(box, other['box']) > ios_threshold:
                items.append(other)
                box = [min(box[0], other['box'][0]), min(box[1], other['box'][1]),
                       max(box[2], other['box'][2]), max(box[3], other['box'][3])]
        x1 = min(c['mask_box'][0] for c in items)
        y1 = min(c['mask_box'][1] for c in items)
        x2 = max(c['mask_box'][2] for c in items)
        y2 = max(c['mask_box'][3] for c in items)
        mask = np.zeros((y2 - y1, x2 - x1), dtype=np.bool_)
        for c in items:
            a, b, d, e = c['mask_box']
            mask[b-y1:e-y1, a-x1:d-x1] |= c['mask']
        merged.append(dict(score=max(c['score'] for c in items), class_id=items[0]['class_id'],
                           mask_box=(x1, y1, x2, y2), mask=mask,
                           merged_tiles=len({c['tile_id'] for c in items})))
        notify('masks', number, len(mappings))
    notify('done', len(merged), len(merged), force=True)
    return merged
