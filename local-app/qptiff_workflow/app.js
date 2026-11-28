const roles = {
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

function renderProbeOptions(selectedName = '') {
    return window.renderFishProbeOptions?.(selectedName)
        || '<option value="">请选择探针名称</option>';
}

function getProbePayloadByName(name) {
    return window.getFishProbePayloadByName?.(name)
        || { probeName: name || '', probeType: '', probeNormalSignal: '' };
}

function formatProbeText(data) {
    return window.formatFishProbeText?.(data)
        || (data?.probe_name || data?.probeName || '未填写');
}

const view = document.getElementById('view');
const accountBar = document.getElementById('accountBar');
let currentUser = null;
let qptiffUploadResult = null;
let qptiffUploadController = null;

const QPTIFF_CHUNK_SIZE = 2 * 1024 * 1024;

function setRoute(route) {
    window.location.hash = route;
}

function getRoute() {
    return window.location.hash.replace(/^#\/?/, '') || 'login';
}

function parseRoute(route = getRoute()) {
    if (route.startsWith('review/')) {
        return {
            name: 'review',
            caseId: route.slice('review/'.length),
        };
    }
    return { name: route };
}

function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;',
    }[ch]));
}

/** 库内时间为 UTC；无时区后缀时按 UTC 解析，再显示为中国时区。 */
function formatChinaTime(value) {
    if (!value) return '';
    const raw = String(value).trim();
    const iso = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw) ? raw : `${raw}Z`;
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleString('zh-CN', {
        timeZone: 'Asia/Shanghai',
        hour12: false,
    });
}

async function apiFetch(url, options = {}) {
    const targetUrl = url.startsWith('/') ? url : '/' + url;
    const response = await fetch(targetUrl, {
        credentials: 'same-origin',
        headers: {
            ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
            ...(options.headers || {}),
        },
        ...options,
    });
    const text = await response.text();
    const data = text ? JSON.parse(text) : {};
    if (!response.ok) {
        if (response.status === 401) {
            const isLoginRequest = new URL(targetUrl, location.origin).pathname === '/api/qptiff_workflow/login';
            if (isLoginRequest) {
                throw new Error(data.error || data.message || '用户名、密码或角色不正确');
            }
            currentUser = null;
            updateAccountBar();
            if (!location.hash.includes('login')) {
                setRoute('login');
                render();
            }
            throw new Error('登录已过期，请重新登录');
        }
        throw new Error(data.error || data.message || '请求失败');
    }
    return data;
}

async function loadCurrentUser() {
    try {
        currentUser = await apiFetch('/api/qptiff_workflow/me');
    } catch (error) {
        currentUser = null;
    }
}

async function updateAccountBar() {
    if (!currentUser) {
        accountBar.innerHTML = '';
        return;
    }

    const showNotifications = currentUser.role === 'doctor' || currentUser.role === 'reviewer';
    let notifHtml = '';
    if (showNotifications) {
        let unreadCount = 0;
        try {
            const notifRes = await apiFetch('/api/qptiff_workflow/notifications');
            unreadCount = notifRes.unread_count || 0;
            window.userNotifications = notifRes.notifications || [];
        } catch (e) {
            console.warn('读取通知失败:', e);
            window.userNotifications = [];
        }
        const badgeHtml = unreadCount > 0 ? `<span class="notif-badge">${unreadCount > 99 ? '99+' : unreadCount}</span>` : '';
        notifHtml = `
            <div class="notif-wrap">
                <button type="button" class="notif-bell-btn" data-toggle-notif aria-label="消息通知" title="消息">
                    <svg class="notif-bell-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                        <path d="M12 22a2.2 2.2 0 0 0 2.2-2.2h-4.4A2.2 2.2 0 0 0 12 22Zm7-6.2V11a7 7 0 1 0-14 0v4.8L3 17.8V19h18v-1.2l-2-1.8Z"/>
                    </svg>
                    ${badgeHtml}
                </button>
                <div id="notifDropdown" class="notif-dropdown hidden"></div>
            </div>
        `;
    } else {
        window.userNotifications = [];
    }

    accountBar.innerHTML = `
        ${notifHtml}
        <span class="account-pill">${currentUser.role_label} · ${currentUser.username}</span>
        <button type="button" data-logout>退出登录</button>
    `;

    accountBar.querySelector('[data-logout]').addEventListener('click', async () => {
        await apiFetch('/api/qptiff_workflow/logout', { method: 'POST', body: '{}' });
        currentUser = null;
        setRoute('login');
        render();
    });

    if (!showNotifications) return;

    const notifBtn = accountBar.querySelector('[data-toggle-notif]');
    const notifDropdown = accountBar.querySelector('#notifDropdown');
    notifBtn?.addEventListener('click', (event) => {
        event.stopPropagation();
        notifDropdown.classList.toggle('hidden');
        if (!notifDropdown.classList.contains('hidden')) {
            renderNotificationDropdown(notifDropdown);
        }
    });
    if (!window.__notifOutsideBound) {
        window.__notifOutsideBound = true;
        document.addEventListener('click', (event) => {
            const wrap = document.querySelector('.notif-wrap');
            const dropdown = document.getElementById('notifDropdown');
            if (!wrap || !dropdown || dropdown.classList.contains('hidden')) return;
            if (!wrap.contains(event.target)) {
                dropdown.classList.add('hidden');
            }
        });
    }
}

function renderNotificationDropdown(container) {
    const notifications = window.userNotifications || [];
    if (!notifications.length) {
        container.innerHTML = `
            <div class="notif-dropdown__head">消息通知</div>
            <div class="notif-dropdown__empty">暂无消息通知</div>
        `;
        return;
    }
    container.innerHTML = `
        <div class="notif-dropdown__head">
            <strong>消息通知 (${notifications.length})</strong>
            <button type="button" class="notif-mark-all" data-mark-all-read>全部标为已读</button>
        </div>
        <div class="notif-list">
            ${notifications.map(item => `
                <div class="notif-item${item.is_read ? '' : ' is-unread'}" data-case-id="${item.case_id}">
                    <div class="notif-item__title${item.type === 'rejected' ? ' is-rejected' : ''}">${escapeHtml(item.title)}</div>
                    <div class="notif-item__msg">${escapeHtml(item.message)}</div>
                    <div class="notif-item__time">${formatChinaTime(item.created_at)}</div>
                </div>
            `).join('')}
        </div>
    `;

    container.querySelector('[data-mark-all-read]')?.addEventListener('click', async () => {
        try {
            await apiFetch('/api/qptiff_workflow/notifications/read_all', { method: 'POST', body: '{}' });
            window.userNotifications.forEach(n => n.is_read = true);
            updateAccountBar();
        } catch (e) {
            console.error(e);
        }
    });

    container.querySelectorAll('.notif-item').forEach(el => {
        el.addEventListener('click', async () => {
            const caseId = el.dataset.caseId;
            if (caseId) {
                if (currentUser?.role === 'reviewer') {
                    setRoute(`review/${caseId}`);
                    render();
                } else if (currentUser?.role === 'doctor') {
                    window.location.assign(`/qptiff_workflow/viewer/?case_id=${encodeURIComponent(caseId)}`);
                }
            }
        });
    });
}

function renderLogin() {
    updateAccountBar();
    view.innerHTML = `
        <section class="panel auth-panel auth-panel--solo">
            <form class="auth-card" data-login-form>
                <h3>账号登录</h3>
                <label>用户名<input name="username" autocomplete="username" required></label>
                <label>密码<input name="password" type="password" autocomplete="current-password" required></label>
                <fieldset class="role-fieldset">
                    <legend>角色</legend>
                    <div class="role-seg" role="radiogroup" aria-label="角色">
                        <label class="role-seg__item">
                            <input type="radio" name="role" value="submitter" required checked>
                            <span>送检人员</span>
                        </label>
                        <label class="role-seg__item">
                            <input type="radio" name="role" value="doctor">
                            <span>医生</span>
                        </label>
                        <label class="role-seg__item">
                            <input type="radio" name="role" value="reviewer">
                            <span>审核人员</span>
                        </label>
                        <label class="role-seg__item">
                            <input type="radio" name="role" value="admin">
                            <span>管理员</span>
                        </label>
                    </div>
                </fieldset>
                <div id="authMessage" class="recognize-status hidden" hidden></div>
                <div class="actions auth-actions">
                    <button class="primary auth-submit" type="submit">登录</button>
                    <button type="button" class="auth-link" data-route="register">申请账号</button>
                </div>
            </form>
        </section>
    `;
    bindRouteActions();
    view.querySelector('[data-login-form]').addEventListener('submit', handleLogin);
}

async function handleLogin(event) {
    event.preventDefault();
    const message = document.getElementById('authMessage');
    const formData = new FormData(event.currentTarget);
    try {
        currentUser = await apiFetch('/api/qptiff_workflow/login', {
            method: 'POST',
            body: JSON.stringify(Object.fromEntries(formData.entries())),
        });
        setRoute(currentUser.role);
        render();
    } catch (error) {
        if (message) {
            message.hidden = false;
            message.textContent = error.message;
            message.className = 'recognize-status warning';
        }
    }
}

function renderRegister() {
    updateAccountBar();
    view.innerHTML = `
        <section class="panel auth-panel auth-panel--solo">
            <form class="auth-card" data-register-form>
                <h3>注册申请</h3>
                <label>用户名<input name="username" autocomplete="username" required></label>
                <label>密码<input name="password" type="password" autocomplete="new-password" required></label>
                <fieldset class="role-fieldset">
                    <legend>申请角色</legend>
                    <div class="role-seg" role="radiogroup" aria-label="申请角色">
                        <label class="role-seg__item">
                            <input type="radio" name="role" value="submitter" required checked>
                            <span>送检人员</span>
                        </label>
                        <label class="role-seg__item">
                            <input type="radio" name="role" value="doctor">
                            <span>医生</span>
                        </label>
                        <label class="role-seg__item">
                            <input type="radio" name="role" value="reviewer">
                            <span>审核人员</span>
                        </label>
                    </div>
                </fieldset>
                <div id="registerMessage" class="recognize-status">用户名 3-30 位；密码至少 8 位，包含字母和数字或下划线。</div>
                <div class="actions auth-actions">
                    <button class="primary auth-submit" type="submit">提交申请</button>
                    <button type="button" class="auth-link" data-route="login">返回登录</button>
                </div>
            </form>
        </section>
    `;
    bindRouteActions();
    view.querySelector('[data-register-form]').addEventListener('submit', handleRegister);
}

async function handleRegister(event) {
    event.preventDefault();
    const message = document.getElementById('registerMessage');
    const formData = new FormData(event.currentTarget);
    try {
        const result = await apiFetch('/api/qptiff_workflow/register', {
            method: 'POST',
            body: JSON.stringify(Object.fromEntries(formData.entries())),
        });
        message.textContent = result.message;
        message.className = 'recognize-status success';
    } catch (error) {
        message.textContent = error.message;
        message.className = 'recognize-status warning';
    }
}

function ensureLogin() {
    if (!currentUser) {
        renderLogin();
        return false;
    }
    return true;
}

function renderSubmitter(role) {
    if (!ensureLogin()) return;
    qptiffUploadResult = null;
    if (qptiffUploadController) {
        qptiffUploadController.abort();
        qptiffUploadController = null;
    }
    view.innerHTML = `
        <section class="panel">
            ${renderWorkspaceHeader(role)}
            <div class="submitter-layout compact">
                <div class="case-panel">
                    <section class="upload-strip">
                        <div>
                            <h3>PDF 病历识别</h3>
                            <div id="selectedPdfName" class="selected-file">尚未选择 PDF 文件</div>
                        </div>
                        <div class="upload-actions">
                            <label class="file-button" data-pdf-picker>选择 PDF<input id="medicalPdf" type="file" accept=".pdf,application/pdf"></label>
                            <button type="button" class="sample-file-btn sample-file-btn--inline" data-use-sample-pdf>使用示例病历</button>
                            <button class="primary hidden" type="button" data-recognize-pdf>识别并填入</button>
                        </div>
                    </section>
                    <div id="samplePdfDialog" class="sample-dialog hidden" hidden>
                        <div class="sample-dialog__panel" role="dialog" aria-label="选择示例病历">
                            <div class="sample-dialog__head">
                                <strong>选择示例病历 PDF</strong>
                                <button type="button" class="sample-dialog__close" data-close-sample-pdf-dialog aria-label="关闭">×</button>
                            </div>
                            <p class="muted sample-dialog__hint">可直接选用项目内置示例病历，无需本地 PDF。</p>
                            <div id="samplePdfList" class="sample-pdf-list"></div>
                        </div>
                    </div>
                    <div id="recognizeStatus" class="recognize-status hidden"></div>
                    <section class="form-section">
                        <div class="section-title">
                            <div><h3>病历信息</h3></div>
                            <button type="button" data-clear-form>清空表单</button>
                        </div>
                        <div class="form-grid">
                            <label>病理号<input id="pathologyNo" placeholder="请输入病理号"></label>
                            <label>患者姓名<input id="patientName" placeholder="请输入患者姓名"></label>
                            <label>性别<input id="gender" placeholder="男 / 女"></label>
                            <label>年龄<input id="age" placeholder="请输入年龄"></label>
                            <label>门诊号<input id="outpatientNo" placeholder="请输入门诊号"></label>
                            <label>床号<input id="bedNo" placeholder="请输入床号"></label>
                            <label>样本编号<input id="sampleId" placeholder="默认使用病理号"></label>
                            <label>送检账号
                                <input id="submitDoctorDisplay" type="text" readonly>
                            </label>
                            <label>分配医生
                                <select id="assignedDoctorUsername">
                                    <option value="">加载中...</option>
                                </select>
                            </label>
                            <label>探针名称
                                <select id="probeName">
                                    ${renderProbeOptions()}
                                </select>
                            </label>
                        </div>
                    </section>
                    <section class="form-section">
                        <div class="section-title"><div><h3>样本文件</h3></div></div>
                        <div class="upload-card-grid">
                            <div class="qptiff-upload-block">
                                <label class="qptiff-dropzone" data-qptiff-dropzone>
                                    <input id="qptiffFile" type="file" accept=".qptiff,.tif,.tiff">
                                    <span class="upload-icon">⬆</span>
                                    <strong>点击或拖拽 <b>.qptiff</b> 文件到此处</strong>
                                    <em id="qptiffFileName">尚未选择文件</em>
                                    <div id="qptiffProgress" class="upload-progress hidden">
                                        <div class="upload-progress-head">
                                            <span id="qptiffProgressPercent">0%</span>
                                            <span id="qptiffProgressStage">等待选择文件</span>
                                        </div>
                                        <div class="upload-progress-track">
                                            <span id="qptiffProgressBar"></span>
                                        </div>
                                    </div>
                                </label>
                                <button type="button" class="sample-file-btn" data-use-sample-qptiff>
                                    使用示例文件
                                </button>
                            </div>
                            <label class="upload-card">
                                <input id="signatureFile" type="file" accept=".png,.jpg,.jpeg">
                                <span class="upload-icon">签</span>
                                <strong>上传电子签名</strong>
                                <em id="signatureFileName">支持 PNG / JPG</em>
                            </label>
                        </div>
                    </section>
                    <div id="sampleFileDialog" class="sample-dialog hidden" hidden>
                        <div class="sample-dialog__panel" role="dialog" aria-label="选择示例文件">
                            <div class="sample-dialog__head">
                                <strong>选择示例文件</strong>
                                <button type="button" class="sample-dialog__close" data-close-sample-dialog aria-label="关闭">×</button>
                            </div>
                            <p class="muted sample-dialog__hint">与查看器共用已上传切片；没有本地 .qptiff 时可直接选用。</p>
                            <div id="sampleFileList" class="sample-file-list">正在加载...</div>
                        </div>
                    </div>
                    <div id="submitProgress" class="submit-progress hidden">
                        <div class="upload-progress-head">
                            <span id="submitProgressPercent">0%</span>
                            <span id="submitProgressStage">等待提交</span>
                        </div>
                        <div class="upload-progress-track">
                            <span id="submitProgressBar"></span>
                        </div>
                    </div>
                    <div class="actions sticky-actions">
                        <button class="primary" type="button" data-submit-case>提交送检</button>
                    </div>
                </div>
            </div>
        </section>
    `;
    const submitterDisplay = document.getElementById('submitDoctorDisplay');
    if (submitterDisplay) {
        submitterDisplay.value = currentUser?.username || '';
    }
    bindSubmitterActions();
    loadAssignedDoctorOptions();
}

