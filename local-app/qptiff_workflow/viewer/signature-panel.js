(function () {
    const STORAGE_KEY = 'qptiff.workflow.signatures';
    const STYLE_ID = 'workflow-signature-panel-style';
    const PANEL_CLASS = 'workflow-signature-panel';
    const currentSearch = new URLSearchParams(window.location.search);
    const currentCaseId = currentSearch.get('case_id') || '';
    const roleConfig = {
        doctor: {
            title: '医生',
            subtitle: '上传医生电子签名后转交审核人员。',
            rows: ['doctor'],
        },
        reviewer: {
            title: '审核人员',
            subtitle: '确认前序签名后导出最终归档 PDF。',
            rows: ['doctor', 'reviewer'],
        },
    };

    const rowMeta = {
        submitter: {
            title: '送检人员',
            hint: '来自送检人员上传的电子签',
            readonly: true,
        },
        doctor: {
            title: '医生签名',
            hint: '点击上传',
            readonly: false,
        },
        reviewer: {
            title: '审核签名',
            hint: '点击上传',
            readonly: false,
        },
    };

    let rolePromise = null;
    let reviewerPromise = null;
    let stateLoaded = false;
    let reviewDialogOpenTried = false;
    let workflowCase = null;

    function escapeHtml(value) {
        return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#39;',
        }[ch]));
    }

    function setWorkflowCase(nextCase) {
        workflowCase = nextCase || null;
        window.__qptiffWorkflowCase = workflowCase;
        window.dispatchEvent(new CustomEvent('qptiff-workflow-case-updated', {
            detail: { case: workflowCase },
        }));
    }

    function readSignatures() {
        try {
            const raw = localStorage.getItem(STORAGE_KEY);
            if (!raw) return {};
            const parsed = JSON.parse(raw);
            return parsed && typeof parsed === 'object' ? parsed : {};
        } catch (error) {
            return {};
        }
    }

    function writeSignatures(next) {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
        refreshAllPanels();
    }

    function mergeSignatures(nextSignatures) {
        if (!nextSignatures || typeof nextSignatures !== 'object') return;
        const signatures = readSignatures();
        writeSignatures({
            ...signatures,
            ...nextSignatures,
        });
    }

    function replaceSignatures(nextSignatures) {
        if (!nextSignatures || typeof nextSignatures !== 'object') return;
        writeSignatures({ ...nextSignatures });
    }

    async function syncWorkflowState() {
        if (stateLoaded) return;
        stateLoaded = true;
        try {
            const url = currentCaseId
                ? `/api/qptiff_workflow/workflow_state?case_id=${encodeURIComponent(currentCaseId)}`
                : '/api/qptiff_workflow/workflow_state';
            const response = await fetch(url, { credentials: 'same-origin' });
            if (!response.ok) return;
            const data = await response.json();
            if (data?.case) {
                setWorkflowCase(data.case);
                replaceSignatures(data.signatures || {});
            }
        } catch (error) {
            console.warn('读取 workflow 签名状态失败:', error);
        }
    }

    async function persistSignature(role, payload) {
        try {
            const response = await fetch('/api/qptiff_workflow/workflow_state/signature', {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({
                    ...(currentCaseId ? { case_id: Number(currentCaseId) } : {}),
                    signature: payload,
                }),
            });
            if (!response.ok) return;
            const data = await response.json();
            replaceSignatures(data?.case?.signatures || {});
        } catch (error) {
            console.warn(`保存 ${role} 签名到 workflow 失败:`, error);
        }
    }

    async function persistClearSignature(role) {
        try {
            const response = await fetch('/api/qptiff_workflow/workflow_state/signature', {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({
                    ...(currentCaseId ? { case_id: Number(currentCaseId) } : {}),
                    clear: true,
                }),
            });
            if (!response.ok) return;
            const data = await response.json();
            replaceSignatures(data?.case?.signatures || {});
        } catch (error) {
            console.warn(`清空 ${role} 签名到 workflow 失败:`, error);
        }
    }

    async function loadReviewerOptions() {
        if (reviewerPromise) return reviewerPromise;
        reviewerPromise = fetch('/api/qptiff_workflow/users?role=reviewer', {
            credentials: 'same-origin',
        })
            .then((response) => (response.ok ? response.json() : []))
            .then((data) => (Array.isArray(data) ? data : []))
            .catch((error) => {
                console.warn('读取审核人员列表失败:', error);
                return [];
            });
        return reviewerPromise;
    }

    function invalidateCachedPdf() {
        window.latestGeneratedPdfData = '';
    }

    function updateSignature(role, payload) {
        const signatures = readSignatures();
        signatures[role] = {
            ...payload,
            updatedAt: Date.now(),
        };
        writeSignatures(signatures);
        invalidateCachedPdf();
        persistSignature(role, signatures[role]);
    }

    function clearSignature(role) {
        const signatures = readSignatures();
        delete signatures[role];
        writeSignatures(signatures);
        invalidateCachedPdf();
        persistClearSignature(role);
    }

    function fileToDataUrl(file) {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result);
            reader.onerror = () =>
                reject(reader.error || new Error('读取签名失败'));
            reader.readAsDataURL(file);
        });
    }

    async function resolvePdfFromPreviewIframe() {
        const iframes = document.querySelectorAll('iframe.pdf-preview-iframe, iframe');
        for (const iframe of iframes) {
            const src = iframe.src || '';
            if (src.startsWith('data:application/pdf')) {
                return src;
            }
            if (src.startsWith('blob:')) {
                try {
                    const res = await fetch(src);
                    const blob = await res.blob();
                    if (blob && blob.type.includes('pdf')) {
                        const dataUrl = await fileToDataUrl(blob);
                        window.latestGeneratedPdfData = dataUrl;
                        return dataUrl;
                    }
                } catch (e) {
                    console.warn('读取预览 PDF 失败:', e);
                }
            }
        }
        return '';
    }

    async function resolveDoctorPdfDataUrl() {
        // 预览阶段已生成时直接复用，避免转交时再生成一遍
        if (
            window.latestGeneratedPdfData &&
            typeof window.latestGeneratedPdfData === 'string' &&
            window.latestGeneratedPdfData.startsWith('data:application/pdf')
        ) {
            return window.latestGeneratedPdfData;
        }

        const fromPreview = await resolvePdfFromPreviewIframe();
        if (fromPreview) return fromPreview;

        // 没有可用预览时才重新生成
        if (window.generateDoctorPdf && typeof window.generateDoctorPdf === 'function') {
            try {
                await window.generateDoctorPdf();
            } catch (e) {
                console.warn('自动触发 generateDoctorPdf 失败:', e);
            }
        }
        if (
            window.latestGeneratedPdfData &&
            typeof window.latestGeneratedPdfData === 'string' &&
            window.latestGeneratedPdfData.startsWith('data:application/pdf')
        ) {
            return window.latestGeneratedPdfData;
        }
        if (window.currentPolygonDrawer && typeof window.currentPolygonDrawer.exportReport === 'function') {
            try {
                const generated = await window.currentPolygonDrawer.exportReport(true);
                if (generated && generated.startsWith('data:application/pdf')) {
                    return generated;
                }
            } catch (e) {
                console.warn('自动调用 exportReport 失败:', e);
            }
        }
        return (await resolvePdfFromPreviewIframe()) || '';
    }

    async function resolveCurrentRole() {
        if (rolePromise) return rolePromise;
        rolePromise = fetch('/api/qptiff_workflow/me', {
            credentials: 'same-origin',
        })
            .then((response) => response.json())
            .then((data) => data?.role || 'doctor')
            .catch(() => 'doctor');
        return rolePromise;
    }

    function ensureStyle() {
        if (document.getElementById(STYLE_ID)) return;
        const style = document.createElement('style');
        style.id = STYLE_ID;
        style.textContent = `
            .${PANEL_CLASS} {
                margin-top: 0;
                margin-bottom: 12px;
                padding: 12px 14px;
                border: 1px solid #e8ecef;
                border-radius: 10px;
                background: #f8fafb;
            }
            .${PANEL_CLASS} .panel-heading {
                display: flex;
                align-items: flex-start;
                justify-content: space-between;
                gap: 12px;
                margin-bottom: 10px;
            }
            .${PANEL_CLASS} .panel-title {
                font-size: 14px;
                font-weight: 600;
                color: #1f2a30;
            }
            .${PANEL_CLASS} .panel-subtitle {
                margin-top: 2px;
                font-size: 12px;
                color: #5b6b73;
                line-height: 1.45;
            }
            .pdf-export-dialog.is-previewing .${PANEL_CLASS} .panel-subtitle,
            .pdf-export-dialog:has(.preview-panel) .${PANEL_CLASS} .panel-subtitle {
                display: none;
            }
            .pdf-export-dialog:has(.preview-panel) .${PANEL_CLASS} .panel-heading {
                margin-bottom: 8px;
            }
            .signature-rows {
                display: flex;
                flex-direction: column;
                gap: 8px;
            }
            .signature-row {
                display: grid;
                grid-template-columns: 72px minmax(0, 1fr) auto;
                gap: 10px;
                align-items: center;
                padding: 0;
                border: none;
                background: transparent;
            }
            .signature-row__title {
                font-size: 13px;
                font-weight: 600;
                color: #1f2a30;
                white-space: nowrap;
            }
            .signature-row__body {
                min-width: 0;
            }
            .signature-preview {
                display: flex;
                align-items: center;
                justify-content: center;
                min-height: 40px;
                padding: 4px 10px;
                border-radius: 8px;
                border: 1px dashed #d8dee3;
                background: #fff;
                overflow: hidden;
                cursor: default;
            }
            .signature-preview.is-uploadable {
                cursor: pointer;
            }
            .signature-preview.is-uploadable:hover {
                border-color: #0f766e;
                background: #ccfbf1;
            }
            .signature-preview img {
                max-width: 100%;
                max-height: 32px;
                object-fit: contain;
            }
            .signature-placeholder {
                font-size: 13px;
                color: #5b6b73;
                text-align: center;
                line-height: 1.4;
            }
            .signature-row__meta {
                display: none;
            }
            .signature-row__meta.hidden,
            .signature-clear-btn.hidden {
                display: none;
            }
            .workflow-transfer {
                display: grid;
                gap: 6px;
                margin-bottom: 10px;
                padding: 0;
                border: none;
                border-radius: 0;
                background: transparent;
            }
            .workflow-transfer__body {
                display: grid;
                gap: 6px;
            }
            .workflow-transfer__label {
                font-size: 13px;
                font-weight: 600;
                color: #1f2a30;
            }
            .workflow-transfer__select {
                width: 100%;
                min-width: 0;
                height: 36px;
                padding: 0 12px;
                border: 1px solid #d8dee3;
                border-radius: 8px;
                background: #fff;
                color: #1f2a30;
                outline: none;
            }
            .workflow-transfer__select:focus {
                border-color: #0f766e;
                box-shadow: 0 0 0 3px rgba(15, 118, 110, 0.15);
            }
            .workflow-transfer__meta {
                font-size: 12px;
                color: #5b6b73;
                line-height: 1.4;
            }
            .workflow-transfer__meta.hidden,
            .signature-row__meta.hidden {
                display: none;
            }
            .pdf-export-dialog.workflow-reviewer-pdf > .export-panel:not(.${PANEL_CLASS}):not(.preview-panel) {
                display: none !important;
            }
            .pdf-export-dialog.workflow-reviewer-pdf {
                max-height: min(72vh, 640px);
            }
            .pdf-export-dialog.workflow-reviewer-pdf .${PANEL_CLASS} {
                margin-top: 0;
                background: #f8fafb;
            }
            .pdf-export-dialog.workflow-reviewer-pdf .preview-panel {
                margin-top: 0;
            }
            .pdf-export-dialog:has(.preview-panel) {
                max-height: min(72vh, 640px);
            }
            .signature-row__actions {
                display: flex;
                gap: 8px;
                flex-wrap: wrap;
                justify-content: flex-end;
            }
            .signature-upload-btn,
            .signature-clear-btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                height: 32px;
                padding: 0 12px;
                border-radius: 8px;
                border: 1px solid #d8dee3;
                cursor: pointer;
                font-size: 13px;
                transition: all .15s ease;
                background: #fff;
                color: #1f2a30;
            }
            .signature-upload-btn {
                display: none;
            }
            .signature-upload-btn:hover {
                color: #0f766e;
                border-color: #0f766e;
                background: #ccfbf1;
            }
            .signature-clear-btn {
                color: #5b6b73;
            }
            .signature-clear-btn:hover {
                color: #b91c1c;
                border-color: #fecaca;
                background: #fef2f2;
            }
            .signature-row input[type="file"] {
                display: none;
            }
            @media (max-width: 960px) {
                .signature-row {
                    grid-template-columns: 1fr;
                }
                .signature-row__actions {
                    justify-content: flex-start;
                }
            }
        `;
        document.head.appendChild(style);
    }

    function createRow(role, currentRole) {
        const meta = rowMeta[role];
        const writable = currentRole === 'reviewer'
            ? role === 'reviewer'
            : currentRole === 'doctor'
                ? role === 'doctor'
                : role === 'submitter';

        const row = document.createElement('section');
        row.className = 'signature-row';
        row.dataset.role = role;
        row.innerHTML = `
            <div class="signature-row__title">${meta.title}</div>
            <div class="signature-row__body">
                <label class="signature-preview${writable ? ' is-uploadable' : ''}" data-preview-wrap>
                    <div class="signature-preview-inner" data-preview></div>
                    ${writable ? '<input type="file" accept=".png,.jpg,.jpeg,image/png,image/jpeg" data-upload-input>' : ''}
                </label>
            </div>
            <div class="signature-row__actions" data-actions></div>
        `;

        const actions = row.querySelector('[data-actions]');
        if (writable) {
            actions.innerHTML = `
                <button type="button" class="signature-clear-btn hidden" data-clear-btn>清空</button>
            `;
        } else {
            actions.innerHTML = '';
        }

        const input = row.querySelector('[data-upload-input]');
        const clearBtn = row.querySelector('[data-clear-btn]');
        if (input) {
            input.addEventListener('change', async () => {
                const file = input.files && input.files[0];
                if (!file) return;
                try {
                    const dataUrl = await fileToDataUrl(file);
                    updateSignature(role, {
                        fileName: file.name,
                        dataUrl,
                    });
                } catch (error) {
                    console.warn('保存签名失败:', error);
                } finally {
                    input.value = '';
                }
            });
        }
        if (clearBtn) {
            clearBtn.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                clearSignature(role);
            });
        }

        row._refresh = () => {
            const preview = row.querySelector('[data-preview]');
            const current = readSignatures()[role];
            preview.innerHTML = '';
            if (current?.dataUrl) {
                const img = document.createElement('img');
                img.alt = meta.title;
                img.src = current.dataUrl;
                preview.appendChild(img);
                if (clearBtn) clearBtn.classList.remove('hidden');
            } else {
                const empty = document.createElement('div');
                empty.className = 'signature-placeholder';
                empty.textContent = writable ? meta.hint : '等待签名';
                preview.appendChild(empty);
                if (clearBtn) clearBtn.classList.add('hidden');
            }
        };

        row._refresh();
        return row;
    }

    function setTransferMeta(meta, text, { error = false } = {}) {
        if (!meta) return;
        if (!text) {
            meta.textContent = '';
            meta.classList.add('hidden');
            meta.style.color = '';
            return;
        }
        meta.classList.remove('hidden');
        meta.style.color = error ? '#b91c1c' : '#5b6b73';
        meta.textContent = text;
    }

    function renderPanel(dialog, currentRole) {
        const body = dialog.querySelector('.pdf-export-dialog');
        if (!body) return;
        ensureStyle();
        body.classList.toggle('workflow-reviewer-pdf', currentRole === 'reviewer');

        const existing = body.querySelector(`.${PANEL_CLASS}`);
        if (existing) existing.remove();

        const config = roleConfig[currentRole] || roleConfig.doctor;
        const panel = document.createElement('section');
        panel.className = `${PANEL_CLASS} export-panel`;
        panel.dataset.role = currentRole;

        if (currentRole === 'doctor') {
            const transfer = document.createElement('div');
            transfer.className = 'workflow-transfer';
            transfer.innerHTML = `
                <div class="workflow-transfer__body">
                    <label class="workflow-transfer__label" for="workflow-reviewer-select">审核人员</label>
                    <select id="workflow-reviewer-select" class="workflow-transfer__select" data-reviewer-select>
                        <option value="">正在加载审核人员...</option>
                    </select>
                    <div class="workflow-transfer__meta hidden" data-reviewer-meta></div>
                </div>
            `;
            panel.appendChild(transfer);
        } else {
            const heading = document.createElement('div');
            heading.className = 'panel-heading';
            heading.innerHTML = `<div class="panel-title">审核签名</div>`;
            panel.appendChild(heading);
        }

        const rows = document.createElement('div');
        rows.className = 'signature-rows';
        const signatures = readSignatures();
        config.rows.forEach((role) => {
            rows.appendChild(createRow(role, currentRole, signatures));
        });
        panel.appendChild(rows);

        const previewPanel = body.querySelector('.preview-panel');
        if (previewPanel) {
            body.insertBefore(panel, previewPanel);
        } else {
            body.appendChild(panel);
        }

        dialog.dataset.signaturePanelReady = '1';
        dialog.dataset.signaturePanelRole = currentRole;

        const dialogRoot = dialog.closest('.el-dialog');
        if (dialogRoot) {
            const titleNode = dialogRoot.querySelector('.el-dialog__title');
            if (titleNode) {
                titleNode.textContent = currentRole === 'reviewer' ? '审核归档' : '转交审核';
            }

            const footerButtons = Array.from(
                dialogRoot.querySelectorAll('.el-dialog__footer button')
            );
            const exportButton = footerButtons.find((button) =>
                /导出|转交/.test(button.textContent || '')
            );

            if (exportButton) {
                if (exportButton._workflowHandler) {
                    exportButton.removeEventListener(
                        'click',
                        exportButton._workflowHandler,
                        true
                    );
                }
                exportButton.textContent =
                    currentRole === 'reviewer' ? '导出归档' : '转交审核';
                exportButton.dataset.workflowRole = currentRole;
                if (currentRole === 'doctor') {
                    exportButton._workflowHandler = async (event) => {
                        event.preventDefault();
                        event.stopImmediatePropagation();
                        event.stopPropagation();

                        const select = panel.querySelector('[data-reviewer-select]');
                        const meta = panel.querySelector('[data-reviewer-meta]');
                        const reviewer = select?.value || '';
                        if (!currentCaseId) {
                            setTransferMeta(meta, '未找到病例编号，无法转交', { error: true });
                            return;
                        }
                        if (!reviewer) {
                            setTransferMeta(meta, '请先选择审核人员', { error: true });
                            alert('请先选择审核人员！');
                            return;
                        }

                        setTransferMeta(meta, '正在转交...');
                        exportButton.disabled = true;
                        try {
                            // 自动保存 Vue 查看器标注状态到后端
                            console.log('[Workflow] 开始保存标注状态...');
                            console.log('[Workflow] window.__vuex_store__ =', window.__vuex_store__);
                            if (window.__vuex_store__ && currentCaseId) {
                                const store = window.__vuex_store__;
                                const areaLabels = store.getters['areaLabel/getLabels'] || [];
                                const drawLabels = store.getters['drawLabel/getLabels'] || [];
                                const areaController = store.state.areaShape?.shapeDrawController;
                                const drawController = store.state.drawShape?.shapeDrawController;
                                console.log('[Workflow] areaController =', areaController);
                                console.log('[Workflow] drawController =', drawController);
                                const areaFeatures = areaController ? areaController.getAllRegions().map(f => ({
                                    id: f.getId(),
                                    geometry: f.getGeometry().getCoordinates(),
                                    properties: f.getProperties()
                                })) : [];
                                const drawFeatures = drawController ? drawController.getAllCells().map(f => ({
                                    id: f.getId(),
                                    geometry: f.getGeometry().getCoordinates(),
                                    properties: f.getProperties()
                                })) : [];
                                console.log('[Workflow] 保存数据:', { areaLabels: areaLabels.length, drawLabels: drawLabels.length, areaFeatures: areaFeatures.length, drawFeatures: drawFeatures.length });
                                try {
                                    const saveController = new AbortController();
                                    const saveTimeout = setTimeout(() => {
                                        saveController.abort();
                                        console.warn('[Workflow] ⚠️ 保存标注状态超时，继续执行转交');
                                    }, 8000);
                                    const saveRes = await fetch(`/api/qptiff_workflow/cases/${encodeURIComponent(currentCaseId)}/viewer_state`, {
                                        method: 'POST',
                                        credentials: 'same-origin',
                                        headers: { 'Content-Type': 'application/json' },
                                        body: JSON.stringify({ areaLabels, drawLabels, areaFeatures, drawFeatures, timestamp: Date.now() }),
                                        signal: saveController.signal,
                                    });
                                    clearTimeout(saveTimeout);
                                    if (saveRes.ok) {
                                        console.log('[Workflow] ✅ 标注状态已成功保存至服务器');
                                    } else {
                                        const errText = await saveRes.text().catch(() => '');
                                        console.warn('[Workflow] ❌ 保存标注状态失败 HTTP', saveRes.status, errText);
                                    }
                                } catch (saveErr) {
                                    if (saveErr.name === 'AbortError') {
                                        console.warn('[Workflow] ⚠️ 保存标注状态请求超时，跳过保存继续转交');
                                    } else {
                                        console.warn('[Workflow] ❌ 保存标注状态网络错误:', saveErr);
                                    }
                                }
                            } else {
                                console.warn('[Workflow] ⚠️ 无法保存：window.__vuex_store__=', window.__vuex_store__, ', currentCaseId=', currentCaseId);
                            }

                            const hasCachedPdf = !!(
                                window.latestGeneratedPdfData &&
                                typeof window.latestGeneratedPdfData === 'string' &&
                                window.latestGeneratedPdfData.startsWith('data:application/pdf')
                            );
                            if (!hasCachedPdf) {
                                setTransferMeta(meta, '正在生成 PDF 并转交...');
                            }
                            const pdfData = await resolveDoctorPdfDataUrl().catch(() => '');
                            const response = await fetch(
                                `/api/qptiff_workflow/cases/${encodeURIComponent(
                                    currentCaseId
                                )}/assign_reviewer`,
                                {
                                    method: 'POST',
                                    credentials: 'same-origin',
                                    headers: {
                                        'Content-Type': 'application/json',
                                    },
                                    body: JSON.stringify({
                                        reviewer_username: reviewer,
                                        pdf_data: pdfData,
                                    }),
                                }
                            );
                            if (!response.ok) {
                                const payload = await response.json().catch(() => ({}));
                                throw new Error(payload.error || '转交审核失败');
                            }
                            setTransferMeta(meta, `已转交审核给 ${reviewer}`);
                            exportButton.textContent = '已转交';
                            exportButton.disabled = true;
                        } catch (error) {
                            console.warn('转交审核失败:', error);
                            setTransferMeta(meta, error.message || '转交审核失败', { error: true });
                            exportButton.disabled = false;
                        }
                    };
                    exportButton.addEventListener(
                        'click',
                        exportButton._workflowHandler,
                        true
                    );

                    loadReviewerOptions().then((reviewers) => {
                        const select = panel.querySelector('[data-reviewer-select]');
                        const meta = panel.querySelector('[data-reviewer-meta]');
                        if (!select) return;
                        select.innerHTML = '<option value="">请选择审核人员</option>';
                        if (!reviewers.length) {
                            select.innerHTML = '<option value="">暂无审核人员</option>';
                            setTransferMeta(meta, '暂无可用审核人员', { error: true });
                            return;
                        }
                        reviewers.forEach((item) => {
                            const option = document.createElement('option');
                            option.value = item.username;
                            option.textContent = `${item.username}（${item.role_label || '审核人员'}）`;
                            select.appendChild(option);
                        });
                        select.addEventListener('change', () => {
                            setTransferMeta(meta, '');
                        });
                    });
                }
            }
        }
    }

    function mountPanel(dialog) {

        if (!dialog) return;
        const body = dialog.querySelector('.pdf-export-dialog');
        if (!body) return;

        const existing = body.querySelector(`.${PANEL_CLASS}`);
        if (existing?.dataset?.role) {
            resolveCurrentRole().then((role) => {
                if (!role || role === existing.dataset.role) return;
                existing.remove();
                renderPanel(dialog, role);
            });
            return;
        }

        const fallbackRole = dialog.dataset.signaturePanelRole || 'doctor';
        renderPanel(dialog, fallbackRole);

        resolveCurrentRole().then((role) => {
            if (!role || role === fallbackRole) return;
            const currentPanel = body.querySelector(`.${PANEL_CLASS}`);
            if (currentPanel) {
                currentPanel.remove();
            }
            renderPanel(dialog, role);
        });
    }

    function refreshAllPanels() {
        document.querySelectorAll(`.${PANEL_CLASS}`).forEach((panel) => {
            panel.querySelectorAll('.signature-row').forEach((row) => {
                if (typeof row._refresh === 'function') {
                    row._refresh();
                }
            });
        });
    }

    function observeDialog() {
        const dialogs = document.querySelectorAll('.el-dialog__body');
        dialogs.forEach((dialog) => {
            if (dialog.querySelector('.pdf-export-dialog')) {
                mountPanel(dialog);
            }
        });
        maybeOpenReviewerPdfDialog();
    }

    function maybeOpenReviewerPdfDialog() {
        if (reviewDialogOpenTried) return;
        resolveCurrentRole().then((role) => {
            if (role !== 'reviewer' || reviewDialogOpenTried) return;
            if (!currentCaseId) return;
            reviewDialogOpenTried = true;
            const target = `/qptiff_workflow/#/review/${encodeURIComponent(currentCaseId)}`;
            window.location.replace(target);
        });
    }

    const observer = new MutationObserver(observeDialog);
    observer.observe(document.body, {
        childList: true,
        subtree: true,
    });

    window.addEventListener('storage', (event) => {
        if (event.key === STORAGE_KEY) {
            refreshAllPanels();
        }
    });

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', observeDialog, {
            once: true,
        });
        document.addEventListener('DOMContentLoaded', syncWorkflowState, {
            once: true,
        });
    } else {
        syncWorkflowState();
        observeDialog();
    }
})();

