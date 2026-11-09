import torch
import torch.nn.functional as F

def min_pool2d(x: torch.Tensor, kernel: int = 3) -> torch.Tensor:
    return -F.max_pool2d(-x, kernel_size=kernel, stride=1, padding=kernel // 2)

def morph_close(x: torch.Tensor, kernel: int = 3) -> torch.Tensor:
    return min_pool2d(F.max_pool2d(x, kernel_size=kernel, stride=1, padding=kernel // 2), kernel=kernel)

def morph_open(x: torch.Tensor, kernel: int = 3) -> torch.Tensor:
    y = min_pool2d(x, kernel=kernel)
    return F.max_pool2d(y, kernel_size=kernel, stride=1, padding=kernel // 2)

def masked_bce_with_logits(
    logits: torch.Tensor,
    targets: torch.Tensor,
    mask: torch.Tensor,
    eps: float = 1e-6,
) -> torch.Tensor:
    if logits.dim() == 4:
        logits = logits[:, 0]
    if targets.dim() == 4:
        targets = targets[:, 0]
    if mask.sum().item() == 0:
        return logits.sum() * 0.0
    per_pixel = F.binary_cross_entropy_with_logits(logits, targets, reduction="none")
    denom = mask.to(dtype=per_pixel.dtype).sum().clamp_min(eps)
    return (per_pixel * mask.to(dtype=per_pixel.dtype)).sum() / denom

def amodal_union_prob(p_visible: torch.Tensor, p_invisible: torch.Tensor) -> torch.Tensor:
    return 1.0 - (1.0 - p_visible) * (1.0 - p_invisible)

