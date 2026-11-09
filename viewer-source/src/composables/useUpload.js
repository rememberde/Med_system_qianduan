import { ref } from 'vue';
import { ElMessage } from 'element-plus';
import axios from 'axios';
import Uploader from '@/utils/Uploader';

export function useUpload() {
    const isUploading = ref(false);
    const uploadProgress = ref(0);
    const progressText = ref('');
    const uploadSpeed = ref(0); // 上传速度，单位 KB/s
    const remainingTime = ref(0); // 剩余时间，单位 秒

    const beforeUpload = (file) => {
        if (!file.name.endsWith('.qptiff')) {
            ElMessage.warning('仅支持 .qptiff 格式');
            return false;
        }
        const MAX = 5000 * 1024 * 1024;
        if (file.size > MAX) {
            ElMessage.warning('文件大小不能超过 5GB');
            return false;
        }
        return true;
    };

    const uploadFile = async (file, onSuccess) => {
        isUploading.value = true;
        uploadProgress.value = 0;
        uploadSpeed.value = 0;
        remainingTime.value = 0;

        // 用于计算速度的变量
        let lastTime = Date.now();
        let lastLoaded = 0;
        let speedHistory = []; // 存储最近几次的速度值，用于平滑处理
        const maxHistoryLength = 5; // 最多保留5次历史记录

        const uploader = new Uploader(file, {
            targetUrl: '/web/upload/chunk',
            chunkSize: 2 * 1024 * 1024,
            maxRetry: 3,
            onProgress: (percent, meta = {}) => {
                uploadProgress.value = percent;

                // 计算上传速度和剩余时间
                const currentTime = Date.now();
                const timeDiff = (currentTime - lastTime) / 1000; // 转换为秒

                // 获取已上传字节数
                const currentLoaded = Math.round((percent / 100) * file.size);

                if (timeDiff > 0.5) { // 每0.5秒更新一次速度，避免频繁计算导致抖动
                    const bytesDiff = currentLoaded - lastLoaded;
                    const currentSpeed = bytesDiff / timeDiff / 1024; // KB/s

                    // 添加到历史记录
                    speedHistory.push(currentSpeed);
                    if (speedHistory.length > maxHistoryLength) {
                        speedHistory.shift();
                    }

                    // 计算平均速度，使用加权平均，最新的速度权重更高
                    let weightedSpeed = 0;
                    let totalWeight = 0;
                    for (let i = 0; i < speedHistory.length; i++) {
                        const weight = i + 1; // 越新的记录权重越高
                        weightedSpeed += speedHistory[i] * weight;
                        totalWeight += weight;
                    }
                    const avgSpeed = weightedSpeed / totalWeight;

                    // 更新速度，使用四舍五入并限制小数位数
                    uploadSpeed.value = Math.round(avgSpeed * 10) / 10;

                    // 计算剩余时间
                    const remainingBytes = file.size - currentLoaded;
                    if (avgSpeed > 0) {
                        remainingTime.value = Math.round(remainingBytes / 1024 / avgSpeed);
                    } else {
                        remainingTime.value = 0;
                    }

                    // 更新时间戳和已上传字节数
                    lastTime = currentTime;
                    lastLoaded = currentLoaded;
                }

                // 更新进度文本 - 分两行显示
                let firstLine = '';
                let secondLine = '';

                // 格式化文件大小显示
                const formatSize = (bytes) => {
                    if (bytes >= 1024 * 1024 * 1024) {
                        return (bytes / 1024 / 1024 / 1024).toFixed(2) + ' GB';
                    } else if (bytes >= 1024 * 1024) {
                        return (bytes / 1024 / 1024).toFixed(2) + ' MB';
                    } else if (bytes >= 1024) {
                        return (bytes / 1024).toFixed(2) + ' KB';
                    } else {
                        return bytes + ' B';
                    }
                };

                // 第二行：显示已上传大小/总大小
                // const currentLoaded_ = Math.round((percent / 100) * file.size);
                secondLine = `${formatSize(currentLoaded)}  /  ${formatSize(file.size)}`;

                // 第一行：显示百分比、速度和剩余时间
                if (uploadSpeed.value > 0 && percent < 100) {
                    // 格式化速度显示，超过1024KB/s显示为MB/s
                    let displaySpeed;
                    if (uploadSpeed.value >= 1024) {
                        displaySpeed = (uploadSpeed.value / 1024).toFixed(1);
                        firstLine = `${percent}% ${displaySpeed} MB/s`;
                    } else {
                        displaySpeed = uploadSpeed.value.toFixed(1);
                        firstLine = `${percent}% ${displaySpeed} KB/s`;
                    }

                    // 格式化剩余时间显示
                    if (remainingTime.value > 0) {
                        let timeText = '';
                        if (remainingTime.value < 60) {
                            timeText = `剩余${remainingTime.value}秒`;
                        } else if (remainingTime.value < 3600) {
                            const minutes = Math.floor(remainingTime.value / 60);
                            const seconds = remainingTime.value % 60;
                            timeText = `剩余${minutes}分${seconds}秒`;
                        } else {
                            const hours = Math.floor(remainingTime.value / 3600);
                            const minutes = Math.floor((remainingTime.value % 3600) / 60);
                            timeText = `剩余${hours}小时${minutes}分`;
                        }
                        firstLine += ` ${timeText}`;
                    }
                } else {
                    // 如果没有速度信息（如校验阶段），只显示百分比
                    firstLine = `${percent}%`;
                }

                // 组合两行文本
                if (meta && meta.text) {
                    // 如果有meta.text（如"正在校验传输文件"），显示在第二行
                    progressText.value = `${firstLine}\n${meta.text}`;
                } else {
                    progressText.value = `${firstLine}\n${secondLine}`;
                }
            },
            onSuccess,
            onError: (err) => {
                ElMessage.error(`文件上传失败: ${err.message || '未知错误'}`);
            },
        });

        try {
            await uploader.upload();
        } catch (e) {
            ElMessage.error(`文件上传失败: ${e.message || '未知错误'}`);
        } finally {
            isUploading.value = false;
            uploadProgress.value = 0;
            uploadSpeed.value = 0;
            remainingTime.value = 0;
        }
    };

    const generateThumbnail = async (md5) => {
        if (!md5) return;
        const ufs = md5.substring(0, 24);
        try {
            const response = await fetch(`/api/${ufs}/save_thumbnail`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
            });
            if (!response.ok) throw new Error('生成失败');
            ElMessage.success('缩略图已生成');
        } catch (err) {
            ElMessage.error('缩略图生成失败');
        }
    };

    const fetchUploadedFiles = async () => {
        const res = await axios.get('/web/upload/files');
        return res.data;
    };

    const deleteUploadedFile = async (fileHash) => {
        try {
            const { data } = await axios.delete(`/web/upload/delete/${fileHash}`);

            // ✅ 根据后端返回的 message 或状态判断是否真的成功
            if (data.message && data.message.startsWith("deleted ")) {
                // 返回成功状态，让调用方决定如何处理
                return { success: true, message: data.message };
            } else {
                // 后端返回了失败信息
                const errorMsg = data.error || '未知错误';
                // 返回失败状态，让调用方决定如何处理
                return { success: false, error: errorMsg };
            }
        } catch (error) {
            // ❌ 网络错误、404、500 等异常
            let errorMsg = '删除失败';
            if (error.response) {
                // 服务器返回了错误状态码（如 500）
                errorMsg = error.response.data?.message || '服务器内部错误';
            } else if (error.request) {
                errorMsg = '网络错误，请检查连接';
            } else {
                errorMsg = '请求出错';
            }
            console.error('删除文件失败:', error);
            // 返回失败状态，让调用方决定如何处理
            return { success: false, error: errorMsg };
        }
    };

    return {
        isUploading,
        uploadProgress,
        progressText,
        uploadSpeed,
        remainingTime,
        beforeUpload,
        uploadFile,
        generateThumbnail,
        fetchUploadedFiles,
        deleteUploadedFile,
    };
}