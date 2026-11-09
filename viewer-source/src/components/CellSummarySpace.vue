<template>
    <div
        class="cell-summary-space"
        @mouseenter="onSummaryPointerEnter"
        @mouseleave="onSummaryPointerLeave"
    >
        <div v-if="summaryGroups.length" ref="summaryListRef" class="summary-list">
            <div
                v-for="group in summaryGroups"
                :key="group.key"
                :data-group-key="group.key"
                class="summary-group"
                :class="{
                    active: group.key === visibleActiveGroupKey,
                }"
                @mouseenter="setHoverGroup(group.key)"
            >
                <div class="summary-row">
                    <button
                        type="button"
                        class="expand-button"
                        :aria-label="isExpanded(group.key) ? '收起明细' : '展开明细'"
                        @click.stop="toggleExpandedGroup(group.key)"
                    >
                        <span class="expand-caret" :class="{ expanded: isExpanded(group.key) }">
                            ▶
                        </span>
                    </button>

                    <div class="summary-main">
                        <div class="summary-name">
                            <span
                                v-if="group.kind === 'fluorescence'"
                                class="signal-class-dot"
                                :class="`signal-class-dot--${group.signalClass}`"
                            ></span>
                            {{ group.displayName }}
                            <span v-if="group.isEdited" class="edited-badge">已调整</span>
                        </div>
                        <div class="summary-meta">
                            原始 {{ group.baselineCount }} | 当前 {{ group.currentCount }} · {{ group.ratioText }}
                            <span v-if="group.regionCount"> · {{ group.regionCount }} 个区域</span>
                        </div>
                    </div>
                </div>

                <div v-if="isExpanded(group.key)" class="detail-list">
                    <div
                        v-for="cell in getDisplayCells(group)"
                        :key="cell.detailId"
                        class="detail-row"
                        :class="{ active: cell.detailId === hoveredDetailId }"
                        @mouseenter="onCellEnter(cell)"
                        @mouseleave="onCellLeave(cell)"
                    >
                        <span class="detail-dot"></span>
                        <span class="detail-name">
                            {{ cell.labelName }}
                            <span v-if="cell.displayTotal > 1" class="detail-index">
                                {{ cell.displayIndex }}/{{ cell.displayTotal }}
                            </span>
                        </span>
                        <span class="detail-coordinate" :title="cell.coordinatePrecise">
                            {{ cell.coordinate }}
                        </span>
                    </div>
                </div>
            </div>
        </div>

        <div v-else class="summary-empty-placeholder"></div>
    </div>
</template>

<script>
import { computed, nextTick, onUnmounted, ref, watch } from 'vue';
import { useStore } from 'vuex';
import {
    getBaselineDisplayName,
    isRegionAssigned,
    parseCellLabel,
    parseFluorescenceLabelName,
    normalizeSignalClass,
    sumBaselineCounts,
} from '@/utils/cellSummaryParse';
import { formatNormalizedExtent } from '@/utils/normalizedImageCoords';