function renderDoctor() {
    if (!ensureLogin()) return;
    renderCaseListWorkspace('doctor', '医生病例列表', '进入查看器', 'assignedDoctor');
}

function renderReviewer(role) {
    if (!ensureLogin()) return;
    renderCaseListWorkspace('reviewer', '审核病例列表', '进入审核页', 'assignedReviewer', {
        hideTasks: true,
    });
}

async function renderReviewerCase(caseId) {
    if (!ensureLogin()) return;
    view.innerHTML = `
        <section class="panel">
            ${renderWorkspaceHeader(roles.reviewer)}
            <div class="review-board">
                <div class="review-board__head">
                    <div>
                        <h2 id="reviewPageTitle">审核 PDF</h2>
                        <p id="reviewPageSubtitle" class="muted">核对报告后上传签名并归档。</p>
                    </div>
                    <div class="actions">
                        <button type="button" data-back-review>返回列表</button>
                        <button type="button" class="primary" data-refresh-review>刷新预览</button>
                        <button type="button" class="btn-danger" data-reject-review>退回修改</button>
                        <button type="button" data-download-review>下载 PDF</button>
                    </div>
                </div>
                <div id="reviewCaseState" class="recognize-status loading">正在加载病例信息...</div>
                <div class="task-card review-meta-card">
                    <div class="section-title">
                        <div><h3>病例摘要</h3></div>
                    </div>
                    <div id="reviewCaseSummary" class="review-summary"></div>
                    <div class="review-signoff">
                        <div class="review-signature-row">
                            <label class="review-signature-drop" for="reviewSignatureFile" id="reviewSignatureDrop">
                                <div id="reviewSignaturePreview" class="review-signature-drop__body"></div>
                                <input id="reviewSignatureFile" type="file" accept=".png,.jpg,.jpeg,image/png,image/jpeg">
                            </label>
                            <button class="review-signature-clear hidden" type="button" data-clear-review-signature>清空</button>
                            <button type="button" class="primary review-archive-btn" data-archive-review>确认归档</button>
                        </div>
                        <div id="reviewSignatureState" class="review-signature-hint" hidden></div>
                    </div>
                </div>
                <div class="task-card review-preview-card">
                    <div class="section-title">
                        <div><h3>PDF 预览</h3></div>
                        <span id="reviewPdfHint" class="muted">服务器归档预览</span>
                    </div>
                    <iframe id="reviewPdfFrame" class="review-pdf-frame" title="审核 PDF 预览"></iframe>
                </div>
            </div>
        </section>
    `;

    const stateNode = document.getElementById('reviewCaseState');
    const summaryNode = document.getElementById('reviewCaseSummary');
    const signatureStateNode = document.getElementById('reviewSignatureState');
    const signaturePreviewNode = document.getElementById('reviewSignaturePreview');
    const pdfFrame = document.getElementById('reviewPdfFrame');
    const signatureInput = document.getElementById('reviewSignatureFile');
    const signatureDrop = document.getElementById('reviewSignatureDrop');
    const clearSignatureBtn = view.querySelector('[data-clear-review-signature]');
    const rejectBtn = view.querySelector('[data-reject-review]');
    const archiveBtn = view.querySelector('[data-archive-review]');
    const titleNode = document.getElementById('reviewPageTitle');
    const subtitleNode = document.getElementById('reviewPageSubtitle');
    const pdfHintNode = document.getElementById('reviewPdfHint');
    let caseData = null;

    const isArchived = () => caseData?.status === 'reviewed';
    const hasReviewerSignature = () => {
        const sig = caseData?.signatures?.reviewer;
        return !!(sig?.dataUrl || sig?.filePath);
    };

    const setSignatureHint = (text, type = '') => {
        if (!signatureStateNode) return;
        if (!text) {
            signatureStateNode.hidden = true;
            signatureStateNode.textContent = '';
            signatureStateNode.className = 'review-signature-hint';
            return;
        }
        signatureStateNode.hidden = false;
        signatureStateNode.textContent = text;
        signatureStateNode.className = `review-signature-hint${type ? ` is-${type}` : ''}`;
    };

    const syncArchiveUi = () => {
        const archived = isArchived();
        const signed = hasReviewerSignature();
        if (titleNode) titleNode.textContent = archived ? '归档 PDF' : '审核 PDF';
        if (subtitleNode) {
            subtitleNode.textContent = archived
                ? '已归档，可预览或下载服务器 PDF。'
                : '核对报告后上传签名并归档。';
        }
        if (pdfHintNode) {
            pdfHintNode.textContent = archived ? '已归档' : '预览';
        }
        if (rejectBtn) rejectBtn.classList.toggle('hidden', archived);
        if (archiveBtn) {
            archiveBtn.classList.toggle('hidden', archived);
            archiveBtn.disabled = !signed;
            archiveBtn.textContent = '确认归档';
        }
        if (signatureDrop) {
            signatureDrop.classList.toggle('is-readonly', archived);
            if (archived) signatureDrop.removeAttribute('for');
            else signatureDrop.setAttribute('for', 'reviewSignatureFile');
        }
        if (signatureInput) signatureInput.disabled = archived;
        if (clearSignatureBtn) {
            clearSignatureBtn.classList.toggle('hidden', archived || !signed);
        }
    };

    const renderSignaturePreview = (reviewerSignature) => {
        if (reviewerSignature?.dataUrl) {
            signaturePreviewNode.innerHTML = `
                <img src="${reviewerSignature.dataUrl}" alt="审核人员电子签名">
            `;
            if (!isArchived()) clearSignatureBtn?.classList.remove('hidden');
            setSignatureHint(isArchived() ? '已归档' : '');
        } else {
            signaturePreviewNode.innerHTML =
                '<span class="review-signature-drop__placeholder">上传审核签名</span>';
            clearSignatureBtn?.classList.add('hidden');
            setSignatureHint('');
        }
        syncArchiveUi();
    };

    const statusLabel = (status) => {
        const map = {
            assigned_reviewer: '待审核',
            reviewed: '已归档',
            doctor_done: '医生已完成',
            rejected_to_doctor: '已退回',
            submitted: '已送检',
        };
        return map[status] || status || 'unknown';
    };

    const renderSummary = (data) => {
        const signatures = data.signatures || {};
        const lines = [
            ['病例编号', data.case_id],
            ['患者姓名', data.patient_name || '未填写'],
            ['病理号', data.pathology_no || '未填写'],
            ['探针名称', formatProbeText(data)],
            ['送检账号', data.submitter_username || data.submit_doctor || '未填写'],
            ['分配医生', data.assigned_doctor_username || '未填写'],
            ['审核人员', data.assigned_reviewer_username || '未分配'],
            ['当前状态', statusLabel(data.status)],
            ['归档 PDF', data.status === 'reviewed' ? '服务器已保存' : (data.workflow_pdf_path ? '待确认归档' : '尚未生成')],
        ];
        summaryNode.innerHTML = lines
            .map(
                ([label, value]) => `
                <div class="review-summary__item">
                    <span class="review-summary__label">${escapeHtml(label)}</span>
                    <span class="review-summary__value">${escapeHtml(value)}</span>
                </div>
            `
            )
            .join('');

        renderSignaturePreview(signatures.reviewer);
    };

    const refreshPreview = () => {
        if (!caseData) return;
        pdfFrame.src = `/api/qptiff_workflow/cases/${encodeURIComponent(
            caseId
        )}/report.pdf?ts=${Date.now()}#toolbar=0&navpanes=0&view=FitH`;
    };

    const loadCase = async () => {
        stateNode.textContent = '正在加载病例信息...';
        stateNode.className = 'recognize-status loading';
        try {
            caseData = await apiFetch(
                `/api/qptiff_workflow/cases/${encodeURIComponent(caseId)}`
            );
            renderSummary(caseData);
            syncArchiveUi();
            stateNode.textContent = isArchived()
                ? `病例 #${caseData.case_id} 已归档。`
                : `病例 #${caseData.case_id} 已加载。`;
            stateNode.className = 'recognize-status success';
            refreshPreview();
        } catch (error) {
            stateNode.textContent = error.message || '病例加载失败';
            stateNode.className = 'recognize-status warning';
        }
    };

    view.querySelector('[data-back-review]').addEventListener('click', () => {
        setRoute('reviewer');
        render();
    });
    view.querySelector('[data-refresh-review]').addEventListener('click', refreshPreview);
    view.querySelector('[data-download-review]').addEventListener('click', () => {
        window.open(
            `/api/qptiff_workflow/cases/${encodeURIComponent(caseId)}/report.pdf?download=1`,
            '_blank'
        );
    });
    rejectBtn?.addEventListener('click', async () => {
        if (isArchived()) {
            alert('已归档病例不可退回。');
            return;
        }
        const reason = prompt('请输入退回给医生的修改原因（必填）：');
        if (reason === null) return;
        const trimmed = (reason || '').trim();
        if (!trimmed) {
            alert('退回原因不能为空！');
            return;
        }
        try {
            await apiFetch(
                `/api/qptiff_workflow/cases/${encodeURIComponent(caseId)}/reject_to_doctor`,
                {
                    method: 'POST',
                    body: JSON.stringify({ reject_reason: trimmed }),
                }
            );
            alert('已成功将病例退回给医生修改！');
            setRoute('reviewer');
            render();
        } catch (err) {
            alert(err.message || '退回操作失败');
        }
    });

    archiveBtn?.addEventListener('click', async () => {
        if (isArchived()) {
            alert('该病例已归档。');
            return;
        }
        if (!hasReviewerSignature()) {
            alert('请先上传审核签名，再确认归档。');
            return;
        }
        if (!confirm('确认将该病例归档？归档后将不可再修改签名或退回。')) {
            return;
        }
        archiveBtn.disabled = true;
        setSignatureHint('正在归档...', 'loading');
        try {
            await apiFetch(
                `/api/qptiff_workflow/cases/${encodeURIComponent(caseId)}/archive`,
                { method: 'POST', body: JSON.stringify({}) }
            );
            setSignatureHint('已归档', 'success');
            await loadCase();
        } catch (error) {
            setSignatureHint(error.message || '归档失败', 'warning');
            archiveBtn.disabled = false;
        }
    });

    signatureInput?.addEventListener('change', async () => {
        const file = signatureInput.files?.[0];
        if (!file) return;
        if (isArchived()) {
            setSignatureHint('已归档病例不可再修改签名', 'warning');
            signatureInput.value = '';
            return;
        }
        setSignatureHint('正在保存签名...', 'loading');
        try {
            const dataUrl = await fileToDataUrl(file);
            signaturePreviewNode.innerHTML = `<img src="${dataUrl}" alt="审核人员电子签名">`;
            await apiFetch('/api/qptiff_workflow/workflow_state/signature', {
                method: 'POST',
                body: JSON.stringify({
                    case_id: Number(caseId),
                    signature: {
                        fileName: file.name,
                        dataUrl,
                    },
                }),
            });
            signatureInput.value = '';
            setSignatureHint('');
            await loadCase();
        } catch (error) {
            setSignatureHint(error.message || '保存失败', 'warning');
        }
    });

    clearSignatureBtn?.addEventListener('click', async (event) => {
        event.preventDefault();
        event.stopPropagation();
        if (isArchived()) {
            setSignatureHint('已归档病例不可清空签名', 'warning');
            return;
        }
        setSignatureHint('正在清空...', 'loading');
        try {
            await apiFetch('/api/qptiff_workflow/workflow_state/signature', {
                method: 'POST',
                body: JSON.stringify({
                    case_id: Number(caseId),
                    clear: true,
                }),
            });
            if (signatureInput) signatureInput.value = '';
            renderSignaturePreview(null);
            refreshPreview();
            await loadCase();
        } catch (error) {
            setSignatureHint(error.message || '清空失败', 'warning');
        }
    });

    await loadCase();
}

