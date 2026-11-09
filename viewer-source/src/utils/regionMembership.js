const normalizeId = (value) => {
    if (value === undefined || value === null) return null;
    return String(value);
};

export const hasAssignedRegion = (regionId) => {
    const normalized = normalizeId(regionId);
    return normalized !== null && normalized !== '' && normalized !== '-1';
};

export const isRegionFeature = (feature) => {
    if (!feature) return false;
    const featureId = normalizeId(feature.getId?.());
    const regionId = normalizeId(feature.get?.('regionId'));
    return featureId !== null && regionId === featureId;
};

/**
 * Region ownership is authoritative when present. Legacy/unassigned annotations
 * fall back to the annotation geometry center, so counting and deletion agree.
 */
export const featureBelongsToRegion = (feature, regionFeature, regionId) => {
    if (!feature || isRegionFeature(feature)) return false;

    const targetId = normalizeId(regionId ?? regionFeature?.getId?.());
    if (targetId === null) return false;

    const assignedRegionId = feature.get?.('regionId');
    if (hasAssignedRegion(assignedRegionId)) {
        return normalizeId(assignedRegionId) === targetId;
    }

    const regionGeometry = regionFeature?.getGeometry?.();
    const featureExtent = feature.getGeometry?.()?.getExtent?.();
    if (!regionGeometry?.intersectsCoordinate || !Array.isArray(featureExtent)) {
        return false;
    }

    const [minX, minY, maxX, maxY] = featureExtent.map(Number);
    if (![minX, minY, maxX, maxY].every(Number.isFinite)) return false;

    return regionGeometry.intersectsCoordinate([
        (minX + maxX) / 2,
        (minY + maxY) / 2,
    ]);
};
