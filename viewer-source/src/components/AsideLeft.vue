<template>
    <div class="common-layout">
        <el-container class="container">
            <el-header v-if="!isWorkflowMode" class="header">
                <QptiffUploader />
            </el-header>
            <el-main class="main" :class="{ 'workflow-main': isWorkflowMode }">
                <ButtonSpace type="draw" />
            </el-main>
        </el-container>
    </div>
</template>

<script>
import { computed } from 'vue';
import QptiffUploader from './QptiffUploader.vue';
import ButtonSpace from './ButtonSpace.vue';

export default {
    name: 'AsideLeft',
    components: {
        QptiffUploader,
        ButtonSpace,
    },
    setup() {
        const isWorkflowMode = computed(() => {
            return !!new URLSearchParams(window.location.search).get('case_id');
        });
        return { isWorkflowMode };
    },
};
</script>

<style scoped>
.common-layout,
.container {
    height: 100%;
    min-height: 0;
    overflow-x: hidden;
    overflow-y: auto;
}

.container {
    display: flex;
    flex-direction: column;
}

.header {
    height: auto;
    flex-basis: auto;
    flex-shrink: 0;
    margin: 10px 10px 0;
    padding: 8px;
    border: 1px dashed var(--viewer-border);
    border-radius: 8px;
    background: var(--viewer-surface-muted);
    display: flex;
    flex-direction: column;
    box-sizing: border-box;
}

.main {
    --el-main-padding: 0;
    flex: 1 0 auto;
    min-height: 0;
    height: auto !important;
    margin: 0;
    padding: 8px;
    border: none;
    background: transparent;
    overflow-x: hidden;
    overflow-y: visible;
    box-sizing: border-box;
}

.main.workflow-main {
    margin: 0 !important;
    padding: 8px !important;
}
</style>
