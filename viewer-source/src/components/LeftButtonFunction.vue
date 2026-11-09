<template>
    <div class="function-toolbar" role="toolbar" aria-label="功能按钮">
        <div class="sub-btns">
            <div class="toolbar-title" aria-hidden="true">
                <el-icon size="17"><SetUp /></el-icon>
                <span>功能</span>
            </div>
            <el-button
                text
                size="default"
                class="first-btn"
                :disabled="disabled || isSubmitting"
                @click="handleAreaSubmit"
            >
                <span class="toolbar-index">1</span>
                <span class="toolbar-label">区域提交</span>
                <el-icon v-if="isSubmitting" class="loading-icon" size="16">
                    <Loading />
                </el-icon>
            </el-button>
            <el-button
                text
                size="default"
                :disabled="disabled || isClassifySubmitting"
                @click="handleClassifySubmit"
            >
                <span class="toolbar-index">2</span>
                <span class="toolbar-label">分类获取</span>
                <el-icon
                    v-if="isClassifySubmitting"
                    class="loading-icon"
                    size="16"
                >
                    <Loading />
                </el-icon>
            </el-button>
            <el-button
                text
                size="default"
                :disabled="disabled"
                :class="{ 'filter-active': isFilterPanelOpen }"
                @click="handleFilterToggle"
            >
                <span class="toolbar-index">3</span>
                <span class="toolbar-label">W/L滤镜</span>
                <el-icon v-if="isFilterPanelOpen" class="filter-icon" size="16">
                    <Check />
                </el-icon>
            </el-button>
            <div
                v-if="isFilterPanelOpen"
                class="filter-controls"
                :style="filterPanelStyle"
            >
                <div
                    class="filter-drawer-header"
                    @pointerdown="handleFilterPanelDragStart"
                >
                    <div>
                        <div class="filter-drawer-title">W/L滤镜</div>
                        <div class="filter-drawer-subtitle">全局或所选区域参数</div>
                    </div>
                    <el-button
                        text
                        circle
                        size="small"
                        aria-label="关闭W/L滤镜"
                        @pointerdown.stop
                        @click="closeFilterPanel"
                    >
                        <el-icon size="16"><Close /></el-icon>
                    </el-button>
                </div>
                <div class="filter-scope-toggle">
                    <span class="filter-scope-label">作用范围</span>
                    <el-radio-group v-model="filterScope" size="small">
                        <el-radio-button label="none">无</el-radio-button>
                        <el-radio-button label="global">全片</el-radio-button>
                        <el-radio-button label="region">所选区域</el-radio-button>
                    </el-radio-group>
                </div>
                <div v-if="filterScope === 'region'" class="region-filter-tools region-filter-top">
                    <div class="region-filter-select">
                        <span class="control-label">区域滤镜对象</span>
                        <el-select
                            v-model="selectedRegionFilterId"
                            placeholder="请选择区域"
                            filterable
                            clearable
                            size="small"
                        >
                            <el-option
                                v-for="region in regionFilterOptions"
                                :key="region.id"
                                :label="region.labelName"
                                :value="region.id"
                            />
                        </el-select>
                    </div>
                </div>
                <div class="control-item">
                    <span class="control-label"
                        >Window: {{ panelFilterWindow }}</span
                    >
                    <el-slider
                        v-model="panelFilterWindow"
                        :min="1"
                        :max="255"
                        @input="handleWindowChange"
                    />
                </div>
                <div class="control-item">
                    <span class="control-label">Level: {{ panelFilterLevel }}</span>
                    <el-slider
                        v-model="panelFilterLevel"
                        :min="0"
                        :max="255"
                        @input="handleLevelChange"
                    />
                </div>
                <div class="control-item color-control color-red">
                    <span class="control-label">Red: {{ panelFilterRed }}%</span>
                    <el-slider
                        v-model="panelFilterRed"
                        :min="0"
                        :max="200"
                        @input="handleColorChange"
                    />
                </div>
                <div class="control-item color-control color-green">
                    <span class="control-label">Green: {{ panelFilterGreen }}%</span>
                    <el-slider
                        v-model="panelFilterGreen"
                        :min="0"
                        :max="200"
                        @input="handleColorChange"
                    />
                </div>
                <div class="control-item color-control color-blue">
                    <span class="control-label">Blue: {{ panelFilterBlue }}%</span>
                    <el-slider
                        v-model="panelFilterBlue"
                        :min="0"
                        :max="200"
                        @input="handleColorChange"
                    />
                </div>
                <div v-if="filterScope === 'region'" class="region-filter-tools">
                    <div class="region-filter-status">
                        已单独设置 {{ regionFilterAppliedCount }} 个区域滤镜
                    </div>
                    <div class="region-filter-actions">
                        <el-button
                            size="small"
                            type="primary"
                            plain
                            :disabled="!selectedRegionFilterId"
                            @click="handleApplyFilterToSelectedRegion"
                        >
                            应用到所选区域
                        </el-button>
                        <el-button
                            size="small"
                            plain
                            :disabled="!selectedRegionFilterId"
                            @click="handleClearFilterFromSelectedRegion"
                        >
                            清除所选区域滤镜
                        </el-button>
                    </div>
                </div>
            </div>
            <el-button
                text
                size="default"
                :disabled="disabled || isPDFExporting"
                @click="handlePDFExport"
            >
                <span class="toolbar-index">4</span>
                <span class="toolbar-label">{{ pdfActionLabel }}</span>
                <el-icon v-if="isPDFExporting" class="loading-icon" size="16">
                    <Loading />
                </el-icon>
            </el-button>
            <el-button
                text
                size="default"
                :disabled="disabled || isSaving"
                @click="handleManualSave"
            >
                <span class="toolbar-index">5</span>
                <span class="toolbar-label">保存标注</span>
                <el-icon v-if="isSaving" class="loading-icon" size="16">
                    <Loading />
                </el-icon>
            </el-button>
            <el-button
                text
                size="default"
                :disabled="disabled || isLoading"
                @click="handleManualLoad"
            >
                <span class="toolbar-index">6</span>
                <span class="toolbar-label">读取标注</span>
                <el-icon v-if="isLoading" class="loading-icon" size="16">
                    <Loading />
                </el-icon>
            </el-button>
            <UndoDrawButton
                compact
                label="7. 回退一步"
                :disabled="disabled"
            />
            <el-button
                text
                size="default"
                :disabled="disabled"
                @click="showFeedbackDialog = true"
            >
                <span class="toolbar-index">8</span>
                <span class="toolbar-label">荧光后训</span>
            </el-button>
            <el-button
                text
                size="default"
                :disabled="disabled"
                @click="showSegmentationFeedbackDialog = true"
            >
                <span class="toolbar-index">9</span>
                <span class="toolbar-label">分割后训</span>
            </el-button>
        </div>
        <div
            class="toolbar-progress-strip"
            :class="{ 'is-active': activeTaskProgress }"
            aria-live="polite"
        >
            <div class="strip-progress-bar">
                <div
                    class="strip-progress-fill"
                    :style="{
                        width: activeTaskProgress
                            ? `${activeTaskProgress.percent}%`
                            : '0%',
                    }"
                ></div>
            </div>
            <div v-if="activeTaskProgress" class="strip-progress-text">
                <span>{{ activeTaskProgress.title }}</span>
                <span>{{ activeTaskProgress.percent }}%</span>
                <span>{{ activeTaskProgress.detail }}</span>
            </div>
            <div v-else class="strip-progress-text strip-progress-placeholder">
                <span>占位</span>
            </div>
        </div>
    </div>

    <RegionSubmitDialog
        v-model:visible="showSubmitDialog"
        @submit="handleRegionSubmit"
    />
    <PDFExportDialog
        v-model:visible="showPDFExportDialog"
        @export="handlePDFExportSubmit"
    />
    <FluorescenceFeedbackDialog
        v-model:visible="showFeedbackDialog"
    />
    <SegmentationFeedbackDialog
        v-model:visible="showSegmentationFeedbackDialog"
    />
