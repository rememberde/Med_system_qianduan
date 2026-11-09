<!-- src/components/QptiffUploader.vue -->
<template>
    <div class="uploader-wrapper">
        <div class="uploader-container">
            <div v-if="!hasUploaded" class="upload-input">
                <FileUploader @upload-success="handleUploadSuccess" />
            </div>
            <div v-else class="upload-success">
                <el-icon color="#67C23A" :size="32"><SuccessFilled /></el-icon>
                <p>文件上传成功！</p>
                <el-button
                    type="primary"
                    @click="handleReupload"
                    style="margin-top: 12px"
                >
                    重新上传
                </el-button>
            </div>
        </div>

        <div v-if="!hasUploaded" class="uploader-text-example">
            <el-button link type="primary" @click="showDialog = true">
                <el-icon :size="24" color="#409EFF"><Document /></el-icon>
                使用示例文件
            </el-button>
        </div>

        <UploadedFilesDialog
            v-model="showDialog"
            @file-selected="handleFileSelected"
            @file-deleted="handleFileDeleted"
        />
    </div>
</template>

<script setup>
import { ref } from 'vue';
import { useStore } from 'vuex';
import { SuccessFilled, Document } from '@element-plus/icons-vue';
import { ElMessage } from 'element-plus';
import axios from 'axios';
import FileUploader from './FileUploader.vue';
import UploadedFilesDialog from './UploadedFilesDialog.vue';
import { useUpload } from '@/composables/useUpload';

const store = useStore();
const hasUploaded = ref(false);
const showDialog = ref(false);
const { generateThumbnail } = useUpload();

const handleUploadSuccess = async (res) => {
    hasUploaded.value = true;
    if (res?.md5) {
        store.dispatch('fileHash/updateMd5', res.md5);
        await generateThumbnail(res.md5);
    }
};

const handleReupload = () => {
    hasUploaded.value = false;
    showDialog.value = false;
    store.dispatch('fileHash/updateMd5', null);
    store.commit('buttonGroupExists/SET_EXISTS', null);
    store.commit('drawButton/SET_MODE', 'idle');
    store.commit('areaButton/SET_MODE', 'idle');
    store.dispatch('cellSummary/clearAll');
    store.dispatch('drawLabel/deleteAllLabels');
    store.dispatch('areaLabel/deleteAllLabels');
    store.commit('drawShape/SET_SHAPE_DRAW_CONTROLLER', null);
    store.commit('areaShape/SET_SHAPE_DRAW_CONTROLLER', null);
};

const validateCachedFile = async (fileHash) => {
    const { data } = await axios.get(`/api/info/${fileHash.slice(0, 24)}`);
    return (
        data &&
        data.status !== 'error' &&
        Array.isArray(data.dimensions) &&
        Array.isArray(data.level_dimensions)
    );
};

const handleFileSelected = async (fileHash) => {
    try {
        const available = await validateCachedFile(fileHash);
        if (!available) {
            ElMessage.warning('该文件的切片缓存已失效，请重新上传 .qptiff 文件。');
            return;
        }
    } catch (error) {
        ElMessage.warning('该文件暂时无法读取，请重新上传 .qptiff 文件。');
        return;
    }
    store.dispatch('fileHash/updateMd5', fileHash);
    hasUploaded.value = true;
};

const handleFileDeleted = (fileHash) => {
    if (store.getters['fileHash/getMd5'] === fileHash) {
        handleReupload();
    }
};
</script>

<style scoped>
.uploader-wrapper {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    width: 100%;
    min-width: 0;
    margin-top: 0;
}

.upload-input {
    width: 100%;
    min-width: 0;
}

.uploader-container,
.uploader-text-example {
    display: flex;
    justify-content: center;
    align-items: center;
    width: 100%;
    min-width: 0;
}

.upload-success {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
}

.upload-success .el-icon {
    display: block;
    margin: 0 auto 12px;
}

.upload-success p {
    margin: 8px 0;
    font-size: 16px;
    color: #67c23a;
}

.uploader-text-example {
    margin-top: 5px;
}

@media (max-width: 768px) {
    .uploader-wrapper {
        gap: 4px;
        margin-top: 8px;
    }

    .uploader-container {
        height: auto;
    }

    .uploader-text-example {
        margin-top: 0;
    }
}
</style>
