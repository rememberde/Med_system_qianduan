import requests
import io
import time
from campus_network import campus_proxies
def get_donet_results(image, filename,visualize=False, save_result=False):
    # 将PIL图像转换为bytes
    img_byte_arr = io.BytesIO()
    image.save(img_byte_arr, format='PNG')
    img_byte_arr = img_byte_arr.getvalue()
    
    files = {'image': (filename, img_byte_arr, 'image/png')}
    data = {
        'visualize': str(visualize).lower(),
        # 'save_result': str(save_result).lower()
    }
    proxies = campus_proxies()
    response = requests.post('http://172.27.111.135:5204/predict', files=files, data=data, proxies=proxies)
    result = response.json()
    return result["masks"]
