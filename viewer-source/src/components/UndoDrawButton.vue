<template>
    <div class="undo-tool" :class="{ compact }">
        <el-tooltip
            :content="tooltip"
            placement="bottom"
        >
            <el-button
                class="undo-button"
                :disabled="disabled || !hasFile"
                @click="handleUndo"
            >
                <span>{{ label }}</span>
            </el-button>
        </el-tooltip>
    </div>
</template>

<script>
import { computed } from 'vue';
import { useStore } from 'vuex';
import { ElMessage } from 'element-plus';

export default {
    name: 'UndoDrawButton',
    props: {
        disabled: {
            type: Boolean,
            default: false,
        },
        compact: {
            type: Boolean,
            default: false,
        },
        label: {
            type: String,
            default: '撤销上一步',
        },
    },
    setup() {
        const store = useStore();
        const hasFile = computed(() => Boolean(store.getters['fileHash/getMd5']));
        const tooltip = '撤销当前多边形绘制的上一个点';

        const handleUndo = () => {
            const group = store.state.buttonGroupExists.exists;
            const drawController = store.state.drawShape?.shapeDrawController;
            const areaController = store.state.areaShape?.shapeDrawController;
            const controllers =
                group === 'area'
                    ? [areaController, drawController]
                    : [drawController, areaController];

            const handled = controllers.some((controller) =>
                controller?.undoLastPoint?.()
            );

            if (!handled) {
                ElMessage.info('请先开始绘制多边形，再撤销上一个点');
            }
        };

        return {
            hasFile,
            tooltip,
            handleUndo,
        };
    },
};
</script>

<style scoped>
.undo-tool {
    padding: 6px 16px 8px;
}

.undo-tool.compact {
    padding: 0;
}

.undo-button {
    width: 100%;
    justify-content: flex-start;
    height: 36px;
    border-radius: 8px;
    color: var(--viewer-text);
    border-color: var(--viewer-border-soft);
    background: #fff;
}

.compact .undo-button {
    border: 0;
    padding: 8px 10px 8px 0;
    min-height: 36px;
    background: transparent;
}

.undo-button:hover:not(.is-disabled) {
    color: var(--viewer-accent);
    border-color: var(--viewer-accent);
    background: var(--viewer-accent-soft);
}

</style>
