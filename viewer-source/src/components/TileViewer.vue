<template>
    <section class="tile-viewer">
        <div ref="mapRoot" class="map" />
        <div v-if="loadError" class="map-error">
            <div class="map-error__title">切片未加载</div>
            <div class="map-error__message">{{ loadError }}</div>
        </div>
    </section>
</template>

<script>
import { ref, onMounted, onUnmounted, watch } from 'vue';
import MapViewer from '@/utils/MapViewer.js';
import ShapeDrawController from '@/utils/ShapeDrawController.js';
import { useStore } from 'vuex';
import { ElMessage } from 'element-plus';

export default {
    name: 'TileViewer',

    setup() {
        const mapRoot = ref(null); // 挂载点
        let tileViewer = null; // ol.Map 实例
        let shapeDrawController = null; // 绘制控制器
        let areaShapeDrawController = null; // 区域绘制控制器
        const store = useStore();
        let isMapInitialized = false;
        const loadError = ref('');

        // 初始化地图的函数
        const initializeMap = async () => {
            if (!isMapInitialized && mapRoot.value) {
                loadError.value = '';
                tileViewer = new MapViewer(mapRoot.value, store);
                try {
                    await tileViewer.init();
                } catch (error) {
                    tileViewer?.dispose();
                    tileViewer = null;
                    isMapInitialized = false;
                    if (mapRoot.value) {
                        mapRoot.value.innerHTML = '';
                    }
                    const message =
                        error?.message ||
                        '切片加载失败，请重新上传该 .qptiff 文件。';
                    loadError.value = message;
                    ElMessage.error(message);
                    return;
                }
                shapeDrawController = new ShapeDrawController(
                    tileViewer,
                    store,
                    'draw',
                    'yellow'
                );
                areaShapeDrawController = new ShapeDrawController(
                    tileViewer,
                    store,
                    'area',
                    'lime'
                );
                store.dispatch(
                    'drawShape/setShapeDrawController',
                    shapeDrawController
                );
                store.dispatch(
                    'areaShape/setShapeDrawController',
                    areaShapeDrawController
                );
                // 将 mapViewer 实例保存到 store 中，供其他组件使用
                store.commit('filter/SET_MAP_VIEWER', tileViewer);
                isMapInitialized = true;
            }
        };

        onMounted(async () => {
            // 检查MD5值是否已存在
            const md5 = store.getters['fileHash/getMd5'];
            if (md5) {
                await initializeMap();
            }
        });

        // 监听MD5值的变化
        watch(
            () => store.getters['fileHash/getMd5'],
            async (newMd5, oldMd5) => {
                if (!newMd5 && oldMd5) {
                    loadError.value = '';
                    if (isMapInitialized) {
                        shapeDrawController?.stop();
                        areaShapeDrawController?.stop();
                        tileViewer?.dispose();
                        isMapInitialized = false;
                    }
                    return;
                }
                if (newMd5 && newMd5 !== oldMd5) {
                    if (isMapInitialized) {
                        shapeDrawController?.stop();
                        areaShapeDrawController?.stop();
                        tileViewer?.dispose();
                        isMapInitialized = false;
                        // 清空地图容器内容
                        if (mapRoot.value) {
                            mapRoot.value.innerHTML = '';
                        }
                    }
                    loadError.value = '';
                    // 重新初始化地图
                    await initializeMap();
                }
            }
        );

        onUnmounted(() => {
            shapeDrawController?.stop();
            areaShapeDrawController?.stop();
            tileViewer?.dispose();
            isMapInitialized = false;
            // 清空地图容器内容
            if (mapRoot.value) {
                mapRoot.value.innerHTML = '';
            }
        });

        watch(
            () => ({
                draw: store.state.drawButton.mode,
                area: store.state.areaButton.mode,
            }),
            ({ draw, area }) => {
                if (!isMapInitialized) return;
                draw === 'idle'
                    ? shapeDrawController?.stop()
                    : shapeDrawController?.start(draw);
                area === 'idle'
                    ? areaShapeDrawController?.stop()
                    : areaShapeDrawController?.start(area);
            }
        );

        function startDraw(type) {
            if (!isMapInitialized) return;
            shapeDrawController?.start(type); // 可扩展：传类型让 controller 只开对应交互
        }
        function stopDraw() {
            if (!isMapInitialized) return;
            shapeDrawController?.stop();
        }

        return { mapRoot, loadError, startDraw, stopDraw };
    },
};
</script>

<style scoped>
.tile-viewer {
    position: relative;
    width: 100%;
    height: 100%;
    min-height: 0;
    border-radius: var(--viewer-radius);
    overflow: hidden;
    border: 1px solid var(--viewer-border);
    box-shadow: var(--viewer-shadow);
    background: var(--viewer-map-well);
}

.map {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    border: none;
    border-radius: 0;
    overflow: hidden;
    background: var(--viewer-map-well);
}

.map :deep(.ol-viewport) {
    overflow: hidden !important;
}

.map-error {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 10px;
    padding: 24px;
    color: rgba(255, 255, 255, 0.9);
    text-align: center;
    background: var(--viewer-map-well);
    z-index: 2;
}

.map-error__title {
    font-size: 20px;
    font-weight: 700;
}

.map-error__message {
    max-width: 520px;
    color: rgba(255, 255, 255, 0.72);
    line-height: 1.6;
}

.draw-bar {
    position: absolute;
    top: 10px;
    left: 10px;
    z-index: 10;
    background: var(--viewer-surface);
    padding: 4px 6px;
    border-radius: 8px;
    border: 1px solid var(--viewer-border-soft);
    box-shadow: var(--viewer-shadow);
}
</style>
