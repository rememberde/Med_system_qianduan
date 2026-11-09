#!/usr/bin/env python
import os
import sys
import random
import numpy as np
import torch

project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)

from detectron2.engine import default_setup, launch
from detectron2.config import get_cfg
from datasets.cell import register_cell
from datasets.registry import register_dataset
from engine.trainer import Trainer
import argparse
from tools.OutputManager import OutputDirManager

from modeling.roi_heads import VGDROIHeads
from torch.utils.tensorboard import SummaryWriter

def parse_seed(value):
    """解析种子参数，支持整数和 'None' 字符串"""
    if value.lower() == 'none':
        return None
    try:
        return int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"种子必须是整数或 'None'，得到: {value}")

def set_random_seed(seed):
    """设置所有随机种子以确保可复现性"""
    if seed is None:
        print("未设置随机种子，使用完全随机模式")
        return
    
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False
    
    print(f"随机种子已设置为: {seed}")

def save_experiment_notes(output_dir: str, notes: str):
    """保存实验修改记录到txt文件"""
    if not notes or notes.strip() == "":
        print("未提供实验修改记录，跳过创建记录文件")
        return
    
    notes_file = os.path.join(output_dir, "experiment_notes.txt")
    
    try:
        with open(notes_file, 'w', encoding='utf-8') as f:
            f.write("=" * 60 + "\n")
            f.write("实验修改记录\n")
            f.write("=" * 60 + "\n\n")
            f.write(f"创建时间: {os.path.basename(output_dir)}\n\n")
            f.write("修改内容:\n")
            f.write("-" * 60 + "\n")
            f.write(notes)
            f.write("\n" + "-" * 60 + "\n")
        
        print(f"实验修改记录已保存到: {notes_file}")
    except Exception as e:
        print(f"保存实验修改记录失败: {e}")

def scale_detectron2_schedule(cfg, target_batch_size: int):
    """线性缩放 schedule，返回被原地修改的 cfg"""
    reference_batch = cfg.SOLVER.IMS_PER_BATCH
    lr_reference = cfg.SOLVER.BASE_LR
    iter_reference = cfg.SOLVER.MAX_ITER
    steps_reference = cfg.SOLVER.STEPS
    warmup_reference = cfg.SOLVER.WARMUP_ITERS
    ratio = target_batch_size / reference_batch
    cfg.SOLVER.IMS_PER_BATCH = target_batch_size
    cfg.SOLVER.BASE_LR        = lr_reference * ratio
    cfg.SOLVER.MAX_ITER       = int(iter_reference / ratio)
    cfg.SOLVER.WARMUP_ITERS   = int(warmup_reference / ratio)
    cfg.SOLVER.STEPS          = tuple(int(s / ratio) for s in steps_reference)
    return cfg

