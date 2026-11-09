from feedback_parameter_preview import preview as preview_feedback_parameters
import os
import io
import json
import numpy as np
from PIL import Image
from flask import Flask, request, jsonify
import base64
from io import BytesIO

from configs.config import ConfigManager
from detect.yolo_detect import YoloDetector
from result_format.result_formatter import DetectionResultFormatter
from regions.region_service import RegionService
from regions.region_visualizer import RegionVisualizer
from feedback_training import FluorescenceFeedbackTrainer


class FlaskApp:
    """Flask应用类 - 整合所有组件的Web服务"""
    
    def __init__(self):
        self.config = ConfigManager()
        self.detector = YoloDetector(self.config)
        self.feedback_trainer = FluorescenceFeedbackTrainer(self.config)
        self.app = Flask(__name__)
        self._setup_routes()
    
    def _setup_routes(self) -> None:
        """设置路由"""
        self.app.route('/imgRectDetect', methods=['POST'])(self.img_rect_detect)
        self.app.route('/health', methods=['GET'])(self.health_check)
        self.app.route('/generateRegions', methods=['POST'])(self.generate_regions)
        self.app.route('/feedback/models', methods=['GET'])(self.feedback_models)
        self.app.route('/feedback/models/<model_id>', methods=['DELETE'])(self.feedback_delete_model)
        self.app.route('/feedback/parameters', methods=['POST'])(self.feedback_parameters)
        self.app.route('/feedback/jobs', methods=['GET'])(self.feedback_jobs)
        self.app.route('/feedback/jobs', methods=['POST'])(self.feedback_create_job)
        self.app.route('/feedback/jobs/<job_id>', methods=['GET'])(self.feedback_job)
        self.app.route('/feedback/jobs/<job_id>', methods=['DELETE'])(self.feedback_delete_job)
        self.app.route('/feedback/jobs/<job_id>/pause', methods=['POST'])(self.feedback_pause_job)
    
    def img_rect_detect(self):
        """矩形检测接口"""
        print("准备矩形检测")
        
        if not self.detector.is_ready():
            return jsonify({"status": "error", "message": "检测模型未加载"}), 500
        
        if 'file' not in request.files:
            return jsonify({"status": "error", "message": "缺少文件"}), 400
        
        try:
            file = request.files['file']
            image = Image.open(io.BytesIO(file.read()))
            progress_callback_url = request.form.get('progress_callback_url')
            progress_start = float(request.form.get('progress_start', 60))
            progress_end = float(request.form.get('progress_end', 85))
            try:
                payload = json.loads(request.form.get('data', '{}'))
            except Exception:
                payload = {}
            model_id = (
                request.form.get('fluorescenceModelId')
                or request.form.get('fluorescence_model_id')
                or payload.get('fluorescenceModelId')
                or payload.get('fluorescence_model_id')
            )
            confidence_threshold = self._parse_confidence(
                request.form.get('fluorescenceConfidence'),
                request.form.get('fluorescence_confidence'),
                request.form.get('fluorescenceScoreThreshold'),
                request.form.get('fluorescence_score_threshold'),
                request.form.get('score_thresh'),
                request.form.get('confidence'),
                payload.get('fluorescenceConfidence'),
                payload.get('fluorescence_confidence'),
                payload.get('fluorescenceScoreThreshold'),
                payload.get('fluorescence_score_threshold'),
                default=self.config.confidence_threshold,
            )
            model_path = None
            if model_id:
                model_path = self.feedback_trainer._resolve_model_path(model_id)
                if not model_path or not model_path.exists():
                    return jsonify({"status": "error", "message": "选择的荧光点模型不存在"}), 400
            
            # 方案 A：直接在当前滤镜后的 RGB 图上做一次三分类检测。
            # red / green / yellow 都是人工最终判读类别，不再按通道过滤后合成黄色。
            predictions = self.detector.detect_objects(
                image,
                [],
                progress_callback_url=progress_callback_url,
                progress_start=progress_start,
                progress_end=progress_end,
                progress_label="荧光点三分类检测",
                model_path=str(model_path) if model_path else None,
                confidence_threshold=confidence_threshold,
            )

            response_data = DetectionResultFormatter.format_results(predictions)
            return jsonify(response_data), 200
            
        except Exception as e:
            print(f"检测过程出错: {e}")
            return jsonify({"status": "error", "message": str(e)}), 500
    
    @staticmethod
    def _parse_confidence(*values, default=0.05):
        for value in values:
            if value is None or value == "":
                continue
            try:
                parsed = float(value)
            except (TypeError, ValueError):
                continue
            return max(0.0, min(1.0, parsed))
        return default

    def health_check(self):
        """健康检查接口"""
        return jsonify({
            "status": "healthy",
            "model_loaded": self.detector.is_ready(),
            "model_path": self.config.model_path
        })

    def feedback_models(self):
        """列出荧光点后训练模型版本"""
        return jsonify(self.feedback_trainer.list_models()), 200

    def feedback_delete_model(self, model_id):
        """删除用户后训练模型。原始模型不可删除。"""
        data, status_code = self.feedback_trainer.delete_model(model_id)
        return jsonify(data), status_code

    def feedback_parameters(self):
        data, code = preview_feedback_parameters(self.feedback_trainer, request.get_json(silent=True) or {},
                                                 "yolo", max(1, int(os.getenv("YOLO_FEEDBACK_BATCH", "8"))))
        return jsonify(data), code

    def feedback_create_job(self):
        """创建荧光点反馈训练任务。"""
        payload = request.get_json(silent=True) or {}
        data, status_code = self.feedback_trainer.create_job(payload)
        return jsonify(data), status_code

    def feedback_jobs(self):
        """列出最近的荧光点反馈训练任务。"""
        return jsonify(self.feedback_trainer.list_jobs()), 200

    def feedback_job(self, job_id):
        """查询荧光点反馈训练任务状态。"""
        data, status_code = self.feedback_trainer.get_job(job_id)
        return jsonify(data), status_code

    def feedback_delete_job(self, job_id):
        """删除非运行中的荧光点反馈训练任务记录。"""
        data, status_code = self.feedback_trainer.delete_job(job_id)
        return jsonify(data), status_code

    def feedback_pause_job(self, job_id):
        """暂停/取消进行中的荧光点反馈训练任务。"""
        data, status_code = self.feedback_trainer.pause_job(job_id)
        return jsonify(data), status_code
    
    def generate_regions(self):
        """区域生成接口 - 基于YOLO检测结果生成高质量区域"""
        print("准备生成区域")
        
        if not self.detector.is_ready():
            return jsonify({"status": "error", "message": "检测模型未加载"}), 500
        
        if 'file' not in request.files:
            return jsonify({"status": "error", "message": "缺少文件"}), 400
        
        try:
            # 获取请求参数
            file = request.files['file']
            num_regions = int(request.form.get('num_regions', 5))
            min_labels = int(request.form.get('min_labels', 10))
            max_labels = int(request.form.get('max_labels', 50))
            grid_step = int(request.form.get('grid_step', 50))
            
            # 加载图像
            image = Image.open(io.BytesIO(file.read()))
            image_array = np.array(image)
            
            # 执行细胞检测
            predictions = self.detector.detect_cells(image)
            
            if not predictions:
                return jsonify({
                    "status": "warning", 
                    "message": "未检测到任何细胞",
                    "regions": []
                }), 200
            
            # 提取检测框和标签
            boxes = []
            labels = []
            for pred in predictions:
                x1, y1, x2, y2 = pred['bbox']
                boxes.append([x1, y1, x2, y2])
                labels.append(pred['class_id'])
            
            # 初始化区域服务
            region_service = RegionService(grid_step=grid_step)
            
            # 生成区域
            regions = region_service.generate_regions(
                image_shape=image_array.shape[:2],
                boxes=np.array(boxes),
                labels=np.array(labels),
                num_regions=num_regions,
                min_labels=min_labels,
                max_labels=max_labels
            )
            
            # 格式化响应
            response_data = {
                "status": "success",
                "message": f"成功生成{len(regions)}个区域",
                "regions": regions,
                "total_cells": len(predictions),
                "parameters": {
                    "num_regions_requested": num_regions,
                    "min_labels": min_labels,
                    "max_labels": max_labels,
                    "grid_step": grid_step
                }
            }
            
            # 可选：生成可视化结果
            if request.form.get('visualize', 'false').lower() == 'true':
                visualizer = RegionVisualizer()
                visualization = visualizer.visualize_regions(
                    image_array, regions, boxes, labels
                )
                
                buffered = BytesIO()
                Image.fromarray(visualization).save(buffered, format="JPEG")
                img_str = base64.b64encode(buffered.getvalue()).decode()
                response_data["visualization"] = f"data:image/jpeg;base64,{img_str}"
            
            return jsonify(response_data), 200
            
        except ValueError as e:
            return jsonify({"status": "error", "message": f"参数错误: {str(e)}"}), 400
        except Exception as e:
            import traceback
            print(f"区域生成过程出错: {e}")
            print("详细错误信息:")
            traceback.print_exc()
            return jsonify({"status": "error", "message": str(e)}), 500
    
    def run(self) -> None:
        """启动应用"""
        self.app.run(
            host=self.config.server_host,
            port=self.config.server_port,
            debug=self.config.debug_mode
        )


if __name__ == '__main__':
    flask_app = FlaskApp()
    flask_app.run()
