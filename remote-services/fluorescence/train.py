from ultralytics import YOLO
import os


if __name__ == '__main__':
# yolo 有几个预训练模型, n, s, m, l, x 大小, 这里使用 yolo11m.pt. 如果没有, 会自动下. 当然也可以不使用.
    # os.environ['ULTRALYTICS_SKIP_FONT_DOWNLOAD'] = '1'
    model = YOLO("yolo11m.pt") 
    train_params = {
            'data': "cell.yaml",   # 数据集配置文件路径，需要自定义修改
            'epochs': 300,               # 总训练轮次，默认值 100，范围 >= 1
            'imgsz': 640,               # 输入图像大小，默认值 640，范围 >= 32
            'batch': 32,                # 批次大小，默认值 16，范围 >= 1
            'save': True,               # 是否保存训练结果和模型，默认值 True
            'save_period': -1,          # 模型保存频率，默认值 -1，表示只保存最终结果
            'cache': False,             # 是否缓存数据集，默认值 False
            'device': [0, 1],             # 训练设备，默认值 None，支持 "cpu", "gpu"(device=0,1), 
            'workers': 16,               # 数据加载线程数，默认值 8，影响数据预处理速度
            'project': None,            # 项目名称，保存训练结果的目录，默认值 None
            'name': None,            # 训练运行的名称，用于创建子目录保存结果，默认值 None
            'exist_ok': False,          # 是否覆盖已有项目/名称目录，默认值 False
            'optimizer': 'auto',        # 优化器，默认值 'auto'，支持 'SGD', 'Adam', 'AdamW'
            'rect': False,              # 是否启用矩形训练（优化批次图像大小），默认值 False
            'resume': False,            # 是否从上次保存的检查点继续训练，默认值 False
            # 'resume': True,            # 是否从上次保存的检查点继续训练，默认值 False
            'amp': True,                # 是否启用自动混合精度（AMP）训练，默认值 True
            'freeze': None,             # 冻结模型的前 N 层，默认值 None
            'lr0': 0.01,                # 初始学习率，默认值 0.01，范围 >= 0
            'lrf': 0.01,                # 最终学习率与初始学习率的比值，默认值 0.01
            'dropout': 0.1,             # 随机失活率，用于防止过拟合，默认值 0.0
            'patience': 100,     # 如果 100 轮内效果没有更好, 就停止训练
        }
        # 进行训练
    results = model.train(**train_params)