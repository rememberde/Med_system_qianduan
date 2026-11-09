import os
class ConfigManager:
    """配置管理器 - 统一管理所有配置参数"""
    
    def __init__(self):
        self.model_path = os.getenv('YOLO_MODEL_PATH', '/home/xjm/project/yolo/runs/detect/fluorescence_3class_20261006_overnight/weights/best.pt')
        self.model_rect_path = os.getenv('YOLO_MODEL_RECT_PATH', '/home/xjm/project/Annotationsystem/models/best_rect2.pt')
        self.device = os.getenv('YOLO_DEVICE', 'cuda:1')
        self.confidence_threshold = float(os.getenv('YOLO_CONFIDENCE', '0.05'))
        self.slice_height = int(os.getenv('SLICE_HEIGHT', '512'))
        self.slice_width = int(os.getenv('SLICE_WIDTH', '512'))
        self.overlap_height_ratio = float(os.getenv('OVERLAP_HEIGHT', '0.2'))
        self.overlap_width_ratio = float(os.getenv('OVERLAP_WIDTH', '0.2'))
        # self.server_host = os.getenv('SERVER_HOST', '0.0.0.0')
        self.server_host = '0.0.0.0'
        self.server_port = int(os.getenv('SERVER_PORT', '5202'))
        self.debug_mode = os.getenv('DEBUG_MODE', 'True').lower() == 'true'
