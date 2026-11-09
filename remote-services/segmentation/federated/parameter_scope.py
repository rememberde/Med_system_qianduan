"""Parameter-scope helpers for federated VGDoNet experiments."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

import torch


FROZEN_BACKBONE_PREFIX = "backbone.bottom_up."
MASK_RCNN_ROI_HEADS_PREFIX = "roi_heads."
VGD_PARAMETER_PREFIXES = (
    "roi_heads.vgd_",
    "roi_heads.cond_proj.",
    "roi_heads.sdf_proj.",
    "roi_heads.coarse_proj.",
    "roi_heads.visible_mask_proj.",
    "roi_heads.multi_task_loss.",
)
DECONV_PREDICTOR_PREFIXES = (
    "roi_heads.vgd_coarse_mask_head.deconv.",
    "roi_heads.vgd_coarse_mask_head.predictor.",
    "roi_heads.vgd_visible_mask_head.deconv.",
    "roi_heads.vgd_visible_mask_head.predictor.",
    "roi_heads.vgd_invisible_mask_head.deconv.",
    "roi_heads.vgd_invisible_mask_head.predictor.",
    "roi_heads.vgd_amodal_mask_head.deconv.",
    "roi_heads.vgd_amodal_mask_head.predictor.",
)
VGD_COARSE_PREFIXES = (
    "roi_heads.vgd_coarse_mask_head.",
)
VGD_VISIBLE_INVISIBLE_PREFIXES = (
    "roi_heads.vgd_visible_mask_head.",
    "roi_heads.vgd_invisible_mask_head.",
    "roi_heads.cond_proj.",
    "roi_heads.sdf_proj.",
    "roi_heads.visible_mask_proj.",
    "roi_heads.coarse_proj.",
)
VGD_AMODAL_VAE_PREFIXES = (
    "roi_heads.vgd_amodal_mask_head.",
    "roi_heads.vgd_vae.",
    "roi_heads.sdf_proj.",
    "roi_heads.coarse_proj.",
    "roi_heads.vgd_quality_rescorer_head.",
)
VGD_QUALITY_RESCORER_PREFIXES = (
    "roi_heads.vgd_quality_rescorer_head.",
)
STAGED_VGD_SCOPES = {
    "vgd_coarse",
    "vgd_visible_invisible",
    "vgd_amodal_vae",
    "vgd_quality_rescorer",
}


def freeze_backbone_bottom_up(model: torch.nn.Module) -> int:
    """Freeze the pretrained ResNet bottom-up while leaving FPN trainable."""
    backbone = getattr(model, "backbone", None)
    if backbone is None:
        raise AttributeError("Model does not expose a backbone module")

    bottom_up = getattr(backbone, "bottom_up", backbone)
    frozen = 0
    for parameter in bottom_up.parameters():
        if parameter.requires_grad:
            parameter.requires_grad = False
            frozen += 1
    return frozen


def keep_backbone_bottom_up_eval(model: torch.nn.Module) -> None:
    """Keep the frozen bottom-up module in evaluation mode after model.train()."""
    backbone = getattr(model, "backbone", None)
    if backbone is None:
        return
    bottom_up = getattr(backbone, "bottom_up", backbone)
    bottom_up.eval()


def is_vgd_parameter(key: str) -> bool:
    """Return whether a state-dict key belongs to a VGD segmentation branch."""
    return any(str(key).startswith(prefix) for prefix in VGD_PARAMETER_PREFIXES)


def is_deconv_predictor_parameter(key: str) -> bool:
    return any(str(key).startswith(prefix) for prefix in DECONV_PREDICTOR_PREFIXES)


def _matches_prefixes(name: str, prefixes: Sequence[str]) -> bool:
    return any(str(name).startswith(prefix) for prefix in prefixes)


def is_adapter_parameter(key: str) -> bool:
    return ".adapter." in str(key)


def is_lora_parameter(key: str) -> bool:
    return ".parametrizations.weight." in str(key) and (
        ".lora_down" in str(key) or ".lora_up" in str(key)
    )


def _scope_matches_parameter(name: str, normalized: str) -> bool:
    if normalized == "all":
        return True
    if normalized == "heads":
        return not name.startswith(FROZEN_BACKBONE_PREFIX)
    if normalized == "vgd":
        return is_vgd_parameter(name)
    if normalized == "mask_rcnn_roi_heads":
        return name.startswith(MASK_RCNN_ROI_HEADS_PREFIX)
    if normalized == "vgd_coarse":
        return _matches_prefixes(name, VGD_COARSE_PREFIXES)
    if normalized == "vgd_visible_invisible":
        return _matches_prefixes(name, VGD_VISIBLE_INVISIBLE_PREFIXES)
    if normalized == "vgd_amodal_vae":
        return _matches_prefixes(name, VGD_AMODAL_VAE_PREFIXES)
    if normalized == "vgd_quality_rescorer":
        return _matches_prefixes(name, VGD_QUALITY_RESCORER_PREFIXES)
    if normalized == "deconv_predictor":
        return is_deconv_predictor_parameter(name)
    if normalized == "adapter":
        return is_adapter_parameter(name)
    if normalized == "lora_rank4":
        return is_lora_parameter(name)
    raise ValueError(f"Unsupported parameter scope {normalized!r}")


def freeze_to_parameter_scope(model: torch.nn.Module, scope: str) -> int:
    """Freeze all parameters outside the requested trainable scope."""
    normalized = normalize_parameter_scope(scope)
    frozen = 0
    for name, parameter in model.named_parameters():
        should_train = _scope_matches_parameter(name, normalized)
        if not should_train and parameter.requires_grad:
            parameter.requires_grad = False
            frozen += 1
    return frozen


def keep_trainable_scope_eval(
    model: torch.nn.Module,
    scope: str,
) -> None:
    """Keep frozen submodules in eval mode while trainable branches train."""
    normalized = normalize_parameter_scope(scope)
    if normalized == "all":
        return

    model.train()
    # VGDROIHeads dispatches training/inference behavior through each child
    # head's ``training`` flag.  Even an inactive frozen branch must remain
    # in training mode while the parent computes the staged loss dictionary;
    # otherwise it returns inference ``Instances`` and breaks ``losses``.
    if normalized in STAGED_VGD_SCOPES:
        return

    modules = list(model.modules())
    for module in reversed(modules):
        if not any(parameter.requires_grad for parameter in module.parameters()):
            module.eval()


def normalize_parameter_scope(scope: str) -> str:
    """Normalize the CLI-facing parameter scope name."""
    normalized = str(scope).strip().lower()
    if normalized not in {
        "all",
        "heads",
        "vgd",
        "mask_rcnn_roi_heads",
        "vgd_coarse",
        "vgd_visible_invisible",
        "vgd_amodal_vae",
        "vgd_quality_rescorer",
        "deconv_predictor",
        "adapter",
        "lora_rank4",
    }:
        raise ValueError(
            f"Unsupported parameter scope {scope!r}; "
            "expected 'all', 'heads', 'vgd', 'mask_rcnn_roi_heads', "
            "'vgd_coarse', 'vgd_visible_invisible', 'vgd_amodal_vae', "
            "'vgd_quality_rescorer', 'deconv_predictor', "
            "'adapter', or 'lora_rank4'"
        )
    return normalized


def selected_parameter_indices(
    state_keys: Sequence[str],
    scope: str,
) -> tuple[int, ...]:
    """Return state-dict tensor indices included in the DP mechanism."""
    normalized = normalize_parameter_scope(scope)
    indices = tuple(
        index
        for index, key in enumerate(state_keys)
        if _scope_matches_parameter(str(key), normalized)
    )
    if not indices:
        raise ValueError(
            f"The '{normalized}' parameter scope selected no tensors; "
            f"state keys={len(state_keys)}"
        )
    return indices


def selected_parameter_count(
    state_keys: Sequence[str],
    shapes: Iterable[tuple[int, ...]],
    indices: Sequence[int],
) -> int:
    """Count scalar values covered by a selected state-dict subset."""
    del state_keys
    shape_list = list(shapes)
    return sum(
        int(torch.tensor(shape, dtype=torch.int64).prod().item())
        for index in indices
        for shape in (shape_list[index],)
    )
