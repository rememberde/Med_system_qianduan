<template>
    <el-dialog
        v-model="dialogVisible"
        title="细胞分割反馈训练"
        width="860px"
        :before-close="handleClose"
    >
        <div class="feedback-dialog">
            <section class="section">
                <div class="section-title">训练区域</div>
                <div class="region-toolbar">
                    <span>已选 {{ checkedRegions.length }} 个区域</span>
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
                    class="region-list"
                    @change="handleCheckedChange"
                >
                    <label
                        v-for="region in regionsWithStats"
                        :key="region.id"
                        class="region-row"
                    >
                        <el-checkbox :value="region.id">
                            <span class="region-name">{{ region.labelName }}</span>
                        </el-checkbox>
                        <span class="region-count">
                            {{ region.feedbackCount }} 个可训练轮廓
                        </span>
                    </label>
                </el-checkbox-group>
            </section>

            <section class="section">
                <div class="training-parameters-header">
                    <div class="section-title">训练参数</div>
                    <button type="button" class="training-recommendation-reset" :disabled="form.parameterRecommendationLoading" @click="resetRecommendedParameters" title="清除手动修改，恢复自动推荐参数">恢复推荐</button>
                </div>
                <div class="form-grid">
                    <label class="form-item">
                        <span>基于权重</span>
                        <el-select
                            v-model="form.baseModelId"
                            placeholder="请选择权重"
                            filterable
                            :loading="isLoadingModels"
                        >
                            <el-option
                                v-for="model in modelOptions"
                                :key="model.id"
                                :label="model.name"
                                :value="model.id"
                            />
                        </el-select>
                    </label>
                    <label class="form-item">
                        <span>训练轮数</span>
                        <el-input-number v-model="form.epochs" :min="1" :max="300" controls-position="right"
                            @change="value => form.parameterOverrides = { ...form.parameterOverrides, epochs: value }" />
                    </label>
                    <label class="form-item">
                        <span>学习率</span>
                        <el-input-number v-model="form.lr0" :min="0.00001" :max="0.1" :step="0.0001" :precision="5" controls-position="right"
                            @change="value => form.parameterOverrides = { ...form.parameterOverrides, lr0: value }" />
                    </label>
                    <label class="form-item">
                        <span>早停等待轮数</span>
                        <el-input-number v-model="form.patience" :min="1" :max="50" controls-position="right"
                            @change="value => form.parameterOverrides = { ...form.parameterOverrides, patience: value }" />
                    </label>
                    <p class="training-parameter-hint" role="status" aria-live="polite">{{ form.parameterRecommendationMessage || '参数将自动推荐，也可自行修改。' }}</p>
                    
                    
                </div>
            </section>

            <section class="section compact">
                <div class="summary-line">
                    <span>当前可训练细胞轮廓</span>
                    <strong :class="{ danger: selectedFeedbackCount < form.minBoxes }">
                        {{ selectedFeedbackCount }} / {{ form.minBoxes }}
                    </strong>
                </div>
            </section>

            <section class="section">
                <div class="section-title">训练任务</div>
                <div v-if="trainingJobs.length === 0" class="empty-models">
                    暂无训练任务。点击“开始后训练”后，会在这里显示进度。
                </div>
                <div v-else class="job-board">
                    <div class="job-list">
                        <button
                            v-for="job in trainingJobs"
                            :key="job.job_id"
                            type="button"
                            class="job-card"
                            :class="{ active: selectedJobId === job.job_id }"
                            @click="selectedJobId = job.job_id"
                        >
                            <div class="job-card-title">
                                <span>{{ formatJobTitle(job) }}</span>
                                <span class="status-pill" :class="`status-${job.status}`">
                                    {{ formatJobStatus(job.status) }}
                                </span>
                            </div>
                            <div class="job-card-message">
                                {{ formatJobMessage(job) }}
                            </div>
                            <el-progress
                                :percentage="normalizeProgress(job.progress)"
                                :stroke-width="8"
                                :show-text="false"
                            />
                        </button>
                    </div>

                    <div class="job-detail">
                        <template v-if="selectedJob">
                            <div class="job-detail-header">
                                <div>
                                    <div class="job-detail-title">
                                        {{ formatJobTitle(selectedJob) }}
                                    </div>
                                    <div class="job-detail-subtitle">
                                        {{ formatJobMessage(selectedJob) }}
                                    </div>
                                </div>
                                <div class="job-detail-actions">
                                    <strong>{{ normalizeProgress(selectedJob.progress) }}%</strong>
                                    <el-button
                                        v-if="isActiveJob(selectedJob)"
                                        size="small"
                                        type="warning"
                                        plain
                                        @click="pauseJob(selectedJob)"
                                    >
                                        暂停训练
                                    </el-button>
                                    <el-button
                                        v-else
                                        size="small"
                                        type="danger"
                                        plain
                                        @click="deleteJob(selectedJob)"
                                    >
                                        删除任务
                                    </el-button>
                                </div>
                            </div>
                            <div class="job-detail-grid">
                                <span>状态</span>
                                <strong>{{ formatJobStatus(selectedJob.status) }}</strong>
                                <span>可训练轮廓</span>
                                <strong>{{ selectedJob.annotations_count || 0 }}</strong>
                                <span>基础权重</span>
                                <strong>{{ formatSegmentationModelText(selectedJob.base_model_id || '-') }}</strong>
                                <span>更新时间</span>
                                <strong>{{ formatJobTime(selectedJob.updated_at) }}</strong>
                                <span>已用时</span>
                                <strong>{{ selectedJob.elapsed_text || '-' }}</strong>
                                <span v-if="selectedJob.model_id">新模型</span>
                                <strong v-if="selectedJob.model_id">{{ formatSegmentationModelText(selectedJob.model_id) }}</strong>
                                <span v-if="selectedJob.error">错误</span>
                                <strong v-if="selectedJob.error" class="danger">
                                    {{ selectedJob.error }}
                                </strong>
                            </div>
                            <div
                                v-if="selectedJob.dataset_stats"
                                class="job-dataset"
                            >
                                数据集：{{ selectedJob.dataset_stats.images || 0 }} 张切片，
                                {{ selectedJob.dataset_stats.instances ?? selectedJob.annotations_count ?? 0 }} 个细胞轮廓
                            </div>
                        </template>
                        <div class="trainer-illustration" :class="{ active: hasRunningJobs }">
                            <TrainingLifter :active="hasRunningJobs" />
                            <div class="trainer-caption">
                                {{ hasRunningJobs ? '模型正在举铁训练中...' : '训练任务完成后可在上方查看反馈' }}
                            </div>
                        </div>
                    </div>
                </div>
            </section>

            <section class="section">
                <div class="section-title">新训练模型（{{ trainedModels.length }} / 5）</div>
                <el-alert v-if="modelLimitReached" title="最多保留5个新训练模型，进行中的任务占用名额。请先删除旧模型后再训练。" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />
                <div v-if="trainedModels.length === 0" class="empty-models">
                    暂无用户后训练模型。
                </div>
                <div
                    v-for="model in trainedModels"
                    :key="model.id"
                    class="model-row"
                >
                    <div>
                        <div class="model-name">{{ model.name }}</div>
                        <div class="model-meta">
                            {{ model.created_at || '-' }} · {{ model.status || 'ready' }}
                        </div>
                    </div>
                    <el-button
                        size="small"
                        type="danger"
                        plain
                        @click="deleteModel(model)"
                    >
                        删除
                    </el-button>
                </div>
            </section>
        </div>
        <template #footer>
            <span class="dialog-footer">
                <el-button @click="handleClose">取消</el-button>
                <el-button
                    type="primary"
                    :loading="isSubmitting"
                    :disabled="!canSubmit || modelLimitReached || isSubmitting"
                    @click="handleSubmit"
                >
                    开始后训练
                </el-button>
            </span>
        </template>
    </el-dialog>
