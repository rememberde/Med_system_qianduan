import json
import cv2
import numpy as np
from typing import Any, Iterator, List, Union
import pycocotools.mask as mask_util
from skimage import measure
import argparse

parser = argparse.ArgumentParser()
parser.add_argument('--json_path', type=str, default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/kaggle/train.json", help="path to the original json file")
parser.add_argument('--output_json_path', type=str, default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/kaggle/tmp_train.json", help="path to the output json file")
parser.add_argument('--special_category_ids', type=str, default="", help="comma-separated category IDs to treat as fully visible (e.g., '1,2,3')")
parser.add_argument('--max_images', type=int, default=0, help="process only first N images (0 means all)")
parser.add_argument('--quiet', action='store_true', help="reduce per-image prints")
args = parser.parse_args()

'''
to run:
python preprocess.py --json_path <path to the original json file> --output_json_path <path to the output json file>
'''

json_path = args.json_path
output_json_path = args.output_json_path
special_category_ids = set()
if args.special_category_ids:
    special_category_ids = set(int(x.strip()) for x in args.special_category_ids.split(','))

def polygons_to_bitmask(polygons: List[np.ndarray], height: int, width: int) -> np.ndarray:
    """
    Args:
        polygons (list[ndarray]): each array has shape (Nx2,)
        height, width (int)

    Returns:
        ndarray: a bool mask of shape (height, width)
    """
    if len(polygons) == 0:
        # COCOAPI does not support empty polygons
        return np.zeros((height, width)).astype(bool)
    rles = mask_util.frPyObjects(polygons, height, width)
    rle = mask_util.merge(rles)
    return mask_util.decode(rle).astype(bool)


def polygon_area(x, y):
    # Using the shoelace formula
    # https://stackoverflow.com/questions/24467972/calculate-area-of-polygon-given-x-y-coordinates
    return 0.5 * np.abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1)))


def close_contour(contour):
    if not np.array_equal(contour[0], contour[-1]):
        contour = np.vstack((contour, contour[0]))
    return contour


def binary_mask_to_polygon(binary_mask, tolerance=0):
    """Converts a binary mask to COCO polygon representation
    Args:
        binary_mask: a 2D binary numpy array where '1's represent the object
        tolerance: Maximum distance from original points of polygon to approximated
            polygonal chain. If tolerance is 0, the original coordinate array is returned.
    """
    polygons = []
    # pad mask to close contours of shapes which start and end at an edge
    # skimage expects numeric array; uint8 is faster/smaller than bool/object
    padded_binary_mask = np.pad(
        binary_mask.astype(np.uint8), pad_width=1, mode='constant', constant_values=0)
    contours = measure.find_contours(padded_binary_mask, 0.5)
    for contour in contours:
        contour = contour - 1  # 对每个轮廓单独处理，避免数组形状不一致问题
        contour = close_contour(contour)
        contour = measure.approximate_polygon(contour, tolerance)
        if len(contour) < 3:
            continue
        contour = np.flip(contour, axis=1)
        segmentation = contour.ravel().tolist()
        # after padding and subtracting 1 we may get -0.5 points in our segmentation
        segmentation = [0 if i < 0 else i for i in segmentation]
        polygons.append(segmentation)
    return polygons


def _bbox_xywh_to_xyxy(bbox):
    # COCO bbox: [x, y, w, h]
    x, y, w, h = bbox
    return float(x), float(y), float(x + w), float(y + h)


def _clamp_int(v: float, lo: int, hi: int) -> int:
    return int(max(lo, min(hi, int(v))))


def _roi_from_bbox_xyxy(x1: float, y1: float, x2: float, y2: float, height: int, width: int):
    # Convert to valid integer ROI slice bounds [y1:y2, x1:x2]
    xi1 = _clamp_int(np.floor(x1), 0, width)
    yi1 = _clamp_int(np.floor(y1), 0, height)
    xi2 = _clamp_int(np.ceil(x2), 0, width)
    yi2 = _clamp_int(np.ceil(y2), 0, height)
    if xi2 <= xi1 or yi2 <= yi1:
        return None
    return yi1, yi2, xi1, xi2


def _append_polygons_with_offset(dst_list, polygons, x_off: int, y_off: int):
    # polygons: list[list[float]] in local ROI coords
    for seg in polygons:
        if not isinstance(seg, list) or len(seg) < 6:
            continue
        out = seg[:]
        for i in range(0, len(out), 2):
            out[i] = out[i] + x_off
            out[i + 1] = out[i + 1] + y_off
        dst_list.append(out)

with open(json_path, 'r', encoding='utf-8') as f:
    jsonobj = json.load(f)

