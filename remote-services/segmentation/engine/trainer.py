from tools.feedback_training_progress import emit_training
from detectron2.engine import DefaultTrainer
from detectron2.evaluation import COCOEvaluator
from detectron2.data import build_detection_train_loader
from evaluation.During_Train_AmodalCocoEvaluation import DuringTrainAmodalEvaluator
import os
from .eval_hook import EvalHook
from .periodic_checkpointer import PeriodicCheckpointer
from detectron2.engine import hooks
from detectron2.engine.hooks import HookBase
from detectron2.utils import comm
from detectron2.utils.events import EventStorage
from detectron2.evaluation.testing import verify_results
from fvcore.nn.precise_bn import get_bn_modules
from datasets.vgdonet_dataset_mapper import VGDoNetDatasetMapper
import torch
import logging
from federated.parameter_scope import (
    freeze_backbone_bottom_up,
    freeze_to_parameter_scope,
    keep_backbone_bottom_up_eval,
    keep_trainable_scope_eval,
    normalize_parameter_scope,
)


class StagedTrainingHook(HookBase):
    """Keep frozen submodules in eval mode during staged training."""

    def __init__(self, trainable_scope: str = "all", freeze_backbone: bool = False):
        super().__init__()
        self.trainable_scope = normalize_parameter_scope(trainable_scope)
        self.freeze_backbone = bool(freeze_backbone)

    def before_step(self):
        if self.freeze_backbone:
            keep_backbone_bottom_up_eval(self.trainer.model)
        if self.trainable_scope != "all":
            keep_trainable_scope_eval(self.trainer.model, self.trainable_scope)

    def after_step(self):
        pass

class Trainer(DefaultTrainer):
    # 类变量，用于存储评估器实例
    _evaluator = None
    _evaluator_dataset = None

    def train(self):
        """Run a mutable-limit loop so the validation hook can stop early."""
        logger = logging.getLogger(__name__)
        logger.info("Starting training from iteration %d", self.start_iter)
        self.iter = self.start_iter
        with EventStorage(self.start_iter) as self.storage:
            try:
                self.before_train()
                while self.iter < self.max_iter:
                    self.before_step()
                    self.run_step()
                    emit_training(self.iter + 1, self.cfg.SOLVER.MAX_ITER)
                    self.after_step()
                    self.iter += 1
            except Exception:
                logger.exception("Exception during training:")
                raise
            finally:
                self.after_train()

        if len(self.cfg.TEST.EXPECTED_RESULTS) and comm.is_main_process():
            assert hasattr(self, "_last_eval_results"), (
                "No evaluation results obtained during training!"
            )
            verify_results(self.cfg, self._last_eval_results)
            return self._last_eval_results

    @classmethod
    def build_model(cls, cfg):
        model = super().build_model(cfg)
        scope = normalize_parameter_scope(
            str(getattr(cfg, "STAGED_TRAINABLE_SCOPE", "all"))
        )
        freeze_backbone = bool(getattr(cfg, "STAGED_FREEZE_BACKBONE", False))
        if scope != "all":
            frozen = freeze_to_parameter_scope(model, scope)
            print(f"[Staged] trainable_scope={scope!r}, frozen_tensors={frozen}")
        elif freeze_backbone:
            frozen = freeze_backbone_bottom_up(model)
            print(f"[Staged] freeze_backbone=True, frozen_tensors={frozen}")
        return model
    
    @classmethod
    def build_evaluator(cls, cfg, dataset_name, output_folder=None):
        if output_folder is None:
            output_folder = os.path.join(cfg.OUTPUT_DIR, "inference")
        
        # 如果评估器不存在或数据集发生变化，则创建新的评估器实例
        if cls._evaluator is None or cls._evaluator_dataset != dataset_name:
            cls._evaluator = DuringTrainAmodalEvaluator(dataset_name, cfg, distributed=True, output_dir=output_folder)
            cls._evaluator_dataset = dataset_name
        
        return cls._evaluator
    
    def build_hooks(self):
        """
        Build a list of default hooks, including timing, evaluation,
        checkpointing, lr scheduling, precise BN, writing events.
        This is a modified version that uses our custom EvalHook and PeriodicCheckpointer.

        Returns:
            list[HookBase]:
        """
        cfg = self.cfg.clone()
        cfg.defrost()
        cfg.DATALOADER.NUM_WORKERS = 0  # save some memory and time for PreciseBN

        ret = [
            hooks.IterationTimer(),
            hooks.LRScheduler(),
        ]
        staged_scope = str(getattr(cfg, "STAGED_TRAINABLE_SCOPE", "all"))
        staged_freeze_backbone = bool(getattr(cfg, "STAGED_FREEZE_BACKBONE", False))
        if staged_scope != "all" or staged_freeze_backbone:
            ret.append(
                StagedTrainingHook(
                    trainable_scope=staged_scope,
                    freeze_backbone=staged_freeze_backbone,
                )
            )
        ret.extend([
            (
                hooks.PreciseBN(
                    # Run at the same freq as (but before) evaluation.
                    cfg.TEST.EVAL_PERIOD,
                    self.model,
                    # Build a new data loader to not affect training
                    self.build_train_loader(cfg),
                    cfg.TEST.PRECISE_BN.NUM_ITER,
                )
                if cfg.TEST.PRECISE_BN.ENABLED and get_bn_modules(self.model)
                else None
            ),
        ])

        # Do PreciseBN before checkpointer, because it updates the model and need to
        # be saved by checkpointer.
        # This is not always the best: if checkpointing has a different frequency,
        # some checkpoints may have more precise statistics than others.
        if comm.is_main_process():
            ret.append(PeriodicCheckpointer(self.checkpointer, cfg.SOLVER.CHECKPOINT_PERIOD))

        def test_and_save_results():
            self._last_eval_results = self.test(self.cfg, self.model)
            return self._last_eval_results

        # Do evaluation after checkpointer, because then if it fails,
        # we can use the saved checkpoint to debug.
        best_metric = cfg.TEST.EXPECT_BEST_METRIC if hasattr(cfg.TEST, "EXPECT_BEST_METRIC") else "segm_AP"
        early_stop_patience_iters = int(
            getattr(cfg.TEST, "EARLY_STOP_PATIENCE_ITERS", 0)
        )
        ret.append(
            EvalHook(
                cfg.TEST.EVAL_PERIOD,
                test_and_save_results,
                best_metric_name=best_metric,
                early_stop_patience_iters=early_stop_patience_iters,
            )
        )

        if comm.is_main_process():
            # Here the default print/log frequency of each writer is used.
            # run writers in the end, so that evaluation metrics are written
            ret.append(hooks.PeriodicWriter(self.build_writers(), period=20))
        return ret

    @classmethod
    def build_train_loader(cls, cfg):
        mapper = VGDoNetDatasetMapper(cfg, is_train=True)
        return build_detection_train_loader(cfg, mapper=mapper)
    
    @classmethod
    def build_optimizer(cls, cfg, model):
        """
        根据配置选择优化器
        """
        # 如果配置里指定了 ADAM
        if cfg.SOLVER.get("OPTIMIZER", "SGD").upper() == "ADAM":
            print("正在启动 ADAM 优化器...")
            return torch.optim.Adam(
                model.parameters(), 
                lr=cfg.SOLVER.BASE_LR,
                weight_decay=cfg.SOLVER.WEIGHT_DECAY
            )
        # 否则回退到默认的 SGD
        return super().build_optimizer(cfg, model)