</template>

<script>
import { computed, onUnmounted, reactive, ref, watch } from 'vue';
import { useStore } from 'vuex';
import TrainingLifter from './TrainingLifter.vue';
import axios from 'axios';
import { installTrainingParameterRecommendations } from '@/utils/trainingParameterRecommendations';
import { formatSegmentationModelText } from '@/utils/segmentationModelDisplay';
import { ElMessage, ElMessageBox } from 'element-plus';
import { parseCellLabelName } from '@/utils/cellSummaryParse';

const DEFAULT_FORM = {
    baseModelId: '',
    epochs: 30,
    lr0: 0.00001,
    patience: 4,
    parameterOverrides: null,
    minBoxes: 30,
};

const buildRegionPayload = (feature, store) => {
    const geometry = feature?.getGeometry?.();
    if (!geometry) return null;
    const coords = geometry
        .getCoordinates()[0]
        .slice(0, -1)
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
    return {
        id: feature.getId(),
        level: 0,
        start_x: Math.max(0, Math.floor(minX)),
        start_y: Math.max(0, Math.floor(minY)),
        width: Math.max(1, Math.floor(maxX - minX)),
        height: Math.max(1, Math.floor(maxY - minY)),
        polygon: coords,
        polygon_type: polygonType,
        filter_enable: filterEnabled,
        filter_window: filterWindow,
        filter_level: filterLevel,
        filter_red: filterRed,
        filter_green: filterGreen,
        filter_blue: filterBlue,
    };
};

