# Copyright (c) Facebook, Inc. and its affiliates.
import logging
from fvcore.common.checkpoint import PeriodicCheckpointer as _PeriodicCheckpointer
from detectron2.engine.hooks import HookBase

class PeriodicCheckpointer(_PeriodicCheckpointer, HookBase):
    """
    Same as :class:`detectron2.checkpoint.PeriodicCheckpointer`, but as a hook.
    This is a modified version that supports saving the best model based on evaluation results.

    It is executed every ``period`` iterations and after the last iteration.
    Additionally, it saves the model when the evaluation indicates it's the best model.
    """

    def __init__(self, checkpointer, period, max_to_keep=None, max_iter=None):
        """
        Args:
            checkpointer (Checkpointer): the checkpointer object used to save checkpoints.
            period (int): the period to save checkpoints.
            max_to_keep (int): maximum number of checkpoints to keep.
            max_iter (int): maximum number of iterations.
        """
        super().__init__(checkpointer, period, max_to_keep, max_iter)
        self._logger = logging.getLogger(__name__)
        self._best_saved = False  # Flag to track if best model has been saved

    def before_train(self):
        self.max_iter = self.trainer.max_iter

    def after_step(self):
        # Save checkpoint periodically - use the original detectron2 logic
        # This ensures periodic checkpoints are saved correctly
        self.step(self.trainer.iter)
        
        # Check if this is the last iteration or an evaluation step
        next_iter = self.trainer.iter + 1
        is_final = next_iter == self.trainer.max_iter
        
        # Check if this is an evaluation step
        is_eval_step = False
        for hook in self.trainer._hooks:
            if hasattr(hook, '_period') and hasattr(hook, '_do_eval'):
                # This is likely an EvalHook
                if hook._period > 0 and next_iter % hook._period == 0:
                    is_eval_step = True
                    break
        
        # If this is an evaluation step or the final step, check if we have evaluation results
        if is_eval_step or is_final:
            if hasattr(self.trainer, '_last_eval_results'):
                results = self.trainer._last_eval_results
                if results and results.get('best'):
                    # Check for any metric update in the 'best' dict
                    # If any key in 'best' is True (excluding 'current_best'), it means an update occurred
                    has_update = False
                    for k, v in results['best'].items():
                        if k != 'current_best' and v is True:
                            has_update = True
                            break
                    
                    if has_update:
                        # Save the best model with a special name
                        self.checkpointer.save("model_best", **{})
                        self._best_saved = True
                        self._logger.info(
                            f"Saved best model at iteration {next_iter} "
                            f"based on evaluation results update."
                        )