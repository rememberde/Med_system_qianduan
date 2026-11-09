"""Parameter-efficient VGD modules used by reduced federated scopes."""

from __future__ import annotations

from collections.abc import Iterable

import torch
from torch import nn
from torch.nn.utils import parametrize


VGD_MASK_HEAD_NAMES = (
    "vgd_coarse_mask_head",
    "vgd_visible_mask_head",
    "vgd_invisible_mask_head",
    "vgd_amodal_mask_head",
)


class VGDFeatureAdapter(nn.Module):
    """A zero-at-start bottleneck residual adapter for a mask feature map."""

    def __init__(self, channels: int, bottleneck: int = 32) -> None:
        super().__init__()
        self.down = nn.Conv2d(channels, bottleneck, kernel_size=1, bias=True)
        self.up = nn.Conv2d(bottleneck, channels, kernel_size=1, bias=True)
        nn.init.kaiming_normal_(self.down.weight, mode="fan_out")
        nn.init.zeros_(self.down.bias)
        nn.init.zeros_(self.up.weight)
        nn.init.zeros_(self.up.bias)

    def forward(self, features: torch.Tensor) -> torch.Tensor:
        return self.up(torch.relu(self.down(features)))


class _LowRankWeight(nn.Module):
    """Low-rank additive weight parametrization for Conv/Linear modules."""

    def __init__(self, weight: torch.Tensor, rank: int) -> None:
        super().__init__()
        if weight.ndim not in (2, 4):
            raise ValueError(
                "Low-rank VGD parametrization supports only Linear/Conv weights; "
                f"got shape={tuple(weight.shape)}"
            )
        self.rank = int(rank)
        self.weight_shape = tuple(weight.shape)
        if weight.ndim == 2:
            output_dim, input_dim = weight.shape
            self.lora_down = nn.Parameter(
                torch.empty(
                    self.rank,
                    input_dim,
                    dtype=weight.dtype,
                    device=weight.device,
                )
            )
            self.lora_up = nn.Parameter(
                torch.zeros(
                    output_dim,
                    self.rank,
                    dtype=weight.dtype,
                    device=weight.device,
                )
            )
        else:
            output_dim, input_dim, kernel_h, kernel_w = weight.shape
            self.lora_down = nn.Parameter(
                torch.empty(
                    self.rank,
                    input_dim,
                    kernel_h,
                    kernel_w,
                    dtype=weight.dtype,
                    device=weight.device,
                )
            )
            self.lora_up = nn.Parameter(
                torch.zeros(
                    output_dim,
                    self.rank,
                    dtype=weight.dtype,
                    device=weight.device,
                )
            )
        nn.init.kaiming_normal_(self.lora_down, mode="fan_out")

    def forward(self, original: torch.Tensor) -> torch.Tensor:
        if original.ndim == 2:
            delta = self.lora_up @ self.lora_down
        else:
            delta = torch.einsum(
                "or,rihw->oihw",
                self.lora_up,
                self.lora_down,
            )
        return original + delta


def _iter_vgd_modules(model: nn.Module) -> Iterable[tuple[str, nn.Module]]:
    for name, module in model.named_modules():
        if not name.startswith("roi_heads."):
            continue
        if not (
            name.startswith("roi_heads.vgd_")
            or name.startswith("roi_heads.cond_proj.")
            or name.startswith("roi_heads.sdf_proj.")
            or name.startswith("roi_heads.coarse_proj.")
            or name.startswith("roi_heads.visible_mask_proj.")
        ):
            continue
        if isinstance(module, (nn.Conv2d, nn.ConvTranspose2d, nn.Linear)):
            yield name, module


def _attach_feature_adapters(model: nn.Module) -> None:
    roi_heads = getattr(model, "roi_heads", None)
    if roi_heads is None:
        raise AttributeError("Model does not expose roi_heads")
    device = next(model.parameters()).device
    for name in VGD_MASK_HEAD_NAMES:
        head = getattr(roi_heads, name, None)
        if head is None:
            continue
        if hasattr(head, "adapter"):
            continue
        channels = int(getattr(head, "deconv").out_channels)
        head.adapter = VGDFeatureAdapter(channels, bottleneck=32).to(device)


def _attach_lora_rank4(model: nn.Module) -> None:
    for name, module in tuple(_iter_vgd_modules(model)):
        del name
        if parametrize.is_parametrized(module, "weight"):
            continue
        device = module.weight.device
        parametrize.register_parametrization(
            module,
            "weight",
            _LowRankWeight(module.weight.detach(), rank=4),
        )
        module.parametrizations.weight[0].to(device)


def prepare_parameter_efficient_scope(
    model: nn.Module,
    scope: str,
) -> None:
    """Add the modules required by a reduced trainable scope.

    ``deconv_predictor`` uses the existing VGD heads and therefore needs no
    graph change. ``adapter`` adds four 256→32→256 residual adapters after
    the VGD deconvolutions. ``lora_rank4`` parametrizes every VGD Conv/Linear
    weight with a rank-4 additive update while leaving the base weight intact.
    """
    normalized = str(scope).strip().lower()
    if normalized == "adapter":
        _attach_feature_adapters(model)
    elif normalized == "lora_rank4":
        _attach_lora_rank4(model)
    elif normalized in {
        "all",
        "heads",
        "vgd",
        "mask_rcnn_roi_heads",
        "vgd_coarse",
        "vgd_visible_invisible",
        "vgd_amodal_vae",
        "deconv_predictor",
    }:
        return
    else:
        raise ValueError(f"Unsupported parameter-efficient scope: {scope!r}")


def apply_vgd_feature_update(
    head: nn.Module,
    features: torch.Tensor,
) -> torch.Tensor:
    """Apply the optional adapter or low-rank feature residual."""
    if hasattr(head, "adapter"):
        features = features + head.adapter(features)
    return features
