import os
import inspect
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import cv2
import numpy as np
import torch
from scipy.spatial.distance import cdist
from sklearn.manifold import TSNE


def _compute_circularity(mask: np.ndarray) -> float:
    """Compute circularity of a binary mask: 4 * pi * area / perimeter^2"""
    mask = mask.astype(np.uint8)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if len(contours) == 0:
        return 0.0
    contour = contours[0]
    area = cv2.contourArea(contour)
    perimeter = cv2.arcLength(contour, closed=True)
    if perimeter < 1e-6 or area < 1e-6:
        return 0.0
    circularity = 4 * np.pi * area / (perimeter ** 2)
    return np.clip(circularity, 0.0, 1.0)


def _compute_shape_properties_from_mask(mask: np.ndarray) -> Tuple[float, float, float]:
    """Compute area, aspect_ratio, and circularity from a binary mask."""
    mask = mask.astype(np.uint8)
    area = float(mask.sum())

    coords = np.argwhere(mask > 0)
    if len(coords) == 0:
        return 0.0, 1.0, 0.0

    ys, xs = coords[:, 0], coords[:, 1]
    height, width = mask.shape[:2]

    y_min, y_max = ys.min(), ys.max()
    x_min, x_max = xs.min(), xs.max()

    bbox_height = max(y_max - y_min + 1, 1)
    bbox_width = max(x_max - x_min + 1, 1)
    aspect_ratio = float(bbox_width) / float(bbox_height)

    circularity = _compute_circularity(mask)

    return area, aspect_ratio, circularity


@dataclass
class LatentTSNEData:
    z_latent: np.ndarray
    areas: np.ndarray
    aspect_ratios: np.ndarray
    circularities: np.ndarray

    @property
    def num_points(self) -> int:
        return int(self.z_latent.shape[0])


