import axios from 'axios';
export default class Uploader {
    constructor(file, opts = {}) {
        this.file = file
        this.size = file.size
        this.name = file.name
        this.url = opts.targetUrl || '/web/upload/chunk'
        this.chunkSize = opts.chunkSize || 2 * 1024 * 1024
        this.maxRetry = opts.maxRetry || 3

        this.onProgress = opts.onProgress || ((percent, text) => {
            void percent;
            void text;
        })
        this.onSuccess = opts.onSuccess || (() => { })
        this.onError = opts.onError || (() => { })

        this.chunks = [] // 所有切片
        this.uploaded = new Set() // 已上传的切片索引
        this.aborted = false // 是否取消上传
        this.loadedBytes = 0 // 已上传的字节数
        this.pool = [];
    }

    async upload() {
        try {
            this.onProgress(0, { text: '正在计算文件...' });
            const md5 = await this.calcFileMd5();
            this.chunks = this.createChunks();
            const { uploaded, existChunks } = await this.verifyUploaded(md5);
            if (uploaded) {
                this.onProgress(100);
                return this.onSuccess({ code: 200, message: '秒传成功', md5 })
            }
            if (existChunks.length === this.chunks.length) {
                await this.mergeChunks(md5);
                return;
            }

            existChunks.forEach(idx => this.uploaded.add(idx));
            await this.uploadChunks(md5);
        } catch (error) {
            this.onError(error)
        }
    }

    abort() {
        this.aborted = true;
        for (const p of this.pool) p.cancel();
    }

    createChunks() {
        const chunks = [];
        let curSize = 0, idx = 0;
        while (curSize < this.size) {
            chunks.push({
                index: idx,
                start: curSize,
                end: Math.min(curSize + this.chunkSize, this.size),
                size: this.size,
                file: this.file.slice(curSize, Math.min(curSize + this.chunkSize, this.size)),
            });
            curSize += this.chunkSize;
            idx++;
        }
        return chunks;
    }

    async calcFileMd5() {
        return new Promise((resolve, reject) => {
            const worker = new Worker('/hash.worker.js');
            worker.postMessage({ file: this.file, chunkSize: 2 * 1024 * 1024 });
            worker.onmessage = ({ data }) => {
                if (data.error) return reject(data.error);
                resolve(data);
                worker.terminate();
            };
            worker.onerror = reject;
        });
    }

    async verifyUploaded(md5) {
        const { data } = await axios.post('/web/upload/verify', {
            name: this.name,
            size: this.size,
            md5,
        });
        return data;
    }

    async uploadChunks(md5) {
        const maxConcurrency = 3; // 同时最多发送三个, Concurrency 是并发的意思
        
        // 跟踪每个切片的上传进度
        const chunkProgress = new Map();
        
        const _do = async (chunk) => {
            if (this.aborted) throw new Error('aborted');
            if (this.uploaded.has(chunk.index)) return; // 已上传
            let retry = 0;
            const source = axios.CancelToken.source();
            
            // 初始化当前切片的进度
            chunkProgress.set(chunk.index, 0);
            
            while (retry < this.maxRetry) {
                try {
                    const fd = new FormData();
                    fd.append('file', chunk.file);
                    fd.append('index', chunk.index);
                    fd.append('md5', md5);
                    fd.append('name', this.name);
                    await axios.post(this.url, fd, {
                        cancelToken: source.token,
                        headers: { 'Content-Type': 'multipart/form-data' },
                        onUploadProgress: (e) => {
                            // 更新当前切片的进度
                            chunkProgress.set(chunk.index, e.loaded);
                            
                            // 计算总进度：已完成切片的字节数 + 正在上传切片的已传字节数
                            let totalBytes = 0;
                            
                            // 添加已完成切片的字节数
                            for (const idx of this.uploaded) {
                                const chunk = this.chunks[idx];
                                totalBytes += chunk.end - chunk.start;
                            }
                            
                            // 添加正在上传的切片的已传字节数
                            for (const [idx, loaded] of chunkProgress) {
                                if (!this.uploaded.has(idx)) {
                                    const chunk = this.chunks[idx];
                                    totalBytes += Math.min(loaded, chunk.end - chunk.start);
                                }
                            }
                            
                            // 确保进度不会倒退
                            const newPercent = Math.round((totalBytes / this.size) * 100);
                            if (newPercent >= this.loadedBytes / this.size * 100) {
                                this.loadedBytes = totalBytes;
                                this.onProgress(newPercent, chunk);
                            }
                        },
                    });
                    this.uploaded.add(chunk.index);
                    break;
                } catch (e) {
                    retry++;
                    if (retry >= this.maxRetry) throw e;
                }
            }
            return source.cancel;
        }

        for (const chunk of this.chunks) {
            const cancelP = _do(chunk);
            const p = cancelP.finally(() => {
                this.pool.splice(this.pool.indexOf(p), 1);
            });
            p.cancel = cancelP;
            this.pool.push(p);
            if (this.pool.length >= maxConcurrency) {
                await Promise.race(this.pool); // 阻塞等待, 直到有切片成功完成再顺序执行
            }
        }
        await Promise.all(this.pool);
        await this.mergeChunks(md5);
    }

    async mergeChunks(md5) {
        this.onProgress(100, { text: '正在校验传输文件…' });
        const { data } = await axios.post('/web/upload/merge', {
            name: this.name,
            md5,
            size: this.size,
        });
        const responseData = { ...data, md5 };
        this.onSuccess(responseData);
    }
}