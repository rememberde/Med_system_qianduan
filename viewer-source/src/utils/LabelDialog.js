import {
    buildLabelFromCounts,
    buildSignalLabel,
    normalizeSignalClass,
} from '@/utils/cellSummaryParse';

/**
 * 标签输入对话框类
 * @description 用于处理标签输入和区域选择的对话框
 */
export default class LabelDialog {
    /**
     * 构造函数
     * @param {Object} options - 配置选项
     * @param {string} options.defaultLabel - 默认标签
     * @param {Array} options.regions - 可用区域列表
     * @param {HTMLElement} options.container - 对话框容器，默认为body
     */
    constructor(options = {}) {
        this.defaultLabel = options.defaultLabel || 'cell';
        this.regions = options.regions || [];
        this.container = options.container || document.body;

        // 创建对话框元素
        this.dialog = this._createDialog();
        this.input = this.dialog.querySelector('input');
        this.select = this.dialog.querySelector('select');
        this.confirmBtn = this.dialog.querySelector('.confirm-btn');
        this.cancelBtn = this.dialog.querySelector('.cancel-btn');

        // 添加事件监听
        this._addEventListeners();
    }

    /**
     * 创建对话框元素
     * @returns {HTMLElement} 对话框DOM元素
     */
    _createDialog() {
        const dialog = document.createElement('div');
        dialog.className = 'label-dialog';
        dialog.innerHTML = `
            <div class="label-dialog-overlay"></div>
            <div class="label-dialog-content">
                <h3>输入标签信息</h3>
                
                <!-- 文本输入模式 -->
                <div class="label-dialog-form text-input-mode">
                    <div class="form-group">
                        <label for="label-input">标签名称：</label>
                        <input type="text" id="label-input" placeholder="请输入标签名称">
                    </div>
                    <div class="form-group region-group">
                        <label for="region-select">所属区域：</label>
                        <select id="region-select">
                            <option value="-1">不选择区域</option>
                        </select>
                    </div>
                </div>
                
                <!-- 数字输入模式（用于绘制画笔） -->
                <div class="label-dialog-form number-input-mode" style="display: none;">
                    <div class="form-group">
                        <label>红点数量：</label>
                        <input type="number" id="red-points-input" min="0" value="0" placeholder="0">
                    </div>
                    <div class="form-group">
                        <label>绿点数量：</label>
                        <input type="number" id="green-points-input" min="0" value="0" placeholder="0">
                    </div>
                    <div class="form-group">
                        <label>黄点数量：</label>
                        <input type="number" id="yellow-points-input" min="0" value="0" placeholder="0">
                    </div>
                    <div class="form-group">
                        <label>细胞数量：</label>
                        <input type="number" id="cell-count-input" min="0" value="1" placeholder="0">
                    </div>
                    <div class="form-group region-group">
                        <label for="region-select-number">所属区域：</label>
                        <select id="region-select-number">
                            <option value="-1">不选择区域</option>
                        </select>
                    </div>
                </div>

                <!-- 固定荧光点类别模式（用于单个荧光点反馈训练） -->
                <div class="label-dialog-form signal-input-mode" style="display: none;">
                    <div class="form-group">
                        <label for="signal-class-select">荧光点类别：</label>
                        <select id="signal-class-select">
                            <option value="red">红点</option>
                            <option value="green">绿点</option>
                            <option value="yellow">黄点</option>
                        </select>
                    </div>
                    <div class="form-group region-group">
                        <label for="region-select-signal">所属区域：</label>
                        <select id="region-select-signal">
                            <option value="-1">不选择区域</option>
                        </select>
                    </div>
                </div>
                
                <div class="label-dialog-actions">
                    <button class="cancel-btn">取消</button>
                    <button class="confirm-btn">确定</button>
                </div>
            </div>
        `;

        // 添加样式
        this._addStyles(dialog);

        return dialog;
    }

