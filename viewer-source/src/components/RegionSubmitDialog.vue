<template>
    <el-dialog
        v-model="dialogVisible"
        title="选择要提交的区域"
        width="620px"
        :before-close="handleClose"
    >
        <div class="region-list">
            <div class="submit-section">
                <div class="section-heading">
                    <span class="section-title">区域处理模式</span>
                </div>
                <div class="cell-mode-tabs">
                    <button
                        v-for="mode in cellModeOptions"
                        :key="mode.value"
                        type="button"
                        class="cell-mode-tab"
                        :class="{ active: selectedCellMode === mode.value }"
                        @click="selectedCellMode = mode.value"
                    >
                        <span class="mode-title">{{ mode.label }}</span>
                    </button>
                </div>
                <div class="mode-note">
                    <span class="mode-note-title">{{
                        selectedCellModeLabel
                    }}</span>
                    <span class="mode-note-desc">{{
                        selectedCellModeDescription
                    }}</span>
                </div>
            </div>

            <div
                v-if="selectedCellMode !== 'fluorescence_only'"
                class="submit-section model-section"
            >
                <div class="section-heading">
                    <span class="section-title">细胞分割模型</span>
                </div>
                <el-select
                    v-model="selectedSegmentationModelId"
                    class="model-select"
                    filterable
                    :loading="isLoadingModels"
                    placeholder="请选择细胞分割模型"
                >
                    <el-option
                        v-for="model in segmentationModelOptions"
                        :key="model.id"
                        :label="model.name"
                        :value="model.id"
                    >
                        <div class="model-option-content">
                            <div class="model-option-main">
                                <span class="model-option-name">{{ model.name }}</span>
                                <span class="model-option-meta">
                                    {{ model.kind === 'base' ? '基础' : '后训练' }}
                                </span>
                            </div>
                            <el-button
                                v-if="model.deletable"
                                class="model-delete-button"
                                type="danger"
                                link
                                size="small"
                                @click.stop.prevent="deleteSegmentationModel(model)"
                            >
                                删除
                            </el-button>
                        </div>
                    </el-option>
                </el-select>
                <div class="model-note">
                    默认使用细胞分割基础模型；用户后训练模型可在这里选择，效果不好时可以删除。
                </div>
                <div class="confidence-control">
                    <div class="confidence-header">
                        <span>分割置信度</span>
                        <span class="confidence-value">{{ segmentationConfidence.toFixed(2) }}</span>
                    </div>
                    <el-slider
                        v-model="segmentationConfidence"
                        :min="0.05"
                        :max="0.95"
                        :step="0.01"
                    />
                </div>
            </div>

            <div
                v-if="selectedCellMode !== 'segmentation_only'"
                class="submit-section model-section"
            >
                <div class="section-heading">
                    <span class="section-title">荧光点检测模型</span>
                </div>
                <el-select
                    v-model="selectedFluorescenceModelId"
                    class="model-select"
                    filterable
                    :loading="isLoadingModels"
                    placeholder="请选择荧光点模型"
                >
                    <el-option
                        v-for="model in modelOptions"
                        :key="model.id"
                        :label="model.name"
                        :value="model.id"
                    >
                        <div class="model-option-content">
                            <div class="model-option-main">
                                <span class="model-option-name">{{ model.name }}</span>
                                <span class="model-option-meta">
                                    {{ model.kind === 'base' ? '基础' : '后训练' }}
                                </span>
                            </div>
                            <el-button
                                v-if="model.deletable"
                                class="model-delete-button"
                                type="danger"
                                link
                                size="small"
                                @click.stop.prevent="deleteModel(model)"
                            >
                                删除
                            </el-button>
                        </div>
                    </el-option>
                </el-select>
                <div class="model-note">
                    默认使用三分类荧光点基础模型；用户后训练模型可在这里选择，效果不好时可以删除。
                </div>
                <div class="confidence-control">
                    <div class="confidence-header">
                        <span>荧光点置信度</span>
                        <span class="confidence-value">{{ fluorescenceConfidence.toFixed(2) }}</span>
                    </div>
                    <el-slider
                        v-model="fluorescenceConfidence"
                        :min="0.05"
                        :max="0.95"
                        :step="0.01"
                    />
                </div>
            </div>

            <div class="region-toolbar">
                <span class="section-title">区域列表</span>
                <el-checkbox
                    v-model="checkAll"
                    :indeterminate="isIndeterminate"
                    @change="handleCheckAllChange"
                >
                    全选
                </el-checkbox>
            </div>
            <el-checkbox-group
                v-model="checkedRegions"
                @change="handleCheckedChange"
            >
                <div
                    v-for="region in regions"
                    :key="region.id"
                    class="region-item"
                >
                    <div class="region-content">
                        <el-checkbox
                            :value="region.id"
                            :disabled="region.submitted"
                        >
                            <span class="region-label">{{
                                region.labelName
                            }}</span>
                        </el-checkbox>
                        <span v-if="region.submitted" class="submitted-tag"
                            >已提交</span
                        >
                    </div>
                </div>
            </el-checkbox-group>
        </div>
        <template #footer>
            <span class="dialog-footer">
                <el-button @click="handleClose">取消</el-button>
                <el-button
                    type="primary"
                    @click="handleSubmit"
                    :disabled="checkedRegions.length === 0"
                >
                    提交选中区域 ({{ checkedRegions.length }})
                </el-button>
            </span>
        </template>
    </el-dialog>