async function renderCaseListWorkspace(roleCode, title, buttonText, assignField, options = {}) {
    const role = roles[roleCode];
    view.innerHTML = `
        <section class="panel">
            ${renderWorkspaceHeader(role)}
            <div class="task-card">
                <div class="section-title">
                    <div><h3>${title}</h3></div>
                    <button type="button" data-refresh-cases>刷新</button>
                </div>
                <div id="caseList" class="await-list">正在加载...</div>
            </div>
        </section>
    `;
    view.querySelector('[data-refresh-cases]').addEventListener('click', loadCaseList);
    await loadCaseList();

    async function loadCaseList() {
        const list = document.getElementById('caseList');
        try {
            const cases = await apiFetch('/api/qptiff_workflow/cases');
            if (!cases.length) {
                list.innerHTML = '<div class="empty-state">暂无分配给你的病例。</div>';
                return;
            }
            list.innerHTML = cases.map((item) => {
                const isReviewed = item.status === 'reviewed';
                const targetUrl = roleCode === 'reviewer'
                    ? `#/review/${item.case_id}`
                    : `/qptiff_workflow/viewer/?case_id=${item.case_id}&md5=${encodeURIComponent(item.qptiff_md5 || '')}`;
                const isRejected = item.status === 'rejected_to_doctor';
                const openLabel = roleCode === 'reviewer'
                    ? (isReviewed ? '查看归档' : buttonText)
                    : buttonText;
                const statusBadge = isRejected
                    ? `<span class="reject-badge">已退回修改</span>`
                    : isReviewed
                        ? `<span class="archive-badge">已归档</span>`
                        : item.status === 'assigned_reviewer'
                            ? `<span class="pending-badge">待审核</span>`
                            : `<span class="badge">${escapeHtml(item.status)}</span>`;
                const probeText = formatProbeText(item);
                const canEditProbe = roleCode !== 'reviewer';
                return `
                    <div class="await-row${isRejected ? ' is-rejected' : ''}${isReviewed ? ' is-archived' : ''}">
                        <div>
                            <strong>#${item.case_id} ${escapeHtml(item.patient_name || item.pathology_no || item.qptiff_name)} ${statusBadge}</strong>
                            <p class="muted">病理号：${escapeHtml(item.pathology_no || '未填写')} · 送检账号：${escapeHtml(item.submitter_username || item.submit_doctor || '未填写')}</p>
                            <div class="probe-row" data-probe-row="${item.case_id}">
                                <div class="probe-row__main">
                                    <span class="probe-row__label">探针名称：</span>
                                    <span class="probe-row__value">${escapeHtml(probeText)}</span>
                                </div>
                                ${canEditProbe ? `<button type="button" class="probe-row__edit" data-edit-probe="${item.case_id}">修改探针</button>` : ''}
                                ${canEditProbe ? `
                                    <div class="probe-row__editor hidden" data-probe-editor="${item.case_id}">
                                        <select class="probe-row__select" data-probe-case="${item.case_id}">
                                            ${renderProbeOptions(item.probe_name || '')}
                                        </select>
                                        <button type="button" class="probe-row__save" data-save-probe="${item.case_id}">保存</button>
                                        <button type="button" class="probe-row__cancel" data-cancel-probe="${item.case_id}">取消</button>
                                    </div>
                                ` : ''}
                            </div>
                            ${isRejected ? `<p class="reject-reason">退回原因：${escapeHtml(item.reject_reason || '需要医生修正标注')}</p>` : ''}
                            <p class="muted">分配医生：${escapeHtml(item.assigned_doctor_username || '未指派')} ${item.assigned_reviewer_username ? `· 审核人员：${escapeHtml(item.assigned_reviewer_username)}` : ''}</p>
                            <p class="muted case-time">送检：${formatChinaTime(item.created_at) || '—'} · 更新：${formatChinaTime(item.updated_at) || '—'}</p>
                        </div>
                        <div class="actions">
                            <button class="primary" type="button" data-open-viewer="${targetUrl}">${openLabel}</button>
                        </div>
                    </div>
                `;
            }).join('');
            list.querySelectorAll('[data-open-viewer]').forEach((button) => {
                button.addEventListener('click', () => {
                    const target = button.dataset.openViewer || '';
                    if (target.startsWith('#/')) {
                        setRoute(target.replace(/^#\/?/, ''));
                        render();
                        return;
                    }
                    window.location.assign(target);
                });
            });
            list.querySelectorAll('[data-edit-probe]').forEach((button) => {
                button.addEventListener('click', () => {
                    const caseId = button.dataset.editProbe;
                    const editor = list.querySelector(`[data-probe-editor="${caseId}"]`);
                    if (!editor) return;
                    editor.classList.remove('hidden');
                    button.classList.add('hidden');
                });
            });
            list.querySelectorAll('[data-cancel-probe]').forEach((button) => {
                button.addEventListener('click', () => {
                    const caseId = button.dataset.cancelProbe;
                    const editor = list.querySelector(`[data-probe-editor="${caseId}"]`);
                    const editButton = list.querySelector(`[data-edit-probe="${caseId}"]`);
                    if (editor) editor.classList.add('hidden');
                    if (editButton) editButton.classList.remove('hidden');
                });
            });
            list.querySelectorAll('[data-save-probe]').forEach((button) => {
                button.addEventListener('click', async () => {
                    const caseId = button.dataset.saveProbe;
                    const select = list.querySelector(`[data-probe-case="${caseId}"]`);
                    const probeName = select?.value || '';
                    if (!probeName) {
                        alert('请选择探针名称');
                        return;
                    }
                    const originalText = button.textContent;
                    button.disabled = true;
                    button.textContent = '保存中...';
                    try {
                        await apiFetch(`/api/qptiff_workflow/cases/${encodeURIComponent(caseId)}/probe`, {
                            method: 'PATCH',
                            body: JSON.stringify(getProbePayloadByName(probeName)),
                        });
                        await loadCaseList();
                    } catch (error) {
                        alert(error.message || '探针名称保存失败');
                        button.disabled = false;
                        button.textContent = originalText;
                    }
                });
            });
        } catch (error) {
            list.innerHTML = `<div class="recognize-status warning">${error.message}</div>`;
        }
    }
}

async function renderAdmin(role) {
    if (!ensureLogin()) return;
    view.innerHTML = `
        <section class="panel">
            ${renderWorkspaceHeader(role)}
            <div class="task-card">
                <div class="section-title">
                    <div><h3>注册审核</h3></div>
                    <div class="actions">
                        <button type="button" data-open-audit>审计查询</button>
                        <button type="button" data-open-stats>统计报表</button>
                        <button type="button" data-open-probes>探针与阈值</button>
                        <button type="button" data-refresh-awaits>刷新</button>
                    </div>
                </div>
                <div id="awaitList" class="await-list">正在加载...</div>
            </div>
        </section>
    `;
    view.querySelector('[data-open-audit]').addEventListener('click', () => setRoute('audit'));
    view.querySelector('[data-open-stats]').addEventListener('click', () => setRoute('statistics'));
    view.querySelector('[data-open-probes]').addEventListener('click', () => setRoute('probes'));
    view.querySelector('[data-refresh-awaits]').addEventListener('click', loadAwaitList);
    await loadAwaitList();
}

async function loadAwaitList() {
    const list = document.getElementById('awaitList');
    try {
        const rows = await apiFetch('/api/qptiff_workflow/awaits');
        if (!rows.length) {
            list.innerHTML = '<div class="empty-state">暂无待审核注册申请。</div>';
            return;
        }
        list.innerHTML = rows.map((row) => `
            <div class="await-row">
                <div>
                    <strong>${row.username}</strong>
                    <p class="muted">申请角色：${row.role_label}</p>
                </div>
                <div class="actions">
                    <button class="primary" type="button" data-approve="${row.await_id}">通过</button>
                    <button type="button" data-reject="${row.await_id}">拒绝</button>
                </div>
            </div>
        `).join('');
        list.querySelectorAll('[data-approve]').forEach((button) => {
            button.addEventListener('click', () => reviewAwait(button.dataset.approve, true));
        });
        list.querySelectorAll('[data-reject]').forEach((button) => {
            button.addEventListener('click', () => reviewAwait(button.dataset.reject, false));
        });
    } catch (error) {
        list.innerHTML = `<div class="recognize-status warning">${error.message}</div>`;
    }
}

async function reviewAwait(id, approved) {
    const action = approved ? 'approve' : 'reject';
    await apiFetch(`/api/qptiff_workflow/${action}/${id}`, { method: 'POST', body: '{}' });
    await loadAwaitList();
}

function renderWorkspaceHeader(role) {
    updateAccountBar();
    return `
        <div class="workspace-head">
            <div>
                <h2>${role.label}工作台</h2>
            </div>
        </div>
    `;
}

function renderTasks(role) {
    return `
        <div class="task-grid">
            ${role.tasks.map(([title, desc]) => `
                <div class="task-card">
                    <h3>${title}</h3>
                    <p class="muted">${desc}</p>
                </div>
            `).join('')}
        </div>
    `;
}

function bindRouteActions() {
    view.querySelectorAll('[data-route]').forEach((button) => {
        button.addEventListener('click', () => setRoute(button.dataset.route));
    });
}

function bindSubmitterActions() {
    const pdfInput = document.getElementById('medicalPdf');
    const status = document.getElementById('recognizeStatus');
    const selectedPdfName = document.getElementById('selectedPdfName');
    const pickerButton = view.querySelector('[data-pdf-picker]');
    const recognizeButton = view.querySelector('[data-recognize-pdf]');
    const submitButton = view.querySelector('[data-submit-case]');
    const qptiffProgress = document.getElementById('qptiffProgress');
    const qptiffProgressBar = document.getElementById('qptiffProgressBar');
    const qptiffProgressPercent = document.getElementById('qptiffProgressPercent');
    const qptiffProgressStage = document.getElementById('qptiffProgressStage');
    const submitProgress = document.getElementById('submitProgress');
    const submitProgressBar = document.getElementById('submitProgressBar');
    const submitProgressPercent = document.getElementById('submitProgressPercent');
    const submitProgressStage = document.getElementById('submitProgressStage');
    bindQptiffDropzone();
    bindNamedFileInput('qptiffFile', 'qptiffFileName');
    bindNamedFileInput('signatureFile', 'signatureFileName');
    loadAssignedDoctorOptions();
    document.getElementById('signatureFile').addEventListener('change', async (event) => {
        const file = event.target.files?.[0];
        if (!file) {
            const signatures = loadWorkflowSignatures();
            delete signatures.submitter;
            localStorage.setItem(signatureStorageKey, JSON.stringify(signatures));
            return;
        }
        try {
            await saveWorkflowSignature('submitter', file);
        } catch (error) {
            console.warn('保存送检人员签名失败:', error);
        }
    });

    const setProgress = (root, bar, percentNode, stageNode, percent, stage, hidden = false) => {
        if (!root) return;
        root.classList.toggle('hidden', hidden);
        if (bar) bar.style.width = `${Math.max(0, Math.min(100, percent))}%`;
        if (percentNode) percentNode.textContent = `${Math.round(Math.max(0, Math.min(100, percent)))}%`;
        if (stageNode) stageNode.textContent = stage;
    };

    bindSampleQptiffPicker({
        status,
        setProgress: (percent, stage, hidden = false) => {
            setProgress(
                qptiffProgress,
                qptiffProgressBar,
                qptiffProgressPercent,
                qptiffProgressStage,
                percent,
                stage,
                hidden
            );
        },
    });
    bindSamplePdfPicker({
        pdfInput,
        status,
        selectedPdfName,
        pickerButton,
        recognizeButton,
    });

    document.getElementById('qptiffFile').addEventListener('change', async (event) => {
        const file = event.target.files?.[0];
        qptiffUploadResult = null;
        if (qptiffUploadController) {
            qptiffUploadController.abort();
            qptiffUploadController = null;
        }
        if (!file) {
            setProgress(qptiffProgress, qptiffProgressBar, qptiffProgressPercent, qptiffProgressStage, 0, '等待选择文件', true);
            return;
        }
        if (!file.name.toLowerCase().endsWith('.qptiff')) {
            status.textContent = '仅支持 .qptiff 文件。';
            status.className = 'recognize-status warning';
            event.target.value = '';
            setProgress(qptiffProgress, qptiffProgressBar, qptiffProgressPercent, qptiffProgressStage, 0, '等待选择文件', true);
            return;
        }

        submitButton.disabled = true;
        status.textContent = `正在上传 qptiff：${file.name}`;
        status.className = 'recognize-status loading';
        try {
            const uploadTask = uploadQptiffFile(file, (percent, stage) => {
                setProgress(qptiffProgress, qptiffProgressBar, qptiffProgressPercent, qptiffProgressStage, percent, stage, false);
            });
            qptiffUploadController = uploadTask;
            await uploadTask.promise;
            qptiffUploadResult = uploadTask.result;
            setProgress(qptiffProgress, qptiffProgressBar, qptiffProgressPercent, qptiffProgressStage, 100, '上传完成', false);
            status.textContent = 'qptiff 文件已上传完成，可以提交送检。';
            status.className = 'recognize-status success';
        } catch (error) {
            if (error.name === 'AbortError') return;
            status.textContent = `qptiff 上传失败：${error.message || '未知错误'}`;
            status.className = 'recognize-status warning';
            setProgress(qptiffProgress, qptiffProgressBar, qptiffProgressPercent, qptiffProgressStage, 0, '上传失败', false);
        } finally {
            if (qptiffUploadController?.file === file) {
                qptiffUploadController = null;
            }
            submitButton.disabled = false;
        }
    });

    pdfInput.addEventListener('change', () => {
        const file = pdfInput.files?.[0];
        if (!file) {
            selectedPdfName.textContent = '尚未选择 PDF 文件';
            selectedPdfName.className = 'selected-file';
            pickerButton.classList.remove('hidden');
            recognizeButton.classList.add('hidden');
            status.textContent = '';
            status.className = 'recognize-status hidden';
            return;
        }
        selectedPdfName.textContent = `已选择：${file.name}`;
        selectedPdfName.className = 'selected-file ready';
        pickerButton.classList.add('hidden');
        recognizeButton.classList.remove('hidden');
        status.textContent = 'PDF 已选择，请点击“识别并填入”。';
        status.className = 'recognize-status loading';
    });

    recognizeButton.addEventListener('click', async () => {
        const file = pdfInput.files?.[0];
        if (!file) {
            status.textContent = '请先选择病历 PDF。';
            status.className = 'recognize-status warning';
            return;
        }
        status.textContent = `正在识别：${file.name}`;
        status.className = 'recognize-status loading';
        try {
            const fields = await recognizePdf(file);
            fillCaseFields(fields);
            status.textContent = '';
            status.className = 'recognize-status hidden';
        } catch (error) {
            const fallback = inferFieldsFromFileName(file.name);
            fillCaseFields(fallback);
            status.textContent = `${error.message}。已尝试从文件名提取样本编号，其余字段请手动填写。`;
            status.className = 'recognize-status warning';
        }
    });
    view.querySelector('[data-clear-form]').addEventListener('click', () => {
        fillCaseFields({});
        status.textContent = '表单已清空，可重新上传 PDF 或手动填写。';
        status.className = 'recognize-status';
    });
    submitButton.addEventListener('click', async () => {
        const signatureFile = document.getElementById('signatureFile').files?.[0];
        const medicalPdfFile = pdfInput.files?.[0];
        if (!qptiffUploadResult?.md5) {
            status.textContent = '请先选择或使用示例 qptiff 文件，并等待就绪。';
            status.className = 'recognize-status warning';
            return;
        }
        if (!signatureFile) {
            status.textContent = '请先上传电子签名。';
            status.className = 'recognize-status warning';
            return;
        }
        const submitterSignature = getWorkflowSignature('submitter');
        if (!submitterSignature?.dataUrl) {
            status.textContent = '请先上传送检人员电子签名。';
            status.className = 'recognize-status warning';
            return;
        }

        const originalText = submitButton.textContent;
        submitButton.disabled = true;
        submitButton.textContent = '提交中...';
        status.textContent = '正在提交送检任务。';
        status.className = 'recognize-status loading';

        try {
            const caseFields = {
                pathologyNo: document.getElementById('pathologyNo').value.trim(),
                patientName: document.getElementById('patientName').value.trim(),
                gender: document.getElementById('gender').value.trim(),
                age: document.getElementById('age').value.trim(),
                outpatientNo: document.getElementById('outpatientNo').value.trim(),
                bedNo: document.getElementById('bedNo').value.trim(),
                sampleId: document.getElementById('sampleId').value.trim(),
                assignedDoctorUsername: document.getElementById('assignedDoctorUsername')?.value.trim(),
                ...getProbePayloadByName(document.getElementById('probeName')?.value.trim()),
            };
            if (!caseFields.probeName) {
                throw new Error('请选择探针名称');
            }
            const result = await apiFetch('/api/qptiff_workflow/cases', {
                method: 'POST',
                body: JSON.stringify({
                    ...caseFields,
                    medicalPdfName: medicalPdfFile?.name || '',
                    medical_pdf_fields: caseFields,
                    qptiff: qptiffUploadResult,
                    signatures: {
                        submitter: submitterSignature,
                    },
                }),
            });
            setProgress(submitProgress, submitProgressBar, submitProgressPercent, submitProgressStage, 100, '任务已提交', false);
            status.textContent = `已提交送检，任务编号：#${result.case?.case_id || 'N/A'}。医生工作台将可接收该任务。`;
            status.className = 'recognize-status success';
        } catch (error) {
            status.textContent = error.message || '提交失败，请稍后重试。';
            status.className = 'recognize-status warning';
            setProgress(submitProgress, submitProgressBar, submitProgressPercent, submitProgressStage, 0, '提交失败', false);
        } finally {
            submitButton.disabled = false;
            submitButton.textContent = originalText;
        }
    });
}

async function loadAssignedDoctorOptions() {
    const select = document.getElementById('assignedDoctorUsername');
    if (!select) return;
    try {
        const users = await apiFetch('/api/qptiff_workflow/users?role=doctor');
        if (!users.length) {
            select.innerHTML = '<option value="">暂无可分配医生</option>';
            return;
        }
        select.innerHTML = ['<option value="">请选择医生账号</option>']
            .concat(users.map((user) => `<option value="${escapeHtml(user.username)}">${escapeHtml(user.username)}</option>`))
            .join('');
    } catch (error) {
        select.innerHTML = '<option value="">医生列表加载失败</option>';
    }
}

function bindQptiffDropzone() {
    const dropzone = view.querySelector('[data-qptiff-dropzone]');
    const input = document.getElementById('qptiffFile');
    dropzone.addEventListener('dragover', (event) => {
        event.preventDefault();
        dropzone.classList.add('dragging');
    });
    dropzone.addEventListener('dragleave', () => {
        dropzone.classList.remove('dragging');
    });
    dropzone.addEventListener('drop', (event) => {
        event.preventDefault();
        dropzone.classList.remove('dragging');
        const file = Array.from(event.dataTransfer.files || []).find((item) => {
            return item.name.toLowerCase().endsWith('.qptiff');
        });
        if (!file) return;
        const files = new DataTransfer();
        files.items.add(file);
        input.files = files.files;
        input.dispatchEvent(new Event('change'));
    });
}

function bindSampleQptiffPicker({ status, setProgress }) {
    const openBtn = view.querySelector('[data-use-sample-qptiff]');
    const dialog = document.getElementById('sampleFileDialog');
    const list = document.getElementById('sampleFileList');
    const closeBtn = view.querySelector('[data-close-sample-dialog]');
    const nameNode = document.getElementById('qptiffFileName');
    const fileInput = document.getElementById('qptiffFile');
    if (!openBtn || !dialog || !list) return;

    const closeDialog = () => {
        dialog.classList.add('hidden');
        dialog.hidden = true;
    };

    const applySampleFile = (md5) => {
        const short = String(md5).slice(0, 8);
        const name = `示例文件_${short}.qptiff`;
        qptiffUploadResult = {
            md5,
            name,
            size: 0,
            uploaded: true,
            fromSample: true,
        };
        if (fileInput) fileInput.value = '';
        if (nameNode) {
            nameNode.textContent = `已选用示例：${name}`;
            nameNode.classList.add('ready');
        }
        setProgress?.(100, '示例文件已就绪', false);
        if (status) {
            status.textContent = '已使用示例 qptiff 文件，可继续填写并提交送检。';
            status.className = 'recognize-status success';
        }
        closeDialog();
    };

    const loadSampleFiles = async () => {
        list.innerHTML = '<div class="sample-file-empty">正在加载示例文件...</div>';
        try {
            const response = await fetch('/web/upload/files', { credentials: 'same-origin' });
            const text = await response.text();
            const data = text ? JSON.parse(text) : [];
            if (!response.ok) {
                throw new Error(data?.error || data?.message || '加载失败');
            }
            const files = Array.isArray(data) ? data : [];
            if (!files.length) {
                list.innerHTML = '<div class="sample-file-empty">暂无可用示例文件。请先在查看器上传切片，或由管理员准备示例。</div>';
                return;
            }
            list.innerHTML = files.map((md5, index) => `
                <button type="button" class="sample-file-item" data-sample-md5="${escapeHtml(md5)}">
                    <span class="sample-file-item__preview">
                        <img src="/web/thumbnails/${encodeURIComponent(md5)}?v=full-overview-20261014" alt="" loading="lazy">
                        <span class="sample-file-item__fallback">暂无预览</span>
                    </span>
                    <strong>示例切片 ${index + 1}</strong>
                    <span class="sample-file-item__hash">${escapeHtml(String(md5).slice(0, 8))}…</span>
                </button>
            `).join('');
            list.querySelectorAll('[data-sample-md5]').forEach((button) => {
                const img = button.querySelector('img');
                if (img) {
                    img.addEventListener('error', () => {
                        button.classList.add('is-broken');
                    });
                    img.addEventListener('load', () => {
                        button.classList.add('is-ready');
                    });
                }
                button.addEventListener('click', () => applySampleFile(button.dataset.sampleMd5));
            });
        } catch (error) {
            list.innerHTML = `<div class="sample-file-empty">加载失败：${escapeHtml(error.message || '未知错误')}</div>`;
        }
    };

    openBtn.addEventListener('click', async () => {
        document.body.appendChild(dialog);
        dialog.hidden = false;
        dialog.classList.remove('hidden');
        await loadSampleFiles();
    });
    closeBtn?.addEventListener('click', closeDialog);
    dialog.addEventListener('click', (event) => {
        if (event.target === dialog) closeDialog();
    });
}

const SAMPLE_MEDICAL_PDFS = [
    {
        id: 'clinical_report_1',
        label: '临床病理诊断报告书（示例 1）',
        url: '/qptiff_workflow/samples/medical_pdf/clinical_report_1.pdf',
        fileName: '临床病理诊断报告书.pdf',
    },
    {
        id: 'clinical_report_2',
        label: '临床病理诊断报告书（示例 2）',
        url: '/qptiff_workflow/samples/medical_pdf/clinical_report_2.pdf',
        fileName: '临床病理诊断报告书1.pdf',
    },
];

function bindSamplePdfPicker({ pdfInput, status, selectedPdfName, pickerButton, recognizeButton }) {
    const openBtn = view.querySelector('[data-use-sample-pdf]');
    const dialog = document.getElementById('samplePdfDialog');
    const list = document.getElementById('samplePdfList');
    const closeBtn = view.querySelector('[data-close-sample-pdf-dialog]');
    if (!openBtn || !dialog || !list || !pdfInput) return;

    const closeDialog = () => {
        dialog.classList.add('hidden');
        dialog.hidden = true;
    };

    list.innerHTML = SAMPLE_MEDICAL_PDFS.map((item) => `
        <button type="button" class="sample-pdf-item" data-sample-pdf="${escapeHtml(item.id)}">
            <strong>${escapeHtml(item.label)}</strong>
            <span>${escapeHtml(item.fileName)}</span>
        </button>
    `).join('');

    const applySamplePdf = async (sample) => {
        try {
            if (status) {
                status.hidden = false;
                status.textContent = `正在加载示例病历：${sample.fileName}`;
                status.className = 'recognize-status loading';
            }
            const response = await fetch(sample.url, { credentials: 'same-origin' });
            if (!response.ok) {
                throw new Error(`示例文件不可用（${response.status}）`);
            }
            const blob = await response.blob();
            const file = new File([blob], sample.fileName, { type: 'application/pdf' });
            const transfer = new DataTransfer();
            transfer.items.add(file);
            pdfInput.files = transfer.files;
            pdfInput.dispatchEvent(new Event('change', { bubbles: true }));
            closeDialog();
            if (status) {
                status.textContent = `已选用示例病历：${sample.fileName}，可点击「识别并填入」。`;
                status.className = 'recognize-status success';
            }
        } catch (error) {
            if (status) {
                status.hidden = false;
                status.textContent = `加载示例病历失败：${error.message || '未知错误'}`;
                status.className = 'recognize-status warning';
            }
        }
    };

    openBtn.addEventListener('click', () => {
        document.body.appendChild(dialog);
        dialog.hidden = false;
        dialog.classList.remove('hidden');
    });
    closeBtn?.addEventListener('click', closeDialog);
    dialog.addEventListener('click', (event) => {
        if (event.target === dialog) closeDialog();
    });
    list.querySelectorAll('[data-sample-pdf]').forEach((button) => {
        button.addEventListener('click', () => {
            const sample = SAMPLE_MEDICAL_PDFS.find((item) => item.id === button.dataset.samplePdf);
            if (sample) applySamplePdf(sample);
        });
    });
}

function bindNamedFileInput(inputId, labelId) {
    const input = document.getElementById(inputId);
    const label = document.getElementById(labelId);
    input.addEventListener('change', () => {
        const file = input.files?.[0];
        label.textContent = file ? file.name : '尚未选择文件';
        label.classList.toggle('ready', Boolean(file));
    });
}

const signatureStorageKey = 'qptiff.workflow.signatures';

function loadWorkflowSignatures() {
    try {
        const raw = localStorage.getItem(signatureStorageKey);
        if (!raw) return {};
        const parsed = JSON.parse(raw);
        return parsed && typeof parsed === 'object' ? parsed : {};
    } catch (error) {
        return {};
    }
}

function getWorkflowSignature(role) {
    return loadWorkflowSignatures()[role] || null;
}

function saveWorkflowSignature(role, file) {
    if (!file) return Promise.resolve();
    return fileToDataUrl(file).then((dataUrl) => {
        const signatures = loadWorkflowSignatures();
        signatures[role] = {
            fileName: file.name,
            dataUrl,
            updatedAt: Date.now(),
        };
        localStorage.setItem(signatureStorageKey, JSON.stringify(signatures));
    });
}

function fileToDataUrl(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(reader.error || new Error('读取文件失败'));
        reader.readAsDataURL(file);
    });
}

