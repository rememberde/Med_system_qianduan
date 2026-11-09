import cv2
import os
import glob

def batch_draw_red_boxes(input_path, output_path, boxes):
    """
    input_path: 输入文件夹
    output_path: 输出文件夹
    boxes: 包含多个框坐标的列表，格式为 [((x1, y1), (x2, y2)), ...]
    """
    # 1. 创建输出目录
    if not os.path.exists(output_path):
        os.makedirs(output_path)

    # 颜色 BGR 格式：红色为 (0, 0, 255)
    color = (0, 0, 255)
    # 线条粗细
    thickness = 2

    # 2. 获取所有图片文件
    extensions = ['*.png', '*.jpg', '*.jpeg']
    image_files = []
    for ext in extensions:
        image_files.extend(glob.glob(os.path.join(input_path, ext)))

    if not image_files:
        print(f"在 {input_path} 中没有找到图片文件。")
        return

    print(f"开始处理，共计 {len(image_files)} 张图片，每张图绘制 {len(boxes)} 个框...")

    # 3. 循环处理每一张图
    for img_path in image_files:
        img = cv2.imread(img_path)
        if img is None:
            print(f"无法读取图片: {img_path}")
            continue

        # --- 核心修改：遍历列表绘制多个框 ---
        for pt1, pt2 in boxes:
            cv2.rectangle(img, pt1, pt2, color, thickness)

        # 获取文件名并保存
        filename = os.path.basename(img_path)
        save_path = os.path.join(output_path, filename)
        cv2.imwrite(save_path, img)

        print(f"已处理并保存: {filename}")

    print("\n所有图片处理完成！")

if __name__ == "__main__":
    # --- 在这里定义你的多个框坐标 ---
    # 格式：[ ( (左上角x, 左上角y), (右下角x, 右下角y) ), ... ]
    my_boxes = [
        # ((175, 299), (292, 429)),  # 第一个框 (你之前的坐标)
        ((93, 80), (118, 112)),  # 第二个框 (你之前的坐标)
        ((172, 79), (198, 123)),  # 第二个框 (你之前的坐标)
        ((164, 124), (198, 168)),  # 第二个框 (你之前的坐标)
    ]

    # input_folder = '/home/xjm/cdut/project/VGDoNet/detectron2-0.6/projects/VGDoNet/tools/cell'
    input_folder = '/home/xjm/cdut/project/VGDoNet/detectron2-0.6/projects/VGDoNet/tools/kaggle'
    output_folder = '/home/xjm/cdut/project/VGDoNet/detectron2-0.6/projects/VGDoNet/tools/kaggle1'

    batch_draw_red_boxes(input_folder, output_folder, my_boxes)