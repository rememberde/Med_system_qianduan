from tools.feedback_training_progress import emit_validation
# Copyright (c) Facebook, Inc. and its affiliates.
import logging
import os
from detectron2.engine.hooks import EvalHook as _EvalHook
from detectron2.utils.events import EventStorage
import detectron2.utils.comm as comm
from detectron2.evaluation.testing import flatten_results_dict

class EvalHook(_EvalHook):
    """
    Run an evaluation function periodically, and at the end of training.
    This is a modified version that supports saving the best model based on evaluation results.
    It is executed every ``eval_period`` iterations and after the last iteration.
    """

    def __init__(
        self,
        eval_period,
        eval_function,
        eval_after_train=True,
        best_metric_name="segm_AP",
        early_stop_patience_iters=0,
    ):
        """
        Args:
            eval_period (int): the period to run `eval_function`. Set to 0 to
                not evaluate periodically (but still evaluate after the last iteration
                if `eval_after_train` is True).
            eval_function (callable): a function which takes no arguments, and
                returns a nested dict of evaluation metrics.
            eval_after_train (bool): whether to evaluate after the last iteration
            best_metric_name (str): the metric name used to determine the best model.
                e.g., "segm_AP", "AJI", "F1", "Dice".
            early_stop_patience_iters (int): stop after this many training iterations
                without a new best validation score. 0 disables early stopping.

        Note:
            This hook must be enabled in all or none workers.
            If you would like only certain workers to perform evaluation,
            give other workers a no-op function (`eval_function=lambda: None`).
        """
        super().__init__(eval_period, eval_function, eval_after_train)
        self._logger = logging.getLogger(__name__)
        self.best_metric_name = best_metric_name
        self.best_metric_value = 0.0
        self.early_stop_patience_iters = max(0, int(early_stop_patience_iters))
        self.best_metric_iter = 0
        
        # Initialize AP change log file
        self._init_ap_change_log()

    def _do_eval(self):
        emit_validation()
        results = self._func()

        if results:
            assert isinstance(
                results, dict
            ), "Eval function must return a dict. Got {} instead.".format(results)

            flattened_results = flatten_results_dict(results)
            for k, v in flattened_results.items():
                try:
                    v = float(v)
                except Exception as e:
                    raise ValueError(
                        "[EvalHook] eval_function should return a nested dict of float. "
                        "Got '{}: {}' instead.".format(k, v)
                    ) from e
            self.trainer.storage.put_scalars(**flattened_results, smoothing_hint=False)

        # Evaluation may take different time among workers.
        # A barrier make them start the next iteration together.
        comm.synchronize()
        if getattr(self.trainer.cfg.TEST, "FEEDBACK_SELECTION", False) and comm.is_main_process():
            self.trainer.checkpointer.save("model_candidate_%07d" % (self.trainer.iter + 1))
        return results

    def after_step(self):
        next_iter = self.trainer.iter + 1
        is_final = next_iter == self.trainer.max_iter
        
        # For VGDoNet, we want to evaluate at the specified periods and at the end
        if is_final or (self._period > 0 and next_iter % self._period == 0):
            results = self._do_eval()
            
            # Store the latest evaluation results in the trainer for other hooks to use
            self.trainer._last_eval_results = results
            
            # Check if this is the best model based on evaluation results
            improved = False
            if results and results.get('best'):
                # Handle both the legacy and flexible metric names
                has_update = False
                current_value = 0.0
                
                # Check based on specified best_metric_name
                # The 'best' dict should contain the metric name as key or generic 'current_best'
                metric_key = self.best_metric_name
                if results['best'].get(metric_key) is True:
                    has_update = True
                    current_value = results['best'].get('current_best', 0.0)
                
                if has_update:
                    improved = True
                    previous_value = self.best_metric_value
                    self.best_metric_value = current_value
                    self.best_metric_iter = next_iter
                    # Log change to both console and file
                    self._log_ap_change(next_iter, previous_value, self.best_metric_value)
                    
                    # Save the best model directly
                    self.trainer.checkpointer.save(
                        "model_best_{}_{:.4f}".format(self.best_metric_name, self.best_metric_value), 
                        **{}
                    )
            if (
                self.early_stop_patience_iters > 0
                and not improved
                and next_iter - self.best_metric_iter >= self.early_stop_patience_iters
            ):
                self._logger.info(
                    "Early stopping at iteration %d: validation %s did not improve "
                    "for %d iterations (best %.4f at iteration %d).",
                    next_iter,
                    self.best_metric_name,
                    next_iter - self.best_metric_iter,
                    self.best_metric_value,
                    self.best_metric_iter,
                )
                # Trainer.train uses a mutable-limit loop; this ends after the
                # current optimizer step rather than running the original full range.
                self.trainer.max_iter = next_iter
        return False

    def after_train(self):
        # This condition is to prevent the eval from running after a failed training
        if self._eval_after_train and self.trainer.iter + 1 >= self.trainer.max_iter:
            results = self._do_eval()
            # Store the final evaluation results in the trainer
            self.trainer._last_eval_results = results
            
            # Check if this is the best model based on evaluation results
            if results and results.get('best'):
                has_update = False
                current_value = 0.0
                
                metric_key = self.best_metric_name
                if results['best'].get(metric_key) is True:
                    has_update = True
                    current_value = results['best'].get('current_best', 0.0)
                
                if has_update:
                    previous_value = self.best_metric_value
                    self.best_metric_value = current_value
                    
                    # Log change to both console and file
                    self._log_ap_change(self.trainer.iter + 1, previous_value, self.best_metric_value)
                    
                    # Save the best model
                    self.trainer.checkpointer.save(
                        "model_best_{}_{:.4f}".format(self.best_metric_name, self.best_metric_value), 
                        **{}
                    )
        
        # func is likely a closure that holds reference to the trainer
        # therefore we clean it to avoid circular reference in the end
        del self._func
    
    def _init_ap_change_log(self):
        """Initialize Metric change log file"""
        # Create log directory if it doesn't exist
        log_dir = os.path.join(os.getcwd(), 'logs')
        os.makedirs(log_dir, exist_ok=True)
        
        # Create Metric change log file
        self.ap_log_file = os.path.join(log_dir, f'best_{self.best_metric_name}_change_log.txt')
        
        # Write header to the log file
        with open(self.ap_log_file, 'w') as f:
            f.write(f"Best {self.best_metric_name} Change Log - VGDoNet Training\n")
            f.write("=" * 60 + "\n")
            f.write(f"Iteration\tPrevious {self.best_metric_name}\tCurrent {self.best_metric_name}\tChange\n")
            f.write("=" * 60 + "\n")
    
    def _log_ap_change(self, iteration, previous_value, current_value):
        """Log metric change to both console and file"""
        change = current_value - previous_value
        
        # Log to console
        self._logger.info(
            f"Best model detected at iteration {iteration} "
            f"with {self.best_metric_name}: {current_value:.4f} (changed from {previous_value:.4f}, delta: {change:+.4f})"
        )
        
        # Log to file
        with open(self.ap_log_file, 'a') as f:
            f.write(f"{iteration}\t{previous_value:.4f}\t{current_value:.4f}\t{change:+.4f}\n")