export default {
    name: 'CellSummarySpace',
    setup() {
        const store = useStore();
        const hoveredGroupKey = ref(null);
        const hoveredCellId = ref(null);
        const hoveredDetailId = ref(null);
        const expandedGroupKeys = ref([]);
        const summaryListRef = ref(null);
        const isPointerOverSummary = ref(false);
        const externalActiveGroupKey = ref(null);
        let hoverGroupTimer = null;
        let externalGroupTimer = null;
        const SUMMARY_HOVER_DWELL_MS = 220;
        const EXTERNAL_GROUP_DELAY_MS = 360;

        const drawLabels = computed(() => store.getters['drawLabel/getLabels'] || []);
        const adjustments = computed(() => store.getters['cellSummary/getAdjustments'] || {});
        const baselinesByRegion = computed(
            () => store.getters['cellSummary/getBaselinesByRegion'] || {}
        );

        const getImageBounds = (controller) => {
            const dimensions = store.getters['filter/getMapViewer']?.meta?.dimensions
                || controller?.mapViewer?.meta?.dimensions;
            if (Array.isArray(dimensions) && dimensions.length >= 2) {
                const [width, height] = dimensions.map(Number);
                if (width > 0 && height > 0) {
                    return [0, 0, width, height];
                }
            }

            const features = controller?._getFeatureCollection?.()
                || controller?.source?.getFeatures?.()
                || [];
            const extents = features
                .map((feature) => feature?.getGeometry?.()?.getExtent?.())
                .filter((extent) => Array.isArray(extent) && extent.length >= 4);
            if (!extents.length) return null;

            return extents.reduce((acc, extent) => [
                Math.min(acc[0], extent[0]),
                Math.min(acc[1], extent[1]),
                Math.max(acc[2], extent[2]),
                Math.max(acc[3], extent[3]),
            ]);
        };

        const getCellCoordinate = (labelId, precise = false) => {
            const controller = store.state.drawShape?.shapeDrawController;
            const feature = controller?.getFeatureById?.(labelId);
            const extent = feature?.getGeometry?.()?.getExtent?.();
            return formatNormalizedExtent(extent, getImageBounds(controller), precise);
        };

        const expandGroupCellsToOriginalCount = (group) => {
            const cells = Array.isArray(group.cells) ? group.cells : [];
            const targetCount = Math.max(0, Number(group.currentCount) || 0);
            if (!cells.length || cells.length >= targetCount) {
                return cells.map((cell, index) => ({
                    ...cell,
                    detailId: `${group.key}-${cell.id}-${index}`,
                    displayIndex: index + 1,
                    displayTotal: cells.length,
                }));
            }

            const expandedCells = [...cells];
            let cursor = 0;
            while (expandedCells.length < targetCount) {
                const sourceCell = cells[cursor % cells.length];
                expandedCells.push({
                    ...sourceCell,
                    isSyntheticDetail: true,
                });
                cursor += 1;
            }

            return expandedCells.map((cell, index) => ({
                ...cell,
                detailId: `${group.key}-${cell.id}-${index}`,
                displayIndex: index + 1,
                displayTotal: expandedCells.length,
            }));
        };

        const getDisplayCells = (group) => {
            const cells = Array.isArray(group?.cells) ? group.cells.filter(Boolean) : [];
            const targetCount = Math.max(
                cells.length,
                Math.ceil(Number(group?.currentCount) || 0)
            );
            const baseCell = cells[0] || {
                id: `${group?.key || 'group'}-virtual`,
                labelName: group?.displayName || '细胞',
                coordinate: '',
                coordinatePrecise: '',
            };
            const rows = [];

            for (let index = 0; index < targetCount; index += 1) {
                const sourceCell = cells[index] || cells[index % cells.length] || baseCell;
                rows.push({
                    ...sourceCell,
                    detailId: `${group?.key || 'group'}-${sourceCell.id}-${index}`,
                    displayIndex: index + 1,
                    displayTotal: targetCount,
                });
            }

            return rows;
        };

        const summaryGroups = computed(() => {
            const groupMap = new Map();

            drawLabels.value.forEach((label) => {
                if (!isRegionAssigned(label?.regionId)) return;

                if (label.cellMode === 'fluorescence_only') {
                    const signalClass = normalizeSignalClass(
                        label.signalClass ??
                        parseFluorescenceLabelName(label.labelName)?.signalClass ??
                        label.labelName
                    );
                    if (!signalClass) return;
                    const signalNames = {
                        red: '红点',
                        green: '绿点',
                        yellow: '黄点',
                    };
                    const key = `fluorescence:${signalClass}`;
                    if (!groupMap.has(key)) {
                        groupMap.set(key, {
                            key,
                            kind: 'fluorescence',
                            signalClass,
                            displayName: signalNames[signalClass],
                            red: signalClass === 'red' ? 1 : 0,
                            green: signalClass === 'green' ? 1 : 0,
                            yellow: signalClass === 'yellow' ? 1 : 0,
                            currentCount: 0,
                            baselineCount: 0,
                            adjustedCount: 0,
                            featureIds: [],
                            regionIds: new Set(),
                            cells: [],
                        });
                    }
                    const group = groupMap.get(key);
                    group.currentCount += 1;
                    group.featureIds.push(label.id);
                    group.regionIds.add(String(label.regionId));
                    group.cells.push({
                        id: label.id,
                        labelName: signalNames[signalClass],
                        coordinate: getCellCoordinate(label.id),
                        coordinatePrecise: getCellCoordinate(label.id, true),
                    });
                    return;
                }

                const parsed = parseCellLabel(label);
                if (!parsed) return;

                if (!groupMap.has(parsed.key)) {
                    groupMap.set(parsed.key, {
                        key: parsed.key,
                        displayName: parsed.displayName,
                        red: parsed.red,
                        green: parsed.green,
                        yellow: parsed.yellow,
                        currentCount: 0,
                        baselineCount: 0,
                        adjustedCount: 0,
                        featureIds: [],
                        regionIds: new Set(),
                        cells: [],
                    });
                }

                const group = groupMap.get(parsed.key);
                group.currentCount += parsed.cellCount;
                group.featureIds.push(label.id);
                group.regionIds.add(String(label.regionId));
                Array.from({ length: parsed.cellCount }).forEach((_, index) => {
                    group.cells.push({
                        id: label.id,
                        detailId: `${label.id}-${index}`,
                        labelName: label.labelName,
                        repeatIndex: index + 1,
                        repeatTotal: parsed.cellCount,
                        coordinate: getCellCoordinate(label.id),
                        coordinatePrecise: getCellCoordinate(label.id, true),
                    });
                });
            });

            const baselineKeys = new Set();
            Object.values(baselinesByRegion.value).forEach((entry) => {
                Object.keys(entry?.groups || {}).forEach((key) => baselineKeys.add(key));
            });

            baselineKeys.forEach((key) => {
                if (groupMap.has(key)) return;
                const sampleLabel = drawLabels.value.find((label) => {
                    if (!isRegionAssigned(label?.regionId)) return false;
                    return parseCellLabel(label)?.key === key;
                });
                const parsed = sampleLabel ? parseCellLabel(sampleLabel) : null;
                const baselineName = getBaselineDisplayName(baselinesByRegion.value, key);
                groupMap.set(key, {
                    key,
                    displayName: parsed?.displayName || baselineName || '未知分类',
                    red: parsed?.red || 0,
                    green: parsed?.green || 0,
                    yellow: parsed?.yellow || 0,
                    currentCount: 0,
                    featureIds: [],
                    regionIds: new Set(),
                    cells: [],
                });
            });

            return Array.from(groupMap.values())
                .map((group) => {
                    const baselineCount = sumBaselineCounts(
                        baselinesByRegion.value,
                        group.key
                    );
                    const adjustment = adjustments.value[group.key];
                    const adjustedCount = Number.isFinite(Number(adjustment?.adjustedCount))
                        ? Number(adjustment.adjustedCount)
                        : group.currentCount;
                    const isEdited = adjustedCount !== group.currentCount;
                    return {
                        ...group,
                        baselineCount,
                        adjustedCount,
                        isEdited,
                        regionCount: group.regionIds.size,
                        cells: expandGroupCellsToOriginalCount({
                            ...group,
                            currentCount: group.currentCount,
                        }),
                    };
                })
                .sort((a, b) => {
                    if (b.currentCount !== a.currentCount) {
                        return b.currentCount - a.currentCount;
                    }
                    return a.displayName.localeCompare(b.displayName, 'zh-Hans-CN');
                });
        });

        const totalCurrentCount = computed(() =>
            summaryGroups.value.reduce((sum, group) => sum + group.currentCount, 0)
        );

        const hoveredCellGroupKey = computed(() => {
            const hoveredLabel = drawLabels.value.find((label) => label.isHovered);
            if (!hoveredLabel || !isRegionAssigned(hoveredLabel.regionId)) return null;
            return parseCellLabel(hoveredLabel)?.key || null;
        });

        const visibleActiveGroupKey = computed(() => {
            if (hoveredCellId.value) return null;
            if (isPointerOverSummary.value) {
                return hoveredGroupKey.value;
            }
            return externalActiveGroupKey.value || null;
        });

        /** Map/list group highlight: only while interacting with the summary panel. */
        const mapHighlightGroupKey = computed(() => {
            if (hoveredCellId.value) return null;
            if (isPointerOverSummary.value) {
                return hoveredGroupKey.value;
            }
            return null;
        });

        const mapHighlightGroup = computed(() =>
            summaryGroups.value.find((group) => group.key === mapHighlightGroupKey.value)
        );

        const applyHighlight = (ids = []) => {
            store.state.drawShape?.shapeDrawController?.setSummaryHighlight(ids);
        };

        const scrollGroupIntoView = async (groupKey) => {
            if (!groupKey || !summaryListRef.value) return;
            await nextTick();
            const groupElement = Array.from(
                summaryListRef.value.querySelectorAll('.summary-group')
            ).find((element) => element.dataset.groupKey === groupKey);
            if (!groupElement) return;

            groupElement.scrollIntoView({
                block: 'center',
                inline: 'nearest',
                behavior: 'smooth',
            });
        };

        const syncMapHighlightFromState = () => {
            if (hoveredCellId.value) return;
            const ids = mapHighlightGroup.value?.featureIds || [];
            applyHighlight(ids);
        };

        watch(
            () => mapHighlightGroup.value?.featureIds || [],
            (ids) => {
                if (hoveredCellId.value) return;
                applyHighlight(ids);
            },
            { immediate: true }
        );

        watch(hoveredCellGroupKey, (groupKey) => {
            if (externalGroupTimer) {
                clearTimeout(externalGroupTimer);
                externalGroupTimer = null;
            }
            if (isPointerOverSummary.value) return;

            if (!groupKey) {
                externalActiveGroupKey.value = null;
                return;
            }

            externalGroupTimer = setTimeout(() => {
                if (isPointerOverSummary.value) return;
                externalActiveGroupKey.value = groupKey;
                scrollGroupIntoView(groupKey);
            }, EXTERNAL_GROUP_DELAY_MS);
        });

        const onSummaryPointerEnter = () => {
            isPointerOverSummary.value = true;
            if (externalGroupTimer) {
                clearTimeout(externalGroupTimer);
                externalGroupTimer = null;
            }
            externalActiveGroupKey.value = null;
        };

        const onSummaryPointerLeave = () => {
            isPointerOverSummary.value = false;
            clearHoverGroup();
            hoveredDetailId.value = null;
            syncMapHighlightFromState();
        };

        const setHoverGroup = (groupKey) => {
            if (hoveredCellId.value) return;
            if (hoverGroupTimer) {
                clearTimeout(hoverGroupTimer);
            }
            hoverGroupTimer = setTimeout(() => {
                if (!isPointerOverSummary.value) return;
                hoveredGroupKey.value = groupKey;
            }, SUMMARY_HOVER_DWELL_MS);
        };

        const clearHoverGroup = () => {
            if (hoverGroupTimer) {
                clearTimeout(hoverGroupTimer);
                hoverGroupTimer = null;
            }
            hoveredGroupKey.value = null;
        };

        const isExpanded = (groupKey) => expandedGroupKeys.value.includes(groupKey);

        const toggleExpandedGroup = (groupKey) => {
            expandedGroupKeys.value = isExpanded(groupKey)
                ? expandedGroupKeys.value.filter((key) => key !== groupKey)
                : [...expandedGroupKeys.value, groupKey];
        };

        const onCellEnter = (cell) => {
            const cellId = cell?.id;
            if (!cellId) return;
            hoveredCellId.value = cellId;
            hoveredDetailId.value = cell?.detailId || null;
            applyHighlight([cellId]);
            store.dispatch('drawLabel/setLabelHover', {
                featureId: cellId,
                isHovered: true,
            });
        };

        const onCellLeave = (cell) => {
            const cellId = cell?.id;
            hoveredCellId.value = null;
            hoveredDetailId.value = null;
            if (cellId) {
                store.dispatch('drawLabel/setLabelHover', {
                    featureId: cellId,
                    isHovered: false,
                });
            }
            applyHighlight(mapHighlightGroup.value?.featureIds || []);
        };

        const updateAdjustedCount = (group, value) => {
            const nextValue = Math.max(0, Number(value) || 0);
            if (nextValue === group.currentCount) {
                store.dispatch('cellSummary/resetGroup', group.key);
                return;
            }

            store.dispatch('cellSummary/setAdjustedCount', {
                groupKey: group.key,
                originalCount: group.currentCount,
                adjustedCount: nextValue,
            });
        };

        const decorateGroup = (group) => {
            const ratio = totalCurrentCount.value
                ? (group.currentCount / totalCurrentCount.value) * 100
                : 0;
            return {
                ...group,
                ratioText: `${ratio.toFixed(ratio >= 10 ? 0 : 1)}%`,
            };
        };

        const decoratedSummaryGroups = computed(() =>
            summaryGroups.value.map((group) => decorateGroup(group))
        );

        onUnmounted(() => {
            if (hoverGroupTimer) clearTimeout(hoverGroupTimer);
            if (externalGroupTimer) clearTimeout(externalGroupTimer);
            applyHighlight([]);
        });

        return {
            summaryGroups: decoratedSummaryGroups,
            summaryListRef,
            visibleActiveGroupKey,
            hoveredCellId,
            hoveredDetailId,
            setHoverGroup,
            clearHoverGroup,
            onSummaryPointerEnter,
            onSummaryPointerLeave,
            isExpanded,
            toggleExpandedGroup,
            getDisplayCells,
            onCellEnter,
            onCellLeave,
            updateAdjustedCount,
        };
    },
};
</script>

