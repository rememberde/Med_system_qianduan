from typing import List, Any, Dict
class DetectionResultFormatter:
    """检测结果格式化器 - 将检测结果格式化为标准输出"""
    
    @staticmethod
    def format_results(predictions: List[Any]) -> Dict[str, Any]:
        """格式化检测结果"""
        result = []
        
        for i, prediction in enumerate(predictions):
            bbox = prediction.bbox.to_voc_bbox()
            x_min, y_min, x_max, y_max = bbox
            width = x_max - x_min
            height = y_max - y_min
            
            rect_data = {
                "rect": i + 1,
                "label": prediction.category.id,
                "coordinate": {
                    "startX": int(x_min),
                    "startY": int(y_min),
                    "width": int(width),
                    "height": int(height)
                }
            }
            result.append(rect_data)
        
        coordinates = [item['coordinate'] for item in result]
        labels = [item['label'] for item in result]
        
        return {
            "status": "success",
            "content": coordinates,
            "labels": labels,
            "total_objects": len(result)
        }
