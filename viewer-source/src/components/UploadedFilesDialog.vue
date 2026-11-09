<!-- src/components/UploadedFilesDialog.vue -->
<template>
    <el-dialog
        v-model="dialogVisible"
        title="示例文件"
        :before-close="handleClose"
    >
        <div v-if="isLoading" class="loading-files">
            <el-icon class="is-loading"><Loading /></el-icon>
            <span>加载文件列表中...</span>
        </div>
        <div v-else-if="files.length > 0" class="uploaded-files-container">
            <div class="files-grid">
                <div
                    v-for="(file, index) in files"
                    :key="file"
                    class="file-item"
                    :class="{
                        readonly: index < 3,
                        deletable: index >= 3,
                    }"
                    @click="selectFile(file)"
                >
                    <div class="file-preview">
                        <img :src="`/web/thumbnails/${file}`" alt="预览" />
                        <el-button
                            v-if="index >= 3"
                            class="delete-btn"
                            type="danger"
                            :icon="Close"
                            circle
                            size="small"
                            @click.stop="confirmDelete(file)"
                        />
                    </div>
                    <div class="file-name">
                        {{ file.substring(0, 6) }}...
                    </div>
                </div>
            </div>
        </div>
        <div v-else class="no-files-dialog">
            <p>暂无已上传文件</p>
        </div>
    </el-dialog>
</template>

<script setup>
import { ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { Close, Loading } from '@element-plus/icons-vue';
import { useUpload } from '@/composables/useUpload';
import { defineProps, defineEmits } from 'vue';

const props = defineProps({
    modelValue: Boolean,
});
const emit = defineEmits(['update:modelValue', 'file-selected']);

const { fetchUploadedFiles, deleteUploadedFile } = useUpload();
const dialogVisible = ref(false);
const files = ref([]);
const isLoading = ref(false);

watch(
    () => props.modelValue,
    async (newVal) => {
        dialogVisible.value = newVal;
        if (newVal) {
            await loadFiles();
        }
    }
);

const loadFiles = async () => {
    isLoading.value = true;
    try {
        files.value = await fetchUploadedFiles();
    } catch (error) {
        ElMessage.error('获取文件列表失败');
    } finally {
        isLoading.value = false;
    }
};

const selectFile = (fileHash) => {
    emit('file-selected', fileHash);
    dialogVisible.value = false;
};

const confirmDelete = (fileHash) => {
    ElMessageBox.confirm(`确定删除该文件？`, '提示', {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        type: 'warning',
    })
        .then(async () => {
            try {
                const deleteResult = await deleteUploadedFile(fileHash);
                // 检查删除操作是否成功
                if (deleteResult && deleteResult.success) {
                    ElMessage.success(`文件 ${fileHash} 删除成功`);
                    await loadFiles();
                    emit('file-deleted', fileHash);
                } else {
                    ElMessage.error(
                        `删除失败: ${deleteResult.error || '未知错误'}`
                    );
                }
            } catch (err) {
                ElMessage.error('删除失败');
            }
        })
        .catch(() => {
            // 用户点击取消，不做任何操作
        });
};

const handleClose = () => {
    emit('update:modelValue', false);
};
</script>

<style scoped>
.loading-files {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    color: #666;
}

.uploaded-files-container {
    width: 100%;
}

.files-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 200px));
    justify-content: center;
    gap: 8px;
    max-height: min(70vh, 680px);
    overflow-y: auto;
    padding: 4px;
}

.file-item {
    width: 200px;
    height: 200px;
    border: 1px solid #ddd;
    border-radius: 4px;
    overflow: hidden;
    cursor: pointer;
    transition: all 0.3s;
    position: relative;
}

.file-item:hover {
    border-color: #409eff;
    box-shadow: 0 2px 8px rgba(64, 158, 255, 0.2);
}

.file-preview {
    width: 100%;
    height: 80%;
    position: relative;
    overflow: hidden;
}

.file-preview img {
    width: 100%;
    height: 100%;
    object-fit: cover;
}

.delete-btn {
    position: absolute;
    top: 2px;
    right: 2px;
    z-index: 10;
}

.file-name {
    height: 20%;
    display: flex;
    align-items: center;
    justify-content: center;
    text-align: center;
    font-size: 18px;
    background: #f5f5f5;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

@media (max-width: 720px) {
    .files-grid {
        grid-template-columns: repeat(2, minmax(0, 200px));
    }
}
</style>
