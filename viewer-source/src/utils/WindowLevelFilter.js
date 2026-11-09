/**
 * WindowLevelFilter 类
 * @description 实现 ImageJ 的 Window/Level 滤镜功能
 * Window/Level 算法: newPixel = ((pixel - level) / window) * 255
 */
export default class WindowLevelFilter {
    /**
     * 构造函数
     * @param {number} window - 窗口宽度,控制对比度
     * @param {number} level - 窗口中心,控制亮度
     */
    constructor(window = 80, level = 80, red = 100, green = 100, blue = 100) {
        this.window = window;
        this.level = level;
        this.red = red;
        this.green = green;
        this.blue = blue;
        this.enabled = false;
    }

    /**
     * 设置窗口宽度
     * @param {number} window - 窗口宽度
     */
    setWindow(window) {
        this.window = window;
    }

    /**
     * 设置窗口中心
     * @param {number} level - 窗口中心
     */
    setLevel(level) {
        this.level = level;
    }

    setColorBalance(red = 100, green = 100, blue = 100) {
        this.red = red;
        this.green = green;
        this.blue = blue;
    }

    /**
     * 启用或禁用滤镜
     * @param {boolean} enabled - 是否启用
     */
    setEnabled(enabled) {
        this.enabled = enabled;
    }

    /**
     * 检查滤镜是否启用
     * @returns {boolean}
     */
    isEnabled() {
        return this.enabled;
    }

    /**
     * 对单个像素应用 Window/Level 变换
     * @private
     * @param {number} pixel - 原始像素值 (0-255)
     * @returns {number} 变换后的像素值 (0-255)
     */
    _applyToPixel(pixel) {
        const result = ((pixel - this.level) / this.window) * 255;
        return Math.max(0, Math.min(255, Math.round(result)));
    }

    _applyColorGain(pixel, gainPercent) {
        const result = pixel * (gainPercent / 100);
        return Math.max(0, Math.min(255, Math.round(result)));
    }

    /**
     * 对图像数据应用 Window/Level 滤镜
     * @param {ImageData} imageData - 图像数据对象
     * @returns {ImageData} 处理后的图像数据
     */
    apply(imageData) {
        if (!this.enabled) {
            return imageData;
        }

        const data = imageData.data;
        const length = data.length;

        for (let i = 0; i < length; i += 4) {
            data[i] = this._applyColorGain(this._applyToPixel(data[i]), this.red);
            data[i + 1] = this._applyColorGain(this._applyToPixel(data[i + 1]), this.green);
            data[i + 2] = this._applyColorGain(this._applyToPixel(data[i + 2]), this.blue);
            data[i + 3] = 255;
        }

        return imageData;
    }

    /**
     * 对 canvas 应用 Window/Level 滤镜
     * @param {HTMLCanvasElement} canvas - canvas 元素
     * @returns {HTMLCanvasElement} 处理后的 canvas
     */
    applyToCanvas(canvas) {
        if (!this.enabled) {
            return canvas;
        }

        const ctx = canvas.getContext('2d');
        const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
        const processedData = this.apply(imageData);
        ctx.putImageData(processedData, 0, 0);

        return canvas;
    }

    /**
     * 重置滤镜参数
     */
    reset() {
        this.window = 80;
        this.level = 80;
        this.red = 100;
        this.green = 100;
        this.blue = 100;
        this.enabled = false;
    }
}