</template>

<script>
import { useStore } from 'vuex';
import { ref, computed, onMounted, onUnmounted, watch } from 'vue';
import {
    SetUp,
    Loading,
    Check,
    Close,
} from '@element-plus/icons-vue';
import { ElMessageBox, ElMessage } from 'element-plus';
import axios from 'axios';
import RegionSubmitDialog from './RegionSubmitDialog.vue';
import PDFExportDialog from './PdfExportDialog.vue';
import UndoDrawButton from './UndoDrawButton.vue';
import FluorescenceFeedbackDialog from './FluorescenceFeedbackDialog.vue';
import SegmentationFeedbackDialog from './SegmentationFeedbackDialog.vue';

export default {
    name: 'FunctionGroup',
    components: {
        SetUp,
        Loading,
        Check,  
        Close,
        RegionSubmitDialog,
        PDFExportDialog,
        UndoDrawButton,
        FluorescenceFeedbackDialog,
        SegmentationFeedbackDialog,
    },
    props: {
        disabled: {
            type: Boolean,
            default: false,
        },
    },
    setup() {
        const store = useStore();
        const isSubmitting = ref(false);
        const regionSubmitProgress = ref({
            percent: 0,
            message: '等待提交区域',
            done: 0,
            total: 0,
        });
        const isClassifySubmitting = ref(false);
        const classifySubmitProgress = ref({
            percent: 0,
            message: '等待分类获取',
            currentTile: 0,
            totalTiles: 0,
        });
        const isPDFExporting = ref(false);
        const isFilterPanelOpen = ref(false);
        const filterScope = ref('none');
        const showSubmitDialog = ref(false);
        const showPDFExportDialog = ref(false);
        const showFeedbackDialog = ref(false);
        const showSegmentationFeedbackDialog = ref(false);
        const regionFilterVersion = ref(0);
        const selectedRegionFilterId = ref(null);
        const panelFilterWindow = ref(store.getters['filter/getWindow']);
        const panelFilterLevel = ref(store.getters['filter/getLevel']);
        const panelFilterRed = ref(store.getters['filter/getRed']);
        const panelFilterGreen = ref(store.getters['filter/getGreen']);
        const panelFilterBlue = ref(store.getters['filter/getBlue']);
        const FILTER_PANEL_WIDTH = 312;
        const FILTER_PANEL_MARGIN = 12;
        const filterPanelPosition = ref({
            x:
                typeof window === 'undefined'
                    ? 920
                    : Math.max(
                          FILTER_PANEL_MARGIN,
                          window.innerWidth - FILTER_PANEL_WIDTH - 26
                      ),
            y: 112,
        });
        const filterPanelDragState = ref(null);
        const pdfActionLabel = computed(() =>
            new URLSearchParams(window.location.search).get('case_id')
                ? 'PDF转交'
                : 'PDF导出'
        );
        const filterPanelStyle = computed(() => ({
            left: `${filterPanelPosition.value.x}px`,
            top: `${filterPanelPosition.value.y}px`,
        }));
        const activeTaskProgress = computed(() => {
            if (isSubmitting.value) {
                const progress = regionSubmitProgress.value;
                const percent = Math.min(
                    100,
                    Math.max(0, Number(progress.percent) || 0)
                );
                return {
                    title: progress.message || '区域提交中',
                    percent,
                    detail: `区域 ${progress.done || 0}/${progress.total || 0}`,
                };
            }
            if (isClassifySubmitting.value) {
                const progress = classifySubmitProgress.value;
                const percent = Math.min(
                    100,
                    Math.max(0, Number(progress.percent) || 0)
                );
                const hasTileProgress =
                    Number(progress.currentTile) > 0 ||
                    Number(progress.totalTiles) > 0;
                return {
                    title: progress.message || '分类获取中',
                    percent,
                    detail: hasTileProgress
                        ? `瓦片 ${progress.currentTile || 0}/${progress.totalTiles || 0}`
                        : '准备分类任务',
                };
            }
            return null;
        });

        /**
         * 滤镜启用状态
         */
        const isFilterEnabled = computed(
            () => store.getters['filter/getEnabled']
        );

        /**
         * 滤镜窗口宽度
         */
        const filterWindow = computed({
            get: () => store.getters['filter/getWindow'],
            set: (value) => store.commit('filter/SET_WINDOW', value),
        });

        /**
         * 滤镜窗口中心
         */
        const filterLevel = computed({
            get: () => store.getters['filter/getLevel'],
            set: (value) => store.commit('filter/SET_LEVEL', value),
        });

        const filterRed = computed({
            get: () => store.getters['filter/getRed'],
            set: (value) => store.commit('filter/SET_RED', value),
        });

        const filterGreen = computed({
            get: () => store.getters['filter/getGreen'],
            set: (value) => store.commit('filter/SET_GREEN', value),
        });

        const filterBlue = computed({
            get: () => store.getters['filter/getBlue'],
            set: (value) => store.commit('filter/SET_BLUE', value),
        });

        const regionFilterOptions = computed(() => {
            regionFilterVersion.value;
            return (store.getters['areaLabel/getLabels'] || []).map((label) => ({
                id: label.id,
                labelName: label.labelName || `区域 ${label.id}`,
            }));
        });

        const getAreaFeatures = () => {
            const areaController = store.state.areaShape?.shapeDrawController;
            if (!areaController || typeof areaController.getAllRegions !== 'function') {
                return [];
            }
            return areaController.getAllRegions();
        };

        const regionFilterAppliedCount = computed(
            () => {
                regionFilterVersion.value;
                return getAreaFeatures().filter((feature) =>
                    Boolean(feature.get('regionFilter'))
                ).length;
            }
        );

        const buildPanelFilter = () => ({
            enabled: true,
            window: Number(panelFilterWindow.value),
            level: Number(panelFilterLevel.value),
            red: Number(panelFilterRed.value),
            green: Number(panelFilterGreen.value),
            blue: Number(panelFilterBlue.value),
            appliedAt: Date.now(),
        });

        const getRegionFeatureById = (regionId) =>
            getAreaFeatures().find(
                (feature) => String(feature.getId()) === String(regionId)
            );

        const loadGlobalFilterToPanel = () => {
            panelFilterWindow.value = store.getters['filter/getWindow'];
            panelFilterLevel.value = store.getters['filter/getLevel'];
            panelFilterRed.value = store.getters['filter/getRed'];
            panelFilterGreen.value = store.getters['filter/getGreen'];
            panelFilterBlue.value = store.getters['filter/getBlue'];
        };

        const loadSelectedRegionFilterToPanel = () => {
            const feature = getRegionFeatureById(selectedRegionFilterId.value);
            const regionFilter = feature?.get('regionFilter') || {};
            panelFilterWindow.value =
                regionFilter.window ?? store.getters['filter/getWindow'];
            panelFilterLevel.value =
                regionFilter.level ?? store.getters['filter/getLevel'];
            panelFilterRed.value =
                regionFilter.red ?? store.getters['filter/getRed'];
            panelFilterGreen.value =
                regionFilter.green ?? store.getters['filter/getGreen'];
            panelFilterBlue.value =
                regionFilter.blue ?? store.getters['filter/getBlue'];
        };

        const applyGlobalFilterPreview = () => {
            store.dispatch('filter/setEnabled', true);
            store.dispatch('filter/setWindowAndLevel', {
                window: panelFilterWindow.value,
                level: panelFilterLevel.value,
            });
            store.dispatch('filter/setColorBalance', {
                red: panelFilterRed.value,
                green: panelFilterGreen.value,
                blue: panelFilterBlue.value,
            });
        };

        const buildRegionFilterPreviewPayload = () => {
            regionFilterVersion.value;
            if (filterScope.value === 'none') return [];
            return getAreaFeatures()
                .map((feature) => {
                    let filter = feature.get('regionFilter');
                    if (
                        filterScope.value === 'region' &&
                        selectedRegionFilterId.value &&
                        String(feature.getId()) === String(selectedRegionFilterId.value)
                    ) {
                        filter = buildPanelFilter();
                    }
                    const geometry = feature.getGeometry?.();
                    if (!filter || !geometry) return null;
                    const coordinates = geometry.getCoordinates?.()?.[0]?.slice(0, -1);
                    if (!Array.isArray(coordinates) || coordinates.length < 3) return null;
                    return {
                        id: feature.getId(),
                        filter,
                        coordinates,
                        extent: geometry.getExtent(),
                    };
                })
                .filter(Boolean);
        };

        const refreshRegionFilterPreview = () => {
            const mapViewer = store.getters['filter/getMapViewer'];
            if (mapViewer && typeof mapViewer.setRegionFilters === 'function') {
                mapViewer.setRegionFilters(buildRegionFilterPreviewPayload());
            }
        };

        const handleApplyFilterToSelectedRegion = () => {
            if (!selectedRegionFilterId.value) {
                ElMessage({ type: 'warning', message: '请先选择要应用滤镜的区域' });
                return;
            }
            store.dispatch('areaShape/setRegionFilter', {
                ids: [selectedRegionFilterId.value],
                regionFilter: buildPanelFilter(),
            });
            regionFilterVersion.value += 1;
            refreshRegionFilterPreview();
            ElMessage({
                type: 'success',
                message: '已为所选区域保存当前 W/L/RGB 参数',
            });
        };

        const handleClearFilterFromSelectedRegion = () => {
            if (!selectedRegionFilterId.value) {
                ElMessage({ type: 'warning', message: '请先选择要清除滤镜的区域' });
                return;
            }
            store.dispatch('areaShape/setRegionFilter', {
                ids: [selectedRegionFilterId.value],
                regionFilter: null,
            });
            // Clear the preview target too, otherwise it immediately reapplies the panel filter.
            selectedRegionFilterId.value = null;
            regionFilterVersion.value += 1;
            refreshRegionFilterPreview();
            ElMessage({
                type: 'success',
                message: '已清除所选区域的单独滤镜参数',
            });
        };

        watch(regionFilterOptions, (options) => {
            if (
                selectedRegionFilterId.value &&
                !options.some((region) => String(region.id) === String(selectedRegionFilterId.value))
            ) {
                selectedRegionFilterId.value = null;
            }
        });

        watch(filterScope, (scope) => {
            if (scope === 'none') {
                store.dispatch('filter/setEnabled', false);
                refreshRegionFilterPreview();
                return;
            }
            if (scope === 'global') {
                loadGlobalFilterToPanel();
                applyGlobalFilterPreview();
                refreshRegionFilterPreview();
                return;
            }
            // Region previews use their own overlay; never retain the global filter.
            store.dispatch('filter/setEnabled', false);
            loadSelectedRegionFilterToPanel();
            refreshRegionFilterPreview();
        });

        watch(selectedRegionFilterId, () => {
            if (filterScope.value !== 'region') return;
            loadSelectedRegionFilterToPanel();
            refreshRegionFilterPreview();
        });

        /**
         * 处理滤镜开关切换
         */
        const handleFilterToggle = () => {
            isFilterPanelOpen.value = !isFilterPanelOpen.value;
            if (isFilterPanelOpen.value && filterScope.value === 'global') {
                loadGlobalFilterToPanel();
            }
        };

        const closeFilterPanel = () => {
            isFilterPanelOpen.value = false;
        };

        const clampFilterPanelPosition = (x, y) => {
            if (typeof window === 'undefined') {
                return { x, y };
            }
            const maxX = Math.max(
                FILTER_PANEL_MARGIN,
                window.innerWidth - FILTER_PANEL_WIDTH - FILTER_PANEL_MARGIN
            );
            const maxY = Math.max(FILTER_PANEL_MARGIN, window.innerHeight - 120);
            return {
                x: Math.min(Math.max(FILTER_PANEL_MARGIN, x), maxX),
                y: Math.min(Math.max(FILTER_PANEL_MARGIN, y), maxY),
            };
        };

        const handleFilterPanelDragMove = (event) => {
            const dragState = filterPanelDragState.value;
            if (!dragState) return;
            const nextPosition = clampFilterPanelPosition(
                event.clientX - dragState.offsetX,
                event.clientY - dragState.offsetY
            );
            filterPanelPosition.value = nextPosition;
        };

        const handleFilterPanelDragEnd = () => {
            filterPanelDragState.value = null;
            window.removeEventListener('pointermove', handleFilterPanelDragMove);
            window.removeEventListener('pointerup', handleFilterPanelDragEnd);
        };

        const handleFilterPanelDragStart = (event) => {
            if (event.button !== undefined && event.button !== 0) return;
            filterPanelDragState.value = {
                offsetX: event.clientX - filterPanelPosition.value.x,
                offsetY: event.clientY - filterPanelPosition.value.y,
            };
            window.addEventListener('pointermove', handleFilterPanelDragMove);
            window.addEventListener('pointerup', handleFilterPanelDragEnd);
        };

        /**
         * 防抖定时器
         */
        let debounceTimer = null;

        const applyPanelFilterPreview = () => {
            if (filterScope.value === 'none') {
                store.dispatch('filter/setEnabled', false);
                refreshRegionFilterPreview();
                return;
            }
            if (filterScope.value === 'global') {
                applyGlobalFilterPreview();
                return;
            }
            if (!selectedRegionFilterId.value) {
                return;
            }
            regionFilterVersion.value += 1;
            refreshRegionFilterPreview();
        };

        /**
         * 处理窗口宽度变化
         * @param {number} value - 新的窗口宽度
         */
        const handleWindowChange = (value) => {
            if (debounceTimer) {
                clearTimeout(debounceTimer);
            }
            debounceTimer = setTimeout(() => {
                panelFilterWindow.value = value;
                applyPanelFilterPreview();
            }, 300);
        };

        /**
         * 处理窗口中心变化
         * @param {number} value - 新的窗口中心
         */
        const handleLevelChange = (value) => {
            if (debounceTimer) {
                clearTimeout(debounceTimer);
            }
            debounceTimer = setTimeout(() => {
                panelFilterLevel.value = value;
                applyPanelFilterPreview();
            }, 300);
        };

        const handleColorChange = () => {
            if (debounceTimer) {
                clearTimeout(debounceTimer);
            }
            debounceTimer = setTimeout(() => {
                applyPanelFilterPreview();
            }, 300);
        };

        const handleAreaSubmit = () => {
            showSubmitDialog.value = true;
        };

        /**
         * 清除指定区域内的所有细胞标签
         * @param {string} regionId - 区域ID
         */
        const clearCellsInRegion = (regionId) => {
            const controller = store.state.drawShape.shapeDrawController;
            if (!controller) return;

            const regionFeature = getRegionFeatureById(regionId);
            const cellsInRegion = controller.getFeaturesInRegion(
                regionFeature,
                regionId
            );

            const cellIds = cellsInRegion.map((cell) => cell.getId());
            if (cellIds.length) {
                store.dispatch('drawShape/deleteByIds', cellIds);
                store.dispatch('drawLabel/deleteLabels', cellIds);
            }

            console.log(
                `已清除区域 ${regionId} 内的 ${cellsInRegion.length} 个标注对象`
            );

            // 重新创建Modify交互，确保与绘制画笔状态一致
            if (controller?.modify && controller._createModifyInteraction) {
                controller._createModifyInteraction();
            }
        };

        const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
        const TASK_REQUEST_TIMEOUT = 120000;
        const SYNC_INFERENCE_TIMEOUT = 600000;

        const formatClassifyFailureMessage = (error, phase) => {
            const timeoutSec = Math.round(TASK_REQUEST_TIMEOUT / 1000);
            const isTimeout =
                error?.code === 'ECONNABORTED'
                || /timeout/i.test(String(error?.message || ''));
            if (isTimeout) {
                return (
                    `[分类获取] ${phase}：请求超时（单次等待超过 ${timeoutSec} 秒）。`
                    + '可能原因：校园 VPN 未连通、分类服务繁忙或网络不稳定，请稍后重试。'
                );
            }
            const status = error?.response?.status;
            if (status) {
                const serverMsg =
                    error.response?.data?.message
                    || error.response?.data?.error
                    || '';
                return `[分类获取] ${phase}：服务异常（HTTP ${status}）${serverMsg ? `，${serverMsg}` : ''}`;
            }
            const message = error?.message || String(error);
            return `[分类获取] ${phase}：${message}`;
        };

        const logClassifyFailure = (error, phase = '执行失败') => {
            const message = formatClassifyFailureMessage(error, phase);
            console.error(message, error);
            ElMessage.error({
                message,
                duration: 8000,
                showClose: true,
            });
        };

        const updateRegionProgress = (
            taskProgress,
            taskMessage,
            currentIndex,
            total
        ) => {
            const safeTotal = Math.max(total, 1);
            const safeTaskProgress = Math.max(
                0,
                Math.min(100, Number(taskProgress) || 0)
            );
            const percent = Math.round(
                ((currentIndex + safeTaskProgress / 100) / safeTotal) * 100
            );
            regionSubmitProgress.value = {
                percent: Math.max(
                    Number(regionSubmitProgress.value.percent) || 0,
                    Math.max(0, Math.min(100, percent))
                ),
                message: taskMessage || '正在处理区域',
                done: currentIndex,
                total,
            };
        };

        const waitRegionTask = async (taskId, currentIndex, total) => {
            let shouldPoll = true;
            while (shouldPoll) {
                const { data } = await axios.get(`/api/region_tasks/${taskId}`, {
                    timeout: TASK_REQUEST_TIMEOUT,
                });
                updateRegionProgress(
                    data.progress,
                    data.message,
                    currentIndex,
                    total
                );

                if (data.status === 'success') {
                    updateRegionProgress(0, '当前区域处理完成', currentIndex + 1, total);
                    return data.result || data;
                }

                if (data.status === 'error') {
                    throw new Error(data.message || '区域处理失败');
                }

                await sleep(1200);
            }

            throw new Error('区域任务轮询异常结束');
        };

        const updateClassifyProgress = (data = {}) => {
            const detail = data.detail || {};
            const nextPercent = Math.max(
                0,
                Math.min(100, Number(data.progress) || 0)
            );
            classifySubmitProgress.value = {
                percent: Math.max(
                    Number(classifySubmitProgress.value.percent) || 0,
                    nextPercent
                ),
                message: data.message || '正在分类获取',
                currentTile: detail.current_tile || 0,
                totalTiles: detail.total_tiles || 0,
            };
        };

        const waitClassifyTask = async (taskId) => {
            let shouldPoll = true;
            while (shouldPoll) {
                const { data } = await axios.get(`/cls/cls_tasks/${taskId}`, {
                    timeout: TASK_REQUEST_TIMEOUT,
                });
                updateClassifyProgress(data);

                if (data.status === 'success') {
                    updateClassifyProgress({
                        progress: 100,
                        message: '分类获取完成',
                        detail: data.detail || {},
                    });
                    return data.result || data;
                }

                if (data.status === 'error') {
                    throw new Error(data.message || '分类获取失败');
                }

                await sleep(1200);
            }
        };

        const handleRegionSubmit = async (
            selectedRegions,
            cellMode = 'merge',
            fluorescenceModelId = '',
            segmentationModelId = 'base-vgdonet-amodal',
            segmentationConfidence = 0.9,
            fluorescenceConfidence = 0.3
        ) => {
            isSubmitting.value = true;
            regionSubmitProgress.value = {
                percent: 0,
                message: '正在准备区域提交',
                done: 0,
                total: selectedRegions.length,
            };
            const md5 = store.getters['fileHash/getMd5'];
            if (!md5) {
                console.error('No file uploaded');
                isSubmitting.value = false;
                return;
            }

            const ids = selectedRegions.map((region) => region.id);
            const features = store.getters['areaShape/getFeaturesByIds'](ids);

            if (features && features.length > 0) {
                regionSubmitProgress.value = {
                    percent: 0,
                    message: '正在清理旧的区域结果',
                    done: 0,
                    total: features.length,
                };
                // 为每个区域清除现有的细胞标签
                selectedRegions.forEach((region) => {
                    clearCellsInRegion(region.id);
                });

                try {
                    for (let i = 0; i < features.length; i += 1) {
                        await saveFeatureRegion(
                            features[i],
                            md5,
                            cellMode,
                            fluorescenceModelId,
                            segmentationModelId,
                            segmentationConfidence,
                            fluorescenceConfidence,
                            i,
                            features.length
                        );
                    }
                    regionSubmitProgress.value = {
                        percent: 100,
                        message: '区域提交完成',
                        done: features.length,
                        total: features.length,
                    };
                } catch (error) {
                    console.error('Some regions failed to save:', error);
                    ElMessage.error(error.message || '区域提交失败');
                }
            } else {
                console.log('No features found for the given IDs');
            }
            isSubmitting.value = false;
        };

        const saveFeatureRegion = async (
            feature,
            md5,
            cellMode = 'merge',
            fluorescenceModelId = '',
            segmentationModelId = 'base-vgdonet-amodal',
            segmentationConfidence = 0.9,
            fluorescenceConfidence = 0.3,
            currentIndex = 0,
            total = 1
        ) => {
            const geometry = feature.getGeometry();
            const coords = geometry
                .getCoordinates()[0] // 外环 [[x,y],...]  浮点
                .slice(0, -1) // 去掉闭合点
                .map(([x, y]) => [Math.round(x), Math.round(y)]);
            const [minX, minY, maxX, maxY] = geometry.getExtent();
            let polygonType = 'polygon';
            if (
                coords.length === 4 &&
                coords.every(
                    ([x, y]) =>
                        (Math.abs(x - minX) < 3 || Math.abs(x - maxX) < 3) &&
                        (Math.abs(y - minY) < 3 || Math.abs(y - maxY) < 3)
                )
            ) {
                polygonType = 'rect';
            }
            const startX = Math.floor(minX);
            const startY = Math.floor(minY);
            const width = Math.floor(maxX - minX);
            const height = Math.floor(maxY - minY);
            const ufs = md5.substring(0, 24);

            // 获取滤镜参数：区域单独设置优先；未设置时沿用当前全局滤镜，保持旧流程不变。
            const savedRegionFilter = feature.get('regionFilter') || {};
            const filterEnabled =
                savedRegionFilter.enabled !== undefined
                    ? savedRegionFilter.enabled
                    : store.getters['filter/getEnabled'];
            const filterWindow =
                savedRegionFilter.window ?? store.getters['filter/getWindow'];
            const filterLevel =
                savedRegionFilter.level ?? store.getters['filter/getLevel'];
            const filterRed =
                savedRegionFilter.red ?? store.getters['filter/getRed'];
            const filterGreen =
                savedRegionFilter.green ?? store.getters['filter/getGreen'];
            const filterBlue =
                savedRegionFilter.blue ?? store.getters['filter/getBlue'];

            const region = {
                level: 0,
                start_x: Math.max(0, startX),
                start_y: Math.max(0, startY),
                width: width,
                height: height,
                polygon: coords,
                polygon_type: polygonType,
                // 添加滤镜参数
                filter_enable: filterEnabled,
                filter_window: filterWindow,
                filter_level: filterLevel,
                filter_red: filterRed,
                filter_green: filterGreen,
                filter_blue: filterBlue,
                cellMode,
                cellAssignmentMode: cellMode,
                fluorescenceModelId,
                fluorescence_model_id: fluorescenceModelId,
                segmentationModelId,
                segmentation_model_id: segmentationModelId,
                cellSegmentationModelId: segmentationModelId,
                cell_segmentation_model_id: segmentationModelId,
                segmentationConfidence,
                segmentation_confidence: segmentationConfidence,
                cellSegmentationConfidence: segmentationConfidence,
                cell_segmentation_confidence: segmentationConfidence,
                fluorescenceConfidence,
                fluorescence_confidence: fluorescenceConfidence,
                fluorescenceScoreThreshold: fluorescenceConfidence,
                fluorescence_score_threshold: fluorescenceConfidence,
            };

            try {
                // 去除最后一个点的请求
                const startTime = Date.now();
                let responseData = null;
                try {
                    let taskId = null;
                    try {
                        const taskResponse = await axios.post(
                            `/api/${ufs}/post_region_task`,
                            region,
                            { timeout: TASK_REQUEST_TIMEOUT }
                        );
                        taskId = taskResponse.data && taskResponse.data.task_id;
                    } catch (taskCreateError) {
                        console.warn(
                            '区域任务进度接口不可用，回退到同步提交:',
                            taskCreateError
                        );
                    }

                    if (taskId) {
                        responseData = await waitRegionTask(
                            taskId,
                            currentIndex,
                            total
                        );
                    } else {
                        updateRegionProgress(
                            10,
                            '正在同步提交区域',
                            currentIndex,
                            total
                        );
                        const response = await axios.post(
                            `/api/${ufs}/post_region`,
                            region,
                            { timeout: SYNC_INFERENCE_TIMEOUT }
                        );
                        responseData = response.data;
                        updateRegionProgress(
                            0,
                            '当前区域处理完成',
                            currentIndex + 1,
                            total
                        );
                    }
                } catch (taskError) {
                    console.warn(
                        '区域任务提交失败:',
                        taskError
                    );
                    throw taskError;
                }
                const endTime = Date.now();
                const duration = (endTime - startTime) / 1000;
                console.log(`[API] ${ufs}/save_region 请求耗时: ${duration}s`);
                console.log(responseData.inference);

                // 获取当前区域的ID
                const regionId = feature.getId();

                // 添加返回的细胞数据，并设置regionId为当前区域的ID
                await store.dispatch('drawShape/addFeatures', {
                    geojson: responseData.inference,
                    defaultProps: {
                        isSelected: true,
                        regionId: regionId, // 设置regionId为当前区域的ID
                        cellMode,
                    },
                    labels: responseData.labels,
                    regionId: regionId, // 传递regionId参数
                });
                store.dispatch('cellSummary/captureRegionBaseline', {
                    regionId,
                    labels: responseData.labels || [],
                });
            } catch (error) {
                console.error('Failed to save region:', error);
                throw error;
            }
        };

        /**
         * 处理分类获取按钮点击事件
         * 显示确认提示框，用户确认后执行分类获取
         */
        const handleClassifySubmit = async () => {
            try {
                await ElMessageBox.confirm(
                    '将进行全图易分辨区域的展示，可能会花几分钟，是否确认？',
                    '确认操作',
                    {
                        confirmButtonText: '确认',
                        cancelButtonText: '取消',
                        type: 'warning',
                    }
                );

                isClassifySubmitting.value = true;
                classifySubmitProgress.value = {
                    percent: 0,
                    message: '正在创建分类任务',
                    currentTile: 0,
                    totalTiles: 0,
                };
                const md5 = store.getters['fileHash/getMd5'];
                if (!md5) return;
                let responseData = null;
                try {
                    const taskResponse = await axios.post(
                        `/cls/cls2_task/${md5}`,
                        null,
                        { timeout: TASK_REQUEST_TIMEOUT }
                    );
                    const taskId =
                        taskResponse.data && taskResponse.data.task_id;
                    if (!taskId) {
                        throw new Error('分类任务未返回 task_id');
                    }
                    responseData = await waitClassifyTask(taskId);
                } catch (taskError) {
                    console.warn(
                        '[分类获取] 异步任务不可用，回退到同步分类：',
                        formatClassifyFailureMessage(taskError, '创建/轮询任务'),
                        taskError
                    );
                    classifySubmitProgress.value = {
                        percent: 5,
                        message: '正在同步分类获取',
                        currentTile: 0,
                        totalTiles: 0,
                    };
                    const response = await axios.get(`/cls/cls2/${md5}`, {
                        timeout: SYNC_INFERENCE_TIMEOUT,
                    });
                    responseData = response.data;
                    classifySubmitProgress.value = {
                        percent: 100,
                        message: '分类获取完成',
                        currentTile: 0,
                        totalTiles: 0,
                    };
                }
                const classifiedRegions = Array.isArray(
                    responseData?.easy_regions?.features
                )
                    ? responseData.easy_regions.features
                    : [];
                const classifiedRegionLabels = classifiedRegions.map(
                    (_, index) => `region${index + 1}`
                );

                store.dispatch('areaShape/addFeatures', {
                    geojson: responseData.easy_regions,
                    defaultProps: {
                        isSelected: true,
                    },
                    labels: classifiedRegionLabels,
                    regionId: null,
                });
            } catch (error) {
                if (error !== 'cancel') {
                    logClassifyFailure(error, '分类获取失败');
                }
            } finally {
                isClassifySubmitting.value = false;
            }
        };

        /**
         * 处理PDF导出按钮点击事件
         */
        const handlePDFExport = () => {
            showPDFExportDialog.value = true;
        };

        const getCaseId = () =>
            new URLSearchParams(window.location.search).get('case_id');

        const nextFrame = () =>
            new Promise((resolve) => {
                if (typeof window !== 'undefined' && window.requestAnimationFrame) {
                    window.requestAnimationFrame(() => resolve());
                } else {
                    setTimeout(resolve, 0);
                }
            });

        const cleanFeatureProperties = (feature) => {
            const properties = { ...(feature.getProperties?.() || {}) };
            delete properties.geometry;
            delete properties.centerGeometry;
            return properties;
        };

        const serializeFeaturesInChunks = async (features = [], chunkSize = 500) => {
            const result = [];
            for (let index = 0; index < features.length; index += 1) {
                const feature = features[index];
                const geometry = feature.getGeometry?.();
                if (!geometry) continue;

                result.push({
                    id: feature.getId(),
                    geometry: geometry.getCoordinates(),
                    properties: cleanFeatureProperties(feature),
                });

                if ((index + 1) % chunkSize === 0) {
                    await nextFrame();
                }
            }
            return result;
        };

        const buildCurrentViewerState = async () => {
            const areaLabels = store.getters['areaLabel/getLabels'] || [];
            const drawLabels = store.getters['drawLabel/getLabels'] || [];
            const cellSummaryAdjustments =
                store.getters['cellSummary/getAdjustments'] || {};
            const cellSummaryBaselinesByRegion =
                store.getters['cellSummary/getBaselinesByRegion'] || {};
            const areaController = store.state.areaShape?.shapeDrawController;
            const drawController = store.state.drawShape?.shapeDrawController;

            const areaFeatures = areaController
                ? await serializeFeaturesInChunks(areaController.getAllRegions())
                : [];

            const drawFeatures = drawController
                ? await serializeFeaturesInChunks(drawController.getAllCells())
                : [];

            return {
                areaLabels,
                drawLabels,
                areaFeatures,
                drawFeatures,
                cellSummaryAdjustments,
                cellSummaryBaselinesByRegion,
            };
        };

        const saveViewerStateToServer = async () => {
            try {
                const caseId = getCaseId();
                if (!caseId) return false;

                const currentState = await buildCurrentViewerState();

                const payload = {
                    ...currentState,
                    timestamp: Date.now(),
                };

                await axios.post(
                    `/api/qptiff_workflow/cases/${encodeURIComponent(caseId)}/viewer_state`,
                    payload
                );
                console.log('[Workflow] 标注状态已保存至服务器');
                return true;
            } catch (error) {
                console.warn('[Workflow] 保存标注状态失败:', error);
                throw error;
            }
        };

        const clearViewerAnnotations = () => {
            const areaController = store.state.areaShape?.shapeDrawController;
            const drawController = store.state.drawShape?.shapeDrawController;
            if (typeof drawController?.clearAll === 'function') {
                drawController.clearAll();
            } else {
                store.dispatch('drawLabel/deleteAllLabels');
            }
            if (typeof areaController?.clearAll === 'function') {
                areaController.clearAll();
            } else {
                store.dispatch('areaLabel/deleteAllLabels');
            }
            store.dispatch('cellSummary/clearAll');
        };

        const applyViewerState = async (state) => {
            const areaLabels = Array.isArray(state?.areaLabels) ? state.areaLabels : [];
            const drawLabels = Array.isArray(state?.drawLabels) ? state.drawLabels : [];
            const areaFeatures = Array.isArray(state?.areaFeatures) ? state.areaFeatures : [];
            const drawFeatures = Array.isArray(state?.drawFeatures) ? state.drawFeatures : [];
            const cellSummaryAdjustments =
                state?.cellSummaryAdjustments &&
                typeof state.cellSummaryAdjustments === 'object'
                    ? state.cellSummaryAdjustments
                    : {};
            const cellSummaryBaselinesByRegion =
                state?.cellSummaryBaselinesByRegion &&
                typeof state.cellSummaryBaselinesByRegion === 'object'
                    ? state.cellSummaryBaselinesByRegion
                    : {};

            const areaController = store.state.areaShape?.shapeDrawController;
            const drawController = store.state.drawShape?.shapeDrawController;
            if (!areaController && !drawController) {
                throw new Error('查看器尚未就绪，请稍后再试');
            }

            clearViewerAnnotations();

            const areaLabelMap = new Map(
                areaLabels.filter((l) => l && l.id != null).map((l) => [l.id, l])
            );
            const drawLabelMap = new Map(
                drawLabels.filter((l) => l && l.id != null).map((l) => [l.id, l])
            );

            if (areaController && areaFeatures.length) {
                areaController.restoreSavedFeatures(areaFeatures, areaLabelMap);
                await nextFrame();
            }
            if (drawController && drawFeatures.length) {
                drawController.restoreSavedFeatures(drawFeatures, drawLabelMap);
                await nextFrame();
            }
            store.dispatch('cellSummary/setAdjustments', cellSummaryAdjustments);
            store.dispatch(
                'cellSummary/setBaselinesByRegion',
                cellSummaryBaselinesByRegion
            );

            regionFilterVersion.value += 1;
            refreshRegionFilterPreview();

            return {
                areaCount: areaFeatures.length,
                drawCount: drawFeatures.length,
            };
        };

        const isSaving = ref(false);
        const handleManualSave = async () => {
            if (!getCaseId()) {
                ElMessage({ type: 'warning', message: '当前不是工作流病例，无法保存标注' });
                return;
            }
            try {
                await ElMessageBox.confirm(
                    '确认将当前画布上的区域与细胞标注覆盖保存到服务器？',
                    '保存标注',
                    {
                        confirmButtonText: '确认保存',
                        cancelButtonText: '取消',
                        type: 'warning',
                    }
                );
            } catch {
                return;
            }
            isSaving.value = true;
            try {
                const isSaved = await saveViewerStateToServer({ force: true });
                ElMessage({
                    type: 'success',
                    message: isSaved ? '保存标注成功' : '当前已是最新状态',
                });
            } catch (error) {
                ElMessage({
                    type: 'error',
                    message: '保存标注失败，请重试',
                });
            } finally {
                isSaving.value = false;
            }
        };

        const isLoading = ref(false);
        const handleManualLoad = async () => {
            const caseId = getCaseId();
            if (!caseId) {
                ElMessage({ type: 'warning', message: '当前不是工作流病例，无法读取标注' });
                return;
            }
            isLoading.value = true;
            try {
                const response = await axios.get(
                    `/api/qptiff_workflow/cases/${encodeURIComponent(caseId)}/viewer_state`
                );
                if (response.data?.status !== 'success' || !response.data.state) {
                    ElMessage({ type: 'warning', message: '尚未保存过标注' });
                    return;
                }
                const counts = await applyViewerState(response.data.state);
                ElMessage({
                    type: 'success',
                    message: `读取标注成功（区域 ${counts.areaCount}，细胞 ${counts.drawCount}）`,
                });
            } catch (error) {
                if (error?.response?.status === 404) {
                    ElMessage({ type: 'warning', message: '尚未保存过标注' });
                } else {
                    console.warn('[Workflow] 读取标注失败:', error);
                    ElMessage({ type: 'error', message: '读取标注失败，请重试' });
                }
            } finally {
                isLoading.value = false;
            }
        };

        onMounted(() => {
            // 供 signature-panel 转交前强制落盘
            window.__workflow_save_viewer_state__ = (options) =>
                saveViewerStateToServer(options || { force: true });
        });

        onUnmounted(() => {
            if (window.__workflow_save_viewer_state__) {
                delete window.__workflow_save_viewer_state__;
            }
            handleFilterPanelDragEnd();
        });

        /**
         * 处理PDF导出提交事件
         * @param {Array} _selectedRegionsData - 选中的区域数据，包含细胞数量
         */
        // eslint-disable-next-line no-unused-vars
        const handlePDFExportSubmit = async (_selectedRegionsData) => {
            isPDFExporting.value = true;
            try {
                // PDF导出逻辑已在 PdfExportDialog 组件中处理
                // 这里只需要等待导出完成
                await new Promise((resolve) => setTimeout(resolve, 100));

                // 普通导出路径再落盘一次（转交审核由 signature-panel 拦截并自行保存）
                await saveViewerStateToServer({ force: true });
            } catch (error) {
                console.error('PDF导出失败:', error);
            } finally {
                isPDFExporting.value = false;
            }
        };

        return {
            handleAreaSubmit,
            handleRegionSubmit,
            handleClassifySubmit,
            handlePDFExport,
            handlePDFExportSubmit,
            handleFilterToggle,
            handleWindowChange,
            handleLevelChange,
            handleColorChange,
            handleApplyFilterToSelectedRegion,
            handleClearFilterFromSelectedRegion,
            handleFilterPanelDragStart,
            closeFilterPanel,
            isSubmitting,
            regionSubmitProgress,
            isClassifySubmitting,
            classifySubmitProgress,
            activeTaskProgress,
            isPDFExporting,
            isFilterEnabled,
            isFilterPanelOpen,
            filterScope,
            filterWindow,
            filterLevel,
            filterRed,
            filterGreen,
            filterBlue,
            panelFilterWindow,
            panelFilterLevel,
            panelFilterRed,
            panelFilterGreen,
            panelFilterBlue,
            selectedRegionFilterId,
            regionFilterOptions,
            regionFilterAppliedCount,
            filterPanelStyle,
            showSubmitDialog,
            showPDFExportDialog,
            showFeedbackDialog,
            showSegmentationFeedbackDialog,
            pdfActionLabel,
            isSaving,
            isLoading,
            handleManualSave,
            handleManualLoad,
        };
    },
};
</script>

