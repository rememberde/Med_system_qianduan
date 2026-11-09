#!/usr/bin/env python3
"""
测试z=13层级的所有瓦片切片
图像尺寸: 1229x1737, 瓦片大小: 512x512
瓦片数量: 3x4=12个
"""

import os
import requests
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

def download_tile(z, x, y, save_dir):
    """下载单个瓦片"""
    url = f"http://localhost:8000/tiles/{z}/{x}/{y}.jpg"
    filename = os.path.join(save_dir, f"{z}-{x}-{y}.jpg")
    
    try:
        response = requests.get(url, timeout=30)
        if response.status_code == 200:
            with open(filename, 'wb') as f:
                f.write(response.content)
            print(f"✓ 成功下载瓦片 {z}-{x}-{y}.jpg")
            return True
        else:
            print(f"✗ 下载失败 {z}-{x}-{y}.jpg, 状态码: {response.status_code}")
            return False
    except Exception as e:
        print(f"✗ 下载错误 {z}-{x}-{y}.jpg: {e}")
        return False

def main():
    # 参数设置
    z = 7
    x_tiles = 3  # X方向瓦片数量
    y_tiles = 4  # Y方向瓦片数量
    x_start = 20
    y_start = 20
    num = 5
    x_num = 4
    y_num = 5
    
    # 创建保存目录
    save_dir = "test_gen"
    os.makedirs(save_dir, exist_ok=True)
    
    print(f"开始测试z={z}层级的所有瓦片切片")
    print(f"瓦片范围: x=0-{x_tiles-1}, y=0-{y_tiles-1}")
    print(f"保存目录: {save_dir}")
    print("-" * 50)
    
    # 使用线程池并发下载
    tasks = []
    with ThreadPoolExecutor(max_workers=4) as executor:
        # for x in range(x_tiles):
        #     for y in range(y_tiles):
        for x in range(x_num):
            for y in range(y_num):
                task = executor.submit(download_tile, z, y, x, save_dir)
                tasks.append(task)
        
        # 等待所有任务完成
        success_count = 0
        for future in as_completed(tasks):
            if future.result():
                success_count += 1
    
    print("-" * 50)
    print(f"测试完成! 成功下载: {success_count}/{x_tiles * y_tiles} 个瓦片")
    
    # 检查文件
    files = os.listdir(save_dir)
    print(f"保存目录中的文件数量: {len(files)}")
    
    if files:
        print("生成的文件列表:")
        for file in sorted(files):
            file_path = os.path.join(save_dir, file)
            file_size = os.path.getsize(file_path)
            print(f"  {file} ({file_size} bytes)")

if __name__ == "__main__":
    main()