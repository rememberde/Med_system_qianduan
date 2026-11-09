#!/usr/bin/env python
"""Convert CISD.json (edf images) -> COCO, split 6:2:2, then leave raw json for preprocess."""
import json
import os
import random
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
import pycocotools.mask as mask_util

SRC = Path("/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/ttmp/CISD")
DST = Path("/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/cisd")
EDF = SRC / "edf"
SEED = 42
RATIOS = {"train": 0.6, "val": 0.2, "test": 0.2}
CAT_NAMES = ["SUPERFICIAL", "UROTHELIAL"]
name2id = {n: i for i, n in enumerate(CAT_NAMES)}


def log(msg):
    print(msg, flush=True)


def decode_mask(rle, height: int, width: int) -> np.ndarray:
    """Decode CISD uncompressed RLE into an HxW binary mask.

    CISD labels size as [H, W], but its counts are encoded in the transposed
    convention. Decoding with size=[W, H] and then transposing yields a mask
    that aligns with the edf image pixels.
    """
    # Decode as (W, H), then transpose -> (H, W)
    m = mask_util.decode(
        mask_util.frPyObjects(
            {"counts": rle["counts"], "size": [width, height]},
            width,
            height,
        )
    )
    if m.ndim == 3:
        m = m[:, :, 0]
    return m.T.astype(np.uint8)


def binary_mask_to_polygon(binary_mask, epsilon_ratio=0.0):
    """Fast polygonize via OpenCV contours (default: no approximation)."""
    polygons = []
    m = (binary_mask > 0).astype(np.uint8)
    contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    for cnt in contours:
        if cnt.shape[0] < 3:
            continue
        if epsilon_ratio > 0:
            peri = cv2.arcLength(cnt, True)
            approx = cv2.approxPolyDP(cnt, epsilon_ratio * peri, True)
        else:
            approx = cnt
        if approx.shape[0] < 3:
            continue
        seg = approx.reshape(-1, 2).astype(np.float32).ravel().tolist()
        if len(seg) >= 6:
            polygons.append(seg)
    return polygons


def main():
    log("Loading CISD.json ...")
    raw = json.load(open(SRC / "CISD.json"))
    assets = raw["assets"]
    log(f"assets={len(assets)}")

    images_meta = []
    skipped_empty = 0
    for i, asset in enumerate(assets):
        if (i + 1) % 500 == 0 or i == 0:
            log(f"  convert progress {i+1}/{len(assets)}")
        fn = asset["file_name"]
        img_path = EDF / fn
        if not img_path.exists():
            raise FileNotFoundError(img_path)
        with Image.open(img_path) as im:
            W, H = im.size

        objects = []
        for ann_group in asset.get("annotations", []):
            for obj in ann_group.get("data", []):
                cat = obj["category_name"]
                if cat not in name2id:
                    continue
                rle = obj["mask"]
                if list(rle["size"]) != [H, W]:
                    raise ValueError(f"size mismatch {fn}: rle={rle['size']} img={[H, W]}")
                mask = decode_mask(rle, height=H, width=W)
                if mask.shape != (H, W):
                    raise ValueError(f"decoded mask shape {mask.shape} != {(H, W)} for {fn}")
                if int(mask.sum()) == 0:
                    continue
                polys = binary_mask_to_polygon(mask, epsilon_ratio=0.0)
                if not polys:
                    continue
                ys, xs = np.where(mask > 0)
                x0, y0 = float(xs.min()), float(ys.min())
                x1, y1 = float(xs.max() + 1), float(ys.max() + 1)
                objects.append(
                    {
                        "category_id": name2id[cat],
                        "bbox": [x0, y0, x1 - x0, y1 - y0],  # COCO xywh from mask
                        "area": float(mask.sum()),
                        "segmentation": polys,
                        "iscrowd": 0,
                    }
                )
        if not objects:
            skipped_empty += 1
            continue
        images_meta.append({"file_name": fn, "width": W, "height": H, "objects": objects})

    log(f"usable images={len(images_meta)}, skipped_empty={skipped_empty}")

    rng = random.Random(SEED)
    idxs = list(range(len(images_meta)))
    rng.shuffle(idxs)
    n = len(idxs)
    n_train = int(n * RATIOS["train"])
    n_val = int(n * RATIOS["val"])
    splits_idx = {
        "train": idxs[:n_train],
        "val": idxs[n_train : n_train + n_val],
        "test": idxs[n_train + n_val :],
    }
    log({k: len(v) for k, v in splits_idx.items()})

    for split in ["train", "val", "test"]:
        (DST / split).mkdir(parents=True, exist_ok=True)
    (DST / "annotations" / "raw").mkdir(parents=True, exist_ok=True)

    edf_link = DST / "edf"
    if not edf_link.exists():
        os.symlink(EDF, edf_link)

    manifest = {
        "seed": SEED,
        "ratios": RATIOS,
        "image_source": "edf",
        "source_json": str(SRC / "CISD.json"),
        "categories": CAT_NAMES,
        "counts": {},
        "splits": {},
    }

    for split, index_list in splits_idx.items():
        images, annotations = [], []
        ann_id = 1
        by_cat = Counter()
        file_names = []
        for new_id, old_i in enumerate(index_list, start=1):
            meta = images_meta[old_i]
            fn = meta["file_name"]
            file_names.append(fn)
            images.append(
                {"id": new_id, "file_name": fn, "width": meta["width"], "height": meta["height"]}
            )
            dst = DST / split / fn
            if dst.exists() or dst.is_symlink():
                dst.unlink()
            os.symlink((EDF / fn).resolve(), dst)
            for obj in meta["objects"]:
                annotations.append(
                    {
                        "id": ann_id,
                        "image_id": new_id,
                        "category_id": obj["category_id"],
                        "bbox": obj["bbox"],
                        "area": obj["area"],
                        "segmentation": obj["segmentation"],
                        "iscrowd": 0,
                        "visible_mask": [],
                        "invisible_mask": [],
                    }
                )
                by_cat[f"{obj['category_id']}_{CAT_NAMES[obj['category_id']]}"] += 1
                ann_id += 1

        coco = {
            "info": {
                "description": "CISD converted to COCO (edf images), split 6:2:2",
                "version": "1.0",
                "year": 2026,
                "date_created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "image_source": "edf",
            },
            "licenses": [{"id": 1, "name": "unknown", "url": ""}],
            "categories": [
                {"id": i, "name": n, "supercategory": "cell"} for i, n in enumerate(CAT_NAMES)
            ],
            "images": images,
            "annotations": annotations,
        }
        out_raw = DST / "annotations" / "raw" / f"cisd_{split}.json"
        with open(out_raw, "w") as f:
            json.dump(coco, f)
        manifest["counts"][split] = {
            "images": len(images),
            "instances": len(annotations),
            "by_category": dict(by_cat),
        }
        manifest["splits"][split] = file_names
        log(f"wrote {out_raw} images={len(images)} anns={len(annotations)} by_cat={dict(by_cat)}")

    with open(DST / "annotations" / "split_manifest.json", "w") as f:
        json.dump(manifest, f, indent=2)
    log(f"done convert+split -> {DST}")


if __name__ == "__main__":
    main()