<style scoped>
.function-toolbar {
    position: relative;
    z-index: 20;
    width: min(100%, 1120px);
    flex: 0 0 auto;
    margin: 0 auto;
    border: 1px solid var(--viewer-border-soft);
    border-radius: 12px;
    background: rgba(255, 255, 255, 0.97);
    box-shadow: 0 8px 22px rgba(15, 23, 27, 0.12);
    box-sizing: border-box;
}

.sub-btns {
    display: flex;
    align-items: center;
    justify-content: center;
    flex-wrap: wrap;
    gap: 4px;
    width: 100%;
    min-width: 0;
    padding: 6px 6px 2px;
    box-sizing: border-box;
}

.toolbar-title {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    flex: 0 0 auto;
    min-height: 30px;
    padding: 0 9px 0 7px;
    border-right: 1px solid var(--viewer-border-soft);
    color: var(--viewer-accent);
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.04em;
}

.sub-btns :deep(.el-button) {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: auto;
    margin: 0 !important;
    padding: 4px 8px;
    height: 30px;
    min-height: 30px;
    text-align: center;
    border-radius: 8px;
    color: var(--viewer-text);
    font-size: 13px;
    font-weight: 600;
    box-sizing: border-box;
}

.sub-btns :deep(.el-button + .el-button) {
    margin-left: 0 !important;
}