<style scoped>
.cell-summary-space {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 2px 0 4px;
}

.summary-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
    max-height: 46vh;
    overflow-y: auto;
    padding-right: 2px;
}

.summary-group {
    flex: 0 0 auto;
    border: 1px solid var(--viewer-border-soft);
    border-radius: 8px;
    background: var(--viewer-surface);
    overflow: hidden;
    transition: background 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
}

.summary-group.active {
    border-color: var(--viewer-accent);
    background: var(--viewer-accent-soft);
    box-shadow: inset 3px 0 0 var(--viewer-accent);
}

.summary-row {
    flex: 0 0 auto;
    display: grid;
    grid-template-columns: 24px minmax(0, 1fr);
    align-items: center;
    gap: 8px;
    min-height: 64px;
    padding: 9px 12px;
    box-sizing: border-box;
    cursor: pointer;
}

.expand-button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 24px;
    height: 24px;
    align-self: center;
    border: none;
    border-radius: 6px;
    background: transparent;
    color: var(--viewer-accent);
    cursor: pointer;
}

.expand-button:hover {
    background: rgba(15, 118, 110, 0.1);
}

.expand-caret {
    display: inline-block;
    font-size: 12px;
    line-height: 1;
    transform: rotate(0deg);
    transition: transform 0.15s ease;
}

