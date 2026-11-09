import os
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np
import torch


@dataclass
class ScoreScatterData:
    cls_scores: np.ndarray
    quality_scores: np.ndarray
    fused_scores: np.ndarray

    @property
    def num_points(self) -> int:
        return int(self.fused_scores.shape[0])


class ScoreScatterPlotter:
    """Collect and plot confidence triplets for all predicted instances in evaluation."""

    def __init__(self, output_dir: str, filename: str = "score_scatter_all_objects.png"):
        self.output_dir = output_dir
        self.filename = filename

    @staticmethod
    def _to_numpy(instances, field: str, fallback: np.ndarray) -> np.ndarray:
        if instances.has(field):
            tensor = instances.get(field)
            if torch.is_tensor(tensor):
                return tensor.detach().cpu().numpy().astype(np.float32, copy=False)
            return np.asarray(tensor, dtype=np.float32)
        return fallback

    def collect(self, model: torch.nn.Module, data_loader: Iterable[Sequence[Dict]]) -> ScoreScatterData:
        cls_list: List[np.ndarray] = []
        quality_list: List[np.ndarray] = []
        fused_list: List[np.ndarray] = []

        model.eval()
        with torch.no_grad():
            for inputs in data_loader:
                outputs = model(inputs)
                for output in outputs:
                    if "instances" not in output:
                        continue
                    inst = output["instances"]
                    if len(inst) == 0 or (not inst.has("scores")):
                        continue

                    fused = inst.scores.detach().cpu().numpy().astype(np.float32, copy=False)
                    fallback = np.full_like(fused, np.nan, dtype=np.float32)
                    cls = self._to_numpy(inst, "pred_cls_scores_raw", fallback)
                    quality = self._to_numpy(inst, "pred_quality_scores", fallback)

                    cls_list.append(cls)
                    quality_list.append(quality)
                    fused_list.append(fused)

        if len(fused_list) == 0:
            empty = np.zeros((0,), dtype=np.float32)
            return ScoreScatterData(cls_scores=empty, quality_scores=empty, fused_scores=empty)

        return ScoreScatterData(
            cls_scores=np.concatenate(cls_list, axis=0),
            quality_scores=np.concatenate(quality_list, axis=0),
            fused_scores=np.concatenate(fused_list, axis=0),
        )

    def plot(self, score_data: ScoreScatterData) -> str:
        os.makedirs(self.output_dir, exist_ok=True)
        output_path = os.path.join(self.output_dir, self.filename)

        # Defer matplotlib import to runtime so evaluation still works if plotting is disabled.
        import matplotlib.pyplot as plt

        n = score_data.num_points
        x = np.arange(1, n + 1, dtype=np.int32)

        fig, ax = plt.subplots(figsize=(18, 8), dpi=160)

        def _scatter(series: np.ndarray, color: str, label: str):
            valid = np.isfinite(series)
            if valid.any():
                ax.scatter(
                    x[valid],
                    series[valid],
                    s=7,
                    alpha=0.6,
                    c=color,
                    edgecolors="none",
                    label=label,
                    rasterized=True,
                )

        _scatter(score_data.cls_scores, "#1f77b4", "Classification confidence")
        _scatter(score_data.quality_scores, "#f1c40f", "Quality score confidence")
        _scatter(score_data.fused_scores, "#2ca02c", "Fused confidence")

        ax.set_title(f"Confidence Scatter for All Objects (N={n})")
        ax.set_xlabel("Result index")
        ax.set_ylabel("Confidence")
        ax.set_ylim(-0.02, 1.02)
        ax.grid(True, linestyle="--", linewidth=0.5, alpha=0.3)
        ax.legend(loc="upper right")

        fig.tight_layout()
        fig.savefig(output_path)
        plt.close(fig)

        return output_path

    def filter_data(
        self,
        score_data: ScoreScatterData,
        cls_lt: Optional[float] = None,
        max_points: Optional[int] = None,
    ) -> ScoreScatterData:
        cls_scores = score_data.cls_scores
        quality_scores = score_data.quality_scores
        fused_scores = score_data.fused_scores

        if cls_lt is not None:
            keep = np.isfinite(cls_scores) & (cls_scores < float(cls_lt))
            cls_scores = cls_scores[keep]
            quality_scores = quality_scores[keep]
            fused_scores = fused_scores[keep]

        if max_points is not None:
            k = int(max_points)
            if k < 0:
                raise ValueError("max_points must be >= 0 or None")
            cls_scores = cls_scores[:k]
            quality_scores = quality_scores[:k]
            fused_scores = fused_scores[:k]

        return ScoreScatterData(
            cls_scores=cls_scores,
            quality_scores=quality_scores,
            fused_scores=fused_scores,
        )

    def run(
        self,
        model: torch.nn.Module,
        data_loader: Iterable[Sequence[Dict]],
        cls_lt: Optional[float] = None,
        max_points: Optional[int] = None,
    ) -> str:
        score_data = self.collect(model, data_loader)
        score_data = self.filter_data(score_data, cls_lt=cls_lt, max_points=max_points)
        return self.plot(score_data)
