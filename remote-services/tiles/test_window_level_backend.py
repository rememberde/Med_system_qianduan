#!/usr/bin/env python3
import numpy as np
from PIL import Image
from modules.ImageFilter import WindowLevelFilter

def main():
    img = Image.new('L', (10, 1), 0)
    arr = np.array(img, dtype=np.uint8)
    arr[0, :] = np.arange(10) * 25  # 0..225

    wl_bounds = WindowLevelFilter(window=100, level=255, enabled=True, algorithm='bounds')
    out_bounds = wl_bounds.apply(arr)
    print('bounds min,max=', int(out_bounds.min()), int(out_bounds.max()))

    wl_center = WindowLevelFilter(window=100, level=255, enabled=True, algorithm='center')
    out_center = wl_center.apply(arr)
    print('center min,max=', int(out_center.min()), int(out_center.max()))

    return 0

if __name__ == '__main__':
    exit(main())