function uploadQptiffFile(file, onProgress) {
    const task = {
        file,
        result: null,
        xhr: null,
        aborted: false,
        abort() {
            this.aborted = true;
            if (this.xhr) this.xhr.abort();
        },
    };
    task.promise = uploadQptiffFileInternal(task, file, onProgress);
    return task;
}

async function uploadQptiffFileInternal(task, file, onProgress) {
    const emit = (percent, stage) => onProgress?.(percent, stage);
    emit(0, '正在计算文件...');
    const md5 = await calcFileMd5(file);
    if (task.aborted) throw new DOMException('上传已取消', 'AbortError');

    const chunks = createFileChunks(file);
    emit(2, '正在检查已上传分片...');
    const verify = await postJson('/web/upload/verify', {
        name: file.name,
        size: file.size,
        md5,
    });

    if (verify.uploaded) {
        task.result = { ...verify, name: file.name, size: file.size, md5 };
        emit(100, '秒传成功');
        return task.result;
    }

    const existed = new Set((verify.existChunks || []).map((item) => Number(item)));
    const uploadedBytes = new Map();
    let completedBytes = chunks
        .filter((chunk) => existed.has(chunk.index))
        .reduce((total, chunk) => total + chunk.size, 0);

    if (completedBytes >= file.size && chunks.length > 0) {
        task.result = await mergeUploadedChunks(file, md5);
        emit(100, '上传完成');
        return task.result;
    }

    for (const chunk of chunks) {
        if (task.aborted) throw new DOMException('上传已取消', 'AbortError');
        if (existed.has(chunk.index)) continue;
        await uploadChunk(task, file, md5, chunk, (loaded) => {
            uploadedBytes.set(chunk.index, Math.min(loaded, chunk.size));
            const activeBytes = Array.from(uploadedBytes.values()).reduce((total, value) => total + value, 0);
            const percent = Math.max(3, Math.min(98, Math.round(((completedBytes + activeBytes) / file.size) * 100)));
            emit(percent, `正在上传分片 ${chunk.index + 1}/${chunks.length}`);
        });
        completedBytes += chunk.size;
        uploadedBytes.delete(chunk.index);
    }

    emit(99, '正在校验传输文件...');
    task.result = await mergeUploadedChunks(file, md5);
    emit(100, '上传完成');
    return task.result;
}

function createFileChunks(file) {
    const chunks = [];
    let start = 0;
    let index = 0;
    while (start < file.size) {
        const end = Math.min(start + QPTIFF_CHUNK_SIZE, file.size);
        chunks.push({
            index,
            start,
            end,
            size: end - start,
            blob: file.slice(start, end),
        });
        start = end;
        index += 1;
    }
    return chunks;
}

function calcFileMd5(file) {
    return new Promise((resolve, reject) => {
        const worker = new Worker('/qptiff_workflow/viewer/hash.worker.js');
        worker.postMessage({ file, chunkSize: QPTIFF_CHUNK_SIZE });
        worker.onmessage = ({ data }) => {
            worker.terminate();
            if (data?.error) reject(new Error(data.error));
            else resolve(data);
        };
        worker.onerror = (error) => {
            worker.terminate();
            reject(error instanceof Error ? error : new Error('MD5 计算失败'));
        };
    });
}

async function postJson(url, body) {
    const response = await fetch(url, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
    });
    const text = await response.text();
    const data = text ? JSON.parse(text) : {};
    if (!response.ok) {
        throw new Error(data.error || data.message || '请求失败');
    }
    return data;
}

function uploadChunk(task, file, md5, chunk, onChunkProgress) {
    return new Promise((resolve, reject) => {
        const formData = new FormData();
        formData.append('file', chunk.blob);
        formData.append('index', chunk.index);
        formData.append('md5', md5);
        formData.append('name', file.name);

        const xhr = new XMLHttpRequest();
        task.xhr = xhr;
        xhr.open('POST', '/web/upload/chunk');
        xhr.withCredentials = true;
        xhr.upload.onprogress = (event) => {
            if (event.lengthComputable) onChunkProgress(event.loaded);
        };
        xhr.onload = () => {
            task.xhr = null;
            if (xhr.status >= 200 && xhr.status < 300) {
                resolve();
                return;
            }
            reject(new Error(`分片上传失败：${xhr.status}`));
        };
        xhr.onerror = () => {
            task.xhr = null;
            reject(new Error('分片上传网络错误'));
        };
        xhr.onabort = () => {
            task.xhr = null;
            reject(new DOMException('上传已取消', 'AbortError'));
        };
        xhr.send(formData);
    });
}

async function mergeUploadedChunks(file, md5) {
    const result = await postJson('/web/upload/merge', {
        name: file.name,
        md5,
        size: file.size,
    });
    return { ...result, name: file.name, size: file.size, md5 };
}

async function recognizePdf(file) {
    const formData = new FormData();
    formData.append('file', file);
    const result = await apiFetch('/api/qptiff_workflow/recognize_pdf', {
        method: 'POST',
        body: formData,
    });
    return result.fields || result;
}

function fillCaseFields(fields) {
    const fieldMap = {
        pathologyNo: 'pathologyNo',
        patientName: 'patientName',
        sampleId: 'sampleId',
        gender: 'gender',
        age: 'age',
        outpatientNo: 'outpatientNo',
        bedNo: 'bedNo',
    };
    Object.entries(fieldMap).forEach(([key, elementId]) => {
        const element = document.getElementById(elementId);
        if (element) {
            element.value = fields[key] || '';
        }
    });
}

function inferFieldsFromFileName(fileName) {
    const sampleMatch = fileName.match(/[A-Za-z]{1,4}[-_ ]?\d{3,}/);
    return {
        sampleId: sampleMatch ? sampleMatch[0].replace(/\s+/g, '') : '',
    };
}

const AUDIT_PAGE_SIZE = 30;
const auditPageState = { page: 1, pages: 0, total: 0 };

function auditDateTimeToIso(value) {
    if (!value) return '';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    return date.toISOString();
}

function auditFilterValues() {
    const read = (id) => (document.getElementById(id)?.value || '').trim();
    return {
        case_id: read('auditCaseId'),
        pathology_no: read('auditPathologyNo'),
        operator: read('auditOperator'),
        category: read('auditCategory'),
        action: read('auditAction'),
        target_type: read('auditTargetType'),
        q: read('auditKeyword'),
        start: auditDateTimeToIso(read('auditStart')),
        end: auditDateTimeToIso(read('auditEnd')),
    };
}