class LatentTSNEPlotter:
    """Collect VAE latent vectors and shape properties, then visualize with t-SNE."""

    def __init__(
        self,
        output_dir: str,
        filename: str = "latent_tsne_shape_properties.png",
        tsne_perplexity: float = 30.0,
        tsne_n_iter: int = 1000,
        random_seed: int = 42,
    ):
        self.output_dir = output_dir
        self.filename = filename
        self.tsne_perplexity = tsne_perplexity
        self.tsne_n_iter = tsne_n_iter
        self.random_seed = random_seed

    def collect(
        self,
        model: torch.nn.Module,
        data_loader: Iterable[Sequence[Dict]],
        max_points: Optional[int] = None,
    ) -> LatentTSNEData:
        z_list: List[np.ndarray] = []
        areas_list: List[np.ndarray] = []
        aspect_ratios_list: List[np.ndarray] = []
        circularities_list: List[np.ndarray] = []

        model.eval()

        def _get_vae_and_encoder(model):
            for module in model.modules():
                if hasattr(module, 'vgd_vae') and module.vgd_vae is not None:
                    return module.vgd_vae
            return None

        vae = _get_vae_and_encoder(model)
        if vae is None:
            print("Warning: VAE not found in model, cannot collect latent vectors")
            empty = np.zeros((0, 32), dtype=np.float32)
            return LatentTSNEData(
                z_latent=empty,
                areas=np.zeros((0,), dtype=np.float32),
                aspect_ratios=np.zeros((0,), dtype=np.float32),
                circularities=np.zeros((0,), dtype=np.float32),
            )

        with torch.no_grad():
            for inputs in data_loader:
                outputs = model(inputs)
                for output in outputs:
                    if "instances" not in output:
                        continue
                    inst = output["instances"]
                    if len(inst) == 0:
                        continue

                    masks = inst.get("pred_masks")
                    if masks is None:
                        masks = inst.get("pred_visible_masks")
                    if masks is None:
                        masks = inst.get("pred_amodal_masks")

                    if masks is None:
                        continue

                    pred_sdf = inst.get("pred_sdf") if inst.has("pred_sdf") else None

                    if pred_sdf is not None:
                        sdf_tensor = pred_sdf
                        if isinstance(sdf_tensor, torch.Tensor):
                            sdf_tensor = sdf_tensor.to(model.device)
                        else:
                            sdf_tensor = torch.from_numpy(sdf_tensor).to(model.device)
                        if sdf_tensor.dim() == 3:
                            sdf_tensor = sdf_tensor.unsqueeze(1)
                        mu_q, lv_q = vae.encoder(sdf_tensor)
                        z = mu_q
                    else:
                        cond = inst.get("vgd_gnn_fused") if inst.has("vgd_gnn_fused") else None
                        if cond is not None:
                            if isinstance(cond, torch.Tensor):
                                cond = cond.to(model.device)
                            mu_p, _ = vae.prior(cond)
                            z = mu_p
                        else:
                            continue

                    z_np = z.detach().cpu().numpy().astype(np.float32, copy=False)
                    z_list.append(z_np)

                    for i in range(len(inst)):
                        mask_i = masks[i]
                        if isinstance(mask_i, torch.Tensor):
                            mask_i = mask_i.cpu().numpy()
                        if mask_i.ndim == 3:
                            mask_i = mask_i[0]
                        if mask_i.ndim != 2:
                            mask_i = np.zeros((10, 10), dtype=np.float32)

                        area, aspect_ratio, circularity = _compute_shape_properties_from_mask(mask_i)
                        areas_list.append(np.array([area], dtype=np.float32))
                        aspect_ratios_list.append(np.array([aspect_ratio], dtype=np.float32))
                        circularities_list.append(np.array([circularity], dtype=np.float32))

        if len(z_list) == 0:
            empty = np.zeros((0, 32), dtype=np.float32)
            return LatentTSNEData(
                z_latent=empty,
                areas=np.zeros((0,), dtype=np.float32),
                aspect_ratios=np.zeros((0,), dtype=np.float32),
                circularities=np.zeros((0,), dtype=np.float32),
            )

        z_all = np.concatenate(z_list, axis=0)
        areas_all = np.concatenate(areas_list, axis=0)
        aspect_ratios_all = np.concatenate(aspect_ratios_list, axis=0)
        circularities_all = np.concatenate(circularities_list, axis=0)

        if max_points is not None and max_points > 0 and z_all.shape[0] > max_points:
            indices = np.random.RandomState(self.random_seed).choice(
                z_all.shape[0], size=max_points, replace=False
            )
            z_all = z_all[indices]
            areas_all = areas_all[indices]
            aspect_ratios_all = aspect_ratios_all[indices]
            circularities_all = circularities_all[indices]

        return LatentTSNEData(
            z_latent=z_all,
            areas=areas_all,
            aspect_ratios=aspect_ratios_all,
            circularities=circularities_all,
        )

    def plot(self, tsne_data: LatentTSNEData) -> str:
        os.makedirs(self.output_dir, exist_ok=True)
        output_path = os.path.join(self.output_dir, self.filename)

        import matplotlib.pyplot as plt
        from matplotlib.colors import Normalize

        n = tsne_data.num_points
        if n < 2:
            print(f"Not enough points ({n}) for t-SNE visualization")
            return output_path

        print(f"Running t-SNE on {n} samples...")
        tsne_kwargs = dict(
            n_components=2,
            perplexity=min(self.tsne_perplexity, n - 1),
            random_state=self.random_seed,
            metric='euclidean',
        )
        tsne_signature = inspect.signature(TSNE.__init__)
        if "max_iter" in tsne_signature.parameters:
            tsne_kwargs["max_iter"] = self.tsne_n_iter
        else:
            tsne_kwargs["n_iter"] = self.tsne_n_iter
        tsne = TSNE(**tsne_kwargs)
        z_2d = tsne.fit_transform(tsne_data.z_latent)

        areas = tsne_data.areas
        aspect_ratios = tsne_data.aspect_ratios
        circularities = tsne_data.circularities

        fig, axes = plt.subplots(1, 3, figsize=(24, 7), dpi=150)

        norm_area = Normalize(vmin=areas.min(), vmax=areas.max())
        norm_ar = Normalize(vmin=aspect_ratios.min(), vmax=aspect_ratios.max())
        norm_circ = Normalize(vmin=circularities.min(), vmax=circularities.max())

        scatter_area = axes[0].scatter(
            z_2d[:, 0], z_2d[:, 1],
            c=areas, cmap='viridis', s=15, alpha=0.7,
            norm=norm_area, rasterized=True,
        )
        axes[0].set_title(f"t-SNE Colored by Area (N={n})")
        axes[0].set_xlabel("t-SNE dim 1")
        axes[0].set_ylabel("t-SNE dim 2")
        plt.colorbar(scatter_area, ax=axes[0], label="Area (pixels)")

        scatter_ar = axes[1].scatter(
            z_2d[:, 0], z_2d[:, 1],
            c=aspect_ratios, cmap='plasma', s=15, alpha=0.7,
            norm=norm_ar, rasterized=True,
        )
        axes[1].set_title(f"t-SNE Colored by Aspect Ratio (N={n})")
        axes[1].set_xlabel("t-SNE dim 1")
        axes[1].set_ylabel("t-SNE dim 2")
        plt.colorbar(scatter_ar, ax=axes[1], label="Aspect Ratio (W/H)")

        scatter_circ = axes[2].scatter(
            z_2d[:, 0], z_2d[:, 1],
            c=circularities, cmap='coolwarm', s=15, alpha=0.7,
            norm=norm_circ, rasterized=True,
        )
        axes[2].set_title(f"t-SNE Colored by Circularity (N={n})")
        axes[2].set_xlabel("t-SNE dim 1")
        axes[2].set_ylabel("t-SNE dim 2")
        plt.colorbar(scatter_circ, ax=axes[2], label="Circularity (4πA/P²)")

        fig.suptitle("VAE Latent Space t-SNE Visualization (Colored by Shape Properties)")
        fig.tight_layout()
        fig.savefig(output_path, bbox_inches='tight')
        plt.close(fig)

        print(f"t-SNE visualization saved to: {output_path}")
        return output_path

    def run(
        self,
        model: torch.nn.Module,
        data_loader: Iterable[Sequence[Dict]],
        max_points: Optional[int] = None,
    ) -> str:
        tsne_data = self.collect(model, data_loader, max_points=max_points)
        return self.plot(tsne_data)
