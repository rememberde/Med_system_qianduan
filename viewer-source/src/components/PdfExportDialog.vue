<template>
    <el-dialog
        v-model="dialogVisible"
        title="PDF导出设置"
        :width="dialogWidth"
        :before-close="handleClose"
        class="pdf-export-dialog-root"
        :class="{ 'is-previewing': showPreview, 'is-workflow': isWorkflow }"
    >
        <div
            class="pdf-export-dialog"
            :class="{ 'is-previewing': showPreview, 'is-workflow': isWorkflow }"
        >
            <!-- 预览后收起设置，避免整页堆叠 -->
            <div
                v-if="showPreview && !setupExpanded"
                class="setup-summary"
            >
                <div class="setup-summary__text">
                    <span>{{ selectedProbe || '未选探针' }}</span>
                    <span class="setup-summary__sep">·</span>
                    <span>已选 {{ checkedRegions.length }} / {{ regions.length }} 区域</span>
                </div>
                <button type="button" class="setup-summary__edit" @click="setupExpanded = true">
                    修改
                </button>
            </div>

            <!-- 探针选择 -->
            <div class="export-panel" v-show="!showPreview || setupExpanded">
                <div class="panel-heading">
                    <span class="panel-title">探针信息</span>
                </div>
                <div class="probe-row">
                    <el-select
                        v-model="selectedProbe"
                        placeholder="请选择探针"
                        clearable
                        filterable
                    >
                        <el-option
                            v-for="probe in probes"
                            :key="probe.name"
                            :label="probe.name"
                            :value="probe.name"
                        />
                    </el-select>
                    <div class="probe-meta" :class="{ empty: !selectedProbeInfo }">
                        <template v-if="selectedProbeInfo">
                            <span>{{ selectedProbeInfo.type }}</span>
                            <span>{{ selectedProbeInfo.signal }}</span>
                        </template>
                        <span v-else>未选择探针</span>
                    </div>
                </div>
            </div>

            <!-- 区域选择 -->
            <div class="export-panel" v-show="!showPreview || setupExpanded">
                <div class="panel-heading">
                    <span class="panel-title">导出区域</span>
                    <div class="region-actions">
                        <span class="selected-count"
                            >已选 {{ checkedRegions.length }} / {{ regions.length }}</span
                        >
                        <el-checkbox
                            v-model="checkAll"
                            :indeterminate="isIndeterminate"
                            @change="handleCheckAllChange"
                        >
                            全选
                        </el-checkbox>
                    </div>
                </div>
                <el-checkbox-group
                    v-model="checkedRegions"
                    @change="handleCheckedChange"
                    class="region-list"
                >
                    <div
                        v-for="region in regions"
                        :key="region.id"
                        class="region-item"
                    >
                        <div class="region-content">
                            <el-checkbox :value="region.id">
                                <span class="region-label">{{
                                    region.labelName
                                }}</span>
                            </el-checkbox>
                        </div>
                    </div>
                </el-checkbox-group>
            </div>

            <div class="export-panel ai-panel" v-show="!showPreview || setupExpanded">
                <div class="panel-heading">
                    <div>
                        <span class="panel-title">AI辅助判读</span>
                        <div class="panel-subtitle">
                            可查看并修改完整提示词；所选探针信息会自动带入
                        </div>
                    </div>
                    <el-button
                        type="primary"
                        plain
                        size="small"
                        @click="handleAiAnalyze"
                        :disabled="checkedRegions.length === 0 || isAiAnalyzing"
                        :loading="isAiAnalyzing"
                    >
                        {{ isAiAnalyzing ? '分析中...' : 'AI分析' }}
                    </el-button>
                </div>
                <div class="ai-prompt">
                    <div class="ai-prompt__heading">
                        <div class="ai-prompt__label">完整分析提示词（可修改）</div>
                        <el-button link type="primary" @click="restoreDefaultAiPrompt">
                            恢复默认
                        </el-button>
                    </div>
                    <el-input
                        v-model="aiPrompt"
                        type="textarea"
                        :rows="10"
                        maxlength="5000"
                        show-word-limit
                        resize="vertical"
                    />
                    <div class="ai-prompt__hint">
                        切换探针会更新提示词中的探针信息并保留其他修改。此文本会发送给AI；请勿填写患者姓名、病理号、样本号等身份信息。
                    </div>
                </div>
                <div v-if="aiError" class="ai-error">{{ aiError }}</div>
                <div v-if="aiAnalysis" class="ai-result">
                    <div class="ai-result__title">辅助判读意见</div>
                    <p>{{ aiAnalysis.conclusion || aiAnalysis.raw || aiRawResponse || '暂无结论' }}</p>
                    <div v-if="aiAnalysis.abnormal_ratio" class="ai-result__meta">
                        异常比例：{{ aiAnalysis.abnormal_ratio }}
                    </div>
                    <ul v-if="aiAnalysis.evidence && aiAnalysis.evidence.length">
                        <li v-for="(item, index) in aiAnalysis.evidence" :key="index">
                            {{ item }}
                        </li>
                    </ul>
                    <div v-if="aiAnalysis.suggestions" class="ai-result__suggestions">
                        {{ aiAnalysis.suggestions }}
                    </div>
                </div>
            </div>

            <!-- 预览区域 -->
            <div class="export-panel preview-panel" v-if="showPreview && previewPdfUrl">
                <div class="panel-heading">
                    <span class="panel-title">PDF预览</span>
                    <span class="panel-subtitle">可滚动查看全文</span>
                </div>
                <div class="preview-container">
                    <iframe
                        :src="previewFrameSrc"
                        class="pdf-preview-iframe"
                        frameborder="0"
                        title="PDF预览"
                    ></iframe>
                </div>
            </div>
        </div>
        <template #footer>
            <div class="dialog-footer">
                <span v-if="isGeneratingPreview" class="generating-tip">
                    正在生成PDF，请稍候...
                </span>
                <el-button @click="handleClose">取消</el-button>
                <el-button
                    type="primary"
                    @click="handlePreview"
                    :disabled="checkedRegions.length === 0 || isGeneratingPreview"
                    :loading="isGeneratingPreview"
                >
                    {{
                        isGeneratingPreview
                            ? '正在生成...'
                            : showPreview
                              ? '重新预览'
                              : '预览PDF'
                    }}
                </el-button>
                <el-button
                    type="success"
                    @click="handleExport"
                    :disabled="
                        checkedRegions.length === 0 ||
                        !showPreview ||
                        isGeneratingPreview
                    "
                >
                    导出PDF
                </el-button>
            </div>
        </template>
    </el-dialog>
</template>

<script>
import { ref, computed, watch } from 'vue';
import { useStore } from 'vuex';
import { jsPDF } from 'jspdf';
import { ElMessage } from 'element-plus';

const DEFAULT_AI_PROMPT = `你是FISH细胞检测报告辅助判读助手。请按照本提示词完成分析，并结合用户随后提供的探针规则和统计摘要。

判读要求：
1. 分析重点和输出要求以本提示词为准；如统计数据不足以回答某项要求，请说明限制，不要自行补造结论。
2. 仅依据提供的探针规则和统计摘要，不要推测未提供的患者信息、临床背景或检测结果。
3. 结合探针预期信号、细胞数量、信号分布和异常比例给出辅助判读意见；发现数据与规则存在矛盾时，明确指出矛盾及其影响。
4. 说明关键统计依据；结论不确定、样本量不足或存在技术质量疑问时，建议医生人工复核。
5. 仅提供辅助意见，不替代医生的专业判断。

输出请使用中文，以医生可直接阅读的文字依次说明：判读意见、统计依据、异常比例（无法判断时说明原因）和复核建议。无需输出JSON结构或代码块。`;

