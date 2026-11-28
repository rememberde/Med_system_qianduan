export const CONFIG = {
    API_BASE: '/api/qptiff_workflow',
    API_AUDIT: '/api/qptiff_audit',
    API_STAT: '/api/qptiff_statistics',
    API_PROBE: '/api/qptiff_probe',
    WEB_UPLOAD: '/web/upload',
    WEB_THUMBNAIL: '/web/thumbnails',
    VIEWER_PATH: '/qptiff_workflow/viewer/',
    ASSET_PATH: '/qptiff_workflow',
};

export const roles = {
    submitter: {
        label: '送检人员',
        mark: '送',
        desc: '填写病历信息，上传样本和附件，提交送检任务。',
        summary: '上传病历、提交送检单并查看进度',
        tasks: [
            ['填写病历信息', '登记患者基础信息和样本编号。'],
            ['上传 qptiff 文件', '上传待处理的 qptiff 文件。'],
            ['提交送检任务', '生成待处理任务，等待医生处理。'],
        ],
    },
    doctor: {
        label: '医生',
        mark: '医',
        desc: '进入切片查看器，完成 qptiff 上传和判读。',
        summary: '接收送检任务，完成细胞处理和结果提交',
        tasks: [
            ['查看待处理任务', '接收送检人员提交的样本和病历信息。'],
            ['处理切片图像', '在切片查看器内完成上传、查看、分割和荧光点检测。'],
            ['提交医生结果', '保存判读结论并转交审核人员。'],
        ],
    },
    reviewer: {
        label: '审核人员',
        mark: '审',
        desc: '审核医生提交的结果，签字后归档到服务器，并可随时回看。',
        summary: '查看医生报告，签字归档后可回看服务器 PDF',
        tasks: [
            ['查看 PDF', '打开医生提交的报告预览。'],
            ['审核签字', '确认无误后上传电子签，报告自动归档到服务器。'],
            ['回看 / 下载', '已归档病例可再次打开预览，也可下载到本地。'],
        ],
    },
    admin: {
        label: '管理员',
        mark: '管',
        desc: '审核 qptiff 多用户系统的注册申请。',
        summary: '审核送检人员、医生和审核人员的注册申请',
        tasks: [
            ['查看注册申请', '查看待审批账号、申请角色和状态。'],
            ['通过或拒绝', '审核后创建正式账号，或拒绝无效申请。'],
            ['维护用户入口', '后续接入用户停用、重置密码和权限调整。'],
        ],
    },
};

export const QPTIFF_CHUNK_SIZE = 2 * 1024 * 1024;
export const signatureStorageKey = 'qptiff.workflow.signatures';

export const globalState = {
    currentUser: null,
    qptiffUploadResult: null,
    qptiffUploadController: null,
    userNotifications: [], // moved from window to state
    probeCatalogCache: null,
    probeCandidateCache: { probe_names: [], probe_types: [] },
    probeSelectedCode: '',
    auditPageState: { page: 1, pages: 0, total: 0 },
    statPageState: { data: null },
    statCaseState: { feature: 'all', page: 1, pages: 0, total: 0 },
    statRequestSeq: 0,
    statResizeHandler: null
};

// UI constants that were global
export const STAT_COLORS = {
    submitted: '#0f766e',
    detected: '#2563eb',
    report_submitted: '#b45309',
    review_archived: '#7c3aed',
};
export const STAT_SIGNAL_COLORS = { red: '#dc2626', green: '#16a34a', yellow: '#eab308' };
export const STAT_CARD_FEATURES = {
    all: '命中病例',
    submitted: '送检',
    detected: '检测完成',
    report_submitted: '提交报告',
    review_archived: '审核归档',
    signals: '信号点数',
};
export const STAT_CASE_STATUS_LABELS = {
    assigned_reviewer: '待审核',
    reviewed: '已归档',
    doctor_done: '医生已完成',
    rejected_to_doctor: '已退回',
    submitted: '已送检',
};
export const AUDIT_PAGE_SIZE = 30;
export const SAMPLE_MEDICAL_PDFS = [
    {
        id: 'clinical_report_1',
        label: '临床病理诊断报告书（示例 1）',
        url: `${CONFIG.ASSET_PATH}/samples/medical_pdf/clinical_report_1.pdf`,
        fileName: '临床病理诊断报告书.pdf',
    },
    {
        id: 'clinical_report_2',
        label: '临床病理诊断报告书（示例 2）',
        url: `${CONFIG.ASSET_PATH}/samples/medical_pdf/clinical_report_2.pdf`,
        fileName: '临床病理诊断报告书1.pdf',
    },
];
export const PROBE_ACTION_LABELS = {
    create: '新建版本',
    enable: '启用',
    disable: '停用',
    disable_auto: '自动停用',
    dict_create: '新增探针',
    dict_update: '修改探针',
};