.sub-btns :deep(.el-button:hover:not(.is-disabled)) {
    background: var(--viewer-accent-soft) !important;
    color: var(--viewer-accent) !important;
}

.toolbar-index {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 17px;
    height: 17px;
    margin-right: 4px;
    border-radius: 5px;
    background: var(--viewer-surface-muted);
    color: var(--viewer-text-muted);
    font-size: 11px;
    font-weight: 700;
    line-height: 1;
}

.toolbar-label {
    white-space: nowrap;
}

.first-btn {
    margin-left: 0 !important;
}

.active {
    background-color: var(--viewer-accent-soft) !important;
    color: var(--viewer-accent) !important;
}

.toolbar-progress-strip {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 0 12px 3px;
    box-sizing: border-box;
}

.strip-progress-bar {
    flex: 1 1 auto;
    height: 2px;
    overflow: hidden;
    border-radius: 999px;
    background: transparent;
}

.strip-progress-fill {
    height: 100%;
    border-radius: inherit;
    background: var(--viewer-accent);
    transition: width 0.2s ease;
}

.toolbar-progress-strip.is-active .strip-progress-bar {
    background: rgba(15, 118, 110, 0.12);
}

.strip-progress-text {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    flex: 0 0 auto;
    min-width: 0;
    margin-top: 0;
    color: var(--viewer-text-muted);
    font-size: 10px;
    font-weight: 600;
    line-height: 1;
    white-space: nowrap;
}