json_new = jsonobj.copy()
json_new["annotations"] = []

img_id_list = []
for img in jsonobj["images"]:
    img_id_list.append(img['id'])

if args.max_images and args.max_images > 0:
    img_id_list = img_id_list[:args.max_images]

# Group annotations by image_id to avoid O(N_images * N_annotations) scan
anns_by_image = {}
for ann in jsonobj.get("annotations", []):
    anns_by_image.setdefault(ann.get("image_id"), []).append(ann)

# image_id -> (height, width)
img_hw = {img["id"]: (img.get("height"), img.get("width")) for img in jsonobj.get("images", [])}

count = 0.0
count_invisible = 0
count_ann = 0
# 统计变量
stats_visible_empty = 0      # visible_mask为空的数量
stats_invisible_non_empty = 0  # invisible_mask非空的数量
stats_total_objects = 0      # 总物体数量
stats_by_category = {}       # 按类别统计
for img_id in img_id_list:
    count += 1
    if not args.quiet:
        print("img_id", img_id, 100*count/len(img_id_list))

    ann_list = anns_by_image.get(img_id, [])

    count_ann += len(ann_list)
    if len(ann_list) > 0:
        height, width = img_hw.get(img_id, (None, None))
        if height is None or width is None:
            raise KeyError(f"Image id {img_id} missing height/width in images field")

        # Cache bitmasks per annotation (keyed by annotation id if present, else by index)
        bitmask_cache = {}
        valid_cache = {}

        def _is_valid_poly_seg(seg) -> bool:
            # seg is expected to be list[list[float]] (polygons)
            if not isinstance(seg, list) or len(seg) == 0:
                return False
            # RLE dict is not supported by this script
            if isinstance(seg, dict):
                return False
            for poly in seg:
                if not isinstance(poly, list) or len(poly) < 6 or (len(poly) % 2 != 0):
                    return False
            return True

        def _get_bitmask(ann, idx: int):
            key = ann.get("id", idx)
            if key in bitmask_cache:
                return bitmask_cache[key]
            seg = ann.get("segmentation", [])
            ok = valid_cache.get(key)
            if ok is None:
                ok = _is_valid_poly_seg(seg)
                valid_cache[key] = ok
            if not ok:
                bitmask_cache[key] = None
                return None
            bm = polygons_to_bitmask(seg, height, width)
            bitmask_cache[key] = bm
            return bm

        def _get_bbox_xyxy(ann):
            bbox = ann.get("bbox")
            if not isinstance(bbox, list) or len(bbox) != 4:
                return None
            return _bbox_xywh_to_xyxy(bbox)

        def _bboxes_intersect(a_xyxy, b_xyxy) -> bool:
            ax1, ay1, ax2, ay2 = a_xyxy
            bx1, by1, bx2, by2 = b_xyxy
            return (ax1 < bx2) and (ax2 > bx1) and (ay1 < by2) and (ay2 > by1)

        for index1, now_ann in enumerate(ann_list):
            # 特殊处理的类别：直接设为全部可见，不计算重叠
            if now_ann["category_id"] in special_category_ids:
                now_ann["invisible_mask"] = []
                now_ann["visible_mask"] = now_ann["segmentation"]
                json_new["annotations"].append(now_ann)
                continue
            now_ann['invisible_mask'] = []
            now_ann['visible_mask'] = []

            ann_bitmask1 = _get_bitmask(now_ann, index1)
            if ann_bitmask1 is None:
                json_new["annotations"].append(now_ann)
                continue

            # Use bbox-driven ROI to avoid full-image operations
            now_bbox_xyxy = _get_bbox_xyxy(now_ann)
            if now_bbox_xyxy is None:
                # Fall back to full image if bbox is missing
                now_roi = (0, height, 0, width)
            else:
                roi = _roi_from_bbox_xyxy(*now_bbox_xyxy, height=height, width=width)
                if roi is None:
                    json_new["annotations"].append(now_ann)
                    continue
                now_roi = roi

            y1, y2, x1, x2 = now_roi
            mask1_roi = ann_bitmask1[y1:y2, x1:x2]
            overlap_roi = np.zeros((y2 - y1, x2 - x1), dtype=bool)

            for index2, other_ann in enumerate(ann_list):
                if index2 == index1:
                    continue
                if other_ann["category_id"] in special_category_ids:
                    continue

                # bbox fast reject
                if now_bbox_xyxy is not None:
                    other_bbox_xyxy = _get_bbox_xyxy(other_ann)
                    if other_bbox_xyxy is not None and (not _bboxes_intersect(now_bbox_xyxy, other_bbox_xyxy)):
                        continue

                ann_bitmask2 = _get_bitmask(other_ann, index2)
                if ann_bitmask2 is None:
                    continue

                # Compute overlap only in ROI of now_ann
                overlap_roi |= (mask1_roi & ann_bitmask2[y1:y2, x1:x2])

            overlap_nnz = int(np.count_nonzero(overlap_roi))
            if overlap_nnz < 2:
                now_ann["invisible_mask"] = []
            else:
                # Avoid very expensive contour extraction for tiny regions
                if overlap_nnz < 20:
                    now_ann["invisible_mask"] = []
                    overlapping_polygon_local = []
                else:
                    overlapping_polygon_local = binary_mask_to_polygon(overlap_roi, tolerance=2)
                if len(overlapping_polygon_local) == 0:
                    now_ann["invisible_mask"] = []
                elif len(overlapping_polygon_local[0]) < 2 or len(overlapping_polygon_local[0]) % 2 != 0:
                    now_ann["invisible_mask"] = []
                else:
                    polys = []
                    _append_polygons_with_offset(polys, overlapping_polygon_local, x_off=x1, y_off=y1)
                    now_ann["invisible_mask"] = polys

            visible_roi = mask1_roi & (~overlap_roi)
            nonoverlap_nnz = int(np.count_nonzero(visible_roi))
            if nonoverlap_nnz < 2:
                now_ann["visible_mask"] = []
            else:
                if nonoverlap_nnz < 20:
                    now_ann["visible_mask"] = []
                    nonoverlapping_polygon_local = []
                else:
                    nonoverlapping_polygon_local = binary_mask_to_polygon(visible_roi, tolerance=2)
                if len(nonoverlapping_polygon_local) == 0:
                    now_ann["visible_mask"] = []
                elif len(nonoverlapping_polygon_local[0]) < 2 or len(nonoverlapping_polygon_local[0]) % 2 != 0:
                    now_ann["visible_mask"] = []
                else:
                    polys = []
                    _append_polygons_with_offset(polys, nonoverlapping_polygon_local, x_off=x1, y_off=y1)
                    now_ann["visible_mask"] = polys
            json_new["annotations"].append(now_ann)
            
            # 统计当前物体的可见/不可见部分情况
            stats_total_objects += 1
            category_id = now_ann["category_id"]
            if category_id not in stats_by_category:
                stats_by_category[category_id] = {
                    'total': 0, 'visible_empty': 0, 'invisible_non_empty': 0
                }
            stats_by_category[category_id]['total'] += 1
            
            if now_ann["visible_mask"] == []:
                stats_visible_empty += 1
                stats_by_category[category_id]['visible_empty'] += 1
            
            if now_ann["invisible_mask"] != []:
                stats_invisible_non_empty += 1
                stats_by_category[category_id]['invisible_non_empty'] += 1
            
            # 原有的调试输出（可选保留）
            if now_ann["visible_mask"] == []:
                count_invisible += 1
                # print(f"Category {category_id}: visible_empty {count_invisible}, rate {count_invisible*100.0/count_ann:.1f}%")
            
            if now_ann["invisible_mask"] != []:
                if not args.quiet:
                    print(f"Category {category_id}: has overlapping!")

