import os
import cv2  
import numpy as np  
import json

def get_mask(path, filename, _width, _height):
    # 定义多边形的顶点  
    DATASET_PATH = path
    datasets_path = os.path.join(DATASET_PATH, filename + "_polygons_coordinate.txt")

    # 读取多边形坐标  
    with open(datasets_path, 'r', encoding="utf-8") as file:  
        data = json.load(file)   

    # 创建一个空白图像  
    height, width = _height, _width  # 图像的高度和宽度  
    mask = np.zeros((height, width), dtype=np.uint8)  

    # 遍历所有多边形并绘制  
    for item in data:  
    # 提取多边形的坐标  
        coordinates = item['coordinate']  # 获取每个多边形的坐标  
        # 将坐标转换为 NumPy 数组  
        polygon_points = np.array([[point['x'], point['y']] for point in coordinates], dtype=np.int32)  
        # 绘制填充多边形  cle
        cv2.fillPoly(mask, [polygon_points], color=255) 

    # 保存掩码为文件  
    save_path = os.path.join(DATASET_PATH, f"{filename}_binary_mask.png")
    cv2.imwrite(save_path, mask)
    return save_path