    /**
     * 添加对话框样式
     * @param {HTMLElement} dialog - 对话框元素
     */
    _addStyles(dialog) {
        const style = document.createElement('style');
        style.textContent = `
            .label-dialog {
                position: fixed;
                inset: 0;
                display: flex;
                align-items: center;
                justify-content: center;
                z-index: 10000;
                font-family: "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
            }

            .label-dialog-overlay {
                position: absolute;
                inset: 0;
                background: rgba(15, 23, 27, 0.45);
            }

            .label-dialog-content {
                position: relative;
                width: min(400px, calc(100vw - 32px));
                padding: 22px 22px 18px;
                border: 1px solid #e8ecef;
                border-radius: 12px;
                background: #fff;
                box-shadow: 0 12px 32px rgba(15, 23, 27, 0.16);
                box-sizing: border-box;
            }

            .label-dialog-content h3 {
                margin: 0 0 16px;
                font-size: 16px;
                font-weight: 650;
                color: #1f2a30;
                letter-spacing: 0.01em;
            }

            .label-dialog-form {
                margin-bottom: 18px;
            }

            .form-group {
                margin-bottom: 14px;
            }

            .form-group:last-child {
                margin-bottom: 0;
            }

            .form-group label {
                display: block;
                margin: 0 0 8px;
                font-size: 13px;
                font-weight: 600;
                color: #1f2a30;
            }

            .form-group input,
            .form-group select {
                width: 100%;
                min-height: 40px;
                padding: 8px 12px;
                border: 1px solid #d8dee3;
                border-radius: 8px;
                background: #fff;
                color: #1f2a30;
                font-size: 14px;
                box-sizing: border-box;
            }

            .form-group input:focus,
            .form-group select:focus {
                outline: none;
                border-color: #0f766e;
                box-shadow: 0 0 0 3px rgba(15, 118, 110, 0.15);
            }

            .label-dialog-actions {
                display: flex;
                justify-content: flex-end;
                gap: 10px;
            }

            .label-dialog-actions button {
                min-height: 36px;
                padding: 0 16px;
                border-radius: 8px;
                font-size: 14px;
                font-weight: 600;
                cursor: pointer;
                transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;
            }

            .cancel-btn {
                border: 1px solid #d8dee3;
                background: #fff;
                color: #5b6b73;
            }

            .cancel-btn:hover {
                border-color: #0f766e;
                background: #ccfbf1;
                color: #0f766e;
            }

            .confirm-btn {
                border: 1px solid #0f766e;
                background: #0f766e;
                color: #fff;
            }

            .confirm-btn:hover {
                border-color: #0b5c56;
                background: #0b5c56;
            }
        `;

        dialog.appendChild(style);
    }

