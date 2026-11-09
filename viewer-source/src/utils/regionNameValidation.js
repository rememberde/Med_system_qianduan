export function validateRegionName(store, name, exclude = {}) {
    const normalized = String(name ?? '').trim();
    if (!normalized) return '请输入区域名称';
    for (const namespace of ['area', 'draw']) {
        const labels = store.getters[`${namespace}Label/getLabels`] || [];
        const duplicate = labels.some((label) => {
            const isRegion = namespace === 'area' ||
                (label.regionId != null && String(label.regionId) === String(label.id));
            const isSelf = exclude.namespace === namespace &&
                exclude.id != null && String(exclude.id) === String(label.id);
            return isRegion && !isSelf && String(label.labelName ?? '').trim() === normalized;
        });
        if (duplicate) return `区域名称“${normalized}”已存在，请使用其他名称`;
    }
    return '';
}
