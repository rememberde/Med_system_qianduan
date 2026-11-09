import torch
import torch.nn as nn
import torch.nn.functional as F
from typing import Dict, Optional, Tuple
from detectron2.utils.events import get_event_storage
from torchvision.utils import make_grid

# ------------------------------
# Helper functions
# ------------------------------

def reparameterize(mu: torch.Tensor, logvar: torch.Tensor) -> torch.Tensor:
    """
    Reparameterization trick: z = mu + std * eps
    mu/logvar: [N, dz]
    logvar = log(sigma^2)
    """
    std = torch.exp(0.5 * logvar)
    eps = torch.randn_like(std)
    return mu + eps * std

def kl_normal_vs_normal(mu_q: torch.Tensor, logvar_q: torch.Tensor,
                        mu_p: torch.Tensor, logvar_p: torch.Tensor,
                        reduction: str = "mean") -> torch.Tensor:
    """
    KL( N(mu_q, sigma_q^2) || N(mu_p, sigma_p^2) ), closed form.
    Inputs: [N, dz]
    """
    # Avoid numerical issues
    logvar_q = torch.clamp(logvar_q, -20.0, 20.0)
    logvar_p = torch.clamp(logvar_p, -20.0, 20.0)

    var_q = torch.exp(logvar_q)
    var_p = torch.exp(logvar_p)

    kl = 0.5 * (
        (logvar_p - logvar_q)                                # log(sigma_p^2 / sigma_q^2)
        + (var_q + (mu_q - mu_p) ** 2) / (var_p + 1e-8)      # (sigma_q^2 + (mu_q-mu_p)^2) / sigma_p^2
        - 1.0
    )  # [N, dz]
    if reduction == "sum":
        return kl.sum()
    elif reduction == "mean":
        return kl.mean()
    else:
        return kl.sum(dim=1)  # per-sample

def huber_loss(pred: torch.Tensor, target: torch.Tensor, delta: float = 1.0, reduction: str = "mean") -> torch.Tensor:
    """
    Smooth L1 / Huber loss.
    """
    diff = pred - target
    abs_diff = diff.abs()
    quadratic = torch.clamp(abs_diff, max=delta)
    linear = abs_diff - quadratic
    loss = 0.5 * quadratic**2 + delta * linear
    if reduction == "mean":
        return loss.mean()
    elif reduction == "sum":
        return loss.sum()
    else:
        return loss