</template>

<script>
import { ref, computed, watch } from 'vue';
import { useStore } from 'vuex';
import axios from 'axios';
import { formatSegmentationModelText } from '@/utils/segmentationModelDisplay';
import { ElMessage, ElMessageBox } from 'element-plus';

export default {
    name: 'RegionSubmitDialog',
    props: {
        visible: {
            type: Boolean,
            default: false,
        },
    },
    emits: ['update:visible', 'submit'],
    setup(props, { emit }) {
        const store = useStore();
        const dialogVisible = ref(props.visible);
        const checkedRegions = ref([]);
        const checkAll = ref(false);
        const isIndeterminate = ref(false);
        const cellModeOptions = [
            {
                label: '分割结果',
                value: 'segmentation_only',
                description: '只返回细胞分割轮廓，不进行荧光点检测',
            },
            {
                label: '仅荧光点',
                value: 'fluorescence_only',
                description: '只检测荧光点，不进行细胞分割',
            },
            {
                label: '合并重叠',
                value: 'merge',
                description: '沿用原逻辑，重叠细胞合并后统计荧光点',
            },
            {
                label: '重叠不合并',
                value: 'overlap_no_merge_nearest',
                description: '保留重叠细胞，荧光点归属最近细胞中心',
            },
        ];
        const storedCellMode = localStorage.getItem('qptiffCellMode');
        const initialCellMode =
            storedCellMode === 'single_only' ? 'segmentation_only' : storedCellMode;
        const selectedCellMode = ref(initialCellMode || 'merge');
        const modelOptions = ref([]);
        const isLoadingModels = ref(false);
        const selectedFluorescenceModelId = ref(
            localStorage.getItem('qptiffFluorescenceModelId') || ''
        );
        const DEFAULT_SEGMENTATION_MODEL_ID = 'base-vgdonet-amodal';
        const SEGMENTATION_MODEL_ALIASES = new Map([
            ['vgdonet-amodal', DEFAULT_SEGMENTATION_MODEL_ID],
            ['vgdonet', DEFAULT_SEGMENTATION_MODEL_ID],
            ['base', DEFAULT_SEGMENTATION_MODEL_ID],
        ]);
        const segmentationModelOptions = ref([]);
        const isVisibleSegmentationModel = (model) => {
            if (!model || model.deleted) return false;
            if (model.id === DEFAULT_SEGMENTATION_MODEL_ID) return true;
            return model.kind === 'trained';
        };
        const normalizeSegmentationModelId = (value) => {
            const normalized = SEGMENTATION_MODEL_ALIASES.get(value) || value;
            if (
                normalized &&
                segmentationModelOptions.value.some((model) => model.id === normalized)
            ) {
                return normalized;
            }
            return DEFAULT_SEGMENTATION_MODEL_ID;
        };
        const selectedSegmentationModelId = ref(
            normalizeSegmentationModelId(
                localStorage.getItem('qptiffSegmentationModelId')
            )
        );
        const normalizeConfidence = (value, fallback) => {
            const parsed = Number(value);
            if (!Number.isFinite(parsed)) return fallback;
            return Math.min(0.95, Math.max(0.05, parsed));
        };
        const segmentationConfidence = ref(
            normalizeConfidence(
                localStorage.getItem('qptiffSegmentationConfidence'),
                0.9
            )
        );
        const fluorescenceConfidence = ref(
            normalizeConfidence(
                localStorage.getItem('qptiffFluorescenceConfidence'),
                0.3
            )
        );
        const selectedCellModeLabel = computed(() => {
            const current = cellModeOptions.find(
                (mode) => mode.value === selectedCellMode.value
            );
            return current?.label || '合并重叠';
        });
        const selectedCellModeDescription = computed(() => {
            const current = cellModeOptions.find(
                (mode) => mode.value === selectedCellMode.value
            );
            return current?.description || cellModeOptions[0].description;
        });
        const isVisibleModel = (model) => {
            if (!model || model.deleted) return false;
            if (model.id === 'base-fluorescence-3class') return true;
            return model.kind === 'trained';
        };
        const getDefaultModelId = (models) => {
            const active = models.find((model) => model.active);
            const base3Class = models.find(
                (model) => model.id === 'base-fluorescence-3class'
            );
            return (active || base3Class || models[0])?.id || '';
        };

        watch(selectedCellMode, (newVal) => {
            localStorage.setItem('qptiffCellMode', newVal);
        });

        watch(selectedFluorescenceModelId, (newVal) => {
            if (newVal) {
                localStorage.setItem('qptiffFluorescenceModelId', newVal);
            }
        });

        watch(selectedSegmentationModelId, (newVal) => {
            selectedSegmentationModelId.value = normalizeSegmentationModelId(newVal);
            localStorage.setItem(
                'qptiffSegmentationModelId',
                selectedSegmentationModelId.value
            );
        });

        watch(segmentationConfidence, (newVal) => {
            localStorage.setItem('qptiffSegmentationConfidence', String(newVal));
        });

        watch(fluorescenceConfidence, (newVal) => {
            localStorage.setItem('qptiffFluorescenceConfidence', String(newVal));
        });

        const loadModels = async () => {
            isLoadingModels.value = true;
            try {
                const [fluorescenceResponse, segmentationResponse] = await Promise.all([
                    axios.get('/api/fluorescence_feedback/models'),
                    axios.get('/api/segmentation_feedback/models'),
                ]);
                modelOptions.value = (fluorescenceResponse.data.models || []).filter(isVisibleModel);
                segmentationModelOptions.value = (
                    segmentationResponse.data.models || []
                ).filter(isVisibleSegmentationModel).map((model) => ({
                    ...model, name: formatSegmentationModelText(model.name),
                }));
                if (!selectedFluorescenceModelId.value && modelOptions.value.length) {
                    selectedFluorescenceModelId.value = getDefaultModelId(modelOptions.value);
                }
                if (
                    selectedFluorescenceModelId.value &&
                    !modelOptions.value.some(
                        (model) => model.id === selectedFluorescenceModelId.value
                    ) &&
                    modelOptions.value.length
                ) {
                    selectedFluorescenceModelId.value = modelOptions.value[0].id;
                }
                const normalizedSegmentationModelId = normalizeSegmentationModelId(
                    selectedSegmentationModelId.value
                );
                selectedSegmentationModelId.value = normalizedSegmentationModelId;
                localStorage.setItem(
                    'qptiffSegmentationModelId',
                    normalizedSegmentationModelId
                );
            } catch (error) {
                ElMessage.error(error?.response?.data?.message || '读取模型列表失败');
            } finally {
                isLoadingModels.value = false;
            }
        };

        const deleteModel = async (model) => {
            if (!model?.deletable) return;
            try {
                await ElMessageBox.confirm(
                    `确定删除模型「${model.name}」吗？删除后不能再选择该模型进行检测。`,
                    '删除后训练模型',
                    { type: 'warning' }
                );
                await axios.delete(
                    `/api/fluorescence_feedback/models/${encodeURIComponent(model.id)}`
                );
                ElMessage.success('模型已删除');
                if (selectedFluorescenceModelId.value === model.id) {
                    selectedFluorescenceModelId.value = '';
                    localStorage.removeItem('qptiffFluorescenceModelId');
                }
                await loadModels();
            } catch (error) {
                if (error === 'cancel') return;
                ElMessage.error(error?.response?.data?.message || '删除模型失败');
            }
        };

        // 获取所有区域
        const regions = computed(() => {
            const labels = store.getters['areaLabel/getLabels'];
            return labels.map((label) => ({
                ...label,
                submitted: label.submitted || false, // 假设有submitted字段表示是否已提交
            }));
        });

        // 监听visible变化
        watch(
            () => props.visible,
            (newVal) => {
                dialogVisible.value = newVal;
                if (newVal) {
                    // 对话框打开时，初始化选中状态
                    initCheckedRegions();
                    loadModels();
                }
            }
        );

        // 监听dialogVisible变化
        watch(dialogVisible, (newVal) => {
            emit('update:visible', newVal);
        });

        // 初始化选中状态
        const initCheckedRegions = () => {
            // 默认选中未提交的区域
            checkedRegions.value = regions.value
                .filter((region) => !region.submitted)
                .map((region) => region.id);
            updateCheckAllStatus();
        };

        // 更新全选状态
        const updateCheckAllStatus = () => {
            const availableRegions = regions.value.filter(
                (region) => !region.submitted
            );
            const checkedCount = checkedRegions.value.length;
            checkAll.value =
                checkedCount === availableRegions.length && checkedCount > 0;
            isIndeterminate.value =
                checkedCount > 0 && checkedCount < availableRegions.length;
        };

        // 全选处理
        const handleCheckAllChange = (val) => {
            const availableRegions = regions.value.filter(
                (region) => !region.submitted
            );
            checkedRegions.value = val
                ? availableRegions.map((region) => region.id)
                : [];
            isIndeterminate.value = false;
        };

        // 选中变化处理
        const handleCheckedChange = () => {
            updateCheckAllStatus();
        };

        // 关闭对话框
        const handleClose = () => {
            dialogVisible.value = false;
        };

        // 提交处理
        const handleSubmit = () => {
            const selectedRegions = regions.value.filter((region) =>
                checkedRegions.value.includes(region.id)
            );
            emit(
                'submit',
                selectedRegions,
                selectedCellMode.value,
                selectedFluorescenceModelId.value,
                normalizeSegmentationModelId(selectedSegmentationModelId.value),
                segmentationConfidence.value,
                fluorescenceConfidence.value
            );
            handleClose();
        };

        const deleteSegmentationModel = async (model) => {
            if (!model?.deletable) return;
            try {
                await ElMessageBox.confirm(
                    `确定删除分割模型「${model.name}」吗？删除后不能再选择该模型进行分割。`,
                    '删除分割后训练模型',
                    { type: 'warning' }
                );
                await axios.delete(
                    `/api/segmentation_feedback/models/${encodeURIComponent(model.id)}`
                );
                ElMessage.success('分割模型已删除');
                if (selectedSegmentationModelId.value === model.id) {
                    selectedSegmentationModelId.value = DEFAULT_SEGMENTATION_MODEL_ID;
                    localStorage.setItem(
                        'qptiffSegmentationModelId',
                        DEFAULT_SEGMENTATION_MODEL_ID
                    );
                }
                await loadModels();
            } catch (error) {
                if (error === 'cancel') return;
                ElMessage.error(error?.response?.data?.message || '删除分割模型失败');
            }
        };

        return {
            dialogVisible,
            regions,
            checkedRegions,
            checkAll,
            isIndeterminate,
            cellModeOptions,
            selectedCellMode,
            selectedCellModeLabel,
            selectedCellModeDescription,
            modelOptions,
            isLoadingModels,
            selectedFluorescenceModelId,
            segmentationModelOptions,
            selectedSegmentationModelId,
            segmentationConfidence,
            fluorescenceConfidence,
            deleteModel,
            deleteSegmentationModel,
            handleCheckAllChange,
            handleCheckedChange,
            handleClose,
            handleSubmit,
        };
    },
};
</script>

