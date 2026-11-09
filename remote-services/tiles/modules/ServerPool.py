import os
import time
import logging
from pathlib import Path
from threading import Lock
from typing import Dict, Optional
from modules.ImageServiceManager import ImageServiceManager

logger = logging.getLogger(__name__)


class ServerPool:
    """管理QptiffServer实例的池子，支持按ufs获取/创建实例"""
    
    _instance = None
    _lock = Lock()
    
    BASE_DIR: str = os.getenv('qptiff_share', '/home/xjm/share/upload')
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(ServerPool, cls).__new__(cls)
            cls._instance.servers: Dict[str, 'QptiffServer'] = {}
            cls._instance.max_idle_time = 3600  # 1小时无访问则清理
        return cls._instance
    
    def set_server_class(self, server_class):
        """延迟设置服务器类，避免循环导入"""
        self.server_class = server_class
    
    def get_server(self, ufs: str) -> Optional['QptiffServer']:
        """获取或创建服务器实例"""
        with self._lock:
            self._cleanup_old_servers()
            
            if ufs not in self.servers:
                # 检查文件是否存在
                file_path = Path(self.BASE_DIR) / f"{ufs}.qptiff"
                if not file_path.exists():
                    logger.error("❌ File not found: %s", file_path)
                    return None
                
                # 创建新实例
                server = self.server_class(ufs)
                if server._service is None:  # 初始化失败
                    return None
                self.servers[ufs] = server
                logger.info("✅ Created new server for ufs: %s", ufs)
            else:
                # 更新访问时间
                self.servers[ufs].last_accessed = time.time()
                logger.debug("🔄 Reusing existing server for ufs: %s", ufs)
            
            return self.servers[ufs]
        
    def remove_server(self, ufs: str) -> bool:
        """根据 ufs 删除对应实例（如存在）"""
        with self._lock:
            server = self.servers.pop(ufs, None)
            if server is None:
                logger.debug("🟨 Server not found for ufs: %s, skip deletion", ufs)
                return False

            server.close()

            # 联动清理 ImageServiceManager
            file_path = Path(self.BASE_DIR) / f"{ufs}.qptiff"
            config_key = f"{file_path}_True_{server.TILE_SIZE}"
            with ImageServiceManager._lock:
                if config_key in ImageServiceManager._instances:
                    ImageServiceManager._instances[config_key].close()
                    del ImageServiceManager._instances[config_key]

            logger.info("🧹 Removed server for ufs: %s", ufs)
            return True
    
    def _cleanup_old_servers(self) -> None:
        """清理长时间未访问的实例"""
        current_time = time.time()
        to_remove = []
        
        for ufs, server in self.servers.items():
            if current_time - server.last_accessed > self.max_idle_time:
                to_remove.append(ufs)
                server.close()
                file_path = Path(self.BASE_DIR) / f"{ufs}.qptiff"
                config_key = f"{file_path}_True_{server.TILE_SIZE}"
                with ImageServiceManager._lock:
                    if config_key in ImageServiceManager._instances:
                        ImageServiceManager._instances[config_key].close()
                        del ImageServiceManager._instances[config_key]
                logger.info("🧹 Cleaned up idle server for ufs: %s", ufs)
        
        for ufs in to_remove:
            del self.servers[ufs]
    
    def cleanup_all(self) -> None:
        """清理所有实例"""
        with self._lock:
            for server in self.servers.values():
                # 关闭服务器实例
                server.close()
            # 清理所有ImageServiceManager实例（只需调用一次）
            ImageServiceManager.close_all()
            self.servers.clear()
            logger.info("🧹 Cleaned up all servers")