function auditQueryParams(extra = {}) {
    const params = new URLSearchParams();
    const merged = { ...auditFilterValues(), page: String(auditPageState.page), page_size: String(AUDIT_PAGE_SIZE), ...extra };
    Object.entries(merged).forEach(([key, value]) => {
        if (value) params.set(key, value);
    });
    return params;
}

async function renderAuditLogPage() {
    if (!ensureLogin()) return;
    const operators = await loadAuditFilterOptions();
    view.innerHTML = `
        <section class="panel">
            ${renderWorkspaceHeader(roles.admin)}
            <div class="task-card">
                <div class="section-title">
                    <div>
                        <h3>审计查询</h3>
                        <p class="muted">按病例、人员、时间、动作组合查询；审计记录只追加，不可修改或删除。</p>
                    </div>
                    <div class="actions">
                        <button type="button" data-back-admin>返回管理台</button>
                    </div>
                </div>
                <div class="audit-filters">
                    <label>病例ID<input id="auditCaseId" type="number" min="1" placeholder="如 12"></label>
                    <label>病例编号<input id="auditPathologyNo" type="text" placeholder="支持模糊"></label>
                    <label>操作人<input id="auditOperator" type="text" placeholder="支持模糊"></label>
                    <label>类别<select id="auditCategory"><option value="">全部</option>${
                        (operators.categories || []).map((item) => `<option value="${escapeHtml(item.value)}">${escapeHtml(item.label)}</option>`).join('')
                    }</select></label>
                    <label>动作<input id="auditAction" type="text" placeholder="如 cell_add / case_archive"></label>
                    <label>对象类型<select id="auditTargetType"><option value="">全部</option>${
                        (operators.target_types || []).map((item) => `<option value="${escapeHtml(item.value)}">${escapeHtml(item.label)}</option>`).join('')
                    }</select></label>
                    <label>开始时间<input id="auditStart" type="datetime-local"></label>
                    <label>结束时间<input id="auditEnd" type="datetime-local"></label>
                    <label>关键字<input id="auditKeyword" type="text" placeholder="摘要 / 原因 / 编号"></label>
                    <div class="audit-filter-actions">
                        <button class="primary" type="button" data-audit-search>查询</button>
                        <button type="button" data-audit-reset>重置</button>
                    </div>
                </div>
                <div class="recognize-status warning">存量历史只迁移了状态节点（转交审核 / 重新提交审核 / 审核退回 / 审核通过），来源标记为「迁移」；2026-11-09 之前的标注变更、探针修改等操作不在审计内。</div>
                <div class="section-title audit-result-head">
                    <div id="auditSummary" class="muted">正在加载…</div>
                    <div class="actions">
                        <button type="button" data-audit-export="csv">导出 CSV</button>
                        <button type="button" data-audit-export="xlsx">导出 Excel</button>
                        <button type="button" data-audit-export="pdf">导出 PDF</button>
                    </div>
                </div>
                <div id="auditList" class="audit-table-wrap">正在加载…</div>
                <div class="audit-pager">
                    <button type="button" data-audit-page="prev">上一页</button>
                    <span id="auditPageInfo" class="muted"></span>
                    <button type="button" data-audit-page="next">下一页</button>
                </div>
            </div>
        </section>
    `;

    view.querySelector('[data-back-admin]').addEventListener('click', () => setRoute('admin'));
    view.querySelector('[data-audit-search]').addEventListener('click', () => {
        auditPageState.page = 1;
        loadAuditLogs();
    });
    view.querySelector('[data-audit-reset]').addEventListener('click', () => {
        ['auditCaseId', 'auditPathologyNo', 'auditOperator', 'auditAction', 'auditKeyword', 'auditStart', 'auditEnd']
            .forEach((id) => { const node = document.getElementById(id); if (node) node.value = ''; });
        ['auditCategory', 'auditTargetType'].forEach((id) => { const node = document.getElementById(id); if (node) node.value = ''; });
        auditPageState.page = 1;
        loadAuditLogs();
    });
    view.querySelectorAll('[data-audit-export]').forEach((button) => {
        button.addEventListener('click', async () => {
            if (!auditPageState.total) {
                alert('当前条件没有可导出的记录');
                return;
            }
            const format = button.dataset.auditExport;
            const params = auditQueryParams({ format });
            button.disabled = true;
            try {
                const response = await fetch(`/api/qptiff_audit/logs/export?${params.toString()}`, { credentials: 'same-origin' });
                if (!response.ok) {
                    const data = await response.json().catch(() => ({}));
                    alert(data.error || '导出失败');
                    return;
                }
                const disposition = response.headers.get('Content-Disposition') || '';
                const matched = disposition.match(/filename=([^;]+)/i);
                const filename = matched ? matched[1].trim().replace(/^"|"$/g, '') : `audit_logs.${format}`;
                const blob = await response.blob();
                const link = document.createElement('a');
                link.href = URL.createObjectURL(blob);
                link.download = filename;
                document.body.appendChild(link);
                link.click();
                link.remove();
                setTimeout(() => URL.revokeObjectURL(link.href), 2000);
            } catch (error) {
                alert(error.message || '导出失败');
            } finally {
                button.disabled = false;
            }
        });
    });
    view.querySelectorAll('[data-audit-page]').forEach((button) => {
        button.addEventListener('click', () => {
            const delta = button.dataset.auditPage === 'next' ? 1 : -1;
            const next = auditPageState.page + delta;
            if (next < 1 || (auditPageState.pages && next > auditPageState.pages)) return;
            auditPageState.page = next;
            loadAuditLogs();
        });
    });
    view.querySelectorAll('.audit-filters input').forEach((input) => {
        input.addEventListener('keydown', (event) => {
            if (event.key === 'Enter') {
                auditPageState.page = 1;
                loadAuditLogs();
            }
        });
    });

    await loadAuditLogs();
}

async function loadAuditFilterOptions() {
    try {
        return await apiFetch('/api/qptiff_audit/filters');
    } catch (error) {
        return {};
    }
}

async function loadAuditLogs() {
    const list = document.getElementById('auditList');
    const summary = document.getElementById('auditSummary');
    const pageInfo = document.getElementById('auditPageInfo');
    if (!list) return;
    list.innerHTML = '<div class="empty-state">正在加载…</div>';
    try {
        const data = await apiFetch(`/api/qptiff_audit/logs?${auditQueryParams().toString()}`);
        auditPageState.pages = data.pages;
        auditPageState.total = data.total;
        summary.textContent = data.total
            ? `共 ${data.total} 条，当前第 ${data.page} / ${data.pages} 页`
            : '没有符合条件的记录';
        pageInfo.textContent = data.total ? `第 ${data.page} / ${data.pages} 页` : '';
        if (!data.items.length) {
            list.innerHTML = '<div class="empty-state">没有符合条件的审计记录。</div>';
            return;
        }
        list.innerHTML = `
            <table class="audit-table">
                <thead>
                    <tr>
                        <th>时间</th><th>病例</th><th>类别 / 动作</th><th>对象</th><th>摘要</th><th>操作人</th>
                    </tr>
                </thead>
                <tbody>
                    ${data.items.map((row) => `
                        <tr class="audit-row" data-audit-row="${row.audit_id}">
                            <td class="nowrap">${escapeHtml(formatChinaTime(row.occurred_at))}</td>
                            <td class="nowrap">#${row.case_id}${row.pathology_no ? `<div class="muted">${escapeHtml(row.pathology_no)}</div>` : ''}</td>
                            <td class="nowrap">${escapeHtml(row.category_label)} / ${escapeHtml(row.action_label)}</td>
                            <td>${escapeHtml(row.target_type_label)}${row.target_id ? `<div class="muted">${escapeHtml(row.target_id)}</div>` : ''}</td>
                            <td>${escapeHtml(row.summary)}${row.reason ? `<div class="muted">原因：${escapeHtml(row.reason)}</div>` : ''}</td>
                            <td class="nowrap">${escapeHtml(row.operator)}<div class="muted">${escapeHtml(row.operator_role)} · ${escapeHtml(row.software_version)}</div></td>
                        </tr>
                        <tr class="audit-detail hidden" data-audit-detail="${row.audit_id}"><td colspan="6"></td></tr>
                    `).join('')}
                </tbody>
            </table>
        `;
        list.querySelectorAll('[data-audit-row]').forEach((row) => {
            row.addEventListener('click', () => toggleAuditDetail(row.dataset.auditRow));
        });
    } catch (error) {
        summary.textContent = '';
        list.innerHTML = `<div class="recognize-status warning">${escapeHtml(error.message)}</div>`;
    }
}

async function toggleAuditDetail(auditId) {
    const row = view.querySelector(`[data-audit-detail="${auditId}"]`);
    if (!row) return;
    if (!row.classList.contains('hidden')) {
        row.classList.add('hidden');
        return;
    }
    const cell = row.querySelector('td');
    cell.innerHTML = '<div class="muted">正在加载前后值…</div>';
    row.classList.remove('hidden');
    try {
        const detail = await apiFetch(`/api/qptiff_audit/logs/${encodeURIComponent(auditId)}`);
        const renderJson = (value) => (value === null || value === undefined || value === '')
            ? '<span class="muted">（无）</span>'
            : `<pre>${escapeHtml(typeof value === 'string' ? value : JSON.stringify(value, null, 2))}</pre>`;
        cell.innerHTML = `
            <div class="audit-detail-grid">
                <div><strong>修改前</strong>${renderJson(detail.before)}</div>
                <div><strong>修改后</strong>${renderJson(detail.after)}</div>
            </div>
            <p class="muted">记录时间：${escapeHtml(formatChinaTime(detail.occurred_at))} · 入库：${escapeHtml(formatChinaTime(detail.recorded_at))} · IP：${escapeHtml(detail.actor_ip || '—')} · 批次：${escapeHtml(detail.batch_id || '—')} · 来源：${escapeHtml(detail.source === 'migrated' ? '迁移' : '实时')}</p>
        `;
    } catch (error) {
        cell.innerHTML = `<div class="recognize-status warning">${escapeHtml(error.message)}</div>`;
    }
}

const STAT_COLORS = {
    submitted: '#0f766e',
    detected: '#2563eb',
    report_submitted: '#b45309',
    review_archived: '#7c3aed',
};
const STAT_SIGNAL_COLORS = { red: '#dc2626', green: '#16a34a', yellow: '#eab308' };
const STAT_CARD_FEATURES = {
    all: '命中病例',
    submitted: '送检',
    detected: '检测完成',
    report_submitted: '提交报告',
    review_archived: '审核归档',
    signals: '信号点数',
};
const STAT_CASE_STATUS_LABELS = {
    assigned_reviewer: '待审核',
    reviewed: '已归档',
    doctor_done: '医生已完成',
    rejected_to_doctor: '已退回',
    submitted: '已送检',
};
const statPageState = { data: null };
const statCaseState = { feature: 'all', page: 1, pages: 0, total: 0 };
let statRequestSeq = 0;
let statResizeHandler = null;

function statDateTimeInput(date) {
    const pad = (value) => String(value).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function statsFilterValues() {
    const read = (id) => (document.getElementById(id)?.value || '').trim();
    return {
        start: auditDateTimeToIso(read('statStart')),
        end: auditDateTimeToIso(read('statEnd')),
        granularity: read('statGranularity') || 'day',
        time_type: read('statTimeType') || 'all',
        probe_name: read('statProbeName'),
        probe_type: read('statProbeType'),
        signal_color: read('statSignal'),
        doctor: read('statDoctor'),
        detector: read('statDetector'),
        judge: read('statJudge'),
        reviewer: read('statReviewer'),
    };
}

function statsParams(extra = {}) {
    const params = new URLSearchParams();
    Object.entries({ ...statsFilterValues(), ...extra }).forEach(([key, value]) => {
        if (value) params.set(key, value);
    });
    return params;
}

async function downloadExportResponse(response, fallbackBase, format) {
    const disposition = response.headers.get('Content-Disposition') || '';
    const matched = disposition.match(/filename=([^;]+)/i);
    const filename = matched ? matched[1].trim().replace(/^"|"$/g, '') : `${fallbackBase}.${format}`;
    const blob = await response.blob();
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
}

async function exportStatCases(format, button) {
    const params = statsParams({ feature: statCaseState.feature, format });
    if (button) button.disabled = true;
    try {
        const response = await fetch(
            `/api/qptiff_statistics/cases/export?${params.toString()}`,
            { credentials: 'same-origin' }
        );
        if (!response.ok) {
            const payload = await response.json().catch(() => ({}));
            alert(payload.error || '导出失败');
            return;
        }
        await downloadExportResponse(response, 'qptiff_statistics_cases', format);
    } catch (error) {
        alert(error.message || '导出失败');
    } finally {
        if (button) button.disabled = false;
    }
}

async function loadStatisticsOptions() {
    try {
        return await apiFetch('/api/qptiff_statistics/options');
    } catch (error) {
        return {};
    }
}

/** 关键字包含匹配：命中位置越靠前越优先，其次短串优先。 */
/**
 * 候选匹配：option 可为字符串，也可为 { value, label }。
 * 后者用于「提交原值、显示带标注的文案」（如探针名加「疑似重复」后缀）。
 */
function comboMatch(options, keyword) {
    const query = (keyword || '').trim().toLowerCase();
    const matched = [];
    (options || []).forEach((option) => {
        const isObject = option && typeof option === 'object';
        const value = String((isObject ? option.value : option) || '');
        if (!value) return;
        const label = isObject && option.label ? String(option.label) : value;
        const lower = value.toLowerCase();
        const at = query ? lower.indexOf(query) : 0;
        if (query && at < 0) return;
        matched.push({ value, label, at, length: value.length });
    });
    matched.sort((a, b) => (a.at - b.at) || (a.length - b.length) || a.value.localeCompare(b.value, 'zh-CN'));
    return matched.slice(0, 60);
}

function comboField(label, inputId, placeholder) {
    return `
        <label>${escapeHtml(label)}
            <div class="combo" data-combo="${inputId}">
                <input id="${inputId}" type="text" placeholder="${escapeHtml(placeholder)}" autocomplete="off" spellcheck="false">
                <button type="button" class="combo-toggle" data-combo-toggle aria-label="展开候选">▾</button>
                <div class="combo-list" data-combo-list hidden></div>
            </div>
        </label>
    `;
}

function bindCombo(inputId, options, onPick) {
    const root = view.querySelector(`[data-combo="${inputId}"]`);
    if (!root) return;
    const input = root.querySelector('input');
    const list = root.querySelector('[data-combo-list]');
    const toggle = root.querySelector('[data-combo-toggle]');
    let active = -1;
    let current = [];

    const close = () => {
        list.hidden = true;
        list.innerHTML = '';
        active = -1;
    };
    const paintActive = () => {
        [...list.querySelectorAll('[data-combo-value]')].forEach((node, index) => {
            node.classList.toggle('is-active', index === active);
        });
        const node = list.querySelector('.combo-item.is-active');
        if (node && node.scrollIntoView) {
            node.scrollIntoView({ block: 'nearest' });
        }
    };
    const render = () => {
        current = comboMatch(options, input.value);
        if (!current.length) {
            list.innerHTML = '<div class="combo-empty">没有匹配项，可直接回车按输入内容查询</div>';
        } else {
            list.innerHTML = current.map((item, index) => `
                <button type="button" class="combo-item${index === active ? ' is-active' : ''}" data-combo-value="${escapeHtml(item.value)}" title="${escapeHtml(item.value)}">${escapeHtml(item.label)}</button>
            `).join('');
        }
        list.hidden = false;
    };
    const choose = (value) => {
        input.value = value;
        close();
        if (onPick) onPick(value);
    };

    input.addEventListener('focus', () => {
        active = -1;
        render();
    });
    input.addEventListener('input', () => {
        active = -1;
        render();
    });
    input.addEventListener('keydown', (event) => {
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            if (list.hidden) render();
            if (!current.length) return;
            event.preventDefault();
            active = event.key === 'ArrowDown'
                ? (active + 1) % current.length
                : (active <= 0 ? current.length - 1 : active - 1);
            paintActive();
            return;
        }
        if (event.key === 'Enter') {
            event.preventDefault();
            if (!list.hidden && active >= 0 && current[active] !== undefined) {
                choose(current[active].value);
            } else {
                close();
                loadStatistics();
            }
            return;
        }
        if (event.key === 'Escape') {
            close();
        }
    });
    toggle.addEventListener('click', () => {
        if (list.hidden) {
            input.focus();
            active = -1;
            render();
        } else {
            close();
        }
    });
    list.addEventListener('mousedown', (event) => {
        const item = event.target.closest('[data-combo-value]');
        if (!item) return;
        event.preventDefault();
        choose(item.dataset.comboValue);
    });
    document.addEventListener('click', (event) => {
        if (!root.contains(event.target)) close();
    });
}