def setup(args):
    cfg = get_cfg()
    cfg.set_new_allowed(True)
    cfg.merge_from_file(args.config_file)
    
    if args.bs is not None:
        cfg = scale_detectron2_schedule(cfg, args.bs)
        print(f"[Schedule] 已按 target_batch={args.bs} 缩放："
              f"LR={cfg.SOLVER.BASE_LR}, MAX_ITER={cfg.SOLVER.MAX_ITER}, "
              f"STEPS={cfg.SOLVER.STEPS}")
    set_random_seed(args.seed)

    cfg.defrost()
    cfg.STAGED_TRAINABLE_SCOPE = str(getattr(args, "trainable_scope", "all"))
    cfg.STAGED_FREEZE_BACKBONE = bool(getattr(args, "freeze_backbone", False))
    if getattr(args, "model_weights", None):
        cfg.MODEL.WEIGHTS = str(args.model_weights)
        print(f"[Staged] 使用初始权重: {cfg.MODEL.WEIGHTS}")
    
    if args.num_gpus > 1:
        # Distributed launch assigns local ranks to the visible devices.  Use
        # the current CUDA device so rank 0/1 are mapped correctly when the
        # caller sets CUDA_VISIBLE_DEVICES to the desired physical GPUs.
        cfg.MODEL.DEVICE = "cuda"
        visible_devices = os.environ.get("CUDA_VISIBLE_DEVICES", "all")
        print(
            f"使用分布式多 GPU 训练: {args.num_gpus} 张 GPU "
            f"(CUDA_VISIBLE_DEVICES={visible_devices})"
        )
    elif getattr(args, "gpu_id", None) is not None:
        cfg.MODEL.DEVICE = int(args.gpu_id)
        print(f"使用指定 GPU: {cfg.MODEL.DEVICE}")
    else:
        from tools.gpu_selector import GPUSelector

        gpu_selector = GPUSelector()
        cfg.MODEL.DEVICE = gpu_selector.get_lowest_memory_gpu()
        gpu_selector.print_gpu_status()
    
    # 从配置文件读取数据集路径并注册数据集
    if hasattr(cfg.DATASETS, 'DATASET_PATHS'):
        dataset_paths = cfg.DATASETS.DATASET_PATHS
        dataset_name = dataset_paths.NAME
        register_dataset(
            dataset_name,
            dataset_paths.TRAIN_ANN,
            dataset_paths.VAL_ANN,
            dataset_paths.TRAIN_IMG,
            dataset_paths.VAL_IMG
        )
        print(f"已注册数据集: {dataset_name}")
    else:
        print("警告: 配置文件中未找到 DATASET_PATHS，使用命令行参数")
        dataset_name = "custom"
        register_dataset(
            dataset_name,
            args.ann_train_file,
            args.ann_val_file,
            args.img_train_dir,
            args.img_val_dir
        )
    
    # 使用指定目录续训时保留原有 checkpoint/metrics；否则创建新的时间目录。
    if getattr(args, "output_dir", None):
        cfg.OUTPUT_DIR = os.path.abspath(args.output_dir)
        os.makedirs(cfg.OUTPUT_DIR, exist_ok=True)
        print(f"复用输出目录续训: {cfg.OUTPUT_DIR}")
    else:
        output_manager = OutputDirManager("./output", mode="train", dataset_name=dataset_name)
        cfg.OUTPUT_DIR = output_manager.get_output_dir()
    print(f"输出目录已设置为: {cfg.OUTPUT_DIR}")
    add_text_to_tensorboard(cfg, cfg.OUTPUT_DIR, config_file=args.config_file)
    # 保存实验修改记录
    save_experiment_notes(cfg.OUTPUT_DIR, args.experiment_notes)
    
    return cfg

def _safe_cfg_get(cfg, dotted_key: str, default=None):
    """Safely get a nested yacs config attribute by dotted path.

    Example:
        _safe_cfg_get(cfg, "MODEL.ROI_VGD_VAE.ENABLED", False)
    """
    cur = cfg
    for part in dotted_key.split("."):
        if not hasattr(cur, part):
            return default
        cur = getattr(cur, part)
    return cur

