#!/usr/bin/env python3
import argparse
from PIL import Image
import numpy as np
from analyzers import FluorescenceIntensityAnalyzer

def parse_bool(x):
    return str(x).strip().lower() in ('1', 'true', 'yes', 'y', 'on')

def parse_type(x):
    s = str(x).strip().lower()
    if s in ('0', 'red', 'r'):
        return 0
    if s in ('1', 'green', 'g'):
        return 1
    if s in ('2', 'yellow', 'y'):
        return 2
    return 0

def parse_rgb(x):
    s = str(x).strip().replace('(', '').replace(')', '')
    parts = [p.strip() for p in s.split(',') if p.strip() != '']
    if len(parts) == 3:
        try:
            return (int(parts[0]), int(parts[1]), int(parts[2]))
        except Exception:
            pass
    return (0, 0, 255)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--image', required=True)
    ap.add_argument('--type', default='red')
    ap.add_argument('--mode', default='simple_trim', choices=['simple_trim', 'simple', 'contrast_area'])
    ap.add_argument('--trim_ratio', type=float, default=0.2)
    ap.add_argument('--percentile', type=int, default=90)
    ap.add_argument('--threshold', type=int, default=25)
    ap.add_argument('--area_alpha', type=float, default=0.6)
    ap.add_argument('--background_color', default='0,0,255')
    ap.add_argument('--enable_visualization', default='true')
    ap.add_argument('--enable_intensity_display', default='true')
    ap.add_argument('--font_path', default=None)
    ap.add_argument('--font_size', type=int, default=14)
    args = ap.parse_args()

    img = Image.open(args.image).convert('RGB')
    w, h = img.size

    rects = [{'startX': 0, 'startY': 0, 'width': w, 'height': h}]
    t = parse_type(args.type)
    labels = [t]

    bg = parse_rgb(args.background_color)
    analyzer = FluorescenceIntensityAnalyzer(
        calculator_type='color',
        enable_visualization=parse_bool(args.enable_visualization),
        enable_intensity_display=parse_bool(args.enable_intensity_display),
        top_k=1,
        font_path=args.font_path,
        font_size=int(args.font_size),
        background_color=bg,
        threshold=int(args.threshold),
        area_alpha=float(args.area_alpha),
        mode=str(args.mode),
        percentile=int(args.percentile),
        trim_ratio=float(args.trim_ratio)
    )

    results = analyzer.analyze_fluorescence(img, rects, labels)
    res = results[0]
    formatted = analyzer.format_labels_with_intensity(labels)

    print('size=', (w, h))
    print('type=', t)
    print('mode=', args.mode)
    print('intensity_norm=', f'{res.normalized_intensity:.4f}')
    print('intensity_raw=', f'{res.raw_intensity:.2f}')
    print('confidence=', f'{res.confidence:.4f}')
    if res.details:
        for k in sorted(res.details.keys()):
            v = res.details[k]
            if isinstance(v, float):
                print(k, f'{v:.4f}')
            else:
                print(k, v)
    print('label=', formatted[0])
    print('vis_dir=', analyzer.vis_dir)
    return 0

if __name__ == '__main__':
    exit(main())
