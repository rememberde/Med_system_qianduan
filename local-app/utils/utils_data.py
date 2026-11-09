from datetime import datetime
import os 
# 创建 datasets/xxxx-xx-xx文件夹, 并返回文件夹名字
def get_date_and_makedir():
    datasets = "datasets"
    today_date = datetime.now().strftime("%Y-%m-%d") 
    directory = os.path.join(datasets, today_date)
    if not os.path.exists(directory): os.makedirs(directory)
    return directory
