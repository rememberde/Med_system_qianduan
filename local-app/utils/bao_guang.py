import cv2  
import numpy as np  
import os
from PIL import Image
import matplotlib.pyplot as plt  

def rgb_filter(image_path: str, channels_to_remove: list) -> Image:  
    """  
    对输入图像进行红、绿、蓝通道滤波，移除指定通道的颜色，并可选地显示灰度图。  
    
    :param image_path: 输入图像的路径  
    :param channels_to_remove: 要移除的通道，列表包含 'red', 'green', 'blue'  
    :param display_gray: 是否显示灰度图像  
    :return: 处理后的图像  
    """  
    img = Image.open(image_path)  
    r, g, b = img.split()  
    
    cnt = 0
    # 创建新的图像通道  
    if 'red' in channels_to_remove:  
        r = Image.new('L', img.size)  # 移除红色通道  
        cnt += 1
    if 'green' in channels_to_remove:  
        g = Image.new('L', img.size)  # 移除绿色通道  
        cnt += 1
    if 'blue' in channels_to_remove:  
        b = Image.new('L', img.size)  # 移除蓝色通道  
        cnt += 1
    
    # 合并通道  
    filtered_img = Image.merge('RGB', (r, g, b))  

    # 可选显示灰度图  
    if cnt >= 2:  
        # gray_img = filtered_img.convert('L')  # 转换为灰度图像  
        plt.imshow(filtered_img, cmap='gray')  
        plt.axis('off')  # 关闭坐标轴  
        plt.title("Gray Image")  
        plt.show()  # 显示灰度图  
        return filtered_img
        # gray_img.show()
        
    return filtered_img  

def overexpose_image(image_path: str, factor: float) -> Image:  
    """  
    对输入图像进行曝光过度处理。  
    
    :param image_path: 输入图像的路径  
    :param factor: 曝光因子，值越大越曝光（建议在 1 到 3.0 之间）  
    :return: 处理后的图像  
    """  
    img = Image.open(image_path)  
    img = img.convert('RGB')  
    
    # 将图像的每个像素的 RGB 值进行增亮处理  
    overexposed_img = Image.eval(img, lambda x: min(255, int(x * factor)))  
    
    return overexposed_img  

def adjust_exposure(image, alpha=1.0, beta=0):  
    """  
    调整图像的曝光。  
    
    参数：  
    - image: 输入图像（numpy array）  
    - alpha: 对比度控制因子（>1增加对比度，<1减小）  
    - beta: 亮度控制因子（>0增加亮度，<0减小）  
    
    返回：  
    - 调整后的图像  
    """  
    # 调整曝光  
    adjusted = cv2.convertScaleAbs(image, alpha=alpha, beta=beta)  
    return adjusted  

def display_images(original, adjusted):  
    """  
    显示原始和调整后的图像。  
    
    参数：  
    - original: 原始图像（numpy array）  
    - adjusted: 调整后的图像（numpy array）  
    """  
    cv2.imshow('Original Image', original)  
    cv2.imshow('Adjusted Image', adjusted)  
    cv2.waitKey(0)  
    cv2.destroyAllWindows()  

def histogram_equalization(image_path):  
    """  
    进行直方图均衡化处理并显示原始与均衡化后的图像。  
    
    参数:  
    image_path: str, 输入图像的文件路径。  
    """  

    # 读取一副灰度图像  
    image = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)  
    if image is None:  
        print("Error: Could not read the image.")  
        return  

    # 进行直方图均衡化  
    equalized_image = cv2.equalizeHist(image)  

    # 创建图像显示窗口  
    plt.figure(figsize=(10, 4))  
    
    # 显示原始图像  
    plt.subplot(1, 2, 1)  
    plt.title('Original Image')  
    plt.imshow(cv2.imread(image_path))  
    plt.axis('off')  # 关闭坐标轴  

    # 显示均衡化后的图像  
    plt.subplot(1, 2, 2)  
    plt.title('Equalized Image')  
    plt.imshow(equalized_image, cmap='gray')  
    plt.axis('off')  # 关闭坐标轴  

    plt.show()  # 展示所有图像  

def gamma_correction(image_path, gamma, output_path):  
    """  
    对图像进行伽马校正并显示原始图像和校正后的图像。  
    
    参数:  
    image_path: str, 输入图像的文件路径。  
    gamma: float, 伽马值, 控制图像亮度的参数。  
    output_path: str, 输出校正后图像的文件路径。  
    """  

    # 读取一副图像  
    image = cv2.imread(image_path)  
    if image is None:  
        print("Error: Could not read the image.")  
        return  

    # 将图像转换为浮点格式并归一化  
    image_float = image / 255.0  

    # 应用伽马校正  
    corrected_image = np.power(image_float, gamma)  # 应用伽马函数  
    corrected_image = (corrected_image * 255).astype(np.uint8)  # 转回到0-255范围内的整数格式  

    # 保存校正后的图像  
    cv2.imwrite(output_path, corrected_image)  # 保存处理后的图像到指定路径  

    # 创建图像显示窗口  
    plt.figure(figsize=(10, 4))  
    
    # 显示原始图像  
    plt.subplot(1, 2, 1)  
    plt.title('Original Image')  
    plt.imshow(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))  # 转换为RGB格式以正确显示  
    plt.axis('off')  # 关闭坐标轴  

    # 显示伽马校正后的图像  
    plt.subplot(1, 2, 2)  
    plt.title('Gamma Corrected Image (gamma={})'.format(gamma))  
    plt.imshow(cv2.cvtColor(corrected_image, cv2.COLOR_BGR2RGB))  # 转换为RGB格式以正确显示  
    plt.axis('off')  # 关闭坐标轴  

    plt.show()  # 展示所有图像  

