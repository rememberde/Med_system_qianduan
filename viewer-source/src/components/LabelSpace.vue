<template>
    <div
        ref="listRef"
        class="label-space"
        @scroll="onScroll"
        @mouseenter="isHoveringLabelList = true"
        @mouseleave="isHoveringLabelList = false"
    >
        <div :style="{ height: totalHeight + 'px', position: 'relative' }">
            <div :style="{ transform: `translateY(${offsetY}px)` }">
                <div
                    v-for="label in visibleLabels"
                    :key="label.id"
                    :data-id="label.id"
                    class="label-row"
                    :class="{
                        hover: label.isHovered,
                        selected: label.isSelected,
                    }"
                    @click="toggle(label)"
                    @mouseenter="onEnter(label.id)"
                    @mouseleave="onLeave(label.id)"
                    @contextmenu="onLabelRightClick($event, label)"
                    :style="{ height: itemHeight + 'px' }"
                >
                    <el-checkbox
                        :model-value="label.isSelected"
                        class="check-box"
                    />
                    <span class="text">{{ label.labelName }}</span>
                    <span class="coordinate" :title="getCoordinateText(label.id, true)">
                        {{ getCoordinateText(label.id) }}
                    </span>
                </div>
            </div>
        </div>
    </div>
</template>

<script>
import { useStore } from 'vuex';
import { computed, nextTick, onMounted, onUnmounted, watch, ref } from 'vue';
import LabelTextContextMenu from '@/utils/LabelTextContextMenu.js';
import { formatNormalizedExtent } from '@/utils/normalizedImageCoords';
import { editLabelViaDialog } from '@/utils/labelEditFlow';
import { isRegionFeature } from '@/utils/regionMembership';

export default {
    name: 'LabelSpace',
    props: {
        type: {
            type: String,
            required: true,
        },
    },
    setup(props) {
        const store = useStore();
        const listRef = ref(null);

        const itemHeight = 54;
        const scrollTop = ref(0);
        const containerHeight = ref(600);

        const labels = computed(
            () => store.getters[`${props.type}Label/getLabels`] || []
        );

        const getController = () =>
            store?.state?.[`${props.type}Shape`]?.shapeDrawController;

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

        const getCoordinateText = (labelId, precise = false) => {
            const controller = getController();
            const feature = controller?.getFeatureById?.(labelId);
            const extent = feature?.getGeometry?.()?.getExtent?.();
            return formatNormalizedExtent(extent, getImageBounds(controller), precise);
        };

        const totalHeight = computed(() => labels.value.length * itemHeight);

        const visibleLabels = computed(() => {
            const start = Math.floor(scrollTop.value / itemHeight);
            const buffer = 5;
            const visibleCount = Math.max(
                1,
                Math.ceil(containerHeight.value / itemHeight)
            );
            const end = Math.min(
                labels.value.length,
                start + visibleCount + buffer
            );
            const realStart = Math.max(0, start - buffer);
            return labels.value.slice(realStart, end);
        });

        const offsetY = computed(() => {
            const start = Math.floor(scrollTop.value / itemHeight);
            const buffer = 5;
            const realStart = Math.max(0, start - buffer);
            return realStart * itemHeight;
        });

        const onScroll = (e) => {
            scrollTop.value = e.target.scrollTop;
        };

        const clampScrollTop = () => {
            if (!listRef.value) return;
            const maxScrollTop = Math.max(
                0,
                totalHeight.value - listRef.value.clientHeight
            );
            const nextScrollTop = Math.min(scrollTop.value, maxScrollTop);
            if (nextScrollTop !== scrollTop.value) {
                scrollTop.value = nextScrollTop;
                listRef.value.scrollTop = nextScrollTop;
            }
        };

        const scrollLabelIntoView = (labelId) => {
            const index = labels.value.findIndex((l) => l.id === labelId);
            if (index === -1 || !listRef.value) return;

            // 计算标签应该滚动到的位置（列表中央）
            const itemTop = index * itemHeight;
            const containerHeight = listRef.value.clientHeight;
            const targetTop = itemTop - containerHeight / 2 + itemHeight / 2;

            // 确保不会滚动超出列表范围
            const maxScrollTop = Math.max(
                0,
                totalHeight.value - containerHeight
            );
            const finalScrollTop = Math.max(
                0,
                Math.min(targetTop, maxScrollTop)
            );

            listRef.value.scrollTo({
                top: finalScrollTop,
                behavior: 'smooth',
            });
        };

        const hoveredId = computed(() => {
            const arr = labels.value;
            return arr.length ? arr.find((l) => l.isHovered)?.id : null;
        });

        // 防抖计时器
        let scrollDebounceTimer = null;
        const SCROLL_DELAY = 300; // 300ms延迟，可根据需要调整

        watch(hoveredId, (newId) => {
            // 清除之前的计时器
            if (scrollDebounceTimer) {
                clearTimeout(scrollDebounceTimer);
            }

            // 设置新的计时器
            scrollDebounceTimer = setTimeout(() => {
                // 只有当鼠标不在标签列表上时才进行自动滚动
                if (newId != null && !isHoveringLabelList.value) {
                    scrollLabelIntoView(newId);
                }
            }, SCROLL_DELAY);
        });

        let menu = null;
        const toggle = (label) => {
            store.dispatch(`${props.type}Label/updateLabel`, {
                ...label,
                isSelected: !label.isSelected,
            });
            store.dispatch(`${props.type}Shape/setShapeDrawIsSelected`, {
                id: label.id,
                isSelected: !label.isSelected,
            });
        };

        // 跟踪鼠标是否在标签列表上
        const isHoveringLabelList = ref(false);

        const onEnter = (labelId) => {
            store.dispatch(`${props.type}Label/setLabelHover`, {
                featureId: labelId,
                isHovered: true,
            });
            store.dispatch(`${props.type}Shape/highlightById`, {
                id: labelId,
                highlight: true,
            });
        };

        const onLeave = (labelId) => {
            store.dispatch(`${props.type}Label/setLabelHover`, {
                featureId: labelId,
                isHovered: false,
            });
            store.dispatch(`${props.type}Shape/highlightById`, {
                id: labelId,
                highlight: false,
            });
        };

        onMounted(() => {
            menu = new LabelTextContextMenu();
            updateContainerHeight();
            window.addEventListener('resize', updateContainerHeight);
        });

        const updateContainerHeight = () => {
            if (listRef.value) {
                containerHeight.value = listRef.value.clientHeight || 600;
                clampScrollTop();
            }
        };

        watch(
            () => labels.value.length,
            async () => {
                await nextTick();
                updateContainerHeight();
                clampScrollTop();
            },
            { flush: 'post' }
        );

        onUnmounted(() => {
            menu?.hide();
            window.removeEventListener('resize', updateContainerHeight);
            // 清除防抖计时器
            if (scrollDebounceTimer) {
                clearTimeout(scrollDebounceTimer);
            }
        });

        const onLabelRightClick = (e, label) => {
            e.preventDefault();
            menu.show([e.clientX, e.clientY], {
                rename: () => {
                    const controller = getController();
                    const feature = controller?.getFeatureById?.(label.id);
                    editLabelViaDialog({
                        store,
                        namespace: props.type,
                        label,
                        feature,
                    });
                },
                delete: () => {
                    // 获取标签信息，判断是否为区域
                    const moduleKey = `${props.type}Shape`;
                    const controller =
                        store?.state?.[moduleKey]?.shapeDrawController;
                    const feature = controller?.getFeatureById(label.id);
                    const isRegion = isRegionFeature(feature);

                    if (isRegion) {
                        // 如果是区域，需要删除属于该区域的所有细胞
                        const regionId = label.id;
                        const drawController =
                            store?.state?.['drawShape']?.shapeDrawController;
                        const regionFeature = feature;
                        const cellsInRegion =
                            drawController?.getFeaturesInRegion?.(regionFeature, regionId) ||
                            [];

                        // 显示更详细的确认信息
                        if (
                            !confirm(
                                `删除区域"${label.labelName}"及其包含的 ${cellsInRegion.length} 个标注对象?`
                            )
                        )
                            return;

                        const cellIds = cellsInRegion.map((cell) => cell.getId());
                        if (cellIds.length) {
                            store.dispatch(`drawShape/deleteByIds`, cellIds);
                            store.dispatch(`drawLabel/deleteLabels`, cellIds);
                        }
                        store.dispatch('cellSummary/deleteRegionBaseline', regionId);

                        console.log(
                            `已删除区域 ${regionId} 及其包含的 ${cellsInRegion.length} 个对象`
                        );
                    } else {
                        // 非区域要素的普通删除确认
                        if (!confirm(`删除标签"${label.labelName}"?`)) return;
                    }

                    // 删除标签本身
                    store.dispatch(`${props.type}Label/deleteLabel`, label.id);
                    store.dispatch(`${props.type}Shape/deleteById`, label.id);

                    // 重新创建Modify交互
                    if (
                        controller?.createModifyInteraction &&
                        controller.modify
                    ) {
                        controller._createModifyInteraction();
                    }
                },
            });
        };

        return {
            labels,
            visibleLabels,
            getCoordinateText,
            toggle,
            onEnter,
            onLeave,
            onLabelRightClick,
            listRef,
            onScroll,
            totalHeight,
            offsetY,
            itemHeight,
            isHoveringLabelList,
        };
    },
};
</script>

