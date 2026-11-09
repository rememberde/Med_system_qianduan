<template>
    <LayoutView>
        <template #header>
            <NavBar />
        </template>
        <template #aside-left>
            <AsideLeft />
        </template>
        <template #body>
            <div class="viewer-body">
                <LeftButtonFunction />
                <div class="viewer-map">
                    <TileViewer />
                </div>
            </div>
        </template>
        <template #aside-right>
            <AsideRight />
        </template>
        <template #footer
            >© 2024–2026 成都理工大学 · Qptiff 病理标注系统</template
        >
    </LayoutView>
</template>

<script>
import { onMounted } from 'vue';
import { useStore } from 'vuex';
import LayoutView from '@/components/LayoutView.vue';
import TileViewer from '@/components/TileViewer.vue';
import NavBar from '@/components/NavBar.vue';
import AsideLeft from '@/components/AsideLeft.vue';
import AsideRight from '@/components/AsideRight.vue';
import LeftButtonFunction from '@/components/LeftButtonFunction.vue';

export default {
    name: 'App',
    components: {
        LayoutView,
        TileViewer,
        NavBar,
        AsideLeft,
        AsideRight,
        LeftButtonFunction,
    },
    setup() {
        const store = useStore();
        onMounted(() => {
            const searchParams = new URLSearchParams(window.location.search);
            const urlMd5 = searchParams.get('md5');
            if (urlMd5) {
                console.log('[Workflow] 从 URL 参数自动读取 md5:', urlMd5);
                store.dispatch('fileHash/updateMd5', urlMd5);
            }
        });
    },
};
</script>

<style scoped>
.viewer-body {
    display: flex;
    flex-direction: column;
    gap: 8px;
    width: 100%;
    height: 100%;
    min-width: 0;
    min-height: 0;
}

.viewer-map {
    flex: 1 1 auto;
    min-width: 0;
    min-height: 0;
}

.viewer-map :deep(.tile-viewer) {
    height: 100%;
}
</style>
