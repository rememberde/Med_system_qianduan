<template>
    <el-collapse-item name="draw" :class="{ 'active-header': !isIdle }">
        <template #title>
            <div class="panel-title">
                <el-icon size="18" class="panel-caret">
                    <CaretBottom v-if="isOpen" />
                    <CaretRight v-else />
                </el-icon>
                <span>绘制画笔</span>
                <div class="panel-icon">
                    <el-icon size="18">
                        <EditPen />
                    </el-icon>
                </div>
            </div>
        </template>

        <div class="sub-btns">
            <el-button
                text
                size="large"
                class="first-btn"
                :class="{ active: mode === 'rect' }"
                @click="setMode('rect')"
                :disabled="disabled"
                >1. 矩形</el-button
            >
            <el-button
                text
                size="large"
                :class="{ active: mode === 'poly' }"
                @click="setMode('poly')"
                :disabled="disabled"
                >2. 多边形</el-button
            >
            <el-button
                text
                size="large"
                :class="{ active: mode === 'idle' }"
                @click="setMode('idle')"
                :disabled="disabled"
                >3. 停止</el-button
            >
        </div>
    </el-collapse-item>
</template>

<script>
import { computed } from 'vue';
import { useStore } from 'vuex';
import { CaretRight, CaretBottom, EditPen } from '@element-plus/icons-vue';

export default {
    name: 'DrawBrush',
    components: { CaretRight, CaretBottom, EditPen },
    props: {
        isOpen: {
            type: Boolean,
            default: false,
        },
        disabled: {
            type: Boolean,
            default: false,
        },
    },
    setup() {
        const store = useStore();

        // 获取当前模式
        const mode = computed(() => store.state.drawButton.mode);
        const isIdle = computed(() => mode.value === 'idle');

        const setMode = (type) => {
            store.dispatch('drawButton/setDrawMode', type);
            if (type === 'idle') {
                store.commit('buttonGroupExists/SET_EXISTS', null);
            } else {
                store.commit('buttonGroupExists/SET_EXISTS', 'draw');
            }
        };

        return {
            mode,
            isIdle,
            setMode,
        };
    },
};
</script>

<style scoped>
.sub-btns {
    display: flex;
    flex-direction: column;
    gap: 6px;
    width: 100%;
    min-width: 0;
    padding: 2px 10px 8px 10px;
    box-sizing: border-box;
}

.sub-btns :deep(.el-button) {
    justify-content: flex-start;
    width: 100%;
    margin: 0 !important;
    padding: 8px 12px 8px 8px;
    height: auto;
    min-height: 38px;
    text-align: left;
    border-radius: 8px;
    color: var(--viewer-text);
    font-size: 15px;
    font-weight: 600;
    box-sizing: border-box;
}

.sub-btns :deep(.el-button + .el-button) {
    margin-left: 0 !important;
}

.first-btn {
    margin-left: 0 !important;
}

.active {
    background-color: var(--viewer-accent-soft) !important;
    color: var(--viewer-accent) !important;
    border-color: transparent !important;
}

.el-button.active:hover {
    background-color: var(--viewer-accent-soft) !important;
    color: var(--viewer-accent) !important;
}

/* 头部激活样式 */
.active-header :deep(.el-collapse-item__header) {
    background-color: var(--viewer-surface-muted);
}

/* 修复头部内容溢出 */
:deep(.el-collapse-item__header) {
    flex-wrap: nowrap;
    white-space: nowrap;
    overflow: hidden;
}

:deep(.el-collapse-item__header) > div {
    display: flex;
    align-items: center;
    min-width: 0;
    flex-shrink: 1;
}

.panel-title {
    display: flex;
    align-items: center;
    width: 100%;
    min-width: 0;
    color: var(--viewer-text);
    font-size: 16px;
    font-weight: 600;
}

.panel-caret {
    flex: 0 0 18px;
    margin-right: 8px;
    color: var(--viewer-text);
}

.panel-icon {
    display: inline-flex;
    align-items: center;
    margin-left: 8px;
    color: var(--viewer-accent);
}
</style>