class PosteriorEncoder(nn.Module):
    """
    q(z | SDF) : VAE 编码器（训练时使用），输入为 SDF 图（单通道）。
    不与 latent_head 共享参数。
    """
    def __init__(self, dz: int, c_sdf: int = 1, width: int = 128, norm_groups: int = 16):
        """
        dz: latent 维度
        c_sdf: SDF 通道数（默认 1）
        width: 基础通道宽度
        """
        super().__init__()
        C = width
        self.backbone = nn.Sequential(
            nn.Conv2d(c_sdf, C, 3, padding=1), nn.GroupNorm(norm_groups, C), nn.SiLU(),
            nn.Conv2d(C, C, 3, stride=2, padding=1), nn.GroupNorm(norm_groups, C), nn.SiLU(),  # /2
            nn.Conv2d(C, C*2, 3, stride=2, padding=1), nn.GroupNorm(norm_groups, C*2), nn.SiLU(),  # /4
            nn.AdaptiveAvgPool2d(1)
        )
        self.fc_mu = nn.Linear(C*2, dz)
        self.fc_lv = nn.Linear(C*2, dz)
        nn.init.constant_(self.fc_lv.bias, -2.0)  # 初始方差较小，训练更稳
        for m in self.modules():
            if isinstance(m, nn.Conv2d):
                nn.init.kaiming_normal_(m.weight, mode="fan_out", nonlinearity="relu")
            elif isinstance(m, nn.Linear):
                nn.init.normal_(m.weight, std=0.02)
                if m.bias is not None:
                    nn.init.constant_(m.bias, 0.0)

    def forward(self, sdf: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        sdf: [N, 1, H, W]，建议已归一化到 [-1, 1] 的截断 SDF
        return: mu_q, logvar_q  [N, dz]
        """
        x = self.backbone(sdf).flatten(1)
        mu = self.fc_mu(x)
        lv = self.fc_lv(x)
        return mu, torch.clamp(lv, -20.0, 20.0)


class PriorLatentHead(nn.Module):
    """
    p(z | cond) : prior/latent 头（训练与推理都使用），输入为融合特征（GNN 输出等）。
    """
    def __init__(self, c_cond: int, dz: int, width: int = 128, norm_groups: int = 16, downsample: bool = True):
        """
        c_cond: 融合特征通道数（例如 256）
        dz: latent 维度
        downsample: 是否做一次下采样（感受野更大）
        """
        super().__init__()
        C = width
        layers = [
            nn.Conv2d(c_cond, C, 3, padding=1), nn.GroupNorm(norm_groups, C), nn.SiLU()
        ]
        if downsample:
            layers += [nn.Conv2d(C, C, 3, stride=2, padding=1), nn.GroupNorm(norm_groups, C), nn.SiLU()]
        layers += [nn.AdaptiveAvgPool2d(1)]
        self.backbone = nn.Sequential(*layers)
        self.fc_mu = nn.Linear(C, dz)
        self.fc_lv = nn.Linear(C, dz)
        nn.init.constant_(self.fc_lv.bias, -2.0)
        for m in self.modules():
            if isinstance(m, nn.Conv2d):
                nn.init.kaiming_normal_(m.weight, mode="fan_out", nonlinearity="relu")
            elif isinstance(m, nn.Linear):
                nn.init.normal_(m.weight, std=0.02)
                if m.bias is not None:
                    nn.init.constant_(m.bias, 0.0)

    def forward(self, cond: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        cond: [N, Cc, H, W]
        return: mu_p, logvar_p [N, dz]
        """
        x = self.backbone(cond).flatten(1)
        mu = self.fc_mu(x)
        lv = self.fc_lv(x)
        return mu, torch.clamp(lv, -20.0, 20.0)


class SDFDecoder(nn.Module):
    """
    p(SDF | z, cond) : VAE 解码器（条件解码），输出与 cond 同空间大小的 SDF。
    """
    def __init__(self, c_cond: int, dz: int, out_size: Optional[Tuple[int,int]] = None,
                 width: int = 256, z_embed: int = 128, norm_groups: int = 16):
        """
        c_cond: 条件特征通道数（与 latent_head 的输入通道一致）
        dz: latent 维度
        out_size: 若不为 None，则最后插值到 out_size (H, W)
        width: 主干通道
        z_embed: 将 z 投影到的通道数
        """
        super().__init__()
        self.out_size = out_size
        self.z_proj = nn.Linear(dz, z_embed)
        self.fuse = nn.Conv2d(c_cond + z_embed, width, 1)

        self.body = nn.Sequential(
            nn.Conv2d(width, width, 3, padding=1), nn.GroupNorm(norm_groups, width), nn.SiLU(),
            nn.Conv2d(width, width, 3, padding=1), nn.GroupNorm(norm_groups, width), nn.SiLU(),
            nn.Conv2d(width, width//2, 3, padding=1), nn.GroupNorm(max(1, norm_groups//2), width//2), nn.SiLU(),
        )
        self.out_head = nn.Conv2d(width//2, 1, 3, padding=1)
        nn.init.normal_(self.z_proj.weight, std=0.02)
        if self.z_proj.bias is not None:
            nn.init.constant_(self.z_proj.bias, 0.0)
        nn.init.kaiming_normal_(self.fuse.weight, mode="fan_out", nonlinearity="relu")
        if self.fuse.bias is not None:
            nn.init.constant_(self.fuse.bias, 0.0)
        for m in self.body.modules():
            if isinstance(m, nn.Conv2d):
                nn.init.kaiming_normal_(m.weight, mode="fan_out", nonlinearity="relu")
                if m.bias is not None:
                    nn.init.constant_(m.bias, 0.0)
        nn.init.constant_(self.out_head.weight, 0.0)
        nn.init.constant_(self.out_head.bias, 0.0)

    def forward(self, z: torch.Tensor, cond: torch.Tensor) -> torch.Tensor:
        """
        z: [N, dz]
        cond: [N, Cc, H, W]
        return: sdf_pred: [N, 1, H, W] 或 out_size 指定的大小
        """
        N, Cc, H, W = cond.shape
        zmap = self.z_proj(z).unsqueeze(-1).unsqueeze(-1).expand(N, -1, H, W)  # [N, z_embed, H, W]
        x = torch.cat([cond, zmap], dim=1)
        x = self.fuse(x)
        x = self.body(x)
        sdf = self.out_head(x)

        if self.out_size is not None and (H, W) != self.out_size:
            sdf = F.interpolate(sdf, size=self.out_size, mode="bilinear", align_corners=False)
        
        # sdf = torch.tanh(sdf)
        return sdf


# ------------------------------
# A simple wrapper to orchestrate training/inference
# ------------------------------

class VGDVAE(nn.Module):
    """
    一个简单封装：包含
      - PosteriorEncoder q(z|SDF)
      - PriorLatentHead p(z|cond)
      - SDFDecoder p(SDF|z,cond)
    用于训练：q 提供 z 的采样与 KL(q||p)，decoder 重建 SDF。
    用于推理：仅用 p(z|cond) 的均值（或采样）走解码器。
    """
    def __init__(self, c_cond: int, dz: int = 32, sdf_out_size: Optional[Tuple[int,int]] = None):
        super().__init__()
        self.encoder = PosteriorEncoder(dz=dz, c_sdf=1, width=128, norm_groups=16)
        self.prior   = PriorLatentHead(c_cond=c_cond, dz=dz, width=128, norm_groups=16, downsample=True)
        self.decoder = SDFDecoder(c_cond=c_cond, dz=dz, out_size=sdf_out_size, width=256, z_embed=128, norm_groups=16)

    def forward_train(self, sdf_gt: torch.Tensor, cond: torch.Tensor,
                      beta_kl: float = -1.0,  # 设负值即启用 warm-up；传正值则使用外部权重
                      lambda_rec: float = 10.0,  # 重建损失权重，补偿归一化后的损失量级
                      rec_loss: str = "huber", huber_delta: float = 1.0,
                      reduction: str = "mean"
                      ) -> Dict[str, torch.Tensor]:
        """
        训练前向：
        - 输入：sdf_gt [N,1,H,W]（建议已归一化/截断），cond [N,Cc,H,W]（GNN 融合特征，和 SDF 同 ROI 网格）
        - 输出：loss 字典与中间产物
        """
        # q(z|SDF)
        mu_q, lv_q = self.encoder(sdf_gt)
        # p(z|cond)
        mu_p, lv_p = self.prior(cond)
        # 采样 z ~ q
        z = reparameterize(mu_q, lv_q)
        # 解码
        sdf_pred = self.decoder(z, cond)

        # 重建损失
        if rec_loss == "huber":
            l_rec = huber_loss(sdf_pred, sdf_gt, delta=huber_delta, reduction=reduction)
        elif rec_loss == "l1":
            l_rec = F.l1_loss(sdf_pred, sdf_gt, reduction=reduction)
        else:
            l_rec = F.mse_loss(sdf_pred, sdf_gt, reduction=reduction)

        # KL(q||p)
        l_kl = kl_normal_vs_normal(mu_q, lv_q, mu_p, lv_p, reduction="mean")

        # KL warm-up（beta_kl<0 时启用；线性 0.1→1.0，前 10k iter）
        storage = get_event_storage()
        t = getattr(storage, "iter", 0)
        warmup_iters = 10000
        if beta_kl is None or beta_kl < 0:
            beta_eff = min(1.0, 0.1 + 0.9 * (t / warmup_iters))
        else:
            beta_eff = float(beta_kl)

        loss = lambda_rec * l_rec + beta_eff * l_kl

        # ===================== TensorBoard 可视化 =====================
        if t % 200 == 0:
            # 1) 预测 vs GT
            sdf_pred_vis = sdf_pred[:16]
            sdf_gt_vis = sdf_gt[:16]

            def normalize_per_sample(x):
                x_norm = torch.zeros_like(x)
                for i in range(x.size(0)):
                    x_min, x_max = x[i].min(), x[i].max()
                    if x_max > x_min:
                        x_norm[i] = (x[i] - x_min) / (x_max - x_min)
                return x_norm

            sdf_pred_vis = normalize_per_sample(sdf_pred_vis)
            sdf_gt_vis = normalize_per_sample(sdf_gt_vis)
            vis_sdfs = torch.cat([sdf_pred_vis, sdf_gt_vis], dim=3)

            mask = ~(torch.isnan(vis_sdfs).view(vis_sdfs.size(0), -1).any(1) |
                torch.isinf(vis_sdfs).view(vis_sdfs.size(0), -1).any(1))
            vis_sdfs = vis_sdfs[mask].expand(-1, 3, -1, -1)
            grid = make_grid(vis_sdfs, nrow=4, padding=2, pad_value=0)
            storage.put_image("VAE SDF: Left=pred, Right=GT", grid)

            # 2) 重建误差热力图
            error_map = torch.abs(sdf_pred - sdf_gt).mean(dim=1, keepdim=True)[:16]
            norm_err = []
            for err in error_map:
                if not (torch.isnan(err).any() or torch.isinf(err).any()):
                    emax = err.max().item() if err.numel() > 0 else 1.0
                    norm_err.append(torch.clamp(err / (emax + 1e-8), 0.0, 1.0))
            if norm_err:
                norm_err = torch.stack(norm_err).expand(-1, 3, -1, -1)
                grid = make_grid(norm_err, nrow=4, padding=2, pad_value=0)
                storage.put_image("VAE reconstruction error", grid)

            # 3) 关键指标
            sdf_pred_mask = (sdf_pred > 0).float()
            sdf_gt_mask = (sdf_gt > 0).float()
            inter = (sdf_pred_mask * sdf_gt_mask).sum(dim=(2, 3))
            union = sdf_pred_mask.sum(dim=(2, 3)) + sdf_gt_mask.sum(dim=(2, 3)) + 1e-6
            dice = (2.0 * inter) / union
            storage.put_scalar("VAE/dice", dice.mean())
            storage.put_scalar("VAE/mse", F.mse_loss(sdf_pred, sdf_gt))
            storage.put_scalar("VAE/mae", F.l1_loss(sdf_pred, sdf_gt))
            storage.put_scalar("VAE/kl", l_kl.detach())
            storage.put_scalar("VAE/beta", beta_eff)

        return {
            "loss_total": loss,
            "loss_rec": l_rec,
            "loss_kl": (beta_eff * l_kl),
            "sdf_pred": sdf_pred,
            "mu_q": mu_q, "logvar_q": lv_q,
            "mu_p": mu_p, "logvar_p": lv_p,
        }

    @torch.no_grad()
    def forward_infer(self, cond: torch.Tensor, sample: bool = False) -> Dict[str, torch.Tensor]:
        """
        推理前向：
        - 输入：cond [N,Cc,H,W]
        - 输出：sdf_pred 与 prior 的 (mu, logvar)
        """
        mu_p, lv_p = self.prior(cond)
        z = reparameterize(mu_p, lv_p) if sample else mu_p
        sdf_pred = self.decoder(z, cond)
        return {"sdf_pred": sdf_pred, "mu_p": mu_p, "logvar_p": lv_p}