function statSummaryCards(data) {
    const cards = [
        { label: '命中病例', value: data.scope.case_count, unit: '例', feature: 'all' },
        ...data.time_features.map((feature) => ({
            label: feature.label,
            value: data.totals[feature.key] || 0,
            unit: '例',
            feature: feature.key,
        })),
        { label: '信号点数', value: data.signals.total, unit: '个', feature: 'signals' },
        {
            label: '细胞总数',
            value: data.signals.cells || 0,
            unit: '个',
            feature: 'all',
            hint: '查看命中病例',
            title: `按标签「共 N 个细胞」解析，未含人工计数调整；已标注病例平均 ${data.signals.cells_by_case || 0} 个/例`,
        },
        {
            label: '无信号细胞',
            value: data.signals.cells_without_signal || 0,
            unit: '个',
            feature: 'all',
            hint: '查看命中病例',
            title: '细胞标签中红/绿/黄计数全为 0 的细胞',
        },
    ];
    return cards.map((card) => `
        <button type="button" class="stat-card" data-stat-card="${card.feature}" title="${escapeHtml(card.title || '点击查看对应病例')}">
            <span class="stat-card-label">${escapeHtml(card.label)}</span>
            <strong class="stat-card-value">${escapeHtml(String(card.value))}</strong>
            <span class="stat-card-unit">${escapeHtml(card.unit)}</span>
            <span class="stat-card-more">${escapeHtml(card.hint || '查看病例')} ›</span>
        </button>
    `).join('');
}

function statLegend(features) {
    return features.map((feature) => `
        <span class="stat-legend-item"><i style="background:${STAT_COLORS[feature.key]}"></i>${escapeHtml(feature.label)}</span>
    `).join('');
}

function statChartFrame(buckets, features, width, height) {
    const padLeft = 38;
    const padRight = 12;
    const padTop = 14;
    const padBottom = 30;
    const plotHeight = height - padTop - padBottom;

    let maxValue = 0;
    buckets.forEach((bucket) => {
        features.forEach((feature) => {
            maxValue = Math.max(maxValue, bucket[feature.key] || 0);
        });
    });
    const tickCount = 4;
    const step = Math.max(1, Math.ceil(Math.max(1, maxValue) / tickCount));
    const topValue = step * tickCount;
    const yOf = (value) => padTop + plotHeight - (plotHeight * (value / topValue));

    const parts = [];
    for (let i = 0; i <= tickCount; i += 1) {
        const value = step * i;
        const y = yOf(value);
        parts.push(`<line x1="${padLeft}" y1="${y.toFixed(1)}" x2="${width - padRight}" y2="${y.toFixed(1)}" stroke="#e8ecef" stroke-width="1"/>`);
        parts.push(`<text x="${padLeft - 6}" y="${(y + 3).toFixed(1)}" text-anchor="end" font-size="10" fill="#5b6b73">${value}</text>`);
    }
    return { padLeft, padRight, padTop, padBottom, plotHeight, topValue, yOf, parts };
}

function statXAxis(buckets, xOf, height, maxLabels) {
    const every = Math.max(1, Math.ceil(buckets.length / maxLabels));
    return buckets.map((bucket, index) => {
        if (index % every !== 0 && index !== buckets.length - 1) return '';
        return `<text x="${xOf(index).toFixed(1)}" y="${height - 10}" text-anchor="middle" font-size="10" fill="#5b6b73">${escapeHtml(bucket.label)}</text>`;
    }).join('');
}

/** 统一柱状图：桶多时按最小 34px 一组横向滚动，不再退化成折线。 */
function statGroupedBar(data, available) {
    const features = data.time_features || [];
    const buckets = data.buckets || [];
    const count = Math.max(1, buckets.length);
    const base = Math.max(520, Math.round(available || 820));
    const ideal = Math.floor((base - 48) / count);
    let group = Math.max(30, Math.min(120, ideal));
    // 能放下就铺满（避免出现 10 来像素的横向滚动），放不下才按最小 30px 横向滚动
    while (group > 30 && 48 + group * count > base) group -= 1;
    const width = Math.max(base, 48 + group * count);
    const height = 250;
    const frame = statChartFrame(buckets, features, width, height);
    const barWidth = Math.max(4, Math.min(22, Math.floor((group - 8) / Math.max(1, features.length)) - 1));
    const barGap = 3;
    const innerWidth = features.length * barWidth + (features.length - 1) * barGap;
    const parts = frame.parts.slice();

    buckets.forEach((bucket, index) => {
        const groupX = frame.padLeft + index * group + (group - innerWidth) / 2;
        features.forEach((feature, featureIndex) => {
            const value = bucket[feature.key] || 0;
            const barHeight = value ? Math.max(1, frame.plotHeight * (value / frame.topValue)) : 0;
            const x = groupX + featureIndex * (barWidth + barGap);
            parts.push(
                `<rect x="${x.toFixed(1)}" y="${(frame.padTop + frame.plotHeight - barHeight).toFixed(1)}" width="${barWidth}" height="${barHeight.toFixed(1)}" rx="2" fill="${STAT_COLORS[feature.key]}">`
                + `<title>${escapeHtml(bucket.key)} ${escapeHtml(feature.label)}：${value}</title></rect>`
            );
        });
    });

    const xOf = (index) => frame.padLeft + index * group + group / 2;
    parts.push(statXAxis(buckets, xOf, height, 14));
    return `
        <div class="stat-chart-box">
            <svg class="stat-chart" viewBox="0 0 ${width} ${height}" style="width:${width}px;height:auto" role="img" aria-label="时段量柱状图">${parts.join('')}</svg>
        </div>
    `;
}

function statChart(data, available) {
    const buckets = data.buckets || [];
    const features = data.time_features || [];
    if (!buckets.length) {
        return '<div class="empty-state">没有可展示的时间桶。</div>';
    }
    const hasValue = buckets.some((bucket) => features.some((feature) => (bucket[feature.key] || 0) > 0));
    if (!hasValue) {
        return '<div class="empty-state">所选时段内没有时点记录。</div>';
    }
    return statGroupedBar(data, available);
}

function statDistribution(title, items, emptyText) {
    if (!items.length) {
        return `<div class="stat-block"><h4>${escapeHtml(title)}</h4><div class="empty-state">${escapeHtml(emptyText)}</div></div>`;
    }
    const max = Math.max(...items.map((item) => item.count)) || 1;
    const rows = items.map((item) => `
        <div class="stat-bar-row">
            <span class="stat-bar-name" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</span>
            <span class="stat-bar-track"><span class="stat-bar-fill" style="width:${(item.count / max * 100).toFixed(1)}%"></span></span>
            <span class="stat-bar-value">${item.count}<span class="muted"> ${(item.ratio * 100).toFixed(1)}%</span></span>
        </div>
    `).join('');
    return `<div class="stat-block"><h4>${escapeHtml(title)}</h4><div class="stat-bars">${rows}</div></div>`;
}

function statSignals(data) {
    const signals = data.signals;
    if (!signals.total) {
        return `<div class="stat-block"><h4>信号颜色分布</h4><div class="empty-state">所选范围内没有已标注的信号点。</div><p class="muted">${escapeHtml(signals.basis)}</p></div>`;
    }
    const segments = [['red', '红色'], ['green', '绿色'], ['yellow', '黄色']]
        .filter(([key]) => signals[key] > 0)
        .map(([key, label]) => {
            const ratio = (signals[key] / signals.total * 100).toFixed(2);
            return `<span class="stat-stack-seg" style="width:${ratio}%;background:${STAT_SIGNAL_COLORS[key]}" title="${label}：${signals[key]}（${ratio}%）"><span>${signals[key]}</span></span>`;
        })
        .join('');
    const legend = [['red', '红色'], ['green', '绿色'], ['yellow', '黄色']].map(([key, label]) => `
        <span class="stat-legend-item"><i style="background:${STAT_SIGNAL_COLORS[key]}"></i>${label} ${signals[key]}<span class="muted"> ${(signals.ratio[key] * 100).toFixed(1)}%</span></span>
    `).join('');
    return `
        <div class="stat-block">
            <h4>信号颜色分布</h4>
            <div class="stat-stack">${segments}</div>
            <div class="stat-legend">${legend}</div>
            <p class="muted">合计 ${signals.total} 个信号点；已标注病例 ${signals.cases_with_annotation} 例，未标注 ${signals.cases_without_annotation} 例。${escapeHtml(signals.basis)}</p>
        </div>
    `;
}

function renderStatisticsBody(data, available) {
    const emptyHint = data.scope.case_count === 0
        ? '<div class="recognize-status warning">所选条件下没有病例，下列统计均为 0。</div>'
        : '';
    return `
        ${emptyHint}
        <div class="stat-cards">${statSummaryCards(data)}</div>
        <p class="muted stat-card-note">
            ${escapeHtml(data.scope.card_note || '')}
            ${escapeHtml(data.signals.cells_basis || '')}
        </p>
        <div class="stat-block">
            <div class="stat-block-head">
                <h4>时段量（${escapeHtml(data.range.granularity_label)}）</h4>
                <span class="muted">${escapeHtml(data.range.start_local)} ~ ${escapeHtml(data.range.end_local)}（本地 UTC+8）</span>
            </div>
            <div class="stat-legend">${statLegend(data.time_features)}</div>
            ${statChart(data, available)}
            <p class="muted">${escapeHtml(data.scope.note)}。各时点按自身发生时间分桶，同一病例可分别计入不同时点；柱高为病例数。</p>
        </div>
        <div class="stat-grid-2">
            ${statDistribution('探针名称分布', data.probes.by_name, '所选范围内没有病例。')}
            ${statDistribution('探针类型分布', data.probes.by_type, '所选范围内没有病例。')}
        </div>
        ${statSignals(data)}
    `;
}

/**
 * 重绘时不清空容器：清空会让页面高度骤降，浏览器把滚动条拉回顶部（表现为“跳回最上面 + 抖动”）。
 * 这里保留旧内容 + 半透明加载态，渲染完成后按原位置恢复滚动。
 */
async function loadStatistics() {
    const box = document.getElementById('statContent');
    if (!box) return;
    const seq = ++statRequestSeq;
    const scroller = document.scrollingElement || document.documentElement;
    const anchor = scroller ? scroller.scrollTop : 0;
    const ready = box.dataset.ready === '1';
    box.classList.add('is-loading');
    if (!ready) {
        box.innerHTML = '<div class="empty-state">正在统计…</div>';
    }
    try {
        const data = await apiFetch(`/api/qptiff_statistics/summary?${statsParams().toString()}`);
        if (seq !== statRequestSeq) return;
        statPageState.data = data;
        // 减去 .stat-block 的左右内边距与边框（16*2 + 2），否则图表会横向溢出几像素
        const available = Math.max(560, (box.clientWidth || 1088) - 36);
        box.innerHTML = renderStatisticsBody(data, available);
        // 桶多时横向滚动，默认停在最右（最新的时段）
        box.querySelectorAll('.stat-chart-box').forEach((node) => {
            if (node.scrollWidth > node.clientWidth) node.scrollLeft = node.scrollWidth;
        });
        box.dataset.ready = '1';
    } catch (error) {
        if (seq !== statRequestSeq) return;
        statPageState.data = null;
        box.innerHTML = `<div class="recognize-status warning">${escapeHtml(error.message)}</div>`;
        box.dataset.ready = '1';
    } finally {
        if (seq === statRequestSeq) {
            box.classList.remove('is-loading');
            if (scroller) {
                const maxTop = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
                scroller.scrollTop = Math.min(anchor, maxTop);
            }
        }
    }
}

function statCaseTimeText(item) {
    const feature = statCaseState.feature;
    const map = {
        submitted: ['submitted_at', '送检'],
        detected: ['detected_at', '检测完成'],
        report_submitted: ['report_submitted_at', '提交报告'],
        review_archived: ['review_archived_at', '审核归档'],
    };
    const picked = map[feature];
    if (picked && item[picked[0]]) {
        return `${picked[1]} ${formatChinaTime(item[picked[0]])}`;
    }
    for (const key of ['review_archived_at', 'report_submitted_at', 'detected_at', 'submitted_at']) {
        if (item[key]) return formatChinaTime(item[key]);
    }
    return formatChinaTime(item.created_at) || '—';
}

