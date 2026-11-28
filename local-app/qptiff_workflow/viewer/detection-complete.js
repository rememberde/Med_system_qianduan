/*
 * 检测完成时点确认按钮（审计方案 P2）
 *
 * 查看器为打包产物、无 Vue 源码，这里沿用 signature-panel.js 的注入式补丁方式：
 * 只在医生打开带 case_id 的查看器时挂一个按钮，点击后写 detect 时点（服务器当前时间）。
 * 已在 /api/qptiff_workflow/cases/<id>/complete_detection 做了角色与幂等校验，
 * 本脚本只负责展示与触发。
 */
(function () {
    'use strict';

    const search = new URLSearchParams(window.location.search);
    const caseId = search.get('case_id') || '';
    if (!caseId) {
        return;
    }

    const STYLE_ID = 'qptiff-detection-complete-style';
    const ROOT_ID = 'qptiff-detection-complete-root';
    const API_BASE = '/api/qptiff_workflow';

    let detectedAt = '';
    let role = '';
    let submitting = false;
    let rendered = false;

    function formatTime(value) {
        if (!value) {
            return '';
        }
        const parsed = new Date(value);
        if (Number.isNaN(parsed.getTime())) {
            return '';
        }
        const pad = (num) => String(num).padStart(2, '0');
        return [
            parsed.getFullYear(),
            pad(parsed.getMonth() + 1),
            pad(parsed.getDate()),
        ].join('-') + ' ' + [pad(parsed.getHours()), pad(parsed.getMinutes())].join(':');
    }

    function ensureStyle() {
        if (document.getElementById(STYLE_ID)) {
            return;
        }
        const style = document.createElement('style');
        style.id = STYLE_ID;
        style.textContent = `
            #${ROOT_ID} {
                display: flex;
                flex-direction: column;
                align-items: stretch;
                gap: 6px;
                margin: 6px 8px 10px;
                padding-top: 8px;
                border-top: 1px dashed var(--viewer-border-soft, #e8ecef);
                font-family: inherit;
            }
            #${ROOT_ID} .dc-button {
                width: 100%;
                box-sizing: border-box;
                padding: 9px 12px;
                border: none;
                border-radius: 8px;
                background: var(--viewer-accent, #0f766e);
                color: #fff;
                font-size: 14px;
                font-weight: 600;
                letter-spacing: 1px;
                cursor: pointer;
                box-shadow: 0 3px 10px rgba(15, 118, 110, .28);
                transition: background .16s ease, transform .16s ease;
            }
            #${ROOT_ID} .dc-button:hover:not(:disabled) {
                background: #0b5c56;
                transform: translateY(-1px);
            }
            #${ROOT_ID} .dc-button:disabled {
                cursor: default;
                background: #90a4ae;
                box-shadow: none;
            }
            #${ROOT_ID} .dc-done {
                width: 100%;
                box-sizing: border-box;
                padding: 8px 10px;
                border: 1px solid #a5d6a7;
                border-radius: 8px;
                background: #e8f5e9;
                color: #2e7d32;
                font-size: 12px;
                font-weight: 600;
                line-height: 1.35;
                text-align: center;
                white-space: normal;
            }
            #${ROOT_ID} .dc-hint {
                font-size: 11px;
                line-height: 1.35;
                text-align: center;
                color: var(--viewer-text-muted, #5b6b73);
            }
        `;
        document.head.appendChild(style);
    }

    /**
     * 目标位置：最左侧「操作」面板（区域画笔所在面板）底部，紧随 el-collapse。
     * 查看器是打包产物，左栏由 Vue 渲染，脚本执行时可能还没挂出来，
     * 因此找不到宿主就返回 null，由下面的 MutationObserver 重试。
     */
    function findLeftPanel() {
        const panel = document.querySelector('.left-panel');
        if (!panel) {
            return null;
        }
        const collapse = panel.querySelector('.el-collapse');
        const anchor =
            collapse && collapse.parentElement === panel ? collapse : null;
        return { panel, anchor };
    }

    function mountRoot() {
        const host = findLeftPanel();
        if (!host) {
            return null;
        }
        let root = document.getElementById(ROOT_ID);
        if (root && root.parentElement === host.panel) {
            return root;
        }
        if (root) {
            root.remove();
        }
        root = document.createElement('div');
        root.id = ROOT_ID;
        if (host.anchor) {
            host.anchor.insertAdjacentElement('afterend', root);
        } else {
            host.panel.appendChild(root);
        }
        return root;
    }

    function render() {
        if (role !== 'doctor') {
            const existing = document.getElementById(ROOT_ID);
            if (existing) {
                existing.remove();
            }
            return;
        }
        ensureStyle();
        const root = mountRoot();
        if (!root) {
            return;
        }
        root.innerHTML = '';

        if (detectedAt) {
            const badge = document.createElement('div');
            badge.className = 'dc-done';
            badge.textContent = '检测完成 ' + formatTime(detectedAt);
            root.appendChild(badge);
            return;
        }

        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'dc-button';
        button.textContent = submitting ? '记录中…' : '检测完成';
        button.disabled = submitting;
        button.addEventListener('click', onConfirm);
        root.appendChild(button);

        const hint = document.createElement('div');
        hint.className = 'dc-hint';
        hint.textContent = '确认后记录当前时间，不可修改';
        root.appendChild(hint);
        rendered = true;
    }

    async function onConfirm() {
        if (submitting) {
            return;
        }
        const ok = window.confirm(
            '确认该病例检测已完成？\n\n将记录服务器当前时间，确认后不能修改，只能由审核人员追加更正记录。'
        );
        if (!ok) {
            return;
        }
        submitting = true;
        render();
        try {
            const response = await fetch(
                `${API_BASE}/cases/${encodeURIComponent(caseId)}/complete_detection`,
                {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({}),
                }
            );
            const data = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(data.error || `HTTP ${response.status}`);
            }
            detectedAt = data.detected_at || new Date().toISOString();
            window.dispatchEvent(new CustomEvent('qptiff-detection-completed', {
                detail: { caseId, detectedAt },
            }));
        } catch (error) {
            window.alert('记录检测完成时间失败：' + error.message);
        } finally {
            submitting = false;
            render();
        }
    }

    async function loadState() {
        try {
            const meResponse = await fetch(`${API_BASE}/me`, { credentials: 'same-origin' });
            if (!meResponse.ok) {
                return;
            }
            const me = await meResponse.json();
            role = me.role || '';
            if (role !== 'doctor') {
                return;
            }
            const stateResponse = await fetch(
                `${API_BASE}/workflow_state?case_id=${encodeURIComponent(caseId)}`,
                { credentials: 'same-origin' }
            );
            if (stateResponse.ok) {
                const state = await stateResponse.json();
                detectedAt = (state && state.case && state.case.detected_at) || '';
            }
            render();
        } catch (error) {
            console.warn('检测完成按钮初始化失败:', error);
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', loadState);
    } else {
        loadState();
    }

    // 左栏（操作面板）由 Vue 异步渲染：宿主未出现时靠观察器补挂，被重渲染顶掉时也补回来
    const retryObserver = new MutationObserver(() => {
        if (role !== 'doctor') {
            return;
        }
        const root = document.getElementById(ROOT_ID);
        if (!root || !root.isConnected) {
            render();
        }
    });
    retryObserver.observe(document.body, { childList: true, subtree: true });

    // 转交/归档等动作可能改变状态，页面内路由切换时重新取一次
    window.addEventListener('hashchange', () => {
        if (!rendered || detectedAt) {
            loadState();
        }
    });
})();
