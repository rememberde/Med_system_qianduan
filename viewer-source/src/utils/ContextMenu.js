export default class ContextMenu {   // 改名也可
    constructor() {
        this.node = this._createNode();
        this._bindEvents();
    }
    show([x, y], { rename, delete: del }) {
        this.callbacks = { rename, delete: del };
        this.node.style.left = x + 'px';
        this.node.style.top = y + 'px';
        this.node.style.display = 'block';
        // 拦截下一次点击
        document.addEventListener('pointerdown', this._hideAndKill, { once: true, capture: true });
    }
    hide() {
        this.node.style.display = 'none';
        this.callbacks = null;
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
        if (action === 'rename') this.callbacks.rename?.();
        if (action === 'delete') this.callbacks.delete?.();
        this.hide();
    }
    _bindEvents() {
        this.node.addEventListener('click', (e) => this._handleClick(e));
    }
    _hideAndKill = (e) => {
        if (e.button === 0) e.stopPropagation(); // 阻止绘制
        this.hide();
    }
}