<style scoped>
.region-list {
    max-height: 500px;
    overflow-y: auto;
    padding: 2px 6px 0;
}

.submit-section {
    padding: 16px;
    border: 1px solid #e4e7ed;
    border-radius: 8px;
    background: #fbfcfe;
}

.model-section {
    margin-top: 14px;
}

.model-select {
    width: 100%;
    margin-top: 10px;
}

.model-option-content {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    width: 100%;
}

.model-option-main {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-width: 0;
    flex: 1;
}

.model-option-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.model-option-meta {
    flex: 0 0 auto;
    color: #8492a6;
    font-size: 12px;
}

.model-delete-button {
    flex: 0 0 auto;
}

.model-note {
    margin-top: 8px;
    color: #7b8794;
    font-size: 13px;
    line-height: 1.5;
}

.confidence-control {
    margin-top: 12px;
}

.confidence-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    color: #5f6f83;
    font-size: 13px;
}

.confidence-value {
    font-weight: 700;
    color: #0f766e;
}

.section-heading,
.region-toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
}

.section-heading {
    margin-bottom: 10px;
}

.section-title {
    font-size: 15px;
    font-weight: 500;
    color: #303133;
}

.cell-mode-tabs {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    border: 1px solid #dcdfe6;
    border-radius: 7px;
    overflow: hidden;
    background: #ffffff;
}