const PROBE_PROMPT_START = '【本次探针信息（自动带入）】';
const PROBE_PROMPT_END = '【探针信息结束】';

const formatProbePromptSection = (probe) => [
    PROBE_PROMPT_START,
    `探针名称：${probe?.name || '未选择'}`,
    `检测类型：${probe?.type || '未提供'}`,
    `正常预期信号：${probe?.signal || '未提供'}`,
    PROBE_PROMPT_END,
].join('\n');

const buildAiPromptForProbe = (probe) => {
    const promptSection = formatProbePromptSection(probe);
    const instructionIndex = DEFAULT_AI_PROMPT.indexOf('判读要求：');
    if (instructionIndex < 0) return `${DEFAULT_AI_PROMPT}\n\n${promptSection}`;
    return `${DEFAULT_AI_PROMPT.slice(0, instructionIndex)}${promptSection}\n\n${DEFAULT_AI_PROMPT.slice(instructionIndex)}`;
};

const replaceProbePromptSection = (prompt, previousSection, probe) => {
    const nextSection = formatProbePromptSection(probe);
    if (previousSection && prompt.includes(previousSection)) {
        return prompt.replace(previousSection, nextSection);
    }

    const startIndex = prompt.indexOf(PROBE_PROMPT_START);
    const endIndex = prompt.indexOf(PROBE_PROMPT_END, startIndex);
    if (startIndex >= 0 && endIndex >= startIndex) {
        return `${prompt.slice(0, startIndex)}${nextSection}${prompt.slice(endIndex + PROBE_PROMPT_END.length)}`;
    }

    const instructionIndex = prompt.indexOf('判读要求：');
    if (instructionIndex >= 0) {
        return `${prompt.slice(0, instructionIndex)}${nextSection}\n\n${prompt.slice(instructionIndex)}`;
    }
    return `${prompt.trimEnd()}\n\n${nextSection}`;
};

/**
 * PDF导出对话框组件
 * 用于选择要导出的区域并预览/导出PDF
 */