const buildAnnotationPayload = (feature, label) => {
    const geometry = feature?.getGeometry?.();
    if (!geometry || geometry.getType?.() !== 'Polygon') return [];
    const coordinates = geometry
        .getCoordinates()[0]
        .slice(0, -1)
        .map(([x, y]) => [Math.round(x), Math.round(y)]);
    if (coordinates.length < 3) return [];
    const extent = geometry.getExtent();
    return [{
        id: feature.getId(),
        labelName: label?.labelName || 'cell',
        className: 'cell',
        extent: extent.map((value) => Math.round(value)),
        polygon: coordinates,
    }];
};

const isTrainableCellContour = (feature, label) => {
    const geometry = feature?.getGeometry?.();
    if (geometry?.getType?.() !== 'Polygon') return false;
    const labelName = label?.labelName || feature.get('label') || '';
    return labelName === 'cell' || Boolean(parseCellLabelName(labelName));
};

export default {
    components: { TrainingLifter },
    name: 'SegmentationFeedbackDialog',
    props: {
        visible: {
            type: Boolean,
            default: false,
        },
    },
    emits: ['update:visible'],
    setup(props, { emit }) {
        const store = useStore();
        const dialogVisible = ref(props.visible);
        const checkedRegions = ref([]);
        const checkAll = ref(false);
        const isIndeterminate = ref(false);
        const isLoadingModels = ref(false);
        const isSubmitting = ref(false);
        const modelOptions = ref([]);
        const trainingJobs = ref([]);
        const selectedJobId = ref(null);
        let jobPollTimer = null;
        const form = reactive({ ...DEFAULT_FORM });

        const regions = computed(() => store.getters['areaLabel/getLabels'] || []);
        const drawLabels = computed(() => store.getters['drawLabel/getLabels'] || []);
        const drawController = computed(
            () => store.state.drawShape?.shapeDrawController
        );
        const areaController = computed(
            () => store.state.areaShape?.shapeDrawController
        );

        const collectRegionFeedback = (regionId) => {
            const controller = drawController.value;
            if (!controller) return [];
            const regionFeature = areaController.value?.getFeatureById?.(regionId);
            const labelById = new Map(
                drawLabels.value.map((label) => [String(label.id), label])
            );
            return controller
                .getFeaturesInRegion(regionFeature, regionId)
                .filter((feature) =>
                    isTrainableCellContour(
                        feature,
                        labelById.get(String(feature.getId()))
                    )
                )
                .flatMap((feature) =>
                    buildAnnotationPayload(
                        feature,
                        labelById.get(String(feature.getId()))
                    )
                );
        };

        const regionsWithStats = computed(() =>
            regions.value.map((region) => ({
                ...region,
                feedbackCount: collectRegionFeedback(region.id).length,
            }))
        );

        const selectedFeedbackCount = computed(() =>
            checkedRegions.value.reduce(
                (sum, regionId) => sum + collectRegionFeedback(regionId).length,
                0
            )
        );

        const formatJobMessage = (job) => {
            if (job?.status === 'success') {
                if (job.message?.includes('未获得足够改善')) return job.message;
                return job.message?.includes('继续使用原模型')
                    ? '训练完成，继续使用原模型'
                    : '训练完成，已生成新模型';
            }
            return formatSegmentationModelText(job?.message || '等待训练状态更新');
        };
        const trainedModels = computed(() =>
            modelOptions.value.filter((model) => model.kind === 'trained')
        );
        const modelLimitReached = computed(() => {
            const ids = new Set(trainedModels.value.map((model) => model.id));
            const pending = trainingJobs.value.filter((job) =>
                !job.deleted && ['queued', 'running'].includes(job.status) && !ids.has(job.model_id)
            ).length;
            return trainedModels.value.length + pending >= 5;
        });
        const isVisibleModel = (model) => {
            if (!model || model.deleted) return false;
            if (model.id === 'base-vgdonet-amodal') return true;
            return model.kind === 'trained';
        };
        const getDefaultModelId = (models) => {
            const active = models.find((model) => model.active);
            const baseModel = models.find((model) => model.id === 'base-vgdonet-amodal');
            return (active || baseModel || models[0])?.id || '';
        };

        const selectedJob = computed(() =>
            trainingJobs.value.find((job) => job.job_id === selectedJobId.value) ||
            trainingJobs.value[0] ||
            null
        );

        const hasRunningJobs = computed(() =>
            trainingJobs.value.some((job) => ['queued', 'running'].includes(job.status))
        );

        const canSubmit = computed(
            () =>
                checkedRegions.value.length > 0 &&
                selectedFeedbackCount.value >= form.minBoxes &&
                Boolean(form.baseModelId)
        );

        const updateCheckAllStatus = () => {
            const ids = regions.value.map((region) => region.id);
            const checkedCount = checkedRegions.value.length;
            checkAll.value = ids.length > 0 && checkedCount === ids.length;
            isIndeterminate.value = checkedCount > 0 && checkedCount < ids.length;
        };

        const handleCheckAllChange = (val) => {
            checkedRegions.value = val ? regions.value.map((region) => region.id) : [];
            updateCheckAllStatus();
        };

        const handleCheckedChange = () => {
            updateCheckAllStatus();
        };

        const loadModels = async () => {
            isLoadingModels.value = true;
            try {
                const { data } = await axios.get('/api/segmentation_feedback/models');
                modelOptions.value = (data.models || []).filter(isVisibleModel).map((model) => ({
                    ...model, name: formatSegmentationModelText(model.name),
                }));
                if (!form.baseModelId && modelOptions.value.length) {
                    form.baseModelId = getDefaultModelId(modelOptions.value);
                }
                if (
                    form.baseModelId &&
                    !modelOptions.value.some((model) => model.id === form.baseModelId)
                ) {
                    form.baseModelId = getDefaultModelId(modelOptions.value);
                }
            } catch (error) {
                ElMessage.error(error?.response?.data?.message || '读取模型列表失败');
            } finally {
                isLoadingModels.value = false;
            }
        };

        const normalizeProgress = (progress) => {
            const numeric = Number(progress);
            if (!Number.isFinite(numeric)) return 0;
            return Math.max(0, Math.min(100, Math.round(numeric)));
        };

        const formatJobStatus = (status) => {
            const statusMap = {
                queued: '排队中',
                running: '训练中',
                success: '已完成',
                error: '失败',
                canceled: '已暂停',
            };
            return statusMap[status] || status || '-';
        };

        const isActiveJob = (job) => ['queued', 'running'].includes(job?.status);

        const formatJobTime = (value) => {
            if (!value) return '-';
            const date = new Date(value);
            if (Number.isNaN(date.getTime())) return value;
            return date.toLocaleString('zh-CN', { hour12: false });
        };

        const formatJobTitle = (job) => {
            const date = job?.created_at ? new Date(job.created_at) : null;
            const timeText =
                date && !Number.isNaN(date.getTime())
                    ? date.toLocaleTimeString('zh-CN', { hour12: false })
                    : '未命名';
            return `训练任务 ${timeText}`;
        };

        const loadJobs = async ({ silent = false } = {}) => {
            try {
                const { data } = await axios.get('/api/segmentation_feedback/jobs');
                trainingJobs.value = data.jobs || [];
                if (
                    trainingJobs.value.length > 0 &&
                    !trainingJobs.value.some((job) => job.job_id === selectedJobId.value)
                ) {
                    selectedJobId.value = trainingJobs.value[0].job_id;
                }
                if (!hasRunningJobs.value) stopJobPolling();
            } catch (error) {
                if (!silent) {
                    ElMessage.error(error?.response?.data?.message || '读取训练任务失败');
                }
            }
        };

        const startJobPolling = () => {
            if (jobPollTimer) return;
            jobPollTimer = window.setInterval(async () => {
                if (!dialogVisible.value) return;
                await loadJobs({ silent: true });
                if (!hasRunningJobs.value) {
                    await loadModels();
                }
            }, 3000);
        };

        const stopJobPolling = () => {
            if (!jobPollTimer) return;
            window.clearInterval(jobPollTimer);
            jobPollTimer = null;
        };

        const initDialog = async () => {
            checkedRegions.value = regions.value
                .filter((region) => collectRegionFeedback(region.id).length > 0)
                .map((region) => region.id);
            updateCheckAllStatus();
            await Promise.all([loadModels(), loadJobs({ silent: true })]);
            if (hasRunningJobs.value) startJobPolling();
        };

        watch(
            () => props.visible,
            (newVal) => {
                dialogVisible.value = newVal;
                if (newVal) initDialog();
            }
        );

        watch(dialogVisible, (newVal) => {
            emit('update:visible', newVal);
            if (!newVal) stopJobPolling();
        });

        const buildSubmitPayload = () => {
            const md5 = store.getters['fileHash/getMd5'];
            const selectedRegionSet = new Set(checkedRegions.value.map(String));
            const payloadRegions = regions.value
                .filter((region) => selectedRegionSet.has(String(region.id)))
                .map((region) => {
                    const feature = areaController.value?.getFeatureById?.(region.id);
                    const regionPayload = buildRegionPayload(feature, store);
                    if (!regionPayload) return null;
                    return {
                        ...regionPayload,
                        labelName: region.labelName,
                        annotations: collectRegionFeedback(region.id),
                    };
                })
                .filter(Boolean);
            return {
                md5,
                base_model_id: form.baseModelId,
                auto_parameters: true,
                parameter_overrides: form.parameterOverrides || {},
                min_boxes: form.minBoxes,
                slice_size: 512,
                overlap: 0.2,
                regions: payloadRegions,
            };
        };

        const resetRecommendedParameters = installTrainingParameterRecommendations({
            watch, onUnmounted, form, visible: dialogVisible, getPayload: buildSubmitPayload, kind: 'seg',
        });

        const handleSubmit = async () => {
            if (isSubmitting.value) return;
            if (modelLimitReached.value) {
                ElMessage.warning('最多保留5个新训练模型，请先删除旧模型后再训练');
                return;
            }
            const md5 = store.getters['fileHash/getMd5'];
            if (!md5) {
                ElMessage.warning('请先上传或打开 qptiff 文件');
                return;
            }
            if (!canSubmit.value) {
                ElMessage.warning(`至少需要 ${form.minBoxes} 个细胞轮廓`);
                return;
            }
            isSubmitting.value = true;
            try {
                const { data } = await axios.post(
                    '/api/segmentation_feedback/jobs',
                    buildSubmitPayload(),
                    { timeout: 30000 }
                );
                const job = data.job || data;
                selectedJobId.value = job.job_id;
                await loadJobs({ silent: true });
                startJobPolling();
                ElMessage.success('已创建分割后训练任务');
                await loadModels();
            } catch (error) {
                ElMessage.error(
                    error?.response?.data?.message ||
                        error?.response?.data?.error ||
                        '创建训练任务失败'
                );
            } finally {
                isSubmitting.value = false;
            }
        };

        const deleteModel = async (model) => {
            try {
                await ElMessageBox.confirm(
                    `确定删除模型「${model.name}」吗？原始模型不会被删除。`,
                    '删除模型',
                    { type: 'warning' }
                );
                await axios.delete(
                    `/api/segmentation_feedback/models/${encodeURIComponent(model.id)}`
                );
                ElMessage.success('模型已删除');
                await loadModels();
            } catch (error) {
                if (error === 'cancel') return;
                ElMessage.error(error?.response?.data?.message || '删除模型失败');
            }
        };

        const pauseJob = async (job) => {
            if (!job?.job_id) return;
            try {
                await ElMessageBox.confirm(
                    '确定暂停/取消这个训练任务吗？如果分割训练已经启动，会在当前训练进程结束后停止产出模型。',
                    '暂停训练',
                    { type: 'warning' }
                );
                await axios.post(
                    `/api/segmentation_feedback/jobs/${encodeURIComponent(job.job_id)}/pause`
                );
                ElMessage.success('已请求暂停训练任务');
                await loadJobs({ silent: true });
            } catch (error) {
                if (error === 'cancel') return;
                ElMessage.error(error?.response?.data?.message || '暂停训练任务失败');
            }
        };

        const deleteJob = async (job) => {
            if (!job?.job_id) return;
            try {
                await ElMessageBox.confirm(
                    `确定删除「${formatJobTitle(job)}」的任务记录吗？`,
                    '删除训练任务',
                    { type: 'warning' }
                );
                await axios.delete(
                    `/api/segmentation_feedback/jobs/${encodeURIComponent(job.job_id)}`
                );
                ElMessage.success('任务记录已删除');
                selectedJobId.value = null;
                await loadJobs({ silent: true });
            } catch (error) {
                if (error === 'cancel') return;
                ElMessage.error(error?.response?.data?.message || '删除训练任务失败');
            }
        };

        const handleClose = () => {
            dialogVisible.value = false;
        };

        onUnmounted(() => {
            stopJobPolling();
        });

        return {
            resetRecommendedParameters,
            formatSegmentationModelText,
            formatJobMessage,
            dialogVisible,
            checkedRegions,
            checkAll,
            isIndeterminate,
            isLoadingModels,
            isSubmitting,
            modelOptions,
            trainedModels,
            modelLimitReached,
            trainingJobs,
            selectedJobId,
            selectedJob,
            hasRunningJobs,
            form,
            regionsWithStats,
            selectedFeedbackCount,
            canSubmit,
            normalizeProgress,
            formatJobStatus,
            formatJobTime,
            formatJobTitle,
            isActiveJob,
            handleCheckAllChange,
            handleCheckedChange,
            handleSubmit,
            pauseJob,
            deleteJob,
            deleteModel,
            handleClose,
        };
    },
};
</script>

