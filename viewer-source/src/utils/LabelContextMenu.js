import { editLabelViaDialog } from '@/utils/labelEditFlow';
import { isRegionFeature } from '@/utils/regionMembership';

export default class LabelContextMenu {
    constructor(map, source, store, namespace) {
        this.map = map;
        this.source = source;
        this.store = store;
        this.namespace = namespace;

        this.ctxFeature = null;          // 当前右键对应的要素
        this.menuNode = this._createNode();
        this._bindMapEvents();
    }

    show(feature, pixel) {
        this.ctxFeature = feature;
        const viewport = this.map.getViewport();
        const rect = viewport.getBoundingClientRect();
        this.menuNode.style.left = rect.left + pixel[0] + 'px';
        this.menuNode.style.top = rect.top + pixel[1] + 'px';
        this.menuNode.style.display = 'block';
        viewport.addEventListener('pointerdown', this._killNextPointerDown, { once: true, capture: true });
    }

    hide() {
        this.menuNode.style.display = 'none';
        this.ctxFeature = null;
        this.map.getViewport().removeEventListener('pointerdown', this._killNextPointerDown, true);
    }

    _createNode() {
        const d = document.createElement('div');
        d.style.cssText = `
      position:absolute;background:#fff;border:1px solid #ccc;
      border-radius:4px;padding:4px 0;display:none;z-index:1000;
      box-shadow:2px 2px 6px rgba(0,0,0,.2);font-size:14px;`;
        d.innerHTML = `
      <div data-action="rename" style="padding:6px 12px;cursor:pointer;">修改标签</div>
      <div data-action="delete" style="padding:6px 12px;cursor:pointer;">删除图像</div>`;
        document.body.appendChild(d);

        d.addEventListener('click', (e) => this._handleClick(e));
        return d;
    }

    _handleClick(e) {
        const action = e.target.dataset.action;
        if (!action || !this.ctxFeature) return;
        if (action === 'rename') this._rename();
        if (action === 'delete') this._delete();
        this.hide();
    }

    async _rename() {
        const feature = this.ctxFeature;
        if (!feature) return;
        const id = feature.getId();
        const currentLabels = this.store.getters[`${this.namespace}Label/getLabels`];
        const currentLabel = currentLabels.find((label) => label.id === id);
        await editLabelViaDialog({
            store: this.store,
            namespace: this.namespace,
            feature,
            label: {
                id,
                labelName: currentLabel?.labelName || feature.get('label'),
                regionId: currentLabel?.regionId ?? feature.get('regionId'),
                isSelected: currentLabel?.isSelected,
                submitted: currentLabel?.submitted,
            },
        });
    }

    _delete() {
        const feature = this.ctxFeature;
        const label = feature.get('label');
        const id = feature.getId();
        const moduleKey = `${this.namespace}Shape`;
        const controller = this.store?.state?.[moduleKey]?.shapeDrawController;

        // 如果是区域，需要删除属于该区域的所有细胞
        if (isRegionFeature(feature)) {
            const regionId = id;
            const drawController = this.store?.state?.["drawShape"]?.shapeDrawController;
            const cellsInRegion = drawController
                ? drawController.getFeaturesInRegion(feature, regionId)
                : [];

            if (!confirm(`删除区域"${label}"及其包含的 ${cellsInRegion.length} 个标注对象?`)) return;

            const cellIds = cellsInRegion.map(cell => cell.getId());
            if (cellIds.length) {
                this.store.dispatch(`drawShape/deleteByIds`, cellIds);
                this.store.dispatch(`drawLabel/deleteLabels`, cellIds);
            }
            this.store.dispatch('cellSummary/deleteRegionBaseline', regionId);

            console.log(`已删除区域 ${regionId} 及其包含的 ${cellsInRegion.length} 个细胞`);
        } else {
            // 非区域要素的普通删除确认
            if (!confirm(`删除标签"${label}"?`)) return;
        }

        // 删除要素本身
        controller?.deleteById?.(id);
        this.store.dispatch(`${this.namespace}Label/deleteLabel`, id);

        // 只有在Modify交互存在时才重新创建，确保与绘制画笔状态一致
        if (controller?.modify) {
            this._recreateModifyInteraction();
        }
    }

    _recreateModifyInteraction() {
        // 查找ShapeDrawController实例并重新创建Modify交互
        const moduleKey = `${this.namespace}Shape`;
        const controller = this.store?.state?.[moduleKey]?.shapeDrawController;
        if (controller?._createModifyInteraction) {
            controller._createModifyInteraction();
        }
    }

    _bindMapEvents() {
        this.map.on('pointerdrag', () => this.hide());
    }

    _killNextPointerDown = (e) => {
        if (e.button !== 0) return;
        e.stopPropagation(); // 阻止 Draw 收到事件
        this.hide();         // 同时关闭菜单
    }
}