.strip-progress-text span:first-child {
    color: var(--viewer-accent);
}

.strip-progress-placeholder {
    visibility: hidden;
}

.filter-active {
    background-color: var(--viewer-accent-soft) !important;
    color: var(--viewer-accent) !important;
}

.filter-icon {
    margin-left: 6px;
    color: var(--viewer-accent);
}

.filter-controls {
    position: fixed;
    z-index: 60;
    width: min(312px, calc(100vw - 24px));
    max-height: min(720px, calc(100vh - 24px));
    overflow-y: auto;
    margin: 0;
    padding: 12px 12px 14px;
    background-color: rgba(248, 250, 250, 0.97);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    border-radius: 12px;
    border: 1px solid var(--viewer-border-soft);
    box-shadow: 0 16px 34px rgba(15, 23, 27, 0.24);
    box-sizing: border-box;
}

.filter-drawer-header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
    margin: -2px -2px 12px;
    padding: 2px 2px 9px;
    border-bottom: 1px solid var(--viewer-border-soft);
    cursor: move;
    user-select: none;
    touch-action: none;
}

.filter-drawer-title {
    color: var(--viewer-text);
    font-size: 15px;
    font-weight: 700;
    line-height: 1.2;
}

.filter-drawer-subtitle {
    margin-top: 3px;
    color: var(--viewer-text-muted);
    font-size: 11px;
    font-weight: 600;
    line-height: 1.2;
}