    /**
     * 添加事件监听
     */
    _addEventListeners() {
        // 点击确认按钮
        this.confirmBtn.addEventListener('click', () => {
            this._handleConfirm();
        });

        // 点击取消按钮
        this.cancelBtn.addEventListener('click', () => {
            this._handleCancel();
        });

        // 按下回车键确认
        this.input.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                this._handleConfirm();
            }
        });

        // 点击遮罩层关闭
        this.dialog.querySelector('.label-dialog-overlay').addEventListener('click', () => {
            this._handleCancel();
        });
    }

    /**
     * 处理确认按钮点击
     */
    _handleConfirm() {
        const isNumberMode = this.dialog.querySelector('.number-input-mode').style.display !== 'none';
        const isSignalMode = this.dialog.querySelector('.signal-input-mode').style.display !== 'none';
        let label;
        let regionId;
        let signalClass = null;

        if (isSignalMode) {
            signalClass = normalizeSignalClass(
                this.dialog.querySelector('#signal-class-select').value
            ) || 'red';
            regionId = parseInt(this.dialog.querySelector('#region-select-signal').value, 10);
            label = buildSignalLabel(signalClass);
        } else if (isNumberMode) {
            const redPoints = parseInt(this.dialog.querySelector('#red-points-input').value, 10) || 0;
            const greenPoints = parseInt(this.dialog.querySelector('#green-points-input').value, 10) || 0;
            const yellowPoints = parseInt(this.dialog.querySelector('#yellow-points-input').value, 10) || 0;
            const cellCount = parseInt(this.dialog.querySelector('#cell-count-input').value, 10) || 0;
            regionId = parseInt(this.dialog.querySelector('#region-select-number').value, 10);
            label = buildLabelFromCounts({
                red: redPoints,
                green: greenPoints,
                yellow: yellowPoints,
                cellCount,
            });
        } else {
            // 文本输入模式：直接使用用户输入的标签
            label = this.input.value.trim() || this.defaultLabel;
            regionId = parseInt(this.select.value, 10);
        }

        const validationMessage = this.validateLabel?.(label);
        if (validationMessage) {
            this.validationError.textContent = validationMessage;
            this.input.setAttribute('aria-invalid', 'true');
            this.input.focus();
            return;
        }
        this.hide();
        this.resolve({ label, regionId, signalClass });
    }

    /**
     * 处理取消按钮点击
     */
    _handleCancel() {
        this.hide();
        this.resolve(null);
    }

    /**
     * 更新区域列表
     * @param {Array} regions - 新的区域列表
     */
    updateRegions(regions) {
        this.regions = regions || [];
        this._renderRegions();
    }

    /**
     * 渲染区域下拉列表
     */
    _renderRegions() {
        // 清空现有选项，保留默认选项
        this.select.innerHTML = '<option value="-1">不选择区域</option>';
        const numberSelect = this.dialog.querySelector('#region-select-number');
        const signalSelect = this.dialog.querySelector('#region-select-signal');
        numberSelect.innerHTML = '<option value="-1">不选择区域</option>';
        signalSelect.innerHTML = '<option value="-1">不选择区域</option>';

        // 添加区域选项
        this.regions.forEach(region => {
            const option = document.createElement('option');
            option.value = region.id;
            option.textContent = `${region.label} (ID: ${region.id})`;
            this.select.appendChild(option);

            const numberOption = document.createElement('option');
            numberOption.value = region.id;
            numberOption.textContent = `${region.label} (ID: ${region.id})`;
            numberSelect.appendChild(numberOption);

            const signalOption = document.createElement('option');
            signalOption.value = region.id;
            signalOption.textContent = `${region.label} (ID: ${region.id})`;
            signalSelect.appendChild(signalOption);
        });
    }

    /**
     * 显示对话框
     * @param {Object} options - 显示选项
     * @param {string} options.defaultLabel - 默认标签
     * @param {Array} options.regions - 可用区域列表
     * @param {boolean} options.showRegionSelect - 是否显示区域选择，默认为true
     * @param {boolean} options.useNumberMode - 是否使用数字输入模式（用于绘制画笔），默认为false
     * @param {string} [options.title] - 对话框标题
     * @param {{red,green,yellow,cellCount}} [options.initialCounts] - 数字模式初始值
     * @param {number} [options.regionId] - 预选所属区域
     * @returns {Promise} 返回Promise，resolve时返回标签和区域ID，reject时返回null
     */
    show(options = {}) {
        this.validateLabel = options.validateLabel || null;
        if (!this.validationError) {
            this.validationError = document.createElement('div');
            this.validationError.setAttribute('role', 'alert');
            this.validationError.style.cssText = 'color:#c2410c;margin-top:8px;font-size:14px;';
            this.input.insertAdjacentElement('afterend', this.validationError);
            this.input.addEventListener('input', () => {
                this.validationError.textContent = '';
                this.input.removeAttribute('aria-invalid');
            });
        }
        this.validationError.textContent = '';
        this.input.removeAttribute('aria-invalid');
        // 更新配置
        if (options.defaultLabel) {
            this.defaultLabel = options.defaultLabel;
        }

        if (options.regions) {
            this.updateRegions(options.regions);
        }

        const titleEl = this.dialog.querySelector('h3');
        if (titleEl) {
            titleEl.textContent = options.title || '输入标签信息';
        }

        // 判断使用哪种输入模式
        const useNumberMode = options.useNumberMode === true;
        const useSignalMode = options.useSignalMode === true;
        const textInputMode = this.dialog.querySelector('.text-input-mode');
        const numberInputMode = this.dialog.querySelector('.number-input-mode');
        const signalInputMode = this.dialog.querySelector('.signal-input-mode');

        if (useSignalMode) {
            textInputMode.style.display = 'none';
            numberInputMode.style.display = 'none';
            signalInputMode.style.display = 'block';

            const signalClass = normalizeSignalClass(options.signalClass) || 'red';
            this.dialog.querySelector('#signal-class-select').value = signalClass;

            const signalRegionSelect = this.dialog.querySelector('#region-select-signal');
            if (options.regionId !== undefined && options.regionId !== null) {
                signalRegionSelect.value = String(options.regionId);
            }

            const regionGroup = signalInputMode.querySelector('.region-group');
            if (options.showRegionSelect === false) {
                regionGroup.style.display = 'none';
            } else {
                regionGroup.style.display = 'block';
            }
        } else if (useNumberMode) {
            // 数字输入模式
            textInputMode.style.display = 'none';
            numberInputMode.style.display = 'block';
            signalInputMode.style.display = 'none';

            const initial = options.initialCounts || {};
            this.dialog.querySelector('#red-points-input').value =
                Number(initial.red) || 0;
            this.dialog.querySelector('#green-points-input').value =
                Number(initial.green) || 0;
            this.dialog.querySelector('#yellow-points-input').value =
                Number(initial.yellow) || 0;
            this.dialog.querySelector('#cell-count-input').value =
                initial.cellCount !== undefined ? Number(initial.cellCount) || 0 : 1;

            const numberSelect = this.dialog.querySelector('#region-select-number');
            if (options.regionId !== undefined && options.regionId !== null) {
                numberSelect.value = String(options.regionId);
            }

            // 显示或隐藏区域选择
            const regionGroup = numberInputMode.querySelector('.region-group');
            if (options.showRegionSelect === false) {
                regionGroup.style.display = 'none';
            } else {
                regionGroup.style.display = 'block';
            }
        } else {
            // 文本输入模式
            textInputMode.style.display = 'block';
            numberInputMode.style.display = 'none';
            signalInputMode.style.display = 'none';

            // 设置默认值
            this.input.value = this.defaultLabel;

            // 显示或隐藏区域选择
            const regionGroup = textInputMode.querySelector('.region-group');
            if (options.showRegionSelect === false) {
                regionGroup.style.display = 'none';
            } else {
                regionGroup.style.display = 'block';
            }
        }

        // 显示对话框
        this.container.appendChild(this.dialog);
        if (useNumberMode) {
            this.dialog.querySelector('#red-points-input').focus();
            this.dialog.querySelector('#red-points-input').select();
        } else {
            this.input.focus();
            this.input.select();
        }

        // 返回Promise
        return new Promise((resolve) => {
            this.resolve = resolve;
        });
    }

    /**
     * 隐藏对话框
     */
    hide() {
        if (this.dialog.parentNode) {
            this.dialog.parentNode.removeChild(this.dialog);
        }
    }

    /**
     * 销毁对话框
     */
    destroy() {
        this.hide();
        // 移除事件监听
        this.confirmBtn.removeEventListener('click', this._handleConfirm);
        this.cancelBtn.removeEventListener('click', this._handleCancel);
        this.input.removeEventListener('keypress', this._handleKeyPress);
    }
}
