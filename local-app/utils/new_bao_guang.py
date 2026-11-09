from PIL import Image, ImageOps, ImageEnhance  
import cv2
import numpy as np  

def Overexposure(img):
    return ImageOps.solarize(img, threshold = 130)

def rgb_filter(img, channels_to_remove: list) -> Image:  
    r, g, b = img.split()  
    cnt = 0
    if 'red' in channels_to_remove:  
        r = Image.new('L', img.size)  # 移除红色通道  
        cnt += 1
    if 'green' in channels_to_remove:  
        g = Image.new('L', img.size)  # 移除绿色通道  
        cnt += 1
    if 'blue' in channels_to_remove:  
        b = Image.new('L', img.size)  # 移除蓝色通道  
        cnt += 1
    
    filtered_img = Image.merge('RGB', (r, g, b))  

    if cnt >= 2:  
        gray_img = filtered_img.convert('L')  # 转换为灰度图像  
        enhancer = ImageEnhance.Brightness(gray_img)  
        adjusted_img = enhancer.enhance(8)  
        return adjusted_img
            
    return filtered_img  

def reduce_overexposure(image, gamma=0.7, beta=-50):  
    """  
    对图像进行过度曝光处理，使较亮的区域变暗。  
    
    参数:  
    image_path: str, 输入图像的文件路径。  
    gamma: float, 伽马值，控制图像亮度变化。值小于1会使较亮区域变暗。  
    beta: int, 亮度调整值，减去该值以降低整个图像的亮度。  
    """  

    # 读取图像  
    # image = cv2.imread(image_path)  
    # if image is None:  
    #     print("Error: Could not read the image.")  
    #     return  

    # 将图像转换为浮点格式并归一化  
    # image_float = np.array(image).astype(np.float32) / 255.0  
    image_float = image.astype(np.float32) / 255.0  

    # 应用伽马校正  
    gamma_corrected_image = np.power(image_float, gamma)  # 应用伽马函数  

    # 增加亮度调整  
    adjusted_image = cv2.convertScaleAbs(gamma_corrected_image * 255 + beta)  # 加上偏移量并转换回0-255范围  

    # 创建图像显示窗口  
    # output_image = Image.fromarray(cv2.cvtColor(adjusted_image, cv2.COLOR_BGR2RGB))   
    output_image = Image.fromarray(adjusted_image)   
    # output_image = cv2.cvtColor(adjusted_image, cv2.COLOR_BGR2RGB)
    return output_image



def preprocessing1(img, channels_to_remove):
    # img = Image.open(image_path)
    img = rgb_filter(img, channels_to_remove)
    img = Overexposure(img)
    return img
    # img.save("save1.jpg")

def preprocessing2(img, channels_to_remove):
    img = reduce_overexposure(img, 2.0, -30)
    img.show()
    return preprocessing1(img, channels_to_remove)


# img = reduce_overexposure("3.jpg", 1.6, -30)
# img.show()
# img = Image.open("3.jpg")
# img = cv2.imread("3.jpg")  
# img1 = preprocessing1(img, ['green', 'blue'])

# img1.show()
# img2.show()

def show_preprocessing_image(img_path):
    img1 = Image.open(img_path)
    img1 = preprocessing1(img1, ['green', 'red'])
    img2 = cv2.imread(img_path)  
    img2 = preprocessing2(img2, ['green', 'blue'])
    # img1.show()
    # img2.show()

img_path = "3.jpg"
show_preprocessing_image(img_path)