<style scoped>
.label-space {
    display: block;
    padding: 2px 0;
    max-height: 65vh;
    overflow-y: auto;
    overflow-x: hidden;
    position: relative;
}

.label-row {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) 156px;
    align-items: center;
    gap: 12px;
    width: 100%;
    margin: 0;
    padding: 0 12px;
    border: 1px solid transparent;
    border-radius: 8px;
    background: transparent;
    box-sizing: border-box;
    cursor: pointer;
    transition: background 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
}

.label-row:hover,
.label-row.hover {
    background: var(--viewer-accent-soft);
    border-color: var(--viewer-accent);
    box-shadow: inset 3px 0 0 var(--viewer-accent);
}

.label-row.selected {
    background: var(--viewer-surface-muted);
    border-color: var(--viewer-border);
}

.label-row.selected:hover,
.label-row.selected.hover {
    background: var(--viewer-accent-soft);
    border-color: var(--viewer-accent);
    box-shadow: inset 3px 0 0 var(--viewer-accent);
}

.check-box {
    flex-shrink: 0;
    height: 18px;
    margin: 0;
    pointer-events: none;
}

.check-box :deep(.el-checkbox__inner) {
    width: 16px;
    height: 16px;
    border-radius: 3px;
}

.check-box :deep(.el-checkbox__label) {
    display: none;
}

.text {
    min-width: 0;
    font-size: 15px;
    font-weight: 600;
    color: var(--viewer-text);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.coordinate {
    justify-self: end;
    min-width: 0;
    color: var(--viewer-text-muted);
    font-family: Consolas, 'SFMono-Regular', 'Roboto Mono', monospace;
    font-size: 11px;
    font-weight: 600;
    line-height: 1.2;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    opacity: 0.78;
}

.label-row:hover .text,
.label-row.hover .text {
    color: var(--viewer-accent);
    font-weight: 600;
}

.label-row:hover .coordinate,
.label-row.hover .coordinate {
    color: var(--viewer-accent);
    opacity: 1;
}
</style>
