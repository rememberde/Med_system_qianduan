from datetime import datetime
import os

class OutputDirManager:
    """
    管理输出目录的包裹类，创建按年/月/日/时间组织的目录结构
    """
    def __init__(self, base_output_dir="./output", mode="train", dataset_name="custom"):
        """
        初始化输出目录管理器
        
        Args:
            base_output_dir (str): 基础输出目录路径
        """
        self.base_output_dir = base_output_dir
        self.mode = mode
        self.dataset_name = dataset_name
        self.output_dir = self._create_time_based_dir()
    
    def _create_time_based_dir(self):
        """
        创建基于时间的目录结构：年/月/日/时间
        
        Returns:
            str: 完整的输出目录路径
        """
        now = datetime.now()
        year = now.strftime("%Y")
        month = now.strftime("%m")
        day = now.strftime("%d")
        time = now.strftime("%H%M%S")
        
        # 创建目录结构：base_dir/year/month/day/time
        output_path = os.path.join(self.base_output_dir, year, month, day, self.mode, self.dataset_name, time)
        
        # 确保目录存在
        os.makedirs(output_path, exist_ok=True)
        
        return output_path
    
    def get_output_dir(self):
        """
        获取当前输出目录路径
        
        Returns:
            str: 输出目录路径
        """
        return self.output_dir