export default {
    name: 'PDFExportDialog',
    props: {
        visible: {
            type: Boolean,
            default: false,
        },
    },
    emits: ['update:visible', 'export'],
    setup(props, { emit }) {
        const store = useStore();
        const dialogVisible = ref(props.visible);
        const checkedRegions = ref([]);
        const checkAll = ref(false);
        const isIndeterminate = ref(false);
        const showPreview = ref(false);
        const selectedProbe = ref('');
        const previewPdfUrl = ref(null);
        const isGeneratingPreview = ref(false);
        const setupExpanded = ref(true);
        const isAiAnalyzing = ref(false);
        const aiAnalysis = ref(null);
        const aiRawResponse = ref('');
        const aiError = ref('');
        const aiPrompt = ref(buildAiPromptForProbe(null));
        const lastAutoProbeSection = ref(formatProbePromptSection(null));
        const isWorkflow = computed(
            () => !!new URLSearchParams(window.location.search).get('case_id')
        );
        const dialogWidth = computed(() =>
            showPreview.value ? (isWorkflow.value ? '720px' : '700px') : '620px'
        );
        const previewFrameSrc = computed(() => {
            if (!previewPdfUrl.value) return '';
            // 隐藏浏览器 PDF 工具栏，减少预览区视觉噪音
            return `${previewPdfUrl.value}#toolbar=0&navpanes=0&view=FitH`;
        });

        // 探针数据：优先使用 workflow 页面注入的统一探针列表，避免和医生工作台不一致。
        const fallbackProbes = [
            { name: '1p32/1q21探针FISH检测', type: '缺失', signal: '2红2绿' },
            { name: 'AML1/ETO探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'API2/MALT1探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'BCR/ABL探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'CBFβ-MYH11探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'IGH/BCL2探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'IGH/MYC探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'MYC探针FISH检测', type: '分离', signal: '2黄' },
            { name: 'PML/RARα探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'ATM探针FISH检测', type: '缺失', signal: '2红' },
            { name: 'CEP12探针FISH检测', type: '扩增', signal: '2绿' },
            { name: 'CEP8探针FISH检测', type: '扩增', signal: '2绿' },
            {
                name: 'EGR1/D5S23,D5S721探针FISH检测',
                type: '缺失',
                signal: '2红2绿',
            },
            {
                name: 'CSF1R/D5S23,D5S721探针FISH检测',
                type: '缺失',
                signal: '2红2绿',
            },
            { name: 'D7S486/CEP7探针FISH检测', type: '缺失', signal: '2红2绿' },
            { name: 'D7S522/CEP7探针FISH检测', type: '缺失', signal: '2红2绿' },
            { name: 'D20S108探针FISH检测', type: '缺失', signal: '2红' },
            { name: 'CRLF2探针FISH检测', type: '分离', signal: '2黄' },
            { name: 'EP0R探针FISH检测', type: '分离', signal: '2黄' },
            { name: 'FGFR1探针FISH检测', type: '分离', signal: '2黄' },
            { name: 'PDGFRA探针FISH检测', type: '分离+缺失', signal: '2黄' },
            { name: 'PDGFRB探针FISH检测', type: '分离', signal: '2黄' },
            { name: 'IGH/CCND1探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'IGH/CCND3探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'IGH/FGFR3探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'IGH/MAFB探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'IGH/MAF探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: '1q21探针FISH检测', type: '扩增', signal: '2红' },
            { name: 'D13S319探针FISH检测', type: '缺失', signal: '2红' },
            { name: 'RB1探针FISH检测', type: '缺失', signal: '2绿' },
            { name: 'p53/CEP17探针FISH检测', type: '缺失', signal: '2红2绿' },
            { name: 'IGH探针FISH检测', type: '分离', signal: '2黄' },
            { name: 'BCL2探针FISH检测', type: '分离', signal: '2黄' },
            { name: 'BCL6探针FISH检测', type: '分离', signal: '2黄' },
            { name: 'CEPX/CEPY探针FISH检测', type: '缺失', signal: '1红1绿' },
            { name: 'ETV6/RUNX1探针FISH检测', type: '融合', signal: '2红2绿' },
            { name: 'IRF4探针FISH检测', type: '分离', signal: '2黄' },
            { name: 'HER-2', type: '扩增', signal: '2红2绿(组织)' },
        ];

        const normalizeProbe = (probe) => ({
            name: probe?.name || '',
            type: probe?.type || '',
            signal: probe?.signal || probe?.normalSignal || probe?.normal_signal || '',
        });

        const probes = computed(() => {
            const globalProbes = Array.isArray(window.FISH_PROBES)
                ? window.FISH_PROBES
                : [];
            const source = globalProbes.length ? globalProbes : fallbackProbes;
            return source.map(normalizeProbe).filter((probe) => probe.name);
        });

        // 选中的区域数据，包含细胞数量
        const selectedRegionsData = ref([]);
        const selectedProbeInfo = computed(() =>
            probes.value.find((probe) => probe.name === selectedProbe.value)
        );

        watch(selectedProbe, () => {
            const probe = selectedProbeInfo.value || { name: selectedProbe.value };
            aiPrompt.value = replaceProbePromptSection(
                aiPrompt.value,
                lastAutoProbeSection.value,
                probe
            );
            lastAutoProbeSection.value = formatProbePromptSection(probe);
        });

        const getWorkflowProbeNameFromWindow = () => {
            const workflowCase = window.__qptiffWorkflowCase || {};
            return workflowCase.probe_name || workflowCase.probeName || '';
        };

        const applyWorkflowProbeName = (probeName) => {
            if (!probeName) return false;
            const matched = probes.value.find((probe) => probe.name === probeName);
            selectedProbe.value = matched?.name || probeName;
            return true;
        };

        const syncWorkflowProbeName = async () => {
            if (!isWorkflow.value) return;
            if (applyWorkflowProbeName(getWorkflowProbeNameFromWindow())) return;
            const caseId = new URLSearchParams(window.location.search).get('case_id');
            if (!caseId) return;
            try {
                const res = await fetch(`/api/qptiff_workflow/workflow_state?case_id=${encodeURIComponent(caseId)}`);
                if (!res.ok) return;
                const data = await res.json();
                const workflowCase = data?.case || {};
                window.__qptiffWorkflowCase = workflowCase;
                applyWorkflowProbeName(workflowCase.probe_name || workflowCase.probeName || '');
            } catch (e) {
                console.warn('同步病例探针失败:', e);
            }
        };

        // 获取所有区域
        const regions = computed(() => {
            const labels = store.getters['areaLabel/getLabels'];
            return labels.map((label) => ({
                ...label,
            }));
        });

        // 监听visible变化
        watch(
            () => props.visible,
            (newVal) => {
                dialogVisible.value = newVal;
                if (newVal) {
                    // 打开时只初始化选项，不自动生成 PDF；等用户点击「预览PDF」
                    initCheckedRegions();
                    syncWorkflowProbeName();
                    const initialProbe = selectedProbeInfo.value || { name: selectedProbe.value };
                    aiPrompt.value = buildAiPromptForProbe(initialProbe);
                    lastAutoProbeSection.value = formatProbePromptSection(initialProbe);
                    showPreview.value = false;
                    setupExpanded.value = true;
                    if (previewPdfUrl.value) {
                        URL.revokeObjectURL(previewPdfUrl.value);
                        previewPdfUrl.value = null;
                    }
                    window.latestGeneratedPdfData = '';
                    aiAnalysis.value = null;
                    aiRawResponse.value = '';
                    aiError.value = '';
                }
            }
        );

        // 监听dialogVisible变化
        watch(dialogVisible, (newVal) => {
            emit('update:visible', newVal);
        });

        // 初始化选中状态
        const initCheckedRegions = () => {
            checkedRegions.value = regions.value.map((r) => r.id);
            const workflowProbeName = getWorkflowProbeNameFromWindow();
            if (workflowProbeName) {
                applyWorkflowProbeName(workflowProbeName);
            } else if (!selectedProbe.value && !isWorkflow.value && probes.value.length > 0) {
                selectedProbe.value = probes.value[0].name;
            }
            updateCheckAllStatus();
        };

        // 更新全选状态
        const updateCheckAllStatus = () => {
            const checkedCount = checkedRegions.value.length;
            checkAll.value =
                checkedCount === regions.value.length && checkedCount > 0;
            isIndeterminate.value =
                checkedCount > 0 && checkedCount < regions.value.length;
        };

        // 全选处理
        const handleCheckAllChange = (val) => {
            checkedRegions.value = val
                ? regions.value.map((region) => region.id)
                : [];
            isIndeterminate.value = false;
        };

        // 选中变化处理
        const handleCheckedChange = () => {
            updateCheckAllStatus();
        };

        const loadHeiFontData = async () => {
            if (window.__hei_font_buffer__) {
                return window.__hei_font_buffer__;
            }
            if (window.__hei_font_loading__) {
                return window.__hei_font_loading__;
            }
            window.__hei_font_loading__ = (async () => {
                let res = await fetch('./hei.TTF').catch(() => null);
                if (!res || !res.ok) {
                    res = await fetch('/qptiff_workflow/viewer/hei.TTF').catch(() => null);
                }
                if (!res || !res.ok) {
                    res = await fetch('/hei.TTF').catch(() => null);
                }
                if (!res || !res.ok) {
                    throw new Error('无法加载中文字体文件 hei.TTF');
                }
                const buf = await res.arrayBuffer();
                window.__hei_font_buffer__ = buf;
                return buf;
            })();
            try {
                return await window.__hei_font_loading__;
            } finally {
                window.__hei_font_loading__ = null;
            }
        };

        const getWorkflowPatientInfo = async () => {
            const caseId = new URLSearchParams(window.location.search).get('case_id');
            const fallback = {
                name: '张三',
                specimenType: '细胞切片',
                specimenId: 'HER2-24-32908',
                age: '35岁',
                hospitalNumber: '',
                pathologyNumber: '202118045',
                department: '',
                bedNumber: '',
                doctor: 'xxx',
                gender: '女',
                hospital: 'xxx',
                submitDate: new Date().toLocaleDateString('zh-CN'),
                contact: 'xxxxxxxxxxx',
            };
            if (!caseId) return fallback;
            try {
                const res = await fetch(`/api/qptiff_workflow/workflow_state?case_id=${encodeURIComponent(caseId)}`);
                if (res.ok) {
                    const data = await res.json();
                    const c = data?.case || {};
                    return {
                        name: c.patient_name || fallback.name,
                        specimenType: 'qptiff切片',
                        specimenId: c.sample_id || c.pathology_no || fallback.specimenId,
                        age: c.age || fallback.age,
                        hospitalNumber: c.outpatient_no || '',
                        pathologyNumber: c.pathology_no || fallback.pathologyNumber,
                        department: '',
                        bedNumber: c.bed_no || '',
                        doctor: c.submitter_username || c.submit_doctor || fallback.doctor,
                        gender: c.gender || fallback.gender,
                        hospital: '',
                        submitDate: c.created_at ? new Date(c.created_at).toLocaleDateString('zh-CN') : fallback.submitDate,
                        contact: '',
                    };
                }
            } catch (e) {
                console.warn('获取病例信息失败:', e);
            }
            return fallback;
        };

        const getWorkflowSignatures = () => {
            try {
                const raw = localStorage.getItem('qptiff.workflow.signatures');
                if (raw) {
                    const sigs = JSON.parse(raw) || {};
                    // 医生/转交阶段不带入历史审核签名，审核栏保持空白待审核后补签
                    const role = window.__workflow_role__ || 'doctor';
                    if (role !== 'reviewer') {
                        delete sigs.reviewer;
                    }
                    return sigs;
                }
            } catch (e) {
                console.warn('读取签名信息失败:', e);
            }
            return {};
        };

        const buildSelectedRegionAnalysisData = () => {
            const selectedRegions = regions.value.filter((region) =>
                checkedRegions.value.includes(region.id)
            );
            const regionsWithStats = selectedRegions.map((region) => {
                const cellCount =
                    store.getters['drawShape/getCellCountByRegionId'](
                        region.id
                    ) || 0;
                const cellLabels = getCellLabelsByRegionId(region.id);
                const cellStats = parseCellLabels(cellLabels);
                const validationResult = validateCellLabels(cellStats);
                return {
                    ...region,
                    cellCount,
                    cellLabels,
                    cellStats,
                    validationResult,
                };
            });
            selectedRegionsData.value = regionsWithStats;
            return regionsWithStats;
        };

        const buildAiSummary = (regionsWithStats) => {
            const distributionMap = new Map();
            const regionSummaries = [];
            let totalCells = 0;
            let totalRedPoints = 0;
            let totalGreenPoints = 0;
            let totalYellowPoints = 0;

            regionsWithStats.forEach((region) => {
                const stats = region.cellStats || {};
                totalCells += stats.totalCells || 0;
                totalRedPoints += stats.redPoints || 0;
                totalGreenPoints += stats.greenPoints || 0;
                totalYellowPoints += stats.yellowPoints || 0;

                (stats.cellDetails || []).forEach((cell) => {
                    const key = `${cell.redPoints}|${cell.greenPoints}|${cell.yellowPoints}`;
                    const current =
                        distributionMap.get(key) || {
                            red: cell.redPoints,
                            green: cell.greenPoints,
                            yellow: cell.yellowPoints,
                            cell_count: 0,
                        };
                    current.cell_count += cell.cellCount || 1;
                    distributionMap.set(key, current);
                });

                regionSummaries.push({
                    region_id: region.id,
                    region_name: region.labelName,
                    cell_count: stats.totalCells || region.cellCount || 0,
                    red_points: stats.redPoints || 0,
                    green_points: stats.greenPoints || 0,
                    yellow_points: stats.yellowPoints || 0,
                    validation: region.validationResult || null,
                });
            });

            const distribution = Array.from(distributionMap.values()).sort(
                (a, b) => b.cell_count - a.cell_count
            );

            return {
                total_cells: totalCells,
                total_red_points: totalRedPoints,
                total_green_points: totalGreenPoints,
                total_yellow_points: totalYellowPoints,
                average_per_cell: {
                    red: totalCells ? +(totalRedPoints / totalCells).toFixed(2) : 0,
                    green: totalCells ? +(totalGreenPoints / totalCells).toFixed(2) : 0,
                    yellow: totalCells ? +(totalYellowPoints / totalCells).toFixed(2) : 0,
                },
                signal_distribution: distribution,
                regions: regionSummaries,
            };
        };

        const handleAiAnalyze = async () => {
            if (isAiAnalyzing.value) return;
            if (!checkedRegions.value.length) {
                ElMessage({ type: 'warning', message: '请先选择分析区域' });
                return;
            }
            if (!aiPrompt.value.trim()) {
                ElMessage({ type: 'warning', message: '请输入分析提示词' });
                return;
            }

            isAiAnalyzing.value = true;
            aiError.value = '';
            aiAnalysis.value = null;
            aiRawResponse.value = '';

            try {
                const regionsWithStats = buildSelectedRegionAnalysisData();
                const res = await fetch('/api/qptiff_ai/analyze', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        probe: {
                            name: selectedProbe.value,
                            type: selectedProbeInfo.value?.type || '',
                            expected_signal: selectedProbeInfo.value?.signal || '',
                        },
                        summary: buildAiSummary(regionsWithStats),
                        prompt: aiPrompt.value,
                    }),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok || data.status === 'error') {
                    throw new Error(data.message || data.error || 'AI分析失败');
                }
                aiAnalysis.value = data.analysis || { raw: data.raw };
                aiRawResponse.value = data.raw || '';
                ElMessage({ type: 'success', message: 'AI分析完成' });
            } catch (error) {
                aiError.value = error.message || 'AI分析失败';
                ElMessage({ type: 'error', message: aiError.value });
            } finally {
                isAiAnalyzing.value = false;
            }
        };

        // 关闭对话框
        const handleClose = () => {
            dialogVisible.value = false;
        };

        const restoreDefaultAiPrompt = () => {
            const probe = selectedProbeInfo.value || { name: selectedProbe.value };
            aiPrompt.value = buildAiPromptForProbe(probe);
            lastAutoProbeSection.value = formatProbePromptSection(probe);
        };

        /**
         * 预览处理
         * @description 生成PDF文档并创建预览URL
         */
        const handlePreview = async () => {
            if (isGeneratingPreview.value) return;
            if (!checkedRegions.value.length) {
                ElMessage({ type: 'warning', message: '请先选择导出区域' });
                return;
            }

            isGeneratingPreview.value = true;

            try {
                const selectedRegions = regions.value.filter((region) =>
                    checkedRegions.value.includes(region.id)
                );

                // area 区域缩略图（放在 PDF 底部）
                const regionThumbnails =
                    await getAreaRegionThumbnails(selectedRegions);

                const regionsWithCellCount = buildSelectedRegionAnalysisData();

                // 创建 PDF 文档
                const pdf = new jsPDF({
                    orientation: 'portrait',
                    unit: 'mm',
                    format: 'a4',
                });

                // 加载中文字体
                const fontData = await loadHeiFontData();
                const base64Font = btoa(
                    new Uint8Array(fontData).reduce(
                        (data, byte) => data + String.fromCharCode(byte),
                        ''
                    )
                );

                // 添加中文字体到 PDF
                pdf.addFileToVFS('hei.ttf', base64Font);
                pdf.addFont('hei.ttf', 'hei', 'normal');
                pdf.setFont('hei');

                // 创建报告生成器实例
                const reportGenerator = new PDFReportGenerator(pdf);

                // 获取动态患者信息与电子签名
                const patientInfo = await getWorkflowPatientInfo();
                const signatures = getWorkflowSignatures();

                // 生成报告
                reportGenerator.generateReport({
                    probeName: selectedProbe.value,
                    regions: regionsWithCellCount,
                    regionThumbnails,
                    patientInfo,
                    signatures,
                });

                // 生成PDF blob URL用于预览
                const pdfBlob = pdf.output('blob');
                if (previewPdfUrl.value) {
                    URL.revokeObjectURL(previewPdfUrl.value);
                }
                previewPdfUrl.value = URL.createObjectURL(pdfBlob);
                window.latestGeneratedPdfData = pdf.output('datauristring');

                showPreview.value = true;
                setupExpanded.value = false;
            } catch (error) {
                console.error('PDF预览生成失败:', error);
                ElMessage({ type: 'error', message: 'PDF预览生成失败，请重试' });
            } finally {
                isGeneratingPreview.value = false;
            }
        };

        window.generateDoctorPdf = handlePreview;

        /**
         * 获取指定区域内的所有细胞标签
         * @param {number} regionId - 区域ID
         * @returns {Array} 细胞标签数组
         */
        const getCellLabelsByRegionId = (regionId) => {
            const allLabels = store.getters['drawLabel/getLabels'] || [];
            return allLabels.filter((label) => label.regionId === regionId);
        };

        /**
         * 解析细胞标签，提取红点、绿点、黄点数量
         * @param {Array} cellLabels - 细胞标签数组
         * @returns {Object} 统计结果 { totalCells, redPoints, greenPoints, yellowPoints, cellDetails }
         */
        const parseCellLabels = (cellLabels) => {
            const cellDetails = [];
            let totalCells = 0;
            let totalRedPoints = 0;
            let totalGreenPoints = 0;
            let totalYellowPoints = 0;

            cellLabels.forEach((label) => {
                const labelName = label.labelName || '';

                // 解析标签格式，例如："1红点,0绿点,0黄点,共一个细胞"
                const redMatch = labelName.match(/(\d+)红点/);
                const greenMatch = labelName.match(/(\d+)绿点/);
                const yellowMatch = labelName.match(/(\d+)黄点/);
                const cellCountMatch = labelName.match(/共(\d+)个细胞/);

                const redPoints = redMatch ? parseInt(redMatch[1]) : 0;
                const greenPoints = greenMatch ? parseInt(greenMatch[1]) : 0;
                const yellowPoints = yellowMatch ? parseInt(yellowMatch[1]) : 0;
                const cellCount = cellCountMatch ? parseInt(cellCountMatch[1]) : 1;

                // 判断是否为细胞标签（包含"共"字）
                const isCellLabel = labelName.includes('共');

                if (isCellLabel) {
                    totalCells += cellCount;
                    totalRedPoints += redPoints;
                    totalGreenPoints += greenPoints;
                    totalYellowPoints += yellowPoints;

                    cellDetails.push({
                        labelName,
                        redPoints,
                        greenPoints,
                        yellowPoints,
                        cellCount,
                    });
                }
            });

            return {
                totalCells,
                redPoints: totalRedPoints,
                greenPoints: totalGreenPoints,
                yellowPoints: totalYellowPoints,
                cellDetails,
            };
        };

        /**
         * 根据选定的探针规则验证细胞标签
         * @param {Object} cellStats - 细胞统计结果
         * @returns {Object} 验证结果 { isValid, message, expectedSignal }
         */
        const validateCellLabels = (cellStats) => {
            if (!selectedProbe.value) {
                return {
                    isValid: true,
                    message: '未选择探针，跳过验证',
                    expectedSignal: '',
                };
            }

            const probe = probes.value.find((p) => p.name === selectedProbe.value);
            if (!probe) {
                return {
                    isValid: false,
                    message: '未找到选定的探针',
                    expectedSignal: '',
                };
            }

            const { redPoints, greenPoints, yellowPoints } = cellStats;
            const expectedSignal = probe.signal;

            // 解析预期信号，例如："2红2绿" -> { red: 2, green: 2, yellow: 0 }
            const expected = parseSignal(expectedSignal);

            // 计算平均值（每个细胞的平均点数）
            const avgRed =
                cellStats.totalCells > 0 ? redPoints / cellStats.totalCells : 0;
            const avgGreen =
                cellStats.totalCells > 0
                    ? greenPoints / cellStats.totalCells
                    : 0;
            const avgYellow =
                cellStats.totalCells > 0
                    ? yellowPoints / cellStats.totalCells
                    : 0;

            // 验证逻辑：允许一定的误差范围（±0.5）
            const tolerance = 0.5;
            const isRedValid = Math.abs(avgRed - expected.red) <= tolerance;
            const isGreenValid =
                Math.abs(avgGreen - expected.green) <= tolerance;
            const isYellowValid =
                Math.abs(avgYellow - expected.yellow) <= tolerance;

            const isValid = isRedValid && isGreenValid && isYellowValid;

            let message = '';
            if (!isValid) {
                const issues = [];
                if (!isRedValid)
                    issues.push(
                        `红点: 平均${avgRed.toFixed(1)}, 预期${expected.red}`
                    );
                if (!isGreenValid)
                    issues.push(
                        `绿点: 平均${avgGreen.toFixed(1)}, 预期${
                            expected.green
                        }`
                    );
                if (!isYellowValid)
                    issues.push(
                        `黄点: 平均${avgYellow.toFixed(1)}, 预期${
                            expected.yellow
                        }`
                    );
                message = `验证失败: ${issues.join('; ')}`;
            } else {
                message = '验证通过';
            }

            return {
                isValid,
                message,
                expectedSignal,
                avgRed: avgRed.toFixed(1),
                avgGreen: avgGreen.toFixed(1),
                avgYellow: avgYellow.toFixed(1),
            };
        };

        /**
         * 解析探针信号字符串
         * @param {string} signal - 信号字符串，例如："2红2绿" 或 "2黄"
         * @returns {Object} 解析结果 { red, green, yellow }
         */
        const parseSignal = (signal) => {
            const result = { red: 0, green: 0, yellow: 0 };

            const redMatch = signal.match(/(\d+)红/);
            const greenMatch = signal.match(/(\d+)绿/);
            const yellowMatch = signal.match(/(\d+)黄/);

            if (redMatch) result.red = parseInt(redMatch[1]);
            if (greenMatch) result.green = parseInt(greenMatch[1]);
            if (yellowMatch) result.yellow = parseInt(yellowMatch[1]);

            return result;
        };

        /**
         * PDF报告生成器类
         * @description 用于生成标准化的FISH检测报告PDF
         */
        class PDFReportGenerator {
            /**
             * 构造函数
             * @param {Object} pdf - jsPDF实例
             */
            constructor(pdf) {
                this.pdf = pdf;
                this.baseFontSize = 10;
                this.currentY = 0;
            }

            /**
             * 生成完整报告
             * @param {Object} options - 报告选项
             * @param {string} options.probeName - 探针名称
             * @param {Array} options.regions - 区域数据
             * @param {Object} options.patientInfo - 患者信息
             */
            generateReport(options) {
                const { probeName, regions, patientInfo, regionThumbnails, signatures } =
                    options;

                this._renderHeader();
                this._renderPatientInfo(patientInfo);
                this._renderTestResults(probeName, regions);
                this._renderRegionThumbnails(regionThumbnails);
                if (signatures) {
                    this._renderSignatures(signatures);
                }
            }

            _renderSignatures(signatures) {
                if (!signatures) return;
                const pageHeight = this.pdf.internal.pageSize.getHeight();
                const pageWidth = this.pdf.internal.pageSize.getWidth();
                let startY = this.currentY + 15;
                if (startY > pageHeight - 50) {
                    this.pdf.addPage();
                    startY = 20;
                }

                this.pdf.setFontSize(this.baseFontSize + 2);
                this.pdf.text('三、电子签名盖章：', 10, startY);
                startY += 10;

                // 转交阶段也始终展示「审核人员」栏；未签时显示占位，审核通过后写入电子签
                const roles = [
                    { key: 'submitter', label: '送检人员' },
                    { key: 'doctor', label: '医生' },
                    { key: 'reviewer', label: '审核人员' },
                ];

                const colWidth = (pageWidth - 30) / roles.length;
                roles.forEach((item, index) => {
                    const x = 10 + index * colWidth;
                    this.pdf.setFontSize(this.baseFontSize);
                    this.pdf.text(`${item.label}:`, x, startY);

                    const sig = signatures[item.key];
                    if (sig && sig.dataUrl) {
                        try {
                            this.pdf.addImage(sig.dataUrl, 'PNG', x, startY + 4, 45, 20);
                        } catch (e) {
                            console.warn(`添加 ${item.label} 签名失败:`, e);
                        }
                    } else {
                        // 未签署时留白，不显示「(未签署)」占位文字
                    }
                });

                this.currentY = startY + 30;
            }

            /**
             * 渲染报告头部
             * @private
             */
            _renderHeader() {
                const pageWidth = this.pdf.internal.pageSize.getWidth();

                this.pdf.setFontSize(18);
                this.pdf.text('荧光原位杂交(FISH)检测报告', pageWidth / 2, 20, {
                    align: 'center',
                });

                this.pdf.setFontSize(14);
                this.pdf.text('成都理工大学', pageWidth / 2, 30, {
                    align: 'center',
                });
                this.pdf.text('AI细胞检测中心', pageWidth / 2, 40, {
                    align: 'center',
                });

                this.currentY = 50;
            }

            /**
             * 渲染患者信息
             * @private
             * @param {Object} patientInfo - 患者信息对象
             */
            _renderPatientInfo(patientInfo) {
                const info = patientInfo || {};

                this.pdf.setFontSize(this.baseFontSize + 2);
                this.pdf.text(
                    '姓名: ' + (info.name || '张三'),
                    10,
                    this.currentY
                );
                this.currentY += 10;

                this.pdf.text(
                    '标本类型: ' + (info.specimenType || '细胞切片'),
                    10,
                    this.currentY
                );
                this.currentY += 10;

                this.pdf.text(
                    '标本编号: ' + (info.specimenId || 'HER2-24-32908'),
                    10,
                    this.currentY
                );
                this.currentY += 10;

                this.pdf.text(
                    '年龄: ' + (info.age || '35岁'),
                    10,
                    this.currentY
                );
                this.currentY += 10;

                this.pdf.text(
                    '住院号: ' + (info.hospitalNumber || ''),
                    10,
                    this.currentY
                );
                this.currentY += 10;

                this.pdf.text(
                    '病理号: ' + (info.pathologyNumber || '202118045'),
                    10,
                    this.currentY
                );
                this.currentY += 10;

                this.pdf.text(
                    '床号: ' + (info.bedNumber || ''),
                    10,
                    this.currentY
                );
                this.currentY += 10;

                this.pdf.text(
                    '送检账号: ' + (info.doctor || 'xxx'),
                    10,
                    this.currentY
                );
                this.currentY += 10;

                this.pdf.text(
                    '性别: ' + (info.gender || '女'),
                    10,
                    this.currentY
                );
                this.currentY += 10;

                this.pdf.text(
                    '送检日期: ' +
                        (info.submitDate ||
                            new Date().toLocaleDateString('zh-CN')),
                    10,
                    this.currentY
                );
                this.currentY += 20;
            }

            /**
             * 渲染检测结果
             * @private
             * @param {string} probeName - 探针名称
             * @param {Array} regions - 区域数据
             */
            _renderTestResults(probeName, regions) {
                this.pdf.setFontSize(this.baseFontSize + 2);
                this.pdf.text('一、检测结果：', 10, this.currentY);
                this.currentY += 10;

                this.pdf.setFontSize(this.baseFontSize);
                this.pdf.text(
                    '包含100个细胞的随机连续区域荧光点计数情况(这里最多展示前5种):',
                    10,
                    this.currentY
                );
                this.currentY += 15;

                // 收集所有标签
                const allLabels = [];
                regions.forEach((region) => {
                    if (region.cellLabels) {
                        region.cellLabels.forEach((label) => {
                            allLabels.push(label.labelName);
                        });
                    }
                });

                // 计算细胞统计
                const cellStats = this._calculateCellStats(allLabels);

                // 渲染细胞统计表格
                this._renderCellStatsTable(cellStats);

                // 渲染区域详细信息
                this.currentY += 20;
                this._renderRegionDetails(probeName, regions);
            }

            /**
             * 计算细胞统计信息
             * @private
             * @param {Array} labels - 标签数组
             * @returns {Object} 细胞统计信息
             */
            _calculateCellStats(labels) {
                const cellStats = {
                    totalCells: labels.reduce((sum, label) => {
                        const match = label.match(/共(\d+)个细胞/);
                        return sum + (match ? parseInt(match[1]) : 0);
                    }, 0),
                    cellGroups: labels.reduce((groups, label) => {
                        const cellMatch = label.match(/共(\d+)个细胞/);
                        const redMatch = label.match(/(\d+)红点/);
                        const greenMatch = label.match(/(\d+)绿点/);
                        const yellowMatch = label.match(/(\d+)黄点/);

                        if (cellMatch) {
                            const cellCount = parseInt(cellMatch[1]);
                            const redCount = redMatch
                                ? parseInt(redMatch[1])
                                : 0;
                            const greenCount = greenMatch
                                ? parseInt(greenMatch[1])
                                : 0;
                            const yellowCount = yellowMatch
                                ? parseInt(yellowMatch[1])
                                : 0;

                            const key = `${(redCount / cellCount).toFixed(
                                2
                            )}红${(greenCount / cellCount).toFixed(2)}绿${(
                                yellowCount / cellCount
                            ).toFixed(2)}黄`;
                            groups[key] = (groups[key] || 0) + cellCount;
                        }
                        return groups;
                    }, {}),
                };

                return cellStats;
            }

            /**
             * 渲染细胞统计表格
             * @private
             * @param {Object} cellStats - 细胞统计信息
             */
            _renderCellStatsTable(cellStats) {
                const tableX = 10;
                const tableY = this.currentY;
                const colWidths = [60, 40, 40];
                const rowHeight = 10;

                // 表头
                this.pdf.setFontSize(this.baseFontSize);
                this.pdf.setFont('hei', 'normal');
                this.pdf.text('细胞类型', tableX, tableY);
                this.pdf.text('细胞数量', tableX + colWidths[0], tableY);
                this.pdf.text(
                    '占比(%)',
                    tableX + colWidths[0] + colWidths[1],
                    tableY
                );
                this.pdf.setFont('hei', 'normal');
                this.currentY += rowHeight;

                // 表格内容（最多显示5种）
                let count = 0;
                for (const [cellType, cellCount] of Object.entries(
                    cellStats.cellGroups
                )) {
                    if (count >= 5) break;

                    const percentage = (
                        (cellCount / cellStats.totalCells) *
                        100
                    ).toFixed(2);

                    this.pdf.text(cellType, tableX, this.currentY);
                    this.pdf.text(
                        cellCount.toString(),
                        tableX + colWidths[0],
                        this.currentY
                    );
                    this.pdf.text(
                        percentage,
                        tableX + colWidths[0] + colWidths[1],
                        this.currentY
                    );

                    this.currentY += rowHeight;
                    count++;
                }

                // 总计
                this.pdf.setFont('hei', 'normal');
                this.pdf.text('总计', tableX, this.currentY);
                this.pdf.text(
                    cellStats.totalCells.toString(),
                    tableX + colWidths[0],
                    this.currentY
                );
                this.pdf.text(
                    '100.00',
                    tableX + colWidths[0] + colWidths[1],
                    this.currentY
                );
                this.pdf.setFont('hei', 'normal');
            }

            /**
             * 渲染区域详细信息
             * @private
             * @param {string} probeName - 探针名称
             * @param {Array} regions - 区域数据
             */
            _renderRegionDetails(probeName, regions) {
                this.pdf.setFontSize(this.baseFontSize + 2);
                this.pdf.text('二、区域详细信息：', 10, this.currentY);
                this.currentY += 15;

                this.pdf.setFontSize(this.baseFontSize);
                this.pdf.text(
                    `探针: ${probeName || '未选择'}`,
                    10,
                    this.currentY
                );
                this.currentY += 10;

                regions.forEach((region, index) => {
                    // 检查是否需要换页
                    if (this.currentY > 250) {
                        this.pdf.addPage();
                        this.currentY = 20;
                    }

                    // 区域名称
                    this.pdf.setFontSize(12);
                    this.pdf.setTextColor(0, 0, 0);
                    this.pdf.text(
                        `${index + 1}. ${region.labelName}`,
                        10,
                        this.currentY
                    );
                    this.currentY += 10;

                    // 细胞数量
                    this.pdf.setFontSize(10);
                    this.pdf.text(
                        `细胞数量: ${region.cellCount}`,
                        15,
                        this.currentY
                    );
                    this.currentY += 7;

                    // 荧光点统计
                    if (region.cellStats) {
                        this.pdf.text(
                            `红点总数: ${region.cellStats.redPoints} | 绿点总数: ${region.cellStats.greenPoints} | 黄点总数: ${region.cellStats.yellowPoints}`,
                            15,
                            this.currentY
                        );
                        this.currentY += 7;
                    }

                    // 验证结果
                    if (region.validationResult) {
                        const { isValid, message, expectedSignal } =
                            region.validationResult;

                        if (isValid) {
                            this.pdf.setTextColor(103, 194, 58);
                        } else {
                            this.pdf.setTextColor(245, 108, 108);
                        }

                        this.pdf.text(
                            `验证结果: ${message}`,
                            15,
                            this.currentY
                        );
                        this.currentY += 7;

                        if (expectedSignal) {
                            this.pdf.setTextColor(0, 0, 0);
                            this.pdf.text(
                                `预期信号: ${expectedSignal}`,
                                15,
                                this.currentY
                            );
                            this.currentY += 7;
                        }
                    }

                    // 区域之间的间距
                    this.currentY += 10;
                });
            }

            /**
             * 渲染区域缩略图（放在报告底部）
             * @private
             * @param {Array<{regionId:number,labelName:string,dataUrl:string|null}>} regionThumbnails
             */
            _renderRegionThumbnails(regionThumbnails = []) {
                const thumbs = (regionThumbnails || []).filter(
                    (t) => t && t.dataUrl
                );
                if (!thumbs.length) return;

                const pageW = this.pdf.internal.pageSize.getWidth();
                const pageH = this.pdf.internal.pageSize.getHeight();
                const marginX = 10;
                const marginBottom = 12;
                const gapX = 6;
                const gapY = 10;
                const thumbW = 55; // mm（固定大小，图片内部已等比缩放）
                const thumbH = 40; // mm
                const titleH = 10;
                const labelH = 6;
                const perRowH = labelH + 4 + thumbH; // 名称 + 间距 + 图片

                const cols = Math.max(
                    1,
                    Math.floor(
                        (pageW - marginX * 2 + gapX) / (thumbW + gapX)
                    )
                );
                const rows = Math.ceil(thumbs.length / cols);
                const blockH = titleH + rows * perRowH + (rows - 1) * gapY;

                // 先尽量紧跟正文；若空间不足，再考虑贴底或分页
                const gapAfterContent = 6;
                const minYStart = this.currentY + gapAfterContent;
                // const bottomYStart = pageH - marginBottom - blockH;

                // 放不下就分页
                if (minYStart + blockH > pageH - marginBottom) {
                    this.pdf.addPage();
                    this.currentY = 20;
                }

                // 若能放下：默认紧跟正文；只有当下方剩余空间很小(接近贴底)才贴底
                const minYStart2 = this.currentY + gapAfterContent;
                const bottomYStart2 = pageH - marginBottom - blockH;
                const slack = bottomYStart2 - minYStart2;
                const bottomAlignThreshold = 12; // 允许的“空隙”，超过就不贴底
                const yStart =
                    slack >= 0 && slack <= bottomAlignThreshold
                        ? bottomYStart2
                        : minYStart2;

                this.pdf.setFontSize(this.baseFontSize + 2);
                this.pdf.setTextColor(0, 0, 0);
                this.pdf.text('三、区域缩略图：', 10, yStart);

                let idx = 0;
                for (let r = 0; r < rows; r++) {
                    for (let c = 0; c < cols; c++) {
                        const t = thumbs[idx++];
                        if (!t) break;

                        const x = marginX + c * (thumbW + gapX);
                        const y = yStart + titleH + r * (perRowH + gapY);

                        this.pdf.setFontSize(this.baseFontSize);
                        this.pdf.setTextColor(0, 0, 0);
                        const name = t.labelName || `区域 ${t.regionId}`;
                        this.pdf.text(name, x, y);

                        const imgY = y + 4;
                        try {
                            const isPng =
                                typeof t.dataUrl === 'string' &&
                                t.dataUrl.startsWith('data:image/png');
                            this.pdf.addImage(
                                t.dataUrl,
                                isPng ? 'PNG' : 'JPEG',
                                x,
                                imgY,
                                thumbW,
                                thumbH
                            );
                        } catch (e) {
                            this.pdf.setTextColor(245, 108, 108);
                            this.pdf.text('图片插入失败', x, imgY + 10);
                        }
                    }
                }

                // 更新 currentY，避免后续内容覆盖（通常这里已经是最后一段了）
                this.currentY = Math.max(this.currentY, yStart + blockH);
            }
        }

        /**
         * 获取 area(区域) 的缩略图（注意不是 draw）
         * @param {Array<{id:number,labelName:string}>} selectedRegions
         * @returns {Promise<Array<{regionId:number,labelName:string,dataUrl:string|null}>>}
         */
        const getAreaRegionThumbnails = async (selectedRegions) => {
            const mapViewer = store.getters['filter/getMapViewer'];
            const areaCtrl = store.state.areaShape?.shapeDrawController;
            const drawCtrl = store.state.drawShape?.shapeDrawController;
            if (!mapViewer || !areaCtrl) return [];

            const jobs = selectedRegions.map((region) => {
                const feature = areaCtrl.getFeatureById(region.id);
                const geom = feature?.getGeometry?.();
                const extent = geom?.getExtent?.();
                if (!extent) {
                    return {
                        regionId: region.id,
                        labelName: region.labelName,
                        extent: null,
                        overlayFeatures: [],
                    };
                }
                const cells =
                    drawCtrl?.getAllCells?.()?.filter(
                        (cell) => cell.get('regionId') === region.id
                    ) || [];
                return {
                    regionId: region.id,
                    labelName: region.labelName,
                    extent,
                    overlayFeatures: [feature, ...cells].filter(Boolean),
                };
            });

            const emptyDataUrls = jobs.map(() => null);

            // 批量离屏截图：复用同一地图/瓦片缓存。线上瓦片偶发加载卡住时，不阻塞 PDF 生成。
            const capturePromise = mapViewer.captureExtentsBatch(
                jobs.map((j) => ({
                    extent: j.extent,
                    overlayFeatures: j.overlayFeatures,
                })),
                {
                    maxWidth: 420,
                    maxHeight: 300,
                    type: 'image/jpeg',
                    quality: 0.85,
                    fitPaddingPx: 20,
                }
            );
            const timeoutPromise = new Promise((resolve) => {
                window.setTimeout(() => {
                    console.warn('区域缩略图生成超时，跳过缩略图继续生成 PDF');
                    resolve(emptyDataUrls);
                }, 8000);
            });
            const dataUrls = await Promise.race([
                capturePromise.catch((error) => {
                    console.warn('区域缩略图生成失败，跳过缩略图继续生成 PDF:', error);
                    return emptyDataUrls;
                }),
                timeoutPromise,
            ]);

            return jobs.map((job, idx) => ({
                regionId: job.regionId,
                labelName: job.labelName,
                dataUrl: dataUrls[idx] || null,
            }));
        };

        /**
         * 导出处理
         * @description 生成PDF文档并导出
         */
        const handleExport = async () => {
            try {
                let pdf;

                if (previewPdfUrl.value) {
                    // 如果已经生成了预览PDF，直接使用它
                    const response = await fetch(previewPdfUrl.value);
                    const pdfBlob = await response.blob();

                    // 创建临时链接下载PDF
                    const link = document.createElement('a');
                    link.href = URL.createObjectURL(pdfBlob);
                    link.download = 'FISH检测报告.pdf';
                    link.click();
                    URL.revokeObjectURL(link.href);
                } else {
                    // 如果没有预览，重新生成PDF
                    pdf = new jsPDF({
                        orientation: 'portrait',
                        unit: 'mm',
                        format: 'a4',
                    });

                    // 加载中文字体
                    const fontData = await loadHeiFontData();
                    const base64Font = btoa(
                        new Uint8Array(fontData).reduce(
                            (data, byte) => data + String.fromCharCode(byte),
                            ''
                        )
                    );

                    // 添加中文字体到 PDF
                    pdf.addFileToVFS('hei.ttf', base64Font);
                    pdf.addFont('hei.ttf', 'hei', 'normal');
                    pdf.setFont('hei');

                    // 创建报告生成器实例
                    const reportGenerator = new PDFReportGenerator(pdf);

                    const selectedRegions = regions.value.filter((region) =>
                        checkedRegions.value.includes(region.id)
                    );
                    const regionThumbnails =
                        await getAreaRegionThumbnails(selectedRegions);

                    // 生成报告
                    reportGenerator.generateReport({
                        probeName: selectedProbe.value,
                        regions: selectedRegionsData.value,
                        regionThumbnails,
                        patientInfo: {
                            name: '张三',
                            specimenType: '细胞切片',
                            specimenId: 'HER2-24-32908',
                            age: '35岁',
                            hospitalNumber: '',
                            pathologyNumber: '202118045',
                            department: '',
                            bedNumber: '',
                            doctor: 'xxx',
                            gender: '女',
                            hospital: 'xxx',
                            submitDate: new Date().toLocaleDateString('zh-CN'),
                            contact: 'xxxxxxxxxxx',
                        },
                    });

                    // 保存 PDF
                    pdf.save('FISH检测报告.pdf');
                }

                emit('export', selectedRegionsData.value);
                handleClose();
            } catch (error) {
                console.error('PDF导出失败:', error);
            }
        };

        return {
            dialogVisible,
            regions,
            checkedRegions,
            checkAll,
            isIndeterminate,
            showPreview,
            previewPdfUrl,
            previewFrameSrc,
            isGeneratingPreview,
            isAiAnalyzing,
            aiAnalysis,
            aiRawResponse,
            aiError,
            aiPrompt,
            restoreDefaultAiPrompt,
            setupExpanded,
            isWorkflow,
            dialogWidth,
            selectedRegionsData,
            selectedProbe,
            selectedProbeInfo,
            probes,
            handleCheckAllChange,
            handleCheckedChange,
            handleClose,
            handlePreview,
            handleAiAnalyze,
            handleExport,
        };
    },
};
</script>