.expand-caret.expanded {
    transform: rotate(90deg);
}

.summary-main {
    min-width: 0;
    align-self: center;
}

.summary-name {
    display: flex;
    align-items: center;
    gap: 6px;
    color: var(--viewer-text);
    font-size: 15px;
    font-weight: 700;
    line-height: 1.2;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.signal-class-dot {
    flex: none;
    width: 9px;
    height: 9px;
    border: 1px solid rgba(15, 23, 42, 0.5);
    border-radius: 50%;
    box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.9);
}

.signal-class-dot--red {
    background: #ff3b30;
}

.signal-class-dot--green {
    background: #00b86b;
}

.signal-class-dot--yellow {
    background: #e6c900;
}

.summary-meta {
    margin-top: 4px;
    color: var(--viewer-text-muted);
    font-size: 13px;
    line-height: 1.25;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.summary-group.active .summary-name {
    color: var(--viewer-accent);
}

.edited-badge {
    flex: none;
    padding: 1px 5px;
    border-radius: 999px;
    color: var(--viewer-accent);
    background: rgba(16, 185, 129, 0.12);
    font-size: 11px;
    font-weight: 700;
}

.detail-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 0 8px 8px 44px;
    background: rgba(255, 255, 255, 0.45);
}

.detail-row {
    display: grid;
    grid-template-columns: 8px minmax(0, 1fr) 150px;
    align-items: center;
    gap: 8px;
    min-height: 34px;
    padding: 5px 8px;
    border-radius: 7px;
    color: var(--viewer-text);
    cursor: default;
    transition: background 0.15s ease, color 0.15s ease;
}

.detail-row:hover {
    background: rgba(15, 118, 110, 0.12);
}

.detail-row.active {
    background: rgba(15, 118, 110, 0.16);
    color: var(--viewer-accent);
}

.detail-dot {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--viewer-accent);
    opacity: 0.75;
}

.detail-name {
    display: flex;
    align-items: center;
    gap: 4px;
    min-width: 0;
    font-size: 13px;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.detail-index {
    flex: none;
    color: var(--viewer-text-muted);
    font-size: 11px;
    font-weight: 700;
}

.detail-coordinate {
    justify-self: end;
    color: var(--viewer-text-muted);
    font-family: Consolas, 'SFMono-Regular', 'Roboto Mono', monospace;
    font-size: 10px;
    font-weight: 600;
    white-space: nowrap;
}

.detail-row:hover .detail-name,
.detail-row:hover .detail-coordinate,
.detail-row.active .detail-name,
.detail-row.active .detail-coordinate {
    color: var(--viewer-accent);
}

.summary-empty-placeholder {
    display: none;
}
</style>
