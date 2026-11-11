/* 右键删除确认：用居中弹层替代浏览器原生 confirm（原生框固定在页面顶部，和「修改标签」弹窗位置不一致）。 */
(function () {
    'use strict';

    if (!new URLSearchParams(location.search).get('case_id')) return;

    let backdrop = null;
    let titleNode = null;
    let messageNode = null;
    let pendingItem = null;
    let bypass = false;

    function ensureUi() {
        if (backdrop) return;
        const style = document.createElement('style');
        style.textContent = `
          .qptiff-confirm[hidden] { display:none; }
          .qptiff-confirm { position:fixed; inset:0; z-index:3000; display:flex; align-items:center; justify-content:center;
            background:rgba(0,0,0,.5); backdrop-filter:blur(2px); -webkit-backdrop-filter:blur(2px); }
          .qptiff-confirm__card { width:min(420px, calc(100vw - 32px)); box-sizing:border-box; padding:20px;
            background:#fff; border-radius:14px; box-shadow:0 24px 60px rgba(15,23,27,.34);
            font-family:inherit; color:#1f2d33; animation:qptiff-confirm-in .16s ease-out; }
          @keyframes qptiff-confirm-in { from { opacity:0; transform:translateY(6px) scale(.98); } to { opacity:1; transform:none; } }
          .qptiff-confirm__title { display:flex; align-items:center; gap:10px; margin:0 0 10px;
            font-size:16px; font-weight:700; line-height:1.3; }
          .qptiff-confirm__badge { flex:0 0 auto; display:inline-flex; align-items:center; justify-content:center;
            width:24px; height:24px; border-radius:50%; background:#fdeceb; color:#b42318;
            font-size:14px; font-weight:700; line-height:1; }
          .qptiff-confirm__text { margin:0; color:#52626b; font-size:13px; line-height:1.7; }
          .qptiff-confirm__actions { display:flex; justify-content:flex-end; gap:10px; margin-top:18px; }
          .qptiff-confirm__actions button { min-width:84px; height:34px; padding:0 14px; border-radius:9px;
            border:1px solid #dde5e9; background:#fff; color:#33454d; font-family:inherit; font-size:13px;
            font-weight:600; cursor:pointer; transition:background .16s ease, border-color .16s ease, color .16s ease; }
          .qptiff-confirm__actions button:hover { background:#f2f6f7; }
          .qptiff-confirm__actions button:focus { outline:none; }
          .qptiff-confirm__actions button:focus-visible { outline:2px solid rgba(15,118,110,.4); outline-offset:2px; }
          .qptiff-confirm__actions .is-danger { border-color:#e7b4ae; background:#b42318; color:#fff; }
          .qptiff-confirm__actions .is-danger:hover { background:#95190f; border-color:#95190f; }
        `;
        document.head.appendChild(style);

        backdrop = document.createElement('div');
        backdrop.className = 'qptiff-confirm';
        backdrop.hidden = true;
        backdrop.setAttribute('role', 'presentation');

        const card = document.createElement('div');
        card.className = 'qptiff-confirm__card';
        card.setAttribute('role', 'dialog');
        card.setAttribute('aria-modal', 'true');
        card.setAttribute('aria-labelledby', 'qptiff-confirm-title');

        const title = document.createElement('h3');
        title.className = 'qptiff-confirm__title';
        title.id = 'qptiff-confirm-title';
        const badge = document.createElement('span');
        badge.className = 'qptiff-confirm__badge';
        badge.setAttribute('aria-hidden', 'true');
        badge.textContent = '!';
        const titleText = document.createElement('span');
        titleText.textContent = '确认删除';
        titleNode = titleText;
        title.append(badge, titleText);

        messageNode = document.createElement('p');
        messageNode.className = 'qptiff-confirm__text';

        const actions = document.createElement('div');
        actions.className = 'qptiff-confirm__actions';
        const cancel = document.createElement('button');
        cancel.type = 'button';
        cancel.textContent = '取消';
        cancel.addEventListener('click', cancelDelete);
        const ok = document.createElement('button');
        ok.type = 'button';
        ok.className = 'is-danger';
        ok.textContent = '删除';
        ok.addEventListener('click', confirmDelete);
        actions.append(cancel, ok);

        card.append(title, messageNode, actions);
        backdrop.appendChild(card);
        document.body.appendChild(backdrop);
    }

    // 用右键位置的命中结果还原原来的区域名/细胞数，取不到就退回通用文案
    function describeTarget(menu) {
        try {
            const store = window.__vuex_store__;
            const area = store?.state?.areaShape?.shapeDrawController;
            const map = area?.mapViewer?.map;
            if (!map) return null;
            const menuRect = menu.getBoundingClientRect();
            const viewRect = map.getViewport().getBoundingClientRect();
            const pixel = [menuRect.left - viewRect.left, menuRect.top - viewRect.top];
            let hit = null;
            map.forEachFeatureAtPixel(pixel, (feature) => { if (!hit) hit = feature; return true; }, { hitTolerance: 4 });
            if (!hit) return null;
            const id = hit.getId();
            const label = hit.get?.('label') || '未命名对象';
            const regions = area.getAllRegions?.() || [];
            const isRegion = regions.some((region) => String(region.getId()) === String(id));
            if (!isRegion) {
                return { title: '删除标签', text: `确认删除标签「${label}」？删除后不可撤销。` };
            }
            const cells = store?.state?.drawShape?.shapeDrawController?.getFeaturesInRegion?.(hit, id) || [];
            return { title: '删除区域', text: `将删除区域「${label}」及其包含的 ${cells.length} 个标注对象，操作不可撤销。` };
        } catch (error) {
            return null;
        }
    }

    function openConfirm(item) {
        ensureUi();
        pendingItem = item;
        const described = describeTarget(item.parentElement) || {
            title: '确认删除',
            text: '将删除选中的标注对象；若选中的是区域，区域内已标注的细胞会一并删除。此操作不可撤销。',
        };
        titleNode.textContent = described.title;
        messageNode.textContent = described.text;
        backdrop.hidden = false;
        backdrop.querySelector('.is-danger').focus({ preventScroll: true });
    }

    function close() {
        if (backdrop) backdrop.hidden = true;
    }

    function hideMenu(item) {
        const menu = item && item.parentElement;
        if (menu && menu.parentElement === document.body) menu.style.display = 'none';
    }

    function cancelDelete() {
        const item = pendingItem;
        pendingItem = null;
        close();
        hideMenu(item);
    }

    function confirmDelete() {
        const item = pendingItem;
        pendingItem = null;
        close();
        if (!item) return;
        // 复用原菜单的删除逻辑：让内部 confirm 直接放行，避免再弹一次原生框
        const nativeConfirm = window.confirm;
        bypass = true;
        window.confirm = function () { return true; };
        try {
            item.click();
        } finally {
            window.confirm = nativeConfirm;
            bypass = false;
        }
    }

    document.addEventListener('click', function (event) {
        if (bypass) return;
        const target = event.target instanceof Element ? event.target : null;
        const item = target && target.closest('[data-action="delete"]');
        if (!item) return;
        const menu = item.parentElement;
        if (!menu || menu.parentElement !== document.body) return;
        if (!menu.querySelector('[data-action="rename"]')) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        openConfirm(item);
    }, true);

    document.addEventListener('keydown', function (event) {
        if (event.key !== 'Escape' || !backdrop || backdrop.hidden) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        cancelDelete();
    }, true);
})();
