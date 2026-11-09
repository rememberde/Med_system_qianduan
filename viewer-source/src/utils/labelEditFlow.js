import { validateRegionName } from '@/utils/regionNameValidation';
import LabelDialog from '@/utils/LabelDialog';
import {
    normalizeSignalClass,
    parseLabelCounts,
} from '@/utils/cellSummaryParse';

let sharedDialog = null;

function getLabelDialog() {
    if (!sharedDialog) {
        sharedDialog = new LabelDialog();
    }
    return sharedDialog;
}

function getDrawRegions(store) {
    const areaShapeController = store.state.areaShape?.shapeDrawController;
    if (!areaShapeController) return [];
    return areaShapeController.getAllRegions().map((region) => ({
        id: region.getId(),
        label: region.get('label'),
    }));
}

function applyLabelUpdate(store, namespace, {
    id,
    labelName,
    regionId,
    signalClass,
    labelState,
}) {
    const label = labelState || store.getters[`${namespace}Label/getLabels`]?.find((l) => l.id === id);
    const submitted = label?.submitted ?? false;

    store.dispatch(`${namespace}Shape/setFeatureLabelName`, { id, label: labelName });
    store.dispatch(`${namespace}Label/updateLabel`, {
        id,
        labelName,
        isSelected: label?.isSelected ?? true,
        isHovered: false,
        submitted,
        regionId: regionId ?? label?.regionId,
        signalClass: signalClass ?? label?.signalClass,
    });

    if (namespace === 'draw' && regionId !== undefined && regionId !== null) {
        store.dispatch(`${namespace}Shape/updateLabelRegion`, { id, regionId });
    }
}

/**
 * 打开与新建细胞一致的标签编辑对话框（替代 prompt）
 * @param {Object} params
 * @param {import('vuex').Store} params.store
 * @param {'draw'|'area'} params.namespace
 * @param {Object} params.label - { id, labelName, regionId?, isSelected?, submitted? }
 * @param {import('ol/Feature').default} [params.feature]
 */
export async function editLabelViaDialog({ store, namespace, label, feature }) {
    const isRegion = feature
        ? String(feature.get('regionId')) === String(feature.getId())
        : false;

    const counts = parseLabelCounts(label.labelName);
    const signalClass = normalizeSignalClass(label.signalClass) || counts?.signalClass;
    const useSignalMode =
        namespace === 'draw' &&
        !isRegion &&
        counts !== null &&
        counts.cellCount === 0 &&
        Boolean(signalClass);
    const useNumberMode = namespace === 'draw' && !isRegion && counts !== null && !useSignalMode;

    const dialog = getLabelDialog();
    const result = await dialog.show({
        title: '修改标签',
        validateLabel: namespace === 'area' || isRegion
            ? (name) => validateRegionName(store, name, { namespace, id: label.id })
            : undefined,
        defaultLabel: label.labelName,
        regions: namespace === 'draw' && !isRegion ? getDrawRegions(store) : [],
        showRegionSelect: namespace === 'draw' && !isRegion,
        useSignalMode,
        useNumberMode,
        initialCounts: counts || undefined,
        signalClass,
        regionId: label.regionId ?? feature?.get?.('regionId') ?? -1,
    });

    if (!result?.label || result.label === label.labelName) {
        if (result && result.label === label.labelName && namespace === 'draw' && !isRegion) {
            const nextRegionId = result.regionId;
            const prevRegionId = label.regionId ?? feature?.get?.('regionId');
            if (nextRegionId !== undefined && String(nextRegionId) !== String(prevRegionId)) {
                applyLabelUpdate(store, namespace, {
                    id: label.id,
                    labelName: label.labelName,
                    regionId: nextRegionId,
                    signalClass: signalClass || label.signalClass,
                    labelState: label,
                });
            }
        }
        return;
    }

    applyLabelUpdate(store, namespace, {
        id: label.id,
        labelName: result.label,
        regionId: result.regionId,
        signalClass: result.signalClass || normalizeSignalClass(result.label),
        labelState: label,
    });
}
