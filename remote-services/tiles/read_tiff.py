import cv2
import numpy as np
import xml.etree.ElementTree as ET
import tifffile
import argparse
import matplotlib.pyplot as plt  

from typing import Tuple, List

from skimage.metrics import structural_similarity as ssim


class qptiff_page():
    """
    page_header
    image_description
    
    """
    def __init__(self, file_path: str, page: tifffile.tifffile.TiffPage, 
                 page_index: int):
        self.file_path = file_path
        self.page_index = page_index
        self.page_header = {}
        self.image_description = None
        # self.page_header.update({"page_index": })
        for tag in page.tags.values():
            if tag.name == "ImageDescription":
                # XML 格式
                self.image_description = ET.fromstring(tag.value)
            else:
                name, value = tag.name, tag.value
                self.page_header[name] = value


    def get_array(self) -> np.ndarray:
        """
        Get the page array as numpy array.

        Parameters
        ----------
        file_path : str
            File path of the qptiff file. Needed to allow lazy loading
            of the arrays when needed.

        Returns
        -------
        arr: np.ndarray
            Numpy array of the page.

        """
        with tifffile.TiffFile(self.file_path) as tif:
            p = tif.pages[self.page_index]
            arr = p.asarray()
        return arr


class qptiff_resolution():
    """
    有同样分辨率图像的组合
    Groups several pages having the same resolution.
    """
    def __init__(self, file_path, tif: tifffile.tifffile.TiffFile, 
                 resolution: Tuple[int, int], 
                 page_indices: List[int]):
        self._width = resolution[0]
        self._height = resolution[1]
        self.pages = []
        for p_idx in page_indices:
            # 从 tif 中获取对应的页面
            p = tif.pages[p_idx]
            self.pages.append(qptiff_page(file_path, p, p_idx))
        

    def get_array(self):
        arr = np.zeros((len(self.pages), self._width, self._height), 
                       dtype=np.uint8)
        for i, p in enumerate(self.pages):
            arr[i, :, :] = p.get_array().T
        return arr



class qptiff():
    """
    Data model for a qptiff file. Tile data is stored in pages 
    in the tiff files, and the data model keeps this convention. 
    However, several pages with the same resolution are grouped together.
    
    Resolutions are sorted highest to lowest.
    
    qptiff.meta_header
    qptiff.resolution[0].resolution_header
    qptiff.resolution[0].get_array()
    qptiff.resolution[0].pages[0].page_header
    qptiff.resolution[0].pages[0].image_description
    qptiff.resolution[0].pages[0].get_array()
    
    """
    def __init__(self, file_path: str):
        self.file_path = file_path
        self.meta_header = {} # 元数据
        self.resolutions = [] # 与分辨率相关的对象
        with tifffile.TiffFile(file_path) as tif:
            # 添加一个键
            self.meta_header.update({"num_pages": len(tif.pages)})
            # 按照分辨率进行分组
            # res_set: (宽度, 高度) 
            # resolutions_dict: {页面对应: 宽度, 高度}
            res_set, resolutions_dict = self.group_pages_by_resolution(tif)
            print(res_set, resolutions_dict) 
            # 第一维从大到小排序
            res_ls = sorted(list(res_set), key = lambda x: x[0], reverse=True)
            # 页面与分辨率对应的情况(哪些页面分辨率相同)
            page_idx_ls = []
            for res in res_ls:
               page_idx_ls.append([int(key) for key, val in resolutions_dict.items() if val[0] == res[0] and val[1] == res[1]])
            # 按索引长度从大到小排序 ((39355, 55593), [0, 1, 2])
            multiplex_first = sorted(zip(res_ls, page_idx_ls), 
                                     key = lambda x: len(x[1]),
                                     reverse=True)
            for res in multiplex_first:
                self.resolutions.append(qptiff_resolution(file_path, tif, 
                                                          res[0], res[1]))
        print(self.meta_header)
        

    def group_pages_by_resolution(self, tif: tifffile.tifffile.TiffFile) -> Tuple[set, dict]:
        """
        从给定的 TIFF 文件中提取各个页面的分辨率信息
        For each page get the ImageWidth and compute the height to
        determine the dimensions.

        Parameters
        ----------
        tif : tifffile.tifffile.TiffFile
            Buffer object of the tiff file.

        Returns
        -------
        res_set : set
            Unique resolutions.
        resolution_dict : dict
            Resolution for each page index.
        """
        resolution_dict = {}
        res_set = set()
        # 页面索引以及当前对象
        for i, p in enumerate(tif.pages):
            for tag in p.tags.values():
                if tag.name == "ImageWidth":
                    width = tag.value
                    height = int(p.size / width)
            res = (width, height) # 将宽度和高度合成一个元组
            p_res = {str(i): res} # 页面, 分辨率
            # print(res)
            res_set.update([res]) # 添加新元素, 若已出现, 则忽略
            resolution_dict.update(p_res)
        return res_set, resolution_dict


parser = argparse.ArgumentParser()
parser.add_argument("--file_path", required=True)

if __name__ == "__main__":
    # args = parser.parse_args()
    args = "/home/jmxjiamingxu/cdut/project/qptiff/backend/qptfile/test.qptiff"
    # qp = qptiff(str(args.file_path))
    qp = qptiff(args)
    # print(len(qp.resolutions))
    ##################
    # qp.resolutions[0], qp.resolutions[1], qp.resolutions[2]... 都是各种分辨率
    # res4 是对应的矩阵
    # qp.resolutions[0].get_array() 矩阵非常大, 需要几分钟来读取
    ##################
    res4 = qp.resolutions[3].get_array()
    # print(res4.shape)
    # x1, x2 = 3000, 6500  # x 方向的起始和结束点  
    # y1, y2 = 3000, 6500  # y 方向的起始和结束点  
    
    
    # 切片图像数组以获取我们需要的部分  
    # 这里我们读取图像的一部分
    img_part = res4[:, 1000 : 1300, 1000 : 1300]  
    # img_part = res4[ : , : , : ]  
    # b, g, r = cv2.split(img_part)
    # img_part = cv2.cvtColor(img_part, cv2.COLOR_BGR2RGB)  
    # 显示所选图像部分  
    plt.figure(figsize=(10, 8))  # 可选：设置图形窗口大小  
    img_part = np.transpose(img_part, (2, 1, 0))
    img_part = img_part[ : , : , [2, 1, 0]]
    plt.imshow(img_part)  # 将维度转置为 (H, W, C)  
    # plt.imshow(img_part)  # 将维度转置为 (H, W, C)  
    plt.title("Part of the Image")  
    plt.axis('off')  # 不显示坐标轴  
    plt.show()  
    
    r = img_part[:,:,0]
    g = img_part[:,:,1]
    b = img_part[:,:,2]

    print('R vs G  SSIM:', ssim(r, g))
    print('R vs B  SSIM:', ssim(r, b))
    # print(img_part)