def adaptive_histogram_equalization(image_path):  
    """  
    对图像进行自适应直方图均衡化，并显示原始与均衡化后的图像。  
    
    参数:  
    image_path: str, 输入图像的文件路径。  
    """  

    # 读取图像并转换为灰度图像  
    image = cv2.imread(image_path)  
    if image is None:  
        print("Error: Could not read the image.")  
        return  
    gray_image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)  

    # 自适应直方图均衡化  
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))  
    equalized_image = clahe.apply(gray_image)  

    # 创建图像显示窗口  
    plt.figure(figsize=(10, 4))  
    
    # 显示原始图像  
    plt.subplot(1, 2, 1)  
    plt.title('Original Image')  
    plt.imshow(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))  # 转换为RGB格式以正确显示  
    plt.axis('off')  # 关闭坐标轴  

    # 显示自适应均衡化后的图像  
    plt.subplot(1, 2, 2)  
    plt.title('Adaptive Histogram Equalization')  
    plt.imshow(equalized_image, cmap='gray')  
    plt.axis('off')  # 关闭坐标轴  

    plt.show()  # 展示所有图像  

def reduce_overexposure(image_path, output_path, gamma=0.7, beta=-50):  
    """  
    对图像进行过度曝光处理，使较亮的区域变暗。  
    
    参数:  
    image_path: str, 输入图像的文件路径。  
    gamma: float, 伽马值，控制图像亮度变化。值小于1会使较亮区域变暗。  
    beta: int, 亮度调整值，减去该值以降低整个图像的亮度。  
    """  

    # 读取图像  
    image = cv2.imread(image_path)  
    if image is None:  
        print("Error: Could not read the image.")  
        return  

    # 将图像转换为浮点格式并归一化  
    image_float = image.astype(np.float32) / 255.0  

    # 应用伽马校正  
    gamma_corrected_image = np.power(image_float, gamma)  # 应用伽马函数  

    # 增加亮度调整  
    adjusted_image = cv2.convertScaleAbs(gamma_corrected_image * 255 + beta)  # 加上偏移量并转换回0-255范围  

    # 创建图像显示窗口  
    # plt.figure(figsize=(10, 4))  
    
    # # # 显示原始图像  
    # plt.subplot(1, 2, 1)  
    # plt.title('Original Image')  
    # plt.imshow(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))  # 转换为RGB格式以正确显示  
    # plt.axis('off')  # 关闭坐标轴  

    # # # 显示调整后的图像  
    # plt.subplot(1, 2, 2)  
    # plt.title('Reduced Overexposure')  
    # output_image = cv2.cvtColor(adjusted_image, cv2.COLOR_BGR2RGB)
    # plt.imshow(output_image)  # 转换为RGB格式以正确显示  
    # plt.axis('off')  # 关闭坐标轴  
    # plt.show()
    # cv2.imwrite(output_path, output_image)
    # plt.show()  # 展示所有图像  
    # plt.figure(figsize=(10, 4))  
    # plt.subplot(1, 1, 1)  
    # plt.imshow(cv2.cvtColor(adjusted_image, cv2.COLOR_BGR2RGB))

    return adjusted_image

# filtered_image = rgb_filter('utils/2.jpg', ['red', 'green']) 
# if filtered_image: 
#     # filtered_image.show()  

# gamma_correction('3.jpg', 0.3, 'res.jpg')
# adaptive_histogram_equalization('3.jpg')
img = reduce_overexposure('3.jpg', 'res23.jpg', gamma=2.0, beta=-30) 
plt.figure(figsize=(10, 4))  # 新建一个窗口  
plt.subplot(1, 1, 1) 
plt.title('new')  
plt.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))  # 确保颜色正确  
plt.axis('off')  # 关闭坐标轴  
plt.imshow(img)
plt.show()



# 使用曝光过度功能  
# overexposed_image = overexpose_image('utils/2.jpg', 1.5)  # 曝光加强 2倍  
# overexposed_image.show()  
# image_path = 'utils/2.jpg'
# image = cv2.imread(image_path)  
# exposure_compensated  = adjust_exposure(image, alpha=2, beta=40)  # 曝光加强 2倍  
# display_images(image, exposure_compensated)