import { CONFIG, globalState, QPTIFF_CHUNK_SIZE } from './config.js';
import { calcFileMd5, createFileChunks } from './utils.js';

export async function apiFetch(url, options = {}) {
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
            const isLoginRequest = new URL(targetUrl, location.origin).pathname === `${CONFIG.API_BASE}/login`;
            if (isLoginRequest) {
                throw new Error(data.error || data.message || '用户名、密码或角色不正确');
            }
            globalState.currentUser = null;
            throw new Error('UNAUTHORIZED');
        }
        throw new Error(data.error || data.message || '请求失败');
    }
    return data;
}

export async function postJson(url, body) {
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

export function uploadChunk(task, file, md5, chunk, onChunkProgress) {
    return new Promise((resolve, reject) => {
        const formData = new FormData();
        formData.append('file', chunk.blob);
        formData.append('index', chunk.index);
        formData.append('md5', md5);
        formData.append('name', file.name);

        const xhr = new XMLHttpRequest();
        task.xhr = xhr;
        xhr.open('POST', `${CONFIG.WEB_UPLOAD}/chunk`);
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

export async function mergeUploadedChunks(file, md5) {
    const result = await postJson(`${CONFIG.WEB_UPLOAD}/merge`, {
        name: file.name,
        md5,
        size: file.size,
    });
    return { ...result, name: file.name, size: file.size, md5 };
}

export async function uploadQptiffFileInternal(task, file, onProgress) {
    const emit = (percent, stage) => onProgress?.(percent, stage);
    emit(0, '正在计算文件...');
    const md5 = await calcFileMd5(file, QPTIFF_CHUNK_SIZE);
    if (task.aborted) throw new DOMException('上传已取消', 'AbortError');

    const chunks = createFileChunks(file, QPTIFF_CHUNK_SIZE);
    emit(2, '正在检查已上传分片...');
    const verify = await postJson(`${CONFIG.WEB_UPLOAD}/verify`, {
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

export function uploadQptiffFile(file, onProgress) {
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