<style scoped>
.pdf-export-dialog {
    max-height: min(68vh, 560px);
    overflow-y: auto;
    padding: 2px 6px 0;
}

.pdf-export-dialog.is-previewing {
    max-height: min(72vh, 640px);
}

.export-panel {
    margin-bottom: 14px;
    padding: 14px;
    border: 1px solid #e8ecef;
    border-radius: 10px;
    background: #f8fafb;
}

.setup-summary {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 12px;
    padding: 10px 12px;
    border: 1px solid #e8ecef;
    border-radius: 10px;
    background: #f5f7f8;
}

.setup-summary__text {
    min-width: 0;
    font-size: 13px;
    color: #1f2a30;
    line-height: 1.4;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.setup-summary__sep {
    margin: 0 6px;
    color: #94a3b8;
}

.setup-summary__edit {
    flex-shrink: 0;
    border: none;
    background: transparent;
    color: #0f766e;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    padding: 0;
}

.setup-summary__edit:hover {
    text-decoration: underline;
}

.panel-heading {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 10px;
}

.panel-title {
    font-size: 14px;
    font-weight: 600;
    color: #1f2a30;
}

.panel-subtitle,
.selected-count {
    font-size: 12px;
    color: #5b6b73;
}

.probe-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 150px;
    gap: 10px;
    align-items: center;
}

