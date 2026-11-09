#!/usr/bin/env bash
set -euo pipefail
source /home/xjm/miniconda3/etc/profile.d/conda.sh
conda activate web
cd /home/xjm/project/yolo
STAMP=20261006_overnight
LOG=/home/xjm/project/yolo/runs/detect/fluorescence_3class_${STAMP}.log
mkdir -p /home/xjm/project/yolo/runs/detect
{
  echo "[INFO] start $(date '+%F %T')"
  echo "[INFO] data=/home/xjm/project/yolo/cell_3class.yaml"
  echo "[INFO] base=/home/xjm/project/Annotationsystem/models/best_0613.pt"
  yolo detect train \
    model=/home/xjm/project/Annotationsystem/models/best_0613.pt \
    data=/home/xjm/project/yolo/cell_3class.yaml \
    epochs=800 \
    patience=200 \
    imgsz=960 \
    batch=16 \
    device=3 \
    workers=8 \
    optimizer=auto \
    lr0=0.005 \
    close_mosaic=20 \
    project=/home/xjm/project/yolo/runs/detect \
    name=fluorescence_3class_${STAMP} \
    save_period=50
  echo "[INFO] end $(date '+%F %T')"
} 2>&1 | tee -a "$LOG"
