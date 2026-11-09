<template>
    <div class="aside-right">
        <div class="title">结果列表</div>
        <el-collapse v-model="activeNames" accordion class="panel-collapse">
            <el-collapse-item name="summary" class="panel-collapse">
                <template #title>
                    <div class="collapse-title">
                        <el-icon size="16" class="caret">
                            <CaretBottom v-if="activeNames === 'summary'" />
                            <CaretRight v-else />
                        </el-icon>
                        <span>分类汇总</span>
                    </div>
                </template>
                <CellSummarySpace />
            </el-collapse-item>

            <el-collapse-item name="area" class="panel-collapse">
                <template #title>
                    <div class="collapse-title">
                        <el-icon size="16" class="caret">
                            <CaretBottom v-if="activeNames === 'area'" />
                            <CaretRight v-else />
                        </el-icon>
                        <span>区域列表</span>
                    </div>
                </template>
                <LabelSpace type="area" />
            </el-collapse-item>

            <el-collapse-item name="draw" class="panel-collapse">
                <template #title>
                    <div class="collapse-title">
                        <el-icon size="16" class="caret">
                            <CaretBottom v-if="activeNames === 'draw'" />
                            <CaretRight v-else />
                        </el-icon>
                        <span>标签列表</span>
                    </div>
                </template>
                <LabelSpace type="draw" />
            </el-collapse-item>
        </el-collapse>
    </div>
</template>

<script>
import LabelSpace from './LabelSpace.vue';
import CellSummarySpace from './CellSummarySpace.vue';
import { ref } from 'vue';
import { CaretRight, CaretBottom } from '@element-plus/icons-vue';
export default {
    name: 'AsideRight',
    components: {
        LabelSpace,
        CellSummarySpace,
        CaretRight,
        CaretBottom,
    },
    setup() {
        const activeNames = ref('summary');
        return { activeNames };
    },
};
</script>

<style scoped>
.aside-right {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 12px;
    height: 100%;
    min-height: 0;
    overflow-x: hidden;
    overflow-y: auto;
    box-sizing: border-box;
}

.title {
    margin: 0;
    border-radius: 8px;
    display: flex;
    justify-content: flex-start;
    align-items: center;
    padding: 10px 12px;
    font-size: 15px;
    font-weight: 600;
    letter-spacing: 0.04em;
    text-transform: none;
    color: var(--viewer-text);
    background: var(--viewer-surface-muted);
    border: 1px solid var(--viewer-border-soft);
}

.collapse-title {
    display: flex;
    align-items: center;
    width: 100%;
    gap: 6px;
    user-select: none;
}

.caret {
    color: var(--viewer-accent);
}

.panel-collapse {
    border: none;
    --el-collapse-border-color: transparent;
}

.panel-collapse :deep(.el-collapse-item__arrow) {
    display: none;
}

.panel-collapse :deep(.el-collapse-item__header) {
    border-bottom: none;
    font-size: 15px;
    font-weight: 600;
    height: 44px;
    line-height: 44px;
    color: var(--viewer-text);
    border-radius: 8px;
    padding: 0 8px;
}

.panel-collapse :deep(.el-collapse-item__header:hover) {
    background: var(--viewer-surface-muted);
}

.panel-collapse :deep(.el-collapse-item__wrap) {
    border-bottom: none;
}

.panel-collapse :deep(.el-collapse-item__content) {
    padding-bottom: 0;
}
</style>