with open(output_json_path, 'w') as f:
    json.dump(json_new, f)

# 打印详细的统计信息
print("\n" + "="*60)
print("📊 预处理统计信息")
print("="*60)
print(f"总物体数量: {stats_total_objects}")
print(f"可见部分为空的物体: {stats_visible_empty} ({stats_visible_empty/stats_total_objects*100:.1f}%)")
print(f"有不可见部分的物体: {stats_invisible_non_empty} ({stats_invisible_non_empty/stats_total_objects*100:.1f}%)")
print(f"正常处理的物体: {stats_total_objects - stats_visible_empty} ({(stats_total_objects - stats_visible_empty)/stats_total_objects*100:.1f}%)")

print("\n📋 按类别统计:")
print("-"*72)
print(f"{'类别ID':<8}{'总数':>8}{'可见空':>10}{'不可见':>10}{'可见空率':>12}{'不可见率':>12}")
print("-"*72)

for category_id in sorted(stats_by_category.keys()):
    stats = stats_by_category[category_id]
    total = stats['total']
    visible_empty = stats['visible_empty']
    invisible_non_empty = stats['invisible_non_empty']
    visible_empty_rate = visible_empty / total * 100 if total > 0 else 0
    invisible_rate = invisible_non_empty / total * 100 if total > 0 else 0
    print(f"{category_id:<8}{total:>8}{visible_empty:>10}{invisible_non_empty:>10}"
          f"{visible_empty_rate:>12.1f}%{invisible_rate:>12.1f}%")
print("="*60)