.cell-mode-tab {
    height: 42px;
    border: 0;
    border-right: 1px solid #e4e7ed;
    background: #ffffff;
    cursor: pointer;
    color: #606266;
    transition: background-color 0.2s ease, color 0.2s ease;
}

.cell-mode-tab:last-child {
    border-right: 0;
}

.cell-mode-tab:hover {
    background: #f5f9ff;
    color: #409eff;
}

.cell-mode-tab.active {
    background: #409eff;
    color: #ffffff;
}

.mode-title {
    font-size: 14px;
    font-weight: 600;
}

.mode-note {
    display: flex;
    align-items: center;
    gap: 10px;
    min-height: 36px;
    margin-top: 12px;
    padding: 8px 12px;
    border-radius: 6px;
    background: #f5f7fa;
    color: #606266;
}

.mode-note-title {
    flex: 0 0 auto;
    color: #303133;
    font-size: 13px;
    font-weight: 600;
}

.mode-note-desc {
    min-width: 0;
    color: #909399;
    font-size: 13px;
}

.region-toolbar {
    margin: 18px 0 8px;
    padding: 0 4px;
}

.region-item {
    margin-bottom: 8px;
    padding: 10px 14px;
    border-radius: 6px;
    transition: all 0.3s ease;
    border: 1px solid #ebeef5;
    display: flex;
    align-items: center;
    justify-content: space-between;
}

.region-item:hover {
    background-color: #f5f7fa;
    border-color: #d9ecff;
    box-shadow: 0 2px 4px rgba(0, 0, 0, 0.05);
}

.region-item .el-checkbox {
    margin-right: 8px;
}

.region-label {
    flex: 1;
    font-weight: 500;
}

.submitted-tag {
    margin-left: 10px;
    font-size: 12px;
    color: #409eff;
    background-color: #ecf5ff;
    padding: 4px 8px;
    border-radius: 4px;
    border: 1px solid #b3d8ff;
}

.dialog-footer {
    display: flex;
    justify-content: flex-end;
    gap: 10px;
    padding-top: 16px;
    border-top: 1px solid #ebeef5;
    margin-top: 16px;
}

.el-divider {
    margin: 12px 0;
}

.el-checkbox-group {
    display: flex;
    flex-direction: column;
    gap: 4px;
}
</style>