.filter-scope-toggle {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 12px;
}

.filter-scope-label {
    color: var(--viewer-text-muted);
    font-size: 12px;
    font-weight: 700;
    white-space: nowrap;
}

.control-item {
    margin-bottom: 11px;
}

.control-item:last-child {
    margin-bottom: 0;
}

.control-label {
    display: block;
    margin-bottom: 8px;
    font-size: 14px;
    color: var(--viewer-text-muted);
    font-weight: 600;
}

.color-red :deep(.el-slider__bar) {
    background-color: #ef4444;
}

.color-green :deep(.el-slider__bar) {
    background-color: #22c55e;
}

.color-blue :deep(.el-slider__bar) {
    background-color: #3b82f6;
}

.region-filter-tools {
    margin-top: 14px;
    padding-top: 12px;
    border-top: 1px dashed var(--viewer-border-soft);
}

.region-filter-top {
    margin-top: 0;
    margin-bottom: 12px;
    padding-top: 0;
    border-top: 0;
}

.region-filter-select {
    margin-bottom: 10px;
}

.region-filter-select :deep(.el-select) {
    width: 100%;
}

.region-filter-status {
    margin-bottom: 8px;
    color: var(--viewer-text-muted);
    font-size: 12px;
    line-height: 1.5;
}

.region-filter-actions {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
}

.region-filter-actions :deep(.el-button) {
    justify-content: center;
    min-height: 32px;
    padding: 6px 10px;
    font-size: 13px;
}

@media (max-width: 900px) {
    .function-toolbar {
        width: 100%;
    }

    .sub-btns {
        justify-content: flex-start;
        overflow-x: auto;
        flex-wrap: nowrap;
    }

    .toolbar-title {
        position: sticky;
        left: 0;
        z-index: 1;
        background: rgba(255, 255, 255, 0.97);
    }
}

@media (max-width: 560px) {
    .filter-controls {
        width: calc(100vw - 16px);
        max-height: calc(100vh - 16px);
    }

    .region-filter-actions {
        grid-template-columns: 1fr;
    }
}

.loading-icon {
    animation: rotate-loading 1.5s linear infinite;
    display: inline-flex;
    margin-left: 6px;
}

@keyframes rotate-loading {
    from {
        transform: rotate(0deg);
    }
    to {
        transform: rotate(360deg);
    }
}
</style>