.probe-meta {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    min-height: 32px;
    padding: 0 10px;
    border-radius: 8px;
    background: #ccfbf1;
    color: #0f766e;
    font-size: 12px;
    font-weight: 600;
}

.probe-meta.empty {
    background: #f5f7f8;
    color: #94a3b8;
    font-weight: 400;
}

.ai-panel {
    background: linear-gradient(180deg, #f8fbff 0%, #ffffff 100%);
}

.ai-prompt {
    margin-bottom: 12px;
}

.ai-prompt__heading {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 6px;
}

.ai-prompt__label {
    color: #334155;
    font-size: 13px;
    font-weight: 600;
}

.ai-prompt__hint {
    margin-top: 5px;
    color: #64748b;
    font-size: 12px;
    line-height: 1.5;
}

.ai-error {
    padding: 10px 12px;
    border: 1px solid #fed7aa;
    border-radius: 8px;
    background: #fff7ed;
    color: #c2410c;
    font-size: 13px;
}

.ai-result {
    padding: 12px 14px;
    border: 1px solid #bfdbfe;
    border-radius: 8px;
    background: #eff6ff;
    color: #1e3a8a;
    font-size: 13px;
    line-height: 1.7;
}

.ai-result__title {
    margin-bottom: 4px;
    color: #1e40af;
    font-size: 14px;
    font-weight: 700;
}

.ai-result p {
    margin: 0 0 6px;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
}

.ai-result ul {
    margin: 6px 0 0;
    padding-left: 18px;
}

.ai-result__meta,
.ai-result__suggestions {
    color: #475569;
}

.region-actions {
    display: flex;
    align-items: center;
    gap: 14px;
}

.region-list {
    max-height: 180px;
    overflow-y: auto;
    padding: 0;
}

.region-item {
    margin-bottom: 8px;
    padding: 10px 14px;
    border-radius: 8px;
    transition: all 0.2s ease;
    border: 1px solid #e8ecef;
    display: flex;
    align-items: center;
    justify-content: space-between;
    background: #fff;
}

.region-item:hover {
    background-color: #f5f7f8;
    border-color: #cbd5e1;
}

.region-item .el-checkbox {
    margin-right: 8px;
}

.region-label {
    flex: 1;
    font-weight: 500;
}

.dialog-footer {
    display: flex;
    justify-content: flex-end;
    align-items: center;
    gap: 10px;
    padding-top: 14px;
    border-top: 1px solid #e8ecef;
    margin-top: 10px;
}

.generating-tip {
    margin-right: auto;
    color: #0f766e;
    font-size: 13px;
}

.el-checkbox-group {
    display: flex;
    flex-direction: column;
    gap: 4px;
}

.preview-panel {
    background: #ffffff;
    margin-bottom: 0;
}

.preview-container {
    padding: 0;
    background-color: #f5f7f8;
    border-radius: 8px;
    border: 1px solid #e8ecef;
    overflow: hidden;
}

.pdf-preview-iframe {
    width: 100%;
    height: 360px;
    border: 0;
    background-color: white;
    display: block;
}

.pdf-export-dialog.is-previewing .pdf-preview-iframe {
    height: 340px;
}

.pdf-export-dialog.is-workflow.is-previewing .pdf-preview-iframe {
    height: 300px;
}
</style>
