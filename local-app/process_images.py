import os
import shutil
import argparse

def process_images(input_folder):
    # 在输入文件夹下创建输出文件夹
    images_dir = os.path.join(input_folder, 'images')
    labels_dir = os.path.join(input_folder, 'labels')
    os.makedirs(images_dir, exist_ok=True)
    os.makedirs(labels_dir, exist_ok=True)
    
    # 遍历输入文件夹中的所有文件
    for filename in os.listdir(input_folder):
        if filename.endswith('.png') or filename.endswith('.jpg'):
            src_path = os.path.join(input_folder, filename)
            
            # 处理带有_binary_mask的图片
            if '_binary_mask' in filename:
                # 移除_binary_mask后缀
                new_filename = filename.replace('_binary_mask', '')
                dst_path = os.path.join(labels_dir, new_filename)
            else:
                # 原始图片直接复制到images文件夹
                dst_path = os.path.join(images_dir, filename)
            
            # 复制文件
            shutil.copy2(src_path, dst_path)

def main():
    parser = argparse.ArgumentParser(description='处理图片文件，将其分类到images和labels文件夹')
    parser.add_argument('input_folder', help='输入文件夹的路径')
    args = parser.parse_args()
    
    process_images(args.input_folder)
    print('处理完成！图片已分类到images和labels文件夹')

if __name__ == '__main__':
    main()