export default class LabelTextContextMenu {
    constructor() {
        this.node = this._createNode();
        this.callbacks = null;
        this._bindEvents();
    }

    show([x, y], { rename, delete: del }) {
        this.callbacks = { rename, delete: del };
        this.node.style.left = x + 'px';
        this.node.style.top = y + 'px';
        this.node.style.display = 'block';
        // 只拦截一次全局点击（左键）来隐藏菜单
        document.addEventListener('pointerdown', this._hideAndKill, { capture: true });
    }

    hide() {
        this.node.style.display = 'none';
        this.callbacks = null;
        document.removeEventListener('pointerdown', this._hideAndKill, { capture: true });
    }

    _createNode() {
        const d = document.createElement('div');
        d.style.cssText = `position:absolute;background:#fff;border:1px solid #ccc;border-radius:4px;padding:4px 0;display:none;z-index:1000;box-shadow:2px 2px 6px rgba(0,0,0,.2);font-size:14px;`;
        d.innerHTML = `
      <div data-action="rename" style="padding:6px 12px;cursor:pointer;">修改标签</div>
      <div data-action="delete" style="padding:6px 12px;cursor:pointer;">删除标签</div>`;
        document.body.appendChild(d);
        // d.addEventListener('click', (e) => this._handleClick(e));
        return d;
    }

    _handleClick(e) {
        const action = e.target.dataset.action;
        if (action === 'rename') this.callbacks.rename?.();
        if (action === 'delete') this.callbacks.delete?.();
        this.hide();
    }

    _bindEvents() {
        this.node.addEventListener('click', (e) => this._handleClick(e));
    }

    _hideAndKill = (e) => {
        if (e.button === 0 && !this.node.contains(e.target)) {
            e.stopPropagation();
            this.hide();
        }
    };

    _delete() {
        if (!confirm(`删除标签"${this.ctxFeature.get('label')}"?`)) return;
        const feature = this.ctxFeature;
        const id = feature.getId();
        const label = feature.get('label');
        console.log('删除标签:', id, label);
        const moduleKey = `${this.namespace}Shape`;
        const controller = this.store?.state?.[moduleKey]?.shapeDrawController;

        // 如果是区域，需要删除属于该区域的所有细胞
        if (label === 'region') {
            const regionId = id;
            // 获取所有细胞
            const allCells = controller?.getAllCells?.() || [];
            // 找出属于该区域的细胞
            const cellsInRegion = allCells.filter(cell => String(cell.get('regionId')) === String(regionId));

            const cellIds = cellsInRegion.map(cell => cell.getId());
            if (cellIds.length) {
                this.store.dispatch(`${this.namespace}Shape/deleteByIds`, cellIds);
                this.store.dispatch(`${this.namespace}Label/deleteLabels`, cellIds);
            }

            console.log(`已删除区域 ${regionId} 及其包含的 ${cellsInRegion.length} 个细胞`);
        }

        // 删除区域本身
        controller?.deleteById?.(id);
        this.store.dispatch(`${this.namespace}Label/deleteLabel`, id);

        // 只有在Modify交互存在时才重新创建，确保与绘制画笔状态一致
        if (controller?.modify) {
            this._recreateModifyInteraction();
        }
    }
}
