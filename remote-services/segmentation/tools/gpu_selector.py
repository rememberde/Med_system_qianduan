import pynvml

class GPUSelector:
    def __init__(self):
        """初始化 NVML"""
        try:
            pynvml.nvmlInit()
            self.initialized = True
            self.device_count = pynvml.nvmlDeviceGetCount()
        except pynvml.NVMLError as e:
            print(f"[GPUSelector] NVML 初始化失败: {e}")
            self.initialized = False
            self.device_count = 0

    def get_gpu_memory_usage(self):
        """获取所有 GPU 的当前显存占用（MiB）"""
        if not self.initialized:
            return []

        usages = []
        for i in range(self.device_count):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)
            mem_info = pynvml.nvmlDeviceGetMemoryInfo(handle)
            used_mib = mem_info.used // (1024 ** 2)
            usages.append(used_mib)
        return usages

    def get_lowest_memory_gpu(self):
        """
        返回当前显存占用最低的 GPU ID
        如果没有可用 GPU，返回 "cpu"
        """
        if not self.initialized or self.device_count == 0:
            return "cpu"

        usages = self.get_gpu_memory_usage()
        if not usages:
            return "cpu"

        min_used = min(usages)
        best_gpu_id = usages.index(min_used)
        return best_gpu_id

    def print_gpu_status(self):
        """打印每张 GPU 的显存使用情况（可选，用于调试）"""
        if not self.initialized:
            print("[GPUSelector] NVML 未初始化")
            return

        usages = self.get_gpu_memory_usage()
        for i, used in enumerate(usages):
            print(f"GPU {i}: 显存使用 {used} MiB")

    def __del__(self):
        """析构时关闭 NVML（如果已初始化）"""
        if getattr(self, 'initialized', False):
            try:
                pynvml.nvmlShutdown()
            except Exception:
                pass  # 忽略 shutdown 错误

gpu_selector = GPUSelector()
gpu_id = gpu_selector.get_lowest_memory_gpu()
print(f"当前显存占用最低的 GPU ID: {gpu_id}")