def _read_model_section_from_yaml(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
        out = []
        found = False
        for l in lines:
            s = l.strip()
            if not found:
                if s.startswith("MODEL:"):
                    out.append("MODEL:")
                    found = True
            else:
                out.append(l)
        return ("\n".join(out)).strip()
    except Exception:
        return ""

def add_text_to_tensorboard(cfg, path: str, step: int=0, config_file: str = ""):
    """将配置信息添加到TensorBoard"""
    writer = SummaryWriter(path)
    
    config_text = "=" * 80 + "\n"
    config_text += "训练配置信息\n"
    config_text += "=" * 80 + "\n\n"
    
    config_text += "【数据集配置】\n"
    config_text += "-" * 80 + "\n"
    config_text += f"训练数据集: {cfg.DATASETS.TRAIN}\n"
    config_text += f"验证数据集: {cfg.DATASETS.TEST}\n"
    if hasattr(cfg.DATASETS, 'DATASET_PATHS'):
        dataset_paths = cfg.DATASETS.DATASET_PATHS
        config_text += f"数据集名称: {dataset_paths.NAME}\n"
        config_text += f"训练标注: {dataset_paths.TRAIN_ANN}\n"
        config_text += f"验证标注: {dataset_paths.VAL_ANN}\n"
        config_text += f"训练图像: {dataset_paths.TRAIN_IMG}\n"
        config_text += f"验证图像: {dataset_paths.VAL_IMG}\n"
    config_text += "\n"
    
    config_text += "【模型配置】\n"
    config_text += "-" * 80 + "\n"
    if config_file:
        config_text += f"配置文件: {config_file}\n"
    config_text += f"模型权重: {cfg.MODEL.WEIGHTS}\n"
    config_text += f"设备: {cfg.MODEL.DEVICE}\n"
    config_text += f"ROI Head: {cfg.MODEL.ROI_HEADS.NAME}\n"
    config_text += f"批次大小 (训练): {cfg.SOLVER.IMS_PER_BATCH}\n"
    config_text += f"检测阈值: {cfg.MODEL.ROI_HEADS.SCORE_THRESH_TEST}\n"
    if hasattr(cfg.MODEL.ROI_HEADS, 'NMS_THRESH_TEST'):
        config_text += f"NMS阈值: {cfg.MODEL.ROI_HEADS.NMS_THRESH_TEST}\n"
    config_text += "\n"

    # VGD ablation switches / hyper-parameters
    config_text += "【VGD 消融开关】\n"
    config_text += "-" * 80 + "\n"
    ablation_text = _read_model_section_from_yaml(config_file) if config_file else ""
    if ablation_text:
        config_text += ablation_text + "\n"
    config_text += "\n"
    
    config_text += "【训练配置】\n"
    config_text += "-" * 80 + "\n"
    config_text += f"学习率: {cfg.SOLVER.BASE_LR}\n"
    if hasattr(cfg.SOLVER, 'LR_SCHEDULER_NAME'):
        config_text += f"学习率调度器: {cfg.SOLVER.LR_SCHEDULER_NAME}\n"
    config_text += f"最大迭代次数: {cfg.SOLVER.MAX_ITER}\n"
    config_text += f"预热迭代次数: {cfg.SOLVER.WARMUP_ITERS}\n"
    if hasattr(cfg.SOLVER, 'WARMUP_FACTOR'):
        config_text += f"预热学习率因子: {cfg.SOLVER.WARMUP_FACTOR}\n"
    config_text += f"权重衰减: {cfg.SOLVER.WEIGHT_DECAY}\n"
    if hasattr(cfg.SOLVER, 'MOMENTUM'):
        config_text += f"动量: {cfg.SOLVER.MOMENTUM}\n"
    if hasattr(cfg.SOLVER, 'CLIP_GRADIENTS'):
        config_text += f"梯度裁剪: {cfg.SOLVER.CLIP_GRADIENTS.ENABLED}\n"
        if cfg.SOLVER.CLIP_GRADIENTS.ENABLED:
            config_text += f"梯度裁剪类型: {cfg.SOLVER.CLIP_GRADIENTS.CLIP_TYPE}\n"
            config_text += f"梯度裁剪值: {cfg.SOLVER.CLIP_GRADIENTS.CLIP_VALUE}\n"
    config_text += "\n"
    
    config_text += "【检查点配置】\n"
    config_text += "-" * 80 + "\n"
    config_text += f"检查点周期: {cfg.SOLVER.CHECKPOINT_PERIOD}\n"
    config_text += f"评估周期: {cfg.TEST.EVAL_PERIOD}\n"
    config_text += "\n"
    
    config_text += "【输入配置】\n"
    config_text += "-" * 80 + "\n"
    config_text += f"最小尺寸: {cfg.INPUT.MIN_SIZE_TRAIN}\n"
    config_text += f"最大尺寸: {cfg.INPUT.MAX_SIZE_TRAIN}\n"
    if hasattr(cfg.INPUT, 'RANDOM_FLIP'):
        config_text += f"随机翻转: {cfg.INPUT.RANDOM_FLIP}\n"
    if hasattr(cfg.INPUT, 'BRIGHTNESS'):
        config_text += f"亮度范围: {cfg.INPUT.BRIGHTNESS}\n"
        config_text += f"对比度范围: {cfg.INPUT.CONTRAST}\n"
        config_text += f"饱和度范围: {cfg.INPUT.SATURATION}\n"
        config_text += f"色调范围: {cfg.INPUT.HUE}\n"
    config_text += "\n"
    
    config_text += "【输出配置】\n"
    config_text += "-" * 80 + "\n"
    config_text += f"输出目录: {cfg.OUTPUT_DIR}\n"
    if hasattr(cfg.SOLVER, 'LOG_PERIOD'):
        config_text += f"日志周期: {cfg.SOLVER.LOG_PERIOD}\n"
    config_text += "\n"
    
    config_text += "=" * 80 + "\n"
    
    writer.add_text("config", config_text, step)
    writer.close()
    
    print("配置信息已添加到 TensorBoard")

def main(args):
    cfg = setup(args)
    trainer = Trainer(cfg)
    trainer.resume_or_load(resume=args.resume)
    trainer.train()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train VGDoNet model")
    # 添加自定义参数
    parser.add_argument('--config-file', type=str, 
                       default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/projects/VGDoNet/configs/ablations/sweeps/6cisd_all.yaml",
                    #    default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/projects/VGDoNet/configs/contrast/cascade_mask_rcngn.yaml",
                    #    help="Path to config file"
                       )
    parser.add_argument('--num-gpus', type=int, 
                       default=1,
                       help="Number of GPUs to use")
    parser.add_argument('--gpu-id', type=int, default=None,
                       help="Explicit physical GPU ID; otherwise select the lowest-memory GPU")
    parser.add_argument('--output-dir', type=str, default=None,
                       help="Reuse an existing output directory and resume its checkpoint")
    parser.add_argument('--seed', type=parse_seed, 
                       default=4399,
                       help="Random seed for reproducibility (use 'None' for random)")
    parser.add_argument('--resume', action='store_true',
                       help="Resume from checkpoint in OUTPUT_DIR")
    parser.add_argument('--model-weights', type=str, default=None,
                       help="Checkpoint loaded before training (stage warm-start)")
    parser.add_argument('--trainable-scope', type=str, default='all',
                       choices=(
                           'all', 'heads', 'vgd', 'mask_rcnn_roi_heads',
                           'vgd_coarse', 'vgd_visible_invisible', 'vgd_amodal_vae',
                           'vgd_quality_rescorer', 'deconv_predictor', 'adapter',
                           'lora_rank4',
                       ),
                       help="Freeze parameters outside the selected trainable scope")
    parser.add_argument('--freeze-backbone', action='store_true',
                       help="Freeze ResNet bottom-up (FPN remains trainable)")
    parser.add_argument('--eval-only', action='store_true',
                       help="Only perform evaluation")
    parser.add_argument('--ann-train-file', type=str,  
                       default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/ucoc/annotations/train.json",
                       help="Path to training annotations file")
    parser.add_argument('--ann-val-file', type=str,
                       default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/ucoc/annotations/val.json", 
                       help="Path to validation annotations file")
    parser.add_argument('--img-train-dir', type=str,
                       default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/ucoc/train",
                       help="Path to training images directory (if None, use default path)")
    parser.add_argument('--img-val-dir', type=str,
                       default="/home/xjm/cdut/project/VGDoNet/detectron2-0.6/datasets/ucoc/val",
                       help="Path to validation images directory (if None, use default path)")
    parser.add_argument('--experiment-notes', type=str,
                       default="cisd edf R101, 30000 iter, SUPERFICIAL only",
                       help="实验修改记录，将保存到输出目录的experiment_notes.txt文件中")
    parser.add_argument('--bs', type=int, default=6,
                    help="目标总 batch 大小（GPU 数×ims_per_gpu），"
                         "将自动线性缩放 LR、MAX_ITER、STEPS、WARMUP_ITERS")
    args = parser.parse_args()
    
    print("Command Line Args:", args)
    
    
    launch(main, args.num_gpus, args=(args,))
    
