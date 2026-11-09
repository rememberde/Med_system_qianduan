# Ablation switches (VGD)

This repo supports ablation via config fields consumed by `VGDROIHeads`.

## Switches

All switches are optional; when omitted, the behavior is intended to match the previous default.

- `MODEL.ROI_VGD_COARSE_MASK_HEAD.ENABLED`: enable/disable **coarse** mask branch.
- `MODEL.ROI_VGD_VISIBLE_MASK_HEAD.ENABLED`: enable/disable **visible** mask branch.
- `MODEL.ROI_VGD_VAE.ENABLED`: enable/disable **VAE** (SDF prediction). When disabled, `pred_sdf` is filled with zeros.
- `MODEL.ROI_VGD_VAE.POOLER_*`: configure the dedicated ROI feature source used by VAE/invisible conditioning.
- `MODEL.ROI_VGD_INVISIBLE_MASK_HEAD.ENABLED`: enable/disable **invisible mask** head.
- `MODEL.ROI_VGD_AMODAL_MASK_HEAD.ENABLED`: enable/disable **amodal** head.
- `MODEL.ROI_VGD_CBAM.ENABLED`: enable/disable **CBAM** on coarse branch.
- `MODEL.ROI_VGD_SDF_MIXING.ENABLED`: enable/disable **SDF mixing**.
- `MODEL.ROI_VGD_AMODAL_CONSISTENCY.ENABLED`: enable/disable **amodal consistency** loss.
- `MODEL.ROI_VGD_AMODAL_CONSISTENCY.UNION_INFERENCE`: enable/disable **union inference** (amodal = union(visible,invisible)).
- `MODEL.ROI_VGD_FUSION.COARSE_INNER_TO_VISIBLE`: enable/disable **coarse_inner_feature concatenation** into visible branch.

## Notes on robustness

Some branches depend on intermediate fields:
- `VAE` uses the dedicated `vgd_roi_features` ROI tensor as its condition and uses `gt_sdf` only for the training posterior.
- `Invisible` uses `vgd_gnn_fused` (the ROI condition) and `pred_sdf`.
- `Amodal` uses `pred_sdf` and the coarse inner feature when enabled.

To make arbitrary ablation combinations runnable, `VGDROIHeads` writes zero placeholders for:
- `vgd_roi_features/vgd_gnn_fused/vgd_roi_residual/vgd_lowfreq_fp` when no ROI-conditioned downstream branch is enabled.
- `pred_sdf` when VAE is disabled.

This prevents `Instances.get(...)` KeyError / shape mismatch.

## Example ablations

### 1) Full model (baseline)
```yaml
MODEL:
  ROI_VGD_COARSE_MASK_HEAD: {ENABLED: True}
  ROI_VGD_VISIBLE_MASK_HEAD: {ENABLED: True}
  ROI_VGD_VAE: {ENABLED: True}
  ROI_VGD_INVISIBLE_MASK_HEAD: {ENABLED: True}
  ROI_VGD_AMODAL_MASK_HEAD: {ENABLED: True}
  ROI_VGD_CBAM: {ENABLED: True}
  ROI_VGD_SDF_MIXING: {ENABLED: True}
  ROI_VGD_AMODAL_CONSISTENCY: {ENABLED: True, UNION_INFERENCE: true}
  ROI_VGD_FUSION: {COARSE_INNER_TO_VISIBLE: True}
```

### 2) No invisible branch
```yaml
MODEL:
  ROI_VGD_INVISIBLE_MASK_HEAD: {ENABLED: False}
  ROI_VGD_AMODAL_CONSISTENCY: {ENABLED: False}  # if you don't want invisible-consistency
```

### 3) No VAE (uses zero `pred_sdf`)
```yaml
MODEL:
  ROI_VGD_VAE: {ENABLED: False}
  ROI_VGD_SDF_MIXING: {ENABLED: False}
```

### 4) No coarse->visible fusion
```yaml
MODEL:
  ROI_VGD_FUSION: {COARSE_INNER_TO_VISIBLE: False}
```
