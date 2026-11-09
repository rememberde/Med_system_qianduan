<template>
    <el-upload
        class="uploader-card"
        drag
        accept=".qptiff"
        :show-file-list="false"
        :before-upload="beforeUpload"
        :http-request="customUpload"
        :disabled="isUploading"
    >
        <el-icon :size="iconSize" color="#409EFF">
            <UploadFilled />
        </el-icon>
        <div class="el-upload__text" v-if="!isUploading">
            点击或拖拽 <em>.qptiff</em> 文件到此处
        </div>
        <div class="el-upload__text" v-else>
            {{ progressText }}
        </div>
        <div v-if="isUploading" class="progress-wrapper">
            <el-progress
                :percentage="uploadProgress"
                :show-text="false"
                class="upload-progress"
            />
        </div>
    </el-upload>
</template>

<script setup>
import { computed } from 'vue';
import { UploadFilled } from '@element-plus/icons-vue';
import { useUpload } from '@/composables/useUpload';
import { defineProps } from 'vue';

const props = defineProps({
    onUploadSuccess: Function,
});

const { isUploading, uploadProgress, progressText, beforeUpload, uploadFile } =
    useUpload();

const iconSize = computed(() => '2rem');

const customUpload = ({ file }) => {
    uploadFile(file, props.onUploadSuccess);
};
</script>

<style scoped>
.uploader-card {
    width: 100%;
    box-sizing: border-box;

    margin-top: 5px;
    min-width: 0;
}

.uploader-card :deep(.el-upload),
.uploader-card :deep(.el-upload-dragger) {
    width: 100%;
    min-width: 0;
    box-sizing: border-box;
}

.uploader-card :deep(.el-upload-dragger) {
    padding: clamp(12px, 3vh, 28px) 8px;
}

.progress-wrapper {
    display: flex;
    justify-content: center;
    width: 100%;
    margin-top: 10px;
}

.upload-progress {
    width: 80%;
}

.el-upload__text {
    margin-top: 18px;
    color: #666;
    white-space: normal;
    overflow-wrap: anywhere;
}

@media (max-width: 768px) {
    .uploader-card {
        width: 100%;
        margin-top: 0;
    }

    .uploader-card :deep(.el-upload-dragger) {
        padding: 18px 10px;
    }

    .el-upload__text {
        margin-top: 8px;
        font-size: 14px;
        line-height: 1.4;
    }
}
</style>
