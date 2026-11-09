import logging
from typing import List, Union

from detectron2.data import detection_utils as utils
from detectron2.data import transforms as T
from detectron2.data.dataset_mapper import DatasetMapper


class VGDoNetDatasetMapper(DatasetMapper):
    """Project-local mapper that extends Detectron2 default augmentations.

    It keeps Detectron2's standard resize/flip/crop behavior and optionally adds
    extra photometric/geometric augmentations controlled by cfg.INPUT.VGD_AUG.
    """

    @classmethod
    def from_config(cls, cfg, is_train: bool = True):
        augs = utils.build_augmentation(cfg, is_train)

        if is_train:
            augs.extend(cls._build_extra_augmentations(cfg))

        if cfg.INPUT.CROP.ENABLED and is_train:
            augs.insert(0, T.RandomCrop(cfg.INPUT.CROP.TYPE, cfg.INPUT.CROP.SIZE))
            recompute_boxes = cfg.MODEL.MASK_ON
        else:
            recompute_boxes = False

        ret = {
            "is_train": is_train,
            "augmentations": augs,
            "image_format": cfg.INPUT.FORMAT,
            "use_instance_mask": cfg.MODEL.MASK_ON,
            "instance_mask_format": cfg.INPUT.MASK_FORMAT,
            "use_keypoint": cfg.MODEL.KEYPOINT_ON,
            "recompute_boxes": recompute_boxes,
        }

        if cfg.MODEL.KEYPOINT_ON:
            ret["keypoint_hflip_indices"] = utils.create_keypoint_hflip_indices(cfg.DATASETS.TRAIN)

        if cfg.MODEL.LOAD_PROPOSALS:
            ret["precomputed_proposal_topk"] = (
                cfg.DATASETS.PRECOMPUTED_PROPOSAL_TOPK_TRAIN
                if is_train
                else cfg.DATASETS.PRECOMPUTED_PROPOSAL_TOPK_TEST
            )

        return ret

    @staticmethod
    def _build_extra_augmentations(cfg) -> List[Union[T.Augmentation, T.Transform]]:
        if not hasattr(cfg.INPUT, "VGD_AUG") or not getattr(cfg.INPUT.VGD_AUG, "ENABLED", False):
            return []

        extra = []
        aug_cfg = cfg.INPUT.VGD_AUG

        def _maybe_random_apply(aug: T.Augmentation, prob: float):
            prob = float(prob)
            if prob <= 0.0:
                return None
            if prob >= 1.0:
                return aug
            return T.RandomApply(aug, prob=prob)

        if getattr(aug_cfg, "BRIGHTNESS_ENABLED", False):
            p = _maybe_random_apply(
                T.RandomBrightness(float(aug_cfg.BRIGHTNESS_MIN), float(aug_cfg.BRIGHTNESS_MAX)),
                float(getattr(aug_cfg, "BRIGHTNESS_PROB", 1.0)),
            )
            if p is not None:
                extra.append(p)

        if getattr(aug_cfg, "CONTRAST_ENABLED", False):
            p = _maybe_random_apply(
                T.RandomContrast(float(aug_cfg.CONTRAST_MIN), float(aug_cfg.CONTRAST_MAX)),
                float(getattr(aug_cfg, "CONTRAST_PROB", 1.0)),
            )
            if p is not None:
                extra.append(p)

        if getattr(aug_cfg, "SATURATION_ENABLED", False):
            p = _maybe_random_apply(
                T.RandomSaturation(float(aug_cfg.SATURATION_MIN), float(aug_cfg.SATURATION_MAX)),
                float(getattr(aug_cfg, "SATURATION_PROB", 1.0)),
            )
            if p is not None:
                extra.append(p)

        if getattr(aug_cfg, "LIGHTING_ENABLED", False):
            p = _maybe_random_apply(
                T.RandomLighting(float(aug_cfg.LIGHTING_SCALE)),
                float(getattr(aug_cfg, "LIGHTING_PROB", 1.0)),
            )
            if p is not None:
                extra.append(p)

        if getattr(aug_cfg, "ROTATION_ENABLED", False):
            p = _maybe_random_apply(
                T.RandomRotation(
                    angle=(float(aug_cfg.ROTATION_MIN), float(aug_cfg.ROTATION_MAX)),
                    expand=bool(getattr(aug_cfg, "ROTATION_EXPAND", False)),
                    sample_style="range",
                ),
                float(getattr(aug_cfg, "ROTATION_PROB", 1.0)),
            )
            if p is not None:
                extra.append(p)

        logger = logging.getLogger(__name__)
        logger.info("[VGDoNetDatasetMapper] Extra training augmentations: %s", extra)
        return extra
