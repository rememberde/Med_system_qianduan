import { CONFIG } from './config.js';

export function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;',
    }[ch]));
}

export function formatChinaTime(value) {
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

export function fileToDataUrl(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(reader.error || new Error('读取文件失败'));
        reader.readAsDataURL(file);
    });
}

export function createFileChunks(file, chunkSize) {
    const chunks = [];
    let start = 0;
    let index = 0;
    while (start < file.size) {
        const end = Math.min(start + chunkSize, file.size);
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

export function calcFileMd5(file, chunkSize) {
    return new Promise((resolve, reject) => {
        const worker = new Worker(`${CONFIG.VIEWER_PATH}hash.worker.js`);
        worker.postMessage({ file, chunkSize });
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

export function inferFieldsFromFileName(fileName) {
    const sampleMatch = fileName.match(/[A-Za-z]{1,4}[-_ ]?\d{3,}/);
    return {
        sampleId: sampleMatch ? sampleMatch[0].replace(/\s+/g, '') : '',
    };
}

export function auditDateTimeToIso(value) {
    if (!value) return '';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    return date.toISOString();
}

export function statDateTimeInput(date) {
    const pad = (value) => String(value).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function comboMatch(options, keyword) {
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