async function loadStatCases() {
    const list = document.getElementById('statCaseList');
    const info = document.getElementById('statCasePageInfo');
    const hint = document.getElementById('statCaseHint');
    if (!list) return;
    list.innerHTML = '<div class="stat-case-empty">正在加载…</div>';
    try {
        const params = statsParams({
            feature: statCaseState.feature,
            page: String(statCaseState.page),
            page_size: '20',
        });
        const data = await apiFetch(`/api/qptiff_statistics/cases?${params.toString()}`);
        statCaseState.pages = data.pages;
        statCaseState.total = data.total;
        if (hint) {
            const timeType = (data.range && data.range.time_type) || 'all';
            const timeNote = timeType === 'all'
                ? '命中范围：四个时点任一落入统计时段'
                : `命中范围：${(data.range && data.range.time_type_label) || timeType}落入统计时段`;
            const signalNote = statCaseState.feature === 'signals'
                ? '；信号点取每个病例最新快照的区域统计之和'
                : '';
            hint.textContent = `统计时段 ${data.range.start_local} ~ ${data.range.end_local}（本地 UTC+8），共 ${data.total} 例。${timeNote}${signalNote}。`;
        }
        if (info) info.textContent = data.total ? `第 ${data.page} / ${data.pages} 页` : '';
        if (!data.items.length) {
            list.innerHTML = '<div class="stat-case-empty">当前条件下没有病例。</div>';
            return;
        }
        list.innerHTML = `
            <table class="stat-case-table">
                <thead>
                    <tr><th>病例</th><th>患者</th><th>探针</th><th title="细胞数按标签解析；信号为红+绿+黄合计">细胞 / 信号</th><th>状态</th><th>时点</th><th>操作</th></tr>
                </thead>
                <tbody>
                    ${data.items.map((item) => `
                        <tr>
                            <td class="nowrap">#${item.case_id}${item.pathology_no ? `<div class="muted">${escapeHtml(item.pathology_no)}</div>` : ''}</td>
                            <td>${escapeHtml(item.patient_name || '未填写')}${(item.gender || item.age) ? `<div class="muted">${escapeHtml(item.gender || '')}${item.age ? ` · ${escapeHtml(String(item.age))} 岁` : ''}</div>` : ''}</td>
                            <td>${escapeHtml(item.probe_name || '未填写')}${item.probe_type ? `<div class="muted">${escapeHtml(item.probe_type)}</div>` : ''}</td>
                            <td class="nowrap">${item.cells ?? 0} / ${item.signals ?? 0}<div class="muted">无信号 ${item.signals_without ?? 0}</div></td>
                            <td class="nowrap">${escapeHtml(STAT_CASE_STATUS_LABELS[item.status] || item.status || '—')}</td>
                            <td class="nowrap">${escapeHtml(statCaseTimeText(item))}</td>
                            <td class="nowrap stat-case-ops">
                                <a href="/qptiff_workflow/viewer/?case_id=${item.case_id}" target="_blank" rel="noopener">查看器</a>
                                ${item.has_report ? `<a href="/api/qptiff_workflow/cases/${item.case_id}/report.pdf" target="_blank" rel="noopener">报告</a>` : '<span class="muted">无报告</span>'}
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
        `;
    } catch (error) {
        if (hint) hint.textContent = '';
        list.innerHTML = `<div class="recognize-status warning">${escapeHtml(error.message)}</div>`;
    }
}

function closeStatCaseDialog() {
    const dialog = document.getElementById('statCaseDialog');
    if (!dialog) return;
    dialog.hidden = true;
    dialog.classList.add('hidden');
}

async function openStatCaseDialog(feature) {
    const dialog = document.getElementById('statCaseDialog');
    if (!dialog) return;
    statCaseState.feature = feature || 'all';
    statCaseState.page = 1;
    statCaseState.pages = 0;
    statCaseState.total = 0;
    const title = document.getElementById('statCaseTitle');
    if (title) {
        title.textContent = `${STAT_CARD_FEATURES[statCaseState.feature] || '命中病例'} · 病例明细`;
    }
    dialog.hidden = false;
    dialog.classList.remove('hidden');
    await loadStatCases();
}

async function renderStatisticsPage() {
    if (!ensureLogin()) return;
    const statOptions = await loadStatisticsOptions();
    // 探针取值同值不同写法（HER2 / her2 / HER-2）：候选里加后缀提示，
    // 提交时仍用原值（后端按包含匹配），只做展示标记，不合并历史数据
    const dupProbeNames = new Set();
    const dupProbeTypes = new Set();
    (statOptions.probe_duplicates || []).forEach((group) => {
        (group.values || []).forEach((value) => {
            (group.kind === 'type' ? dupProbeTypes : dupProbeNames).add(value);
        });
    });
    const withDupMark = (value, dupSet) => (dupSet.has(value) ? `${value}（疑似重复）` : value);
    const probeTypes = (statOptions.probe_types || []).map(
        (item) => `<option value="${escapeHtml(item)}">${escapeHtml(withDupMark(item, dupProbeTypes))}</option>`
    ).join('');
    view.innerHTML = `
        <section class="panel">
            ${renderWorkspaceHeader(roles.admin)}
            <div class="task-card">
                <div class="section-title">
                    <div>
                        <h3>统计报表</h3>
                        <p class="muted">按检测时段、探针、人员统计工作量与信号分布；点击上方数字卡片可查看对应病例。</p>
                        <p class="muted stat-dup-hint" id="statDupHint" hidden></p>
                    </div>
                    <div class="actions">
                        <button type="button" data-back-admin>返回管理台</button>
                        <button type="button" data-stat-export="csv">导出 CSV</button>
                        <button type="button" data-stat-export="xlsx">导出 Excel</button>
                        <button type="button" data-stat-export="pdf">导出 PDF</button>
                    </div>
                </div>
                <div class="audit-filters stat-filters">
                    <label>开始时间<input id="statStart" type="datetime-local"></label>
                    <label>结束时间<input id="statEnd" type="datetime-local"></label>
                    <label>粒度<select id="statGranularity">
                        <option value="day">按日</option>
                        <option value="week">按周</option>
                        <option value="month">按月</option>
                    </select></label>
                    <label>时间口径<select id="statTimeType">
                        <option value="all">全部时点（任一命中）</option>
                        <option value="submitted">送检时间</option>
                        <option value="detected">检测完成时间</option>
                        <option value="report_submitted">报告提交时间</option>
                        <option value="review_archived">审核归档时间</option>
                    </select></label>
                    ${comboField('探针名称', 'statProbeName', '输入关键字，按包含匹配')}
                    <label>探针类型<select id="statProbeType"><option value="">全部</option>${probeTypes}</select></label>
                    <label>信号颜色<select id="statSignal">
                        <option value="">全部</option>
                        <option value="red">含红色信号</option>
                        <option value="green">含绿色信号</option>
                        <option value="yellow">含黄色信号</option>
                    </select></label>
                    ${comboField('负责医生', 'statDoctor', '按分配医生筛选')}
                    ${comboField('检测确认人', 'statDetector', '按检测完成确认人筛选')}
                    ${comboField('判读人员', 'statJudge', '与检测确认人互斥，二选一')}
                    ${comboField('审核人', 'statReviewer', '按审核人筛选')}
                    <div class="audit-filter-actions">
                        <button class="primary" type="button" data-stat-search>查询</button>
                        <button type="button" data-stat-days="7">近7天</button>
                        <button type="button" data-stat-days="30">近30天</button>
                        <button type="button" data-stat-days="90">近90天</button>
                    </div>
                </div>
                <div id="statContent" class="stat-content">正在统计…</div>
            </div>
        </section>
        <div id="statCaseDialog" class="sample-dialog hidden" hidden>
            <div class="sample-dialog__panel stat-case-panel" role="dialog" aria-label="病例明细">
                <div class="sample-dialog__head">
                    <strong id="statCaseTitle">病例明细</strong>
                    <button type="button" class="sample-dialog__close" data-close-stat-case aria-label="关闭">×</button>
                </div>
                <p class="muted" id="statCaseHint"></p>
                <div id="statCaseList" class="stat-case-list">正在加载…</div>
                <div class="audit-pager">
                    <button type="button" data-stat-case-page="prev">上一页</button>
                    <span id="statCasePageInfo" class="muted"></span>
                    <button type="button" data-stat-case-page="next">下一页</button>
                </div>
                <div class="stat-case-export">
                    <button type="button" data-stat-case-export="csv">导出明细 CSV</button>
                    <button type="button" data-stat-case-export="xlsx">导出明细 Excel</button>
                    <span class="muted">导出当前筛选条件下的全部病例，不只当前页</span>
                </div>
            </div>
        </div>
    `;

    view.querySelector('[data-back-admin]').addEventListener('click', () => setRoute('admin'));
    view.querySelector('[data-stat-search]').addEventListener('click', loadStatistics);
    view.querySelectorAll('[data-stat-days]').forEach((button) => {
        button.addEventListener('click', () => {
            const days = Number(button.dataset.statDays) || 30;
            const end = new Date();
            const start = new Date();
            start.setDate(start.getDate() - (days - 1));
            start.setHours(0, 0, 0, 0);
            document.getElementById('statStart').value = statDateTimeInput(start);
            document.getElementById('statEnd').value = statDateTimeInput(end);
            loadStatistics();
        });
    });
    view.querySelectorAll('[data-stat-export]').forEach((button) => {
        button.addEventListener('click', async () => {
            if (!statPageState.data) {
                alert('请先查询统计数据');
                return;
            }
            const format = button.dataset.statExport;
            const params = statsParams({ format });
            button.disabled = true;
            try {
                const response = await fetch(`/api/qptiff_statistics/export?${params.toString()}`, { credentials: 'same-origin' });
                if (!response.ok) {
                    const payload = await response.json().catch(() => ({}));
                    alert(payload.error || '导出失败');
                    return;
                }
                await downloadExportResponse(response, 'qptiff_statistics', format);
            } catch (error) {
                alert(error.message || '导出失败');
            } finally {
                button.disabled = false;
            }
        });
    });
    view.querySelectorAll('.audit-filters input').forEach((input) => {
        input.addEventListener('keydown', (event) => {
            if (event.key !== 'Enter') return;
            if (event.target.closest('.combo')) return;
            loadStatistics();
        });
    });

    bindCombo(
        'statProbeName',
        (statOptions.probe_names || []).map((name) => ({
            value: name,
            label: withDupMark(name, dupProbeNames),
        })),
        () => loadStatistics()
    );
    bindCombo('statDoctor', statOptions.doctors || [], () => loadStatistics());
    // 判读人员与检测确认人当前同源（同一份 detect 事件），界面二选一
    bindCombo('statDetector', statOptions.detectors || [], () => {
        const judge = document.getElementById('statJudge');
        if (judge && judge.value) judge.value = '';
        loadStatistics();
    });
    bindCombo('statJudge', statOptions.judges || [], () => {
        const detector = document.getElementById('statDetector');
        if (detector && detector.value) detector.value = '';
        loadStatistics();
    });
    bindCombo('statReviewer', statOptions.reviewers || [], () => loadStatistics());

    const dupHint = document.getElementById('statDupHint');
    if (dupHint) {
        const duplicates = statOptions.probe_duplicates || [];
        if (duplicates.length) {
            dupHint.hidden = false;
            dupHint.textContent = '探针取值存在疑似重复：' + duplicates.map(
                (item) => `${item.kind === 'name' ? '名称' : '类型'}「${item.values.join(' / ')}」`
            ).join('；') + '。本批次只做展示归一化，未合并历史数据。';
        } else {
            dupHint.hidden = true;
        }
    }

    const content = document.getElementById('statContent');
    if (content) {
        content.addEventListener('click', (event) => {
            const card = event.target.closest('[data-stat-card]');
            if (!card) return;
            openStatCaseDialog(card.dataset.statCard);
        });
    }

    const dialog = document.getElementById('statCaseDialog');
    if (dialog) {
        dialog.querySelector('[data-close-stat-case]').addEventListener('click', closeStatCaseDialog);
        dialog.addEventListener('click', (event) => {
            if (event.target === dialog) closeStatCaseDialog();
        });
        dialog.querySelectorAll('[data-stat-case-export]').forEach((button) => {
            button.addEventListener('click', () => {
                exportStatCases(button.dataset.statCaseExport, button);
            });
        });
        dialog.querySelectorAll('[data-stat-case-page]').forEach((button) => {
            button.addEventListener('click', () => {
                const delta = button.dataset.statCasePage === 'next' ? 1 : -1;
                const next = statCaseState.page + delta;
                if (next < 1 || (statCaseState.pages && next > statCaseState.pages)) return;
                statCaseState.page = next;
                loadStatCases();
            });
        });
    }
    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && dialog && !dialog.hidden) closeStatCaseDialog();
    });

    // 窗口宽度变化时按新宽度重绘（图表是像素宽度，否则缩窗后会溢出）
    if (statResizeHandler) window.removeEventListener('resize', statResizeHandler);
    let resizeTimer = null;
    statResizeHandler = () => {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(() => {
            const box = document.getElementById('statContent');
            if (!box || box.dataset.ready !== '1' || !statPageState.data) return;
            const scroller = document.scrollingElement || document.documentElement;
            const anchor = scroller ? scroller.scrollTop : 0;
            box.innerHTML = renderStatisticsBody(statPageState.data, Math.max(560, box.clientWidth - 36));
            box.querySelectorAll('.stat-chart-box').forEach((node) => {
                if (node.scrollWidth > node.clientWidth) node.scrollLeft = node.scrollWidth;
            });
            if (scroller) {
                scroller.scrollTop = Math.min(anchor, Math.max(0, scroller.scrollHeight - scroller.clientHeight));
            }
        }, 200);
    };
    window.addEventListener('resize', statResizeHandler);

    const end = new Date();
    const start = new Date();
    start.setDate(start.getDate() - 29);
    start.setHours(0, 0, 0, 0);
    document.getElementById('statStart').value = statDateTimeInput(start);
    document.getElementById('statEnd').value = statDateTimeInput(end);
    await loadStatistics();
}

// ---------------------------------------------------------------------------
// 探针与判读规则（F33 第二批 S2）
//
// 规则按探针版本化：改条件 = 新增版本，旧版本只停用不删除。
// 未登记 / 未启用的探针不出系统判读结论，统计里一律记为「未判定」。
// ---------------------------------------------------------------------------

let probeCatalogCache = null;
let probeCandidateCache = { probe_names: [], probe_types: [] };
let probeSelectedCode = '';

const PROBE_ACTION_LABELS = {
    create: '新建版本',
    enable: '启用',
    disable: '停用',
    disable_auto: '自动停用',
    dict_create: '新增探针',
    dict_update: '修改探针',
};

function probeRuleConditionText(rule) {
    if (!rule) return '未配置规则';
    const parts = [];
    if (rule.cell_red_min !== null && rule.cell_red_min !== undefined) parts.push(`红≥${rule.cell_red_min}`);
    if (rule.cell_green_min !== null && rule.cell_green_min !== undefined) parts.push(`绿≥${rule.cell_green_min}`);
    if (rule.cell_yellow_min !== null && rule.cell_yellow_min !== undefined) parts.push(`黄≥${rule.cell_yellow_min}`);
    const ratio = Number(rule.region_abnormal_ratio);
    const compare = rule.region_comparator === '>' ? '>' : '≥';
    return `${parts.length ? parts.join(' / ') : '无颜色约束'}，异常细胞占比 ${compare} ${Number.isFinite(ratio) ? ratio : 0.5}`;
}

function probeRulesOf(code) {
    return (probeCatalogCache?.rules || {})[code] || [];
}

function probeActiveRule(code) {
    const activeId = (probeCatalogCache?.active_rule_ids || {})[code];
    return probeRulesOf(code).find((item) => item.id === activeId) || null;
}

function probeFormHtml() {
    const nameOptions = (probeCandidateCache.probe_names || [])
        .map((item) => `<option value="${escapeHtml(item)}"></option>`).join('');
    const typeOptions = (probeCandidateCache.probe_types || [])
        .map((item) => `<option value="${escapeHtml(item)}"></option>`).join('');
    return `
        <div class="probe-form" id="probeForm" hidden>
            <h4 id="probeFormTitle">新增探针</h4>
            <div class="probe-form-grid">
                <label>探针编码 *<input id="probeCode" maxlength="64" placeholder="唯一标识，如 HER2"></label>
                <label>探针名称<input id="probeName" maxlength="128" list="probeNameOptions" placeholder="与病例里写的探针名一致"></label>
                <label>探针类型<input id="probeType" maxlength="64" list="probeTypeOptions" placeholder="可选"></label>
                <label>正常信号<input id="probeNormal" maxlength="32" placeholder="如 2红1绿"></label>
                <label class="probe-form-wide">备注<input id="probeNote" placeholder="可选"></label>
            </div>
            <p class="muted">匹配顺序：探针编码 → 探针名称 → 探针类型（类型需在字典里唯一命中）。类型命中多条时不猜，按未判定处理。</p>
            <div class="actions">
                <button class="primary" type="button" data-probe-save>保存</button>
                <button type="button" data-probe-cancel>取消</button>
            </div>
            <datalist id="probeNameOptions">${nameOptions}</datalist>
            <datalist id="probeTypeOptions">${typeOptions}</datalist>
        </div>
    `;
}

function probeListHtml() {
    const probes = probeCatalogCache?.probes || [];
    if (!probes.length) {
        const names = (probeCandidateCache.probe_names || []).join(' / ');
        return `<div class="empty-state">探针字典为空。病例里现有的探针是「${escapeHtml(names || '无')}」。先新增探针并配置阈值规则，统计才会有系统判读结论；未登记的探针记为「未判定」，不进阳性率分母。</div>`;
    }
    const rows = probes.map((probe) => {
        const active = probeActiveRule(probe.probe_code);
        const ruleText = active
            ? `<span class="probe-tag probe-tag--on">v${active.rule_version}</span> ${escapeHtml(probeRuleConditionText(active))}`
            : '<span class="probe-tag probe-tag--off">未启用规则</span>';
        return `
            <tr class="${probeSelectedCode === probe.probe_code ? 'probe-row--active' : ''}">
                <td class="nowrap"><span class="probe-code">${escapeHtml(probe.probe_code)}</span></td>
                <td>${escapeHtml(probe.probe_name || '—')}</td>
                <td>${escapeHtml(probe.probe_type || '—')}</td>
                <td class="nowrap">${probe.case_count || 0}</td>
                <td>${ruleText}</td>
                <td class="nowrap">
                    <button type="button" data-probe-detail="${escapeHtml(probe.probe_code)}">规则</button>
                    <button type="button" data-probe-edit="${escapeHtml(probe.probe_code)}">编辑</button>
                </td>
            </tr>
        `;
    }).join('');
    return `
        <div class="audit-table-wrap probe-table-wrap">
            <table class="audit-table">
                <thead><tr><th>编码</th><th>名称</th><th>类型</th><th>覆盖病例</th><th>当前规则</th><th>操作</th></tr></thead>
                <tbody>${rows}</tbody>
            </table>
        </div>
    `;
}

function probeDetailHtml(code) {
    const probe = (probeCatalogCache?.probes || []).find((item) => item.probe_code === code);
    if (!probe) return '';
    const rules = probeRulesOf(code);
    const ruleRows = rules.length ? rules.map((rule) => `
        <tr>
            <td class="nowrap">v${rule.rule_version}</td>
            <td>${escapeHtml(probeRuleConditionText(rule))}</td>
            <td class="nowrap">${rule.enabled
                ? '<span class="probe-tag probe-tag--on">启用</span>'
                : '<span class="probe-tag probe-tag--off">停用</span>'}</td>
            <td class="nowrap">${escapeHtml(rule.created_by || '—')}<br><span class="muted">${escapeHtml(formatChinaTime(rule.created_at) || '')}</span></td>
            <td>${escapeHtml(rule.reason || '')}</td>
            <td class="nowrap">
                <button type="button" data-probe-rule-toggle="${rule.id}" data-target-enabled="${rule.enabled ? 0 : 1}">${rule.enabled ? '停用' : '启用'}</button>
            </td>
        </tr>
    `).join('') : '<tr><td colspan="6" class="muted">还没有规则版本。填好阈值后保存，会生成 v1。</td></tr>';

    return `
        <div class="probe-detail-head">
            <div>
                <h3>${escapeHtml(probe.probe_name || probe.probe_code)}</h3>
                <p class="muted">编码 ${escapeHtml(probe.probe_code)}　·　类型 ${escapeHtml(probe.probe_type || '未填')}　·　覆盖病例 ${probe.case_count || 0}</p>
            </div>
            <button type="button" data-probe-detail-close>收起</button>
        </div>
        <div class="probe-rule-form">
            <h4>新增规则版本</h4>
            <div class="probe-form-grid">
                <label>红点下限<input id="probeRuleRed" type="number" min="0" step="1" placeholder="不限制"></label>
                <label>绿点下限<input id="probeRuleGreen" type="number" min="0" step="1" placeholder="不限制"></label>
                <label>黄点下限<input id="probeRuleYellow" type="number" min="0" step="1" placeholder="不限制"></label>
                <label>异常细胞占比阈值<input id="probeRuleRatio" type="number" min="0" max="1" step="0.01" value="0.5"></label>
                <label>比较符<select id="probeRuleComparator">
                    <option value=">=">≥（含等于）</option>
                    <option value=">">＞（严格）</option>
                </select></label>
                <label>多区域合成<select id="probeRuleCombine">
                    <option value="any">任一区域阳性 → 阳性</option>
                    <option value="all">全部区域阳性 → 阳性</option>
                </select></label>
                <label>生效时间<input id="probeRuleEffective" type="datetime-local" title="留空表示立即生效"></label>
                <label class="probe-check"><input id="probeRuleEnabled" type="checkbox"> 保存后立即启用</label>
            </div>
            <p class="muted">红 / 绿 / 黄至少填一项，留空表示不约束该颜色；未启用的版本只存档、不参与判定。规则只对保存后的新标注生效，历史区域统计不会自动重判。</p>
            <div class="actions">
                <button class="primary" type="button" data-probe-rule-save>保存为新版本</button>
            </div>
        </div>
        <h4>历史版本</h4>
        <div class="audit-table-wrap">
            <table class="audit-table">
                <thead><tr><th>版本</th><th>判定条件</th><th>状态</th><th>创建</th><th>原因</th><th>操作</th></tr></thead>
                <tbody>${ruleRows}</tbody>
            </table>
        </div>
        <h4>变更历史</h4>
        <div id="probeHistory" class="probe-history muted">加载中…</div>
    `;
}

async function loadProbeHistory(code) {
    const box = document.getElementById('probeHistory');
    if (!box) return;
    try {
        const data = await apiFetch(`/api/qptiff_probe/history?probe_code=${encodeURIComponent(code)}`);
        const items = data.items || [];
        if (!items.length) {
            box.textContent = '暂无变更记录';
            return;
        }
        box.innerHTML = items.map((item) => `
            <div class="probe-history-item">
                <span class="nowrap">${escapeHtml(formatChinaTime(item.occurred_at) || '')}</span>
                <span class="nowrap">${escapeHtml(item.operator || '—')}</span>
                <span class="nowrap">${escapeHtml(PROBE_ACTION_LABELS[item.action] || item.action)}${item.rule_version ? ` v${item.rule_version}` : ''}</span>
                <span>${escapeHtml(item.reason || '')}</span>
            </div>
        `).join('');
    } catch (error) {
        box.textContent = error.message;
    }
}

async function refreshProbeCatalog() {
    probeCatalogCache = await apiFetch('/api/qptiff_probe/catalog');
    const list = document.getElementById('probeList');
    if (list) list.innerHTML = probeListHtml();
    if (probeSelectedCode) {
        const box = document.getElementById('probeDetail');
        if (box) {
            box.hidden = false;
            box.innerHTML = probeDetailHtml(probeSelectedCode);
            await loadProbeHistory(probeSelectedCode);
        }
    }
}

async function showProbeDetail(code) {
    probeSelectedCode = code;
    const box = document.getElementById('probeDetail');
    const list = document.getElementById('probeList');
    if (list) list.innerHTML = probeListHtml();
    if (!box) return;
    box.hidden = false;
    box.innerHTML = probeDetailHtml(code);
    await loadProbeHistory(code);
}

function hideProbeDetail() {
    probeSelectedCode = '';
    const box = document.getElementById('probeDetail');
    if (box) {
        box.hidden = true;
        box.innerHTML = '';
    }
    const list = document.getElementById('probeList');
    if (list) list.innerHTML = probeListHtml();
}

function openProbeForm(code = '') {
    const form = document.getElementById('probeForm');
    if (!form) return;
    const probe = code
        ? (probeCatalogCache?.probes || []).find((item) => item.probe_code === code)
        : null;
    form.hidden = false;
    form.dataset.mode = probe ? 'edit' : 'create';
    document.getElementById('probeFormTitle').textContent = probe
        ? `编辑探针 ${probe.probe_code}` : '新增探针';
    const codeInput = document.getElementById('probeCode');
    codeInput.value = probe ? probe.probe_code : '';
    codeInput.disabled = Boolean(probe);
    document.getElementById('probeName').value = probe?.probe_name || '';
    document.getElementById('probeType').value = probe?.probe_type || '';
    document.getElementById('probeNormal').value = probe?.normal_signal || '';
    document.getElementById('probeNote').value = probe?.note || '';
}

function closeProbeForm() {
    const form = document.getElementById('probeForm');
    if (!form) return;
    form.hidden = true;
    form.dataset.mode = 'create';
}

async function saveProbeDict() {
    const form = document.getElementById('probeForm');
    const mode = form?.dataset.mode || 'create';
    const code = (document.getElementById('probeCode')?.value || '').trim();
    if (!code) {
        alert('请填写探针编码');
        return;
    }
    let reason = '';
    if (mode === 'edit') {
        reason = (prompt('修改探针须填写变更原因') || '').trim();
        if (!reason) return;
    }
    const payload = {
        probe_code: code,
        probe_name: (document.getElementById('probeName')?.value || '').trim(),
        probe_type: (document.getElementById('probeType')?.value || '').trim(),
        normal_signal: (document.getElementById('probeNormal')?.value || '').trim(),
        note: (document.getElementById('probeNote')?.value || '').trim(),
        reason,
    };
    if (mode === 'create') payload.enabled = true;
    try {
        await apiFetch('/api/qptiff_probe/dict', { method: 'POST', body: JSON.stringify(payload) });
        closeProbeForm();
        await refreshProbeCatalog();
    } catch (error) {
        alert(error.message);
    }
}

async function saveProbeRule() {
    const code = probeSelectedCode;
    if (!code) return;
    const reason = (prompt('新增规则版本须填写变更原因') || '').trim();
    if (!reason) return;
    const read = (id) => (document.getElementById(id)?.value || '').trim();
    const payload = {
        probe_code: code,
        reason,
        cell_red_min: read('probeRuleRed'),
        cell_green_min: read('probeRuleGreen'),
        cell_yellow_min: read('probeRuleYellow'),
        region_abnormal_ratio: read('probeRuleRatio') || '0.5',
        region_comparator: read('probeRuleComparator') || '>=',
        case_combine: read('probeRuleCombine') || 'any',
        enabled: Boolean(document.getElementById('probeRuleEnabled')?.checked),
        effective_from: '',
    };
    const effective = read('probeRuleEffective');
    if (effective) {
        const date = new Date(effective);
        if (!Number.isNaN(date.getTime())) payload.effective_from = date.toISOString();
    }
    try {
        await apiFetch('/api/qptiff_probe/rules', { method: 'POST', body: JSON.stringify(payload) });
        await refreshProbeCatalog();
    } catch (error) {
        alert(error.message);
    }
}

async function toggleProbeRule(button) {
    const ruleId = button.dataset.probeRuleToggle;
    const enable = button.dataset.targetEnabled === '1';
    const reason = (prompt(enable ? '启用该版本的原因（必填）' : '停用该版本的原因（必填）') || '').trim();
    if (!reason) return;
    try {
        await apiFetch(`/api/qptiff_probe/rules/${ruleId}/toggle`, {
            method: 'POST',
            body: JSON.stringify({ enabled: enable, reason }),
        });
        await refreshProbeCatalog();
    } catch (error) {
        alert(error.message);
    }
}

function bindProbePage() {
    const root = document.getElementById('probePageRoot');
    if (!root) return;
    root.querySelector('[data-back-admin]')?.addEventListener('click', () => setRoute('admin'));
    root.querySelector('[data-probe-new]')?.addEventListener('click', () => openProbeForm());
    root.querySelector('[data-probe-save]')?.addEventListener('click', saveProbeDict);
    root.querySelector('[data-probe-cancel]')?.addEventListener('click', closeProbeForm);
    root.onclick = (event) => {
        const detailBtn = event.target.closest('[data-probe-detail]');
        if (detailBtn) {
            showProbeDetail(detailBtn.dataset.probeDetail);
            return;
        }
        const editBtn = event.target.closest('[data-probe-edit]');
        if (editBtn) {
            openProbeForm(editBtn.dataset.probeEdit);
            return;
        }
        if (event.target.closest('[data-probe-detail-close]')) {
            hideProbeDetail();
            return;
        }
        if (event.target.closest('[data-probe-rule-save]')) {
            saveProbeRule();
            return;
        }
        const toggleBtn = event.target.closest('[data-probe-rule-toggle]');
        if (toggleBtn) toggleProbeRule(toggleBtn);
    };
}

async function renderProbePage() {
    if (!ensureLogin()) return;
    try {
        [probeCatalogCache, probeCandidateCache] = await Promise.all([
            apiFetch('/api/qptiff_probe/catalog'),
            apiFetch('/api/qptiff_probe/candidates'),
        ]);
    } catch (error) {
        view.innerHTML = `
            <section class="panel">
                <div class="task-card">
                    <div class="recognize-status warning">${escapeHtml(error.message)}</div>
                </div>
            </section>`;
        return;
    }
    probeSelectedCode = '';
    view.innerHTML = `
        <section class="panel">
            ${renderWorkspaceHeader(roles.admin)}
            <div class="task-card" id="probePageRoot">
                <div class="section-title">
                    <div>
                        <h3>探针与判读规则</h3>
                        <p class="muted">规则按探针分版本：改条件 = 新增版本，历史版本只停用不删除。未登记或未启用规则的探针不产生系统判读结论，统计里记为「未判定」。</p>
                    </div>
                    <div class="actions">
                        <button type="button" data-back-admin>返回管理台</button>
                        <button class="primary" type="button" data-probe-new>新增探针</button>
                    </div>
                </div>
                ${probeFormHtml()}
                <div id="probeList">${probeListHtml()}</div>
                <div id="probeDetail" class="probe-detail" hidden></div>
            </div>
        </section>
    `;
    bindProbePage();
}

async function render() {
    await loadCurrentUser();
    const route = getRoute();
    const routeInfo = parseRoute(route);
    if (!currentUser && route !== 'register') {
        renderLogin();
        return;
    }
    if (route === 'register') {
        renderRegister();
        return;
    }
    const userRoute = currentUser?.role || 'login';
    const isAdminPage = ['audit', 'statistics', 'probes'].includes(routeInfo.name) && currentUser?.role === 'admin';
    if (route !== userRoute && route !== 'login' && !isAdminPage) {
        if (routeInfo.name === 'review' && currentUser?.role === 'reviewer') {
            await renderReviewerCase(routeInfo.caseId);
            return;
        }
        setRoute(userRoute);
        return;
    }
    if (userRoute === 'submitter') renderSubmitter(roles.submitter);
    else if (userRoute === 'doctor') renderDoctor(roles.doctor);
    else if (routeInfo.name === 'review' && currentUser?.role === 'reviewer') {
        await renderReviewerCase(routeInfo.caseId);
    } else if (userRoute === 'reviewer') renderReviewer(roles.reviewer);
    else if (userRoute === 'admin') {
        if (routeInfo.name === 'audit') await renderAuditLogPage();
        else if (routeInfo.name === 'statistics') await renderStatisticsPage();
        else if (routeInfo.name === 'probes') await renderProbePage();
        else await renderAdmin(roles.admin);
    }
    else renderLogin();
}

window.addEventListener('hashchange', render);
render();