<style scoped>
.feedback-dialog {
    display: flex;
    flex-direction: column;
    gap: 14px;
}

.section {
    border: 1px solid var(--viewer-border-soft, #dce3ea);
    border-radius: 10px;
    padding: 14px;
    background: #fff;
}

.section.compact {
    padding: 10px 14px;
}

.section-title {
    font-weight: 700;
    color: var(--viewer-text, #17232f);
    margin-bottom: 10px;
}

.region-toolbar,
.summary-line,
.model-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
}

.region-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
    max-height: 220px;
    overflow-y: auto;
}

.region-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 8px 10px;
    border-radius: 8px;
    background: var(--viewer-surface-muted, #f5f7f9);
}

.region-name {
    font-weight: 600;
}

.region-count,
.model-meta {
    color: var(--viewer-text-muted, #65727e);
    font-size: 13px;
}

.form-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
}

.form-item {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-weight: 600;
    color: var(--viewer-text, #17232f);
}

.danger {
    color: #dc2626;
}

.job-result {
    margin-top: 8px;
    color: var(--viewer-text-muted, #65727e);
}

.job-board {
    display: grid;
    grid-template-columns: minmax(260px, 0.9fr) minmax(320px, 1.1fr);
    gap: 14px;
}

.job-list {
    display: flex;
    flex-direction: column;
    gap: 10px;
    max-height: 280px;
    overflow-y: auto;
    padding-right: 4px;
}

.job-card {
    width: 100%;
    border: 1px solid var(--viewer-border-soft, #dce3ea);
    border-radius: 10px;
    background: #fff;
    padding: 10px 12px;
    text-align: left;
    cursor: pointer;
    transition: border-color 0.2s ease, background 0.2s ease, box-shadow 0.2s ease;
}

.job-card:hover,
.job-card.active {
    border-color: var(--viewer-primary, #0f8178);
    background: rgba(15, 129, 120, 0.08);
    box-shadow: inset 4px 0 0 var(--viewer-primary, #0f8178);
}

.job-card-title,
.job-detail-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
}

.job-card-title {
    font-weight: 700;
    color: var(--viewer-text, #17232f);
}

.job-card-message {
    margin: 7px 0 8px;
    color: var(--viewer-text-muted, #65727e);
    font-size: 13px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.status-pill {
    flex: 0 0 auto;
    border-radius: 999px;
    padding: 2px 8px;
    font-size: 12px;
    color: #546270;
    background: #edf1f5;
}

.status-running,
.status-queued {
    color: #0f8178;
    background: #dbf6f0;
}

.status-success {
    color: #2f7d32;
    background: #e4f5e4;
}

.status-error {
    color: #c2410c;
    background: #fff0e5;
}

.status-canceled {
    color: #7c3aed;
    background: #f1eafe;
}

.job-detail {
    border: 1px solid var(--viewer-border-soft, #dce3ea);
    border-radius: 10px;
    padding: 12px;
    background: linear-gradient(180deg, #ffffff 0%, #f8fbfb 100%);
    min-height: 250px;
}

.job-detail-title {
    font-weight: 800;
    color: var(--viewer-text, #17232f);
}

.job-detail-actions {
    display: flex;
    align-items: center;
    gap: 10px;
    flex: 0 0 auto;
}

.job-detail-subtitle,
.job-dataset {
    color: var(--viewer-text-muted, #65727e);
    font-size: 13px;
    margin-top: 4px;
}

.job-detail-grid {
    display: grid;
    grid-template-columns: 76px 1fr;
    gap: 8px 12px;
    margin-top: 12px;
    padding-top: 12px;
    border-top: 1px dashed var(--viewer-border-soft, #dce3ea);
    color: var(--viewer-text-muted, #65727e);
    font-size: 13px;
}

.job-detail-grid strong {
    color: var(--viewer-text, #17232f);
    word-break: break-all;
}

.trainer-illustration {
    margin-top: 16px;
    border-radius: 12px;
    min-height: 150px;
    padding: 12px;
    flex-wrap: wrap;
    background:
        radial-gradient(circle at 30% 28%, rgba(15, 129, 120, 0.16), transparent 26%),
        linear-gradient(135deg, #eef8f6, #f8fbff);
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 18px;
    overflow: hidden;
}

.trainer-caption {
    color: var(--viewer-text-muted, #65727e);
    font-weight: 700;
}

.model-row + .model-row {
    margin-top: 8px;
}

.model-name {
    font-weight: 700;
}

.empty-models {
    color: var(--viewer-text-muted, #65727e);
}

@media (max-width: 760px) {
    .job-board {
        grid-template-columns: 1fr;
    }
}
/* Training parameters: quiet status text and a compact header action. */
.feedback-dialog .training-parameters-header { display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:10px; }
.feedback-dialog .training-parameters-header .section-title { margin-bottom:0; }
.feedback-dialog .training-recommendation-reset { flex:none; appearance:none; border:0; border-radius:4px; background:transparent; color:#0f7772; padding:4px 6px; font:inherit; font-size:13px; font-weight:400; line-height:1.5; cursor:pointer; }
.feedback-dialog .training-recommendation-reset:hover:not(:disabled) { background:#eef8f6; color:#075e59; }
.feedback-dialog .training-recommendation-reset:focus-visible { outline:2px solid #0f7772; outline-offset:2px; }
.feedback-dialog .training-recommendation-reset:disabled { color:#9ca9b2; cursor:wait; }
.feedback-dialog .training-parameter-hint { grid-column:1 / -1; margin:0; color:#788791; font-size:13px; font-weight:400; line-height:1.6; }

</style>
