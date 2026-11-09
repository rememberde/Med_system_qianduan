<template>
    <div class="left-panel">
        <div class="title">操作</div>
        <el-collapse v-model="activeNames" accordion class="no-extra-arrow">
            <DrawBrush
                :is-open="activeNames === 'draw'"
                :disabled="drawDisabled"
            />

            <AreaBrush
                :is-open="activeNames === 'area'"
                :disabled="areaDisabled"
            />
        </el-collapse>
    </div>
</template>

<script>
import { ref, computed } from 'vue';
import { useStore } from 'vuex';
import DrawBrush from './DrawBrush.vue';
import AreaBrush from './AreaBrush.vue';

export default {
    name: 'LeftPopBrush',
    components: {
        DrawBrush,
        AreaBrush,
    },
    props: {
        type: {
            type: String,
            required: true,
            validator: (val) => ['draw', 'area'].includes(val),
        },
    },
    setup() {
        const activeNames = ref('');
        const store = useStore();

        // 抽离出的公共禁用逻辑
        const isDisabled = (group) =>
            computed(() => {
                const cur = store.state.buttonGroupExists.exists;
                const md5 = store.getters['fileHash/getMd5'];
                if (!md5) return true;
                return cur !== null && cur !== group;
            });

        const drawDisabled = isDisabled('draw');
        const areaDisabled = isDisabled('area');
        return {
            activeNames,
            drawDisabled,
            areaDisabled,
        };
    },
};
</script>

<style scoped>
.left-panel {
    background: #fff;
    padding: 8px 0;
}

.title {
    margin-bottom: 8px;
    border-radius: 4px;
    display: flex;
    justify-content: center;
    align-items: center;
    padding: 4px 8px;
    font-size: 19px;
    font-weight: 500;
    background: rgb(248, 249, 250);
    white-space: nowrap;
    flex-wrap: nowrap;
    overflow: hidden;
    min-width: 0;
}

/* 下面的样式主要用于控制 el-collapse 的整体外观，需要保留在父组件 */
.no-extra-arrow {
    border-top: none !important;
    padding-top: 0;
}

.no-extra-arrow :deep(.el-collapse-item__wrap) {
    border-bottom: none !important;
}

.no-extra-arrow :deep(.el-collapse-item__arrow) {
    display: none;
}

.no-extra-arrow :deep(.el-collapse-item__header) {
    font-size: 16px;
    font-weight: 500;
    height: 40px;
    line-height: 40px;
    user-select: none;
    border-bottom: none;
    transition: box-shadow 0.5s;
}

.no-extra-arrow :deep(.el-collapse-item__header:hover) {
    background: rgb(245, 247, 250);
}

.no-extra-arrow :deep(.el-collapse-item__content) {
    padding-bottom: 0;
}
</style>
