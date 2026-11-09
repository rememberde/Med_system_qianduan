<template>
    <CardVertical>
        <template #header> 我的自定义标题 </template>
        <template #body>
            <CardHorizontal>
                <template #left>
                    <CardTopDown>
                        <template #top> 上传区域 </template>
                        <template #down> 按钮区域 </template>
                    </CardTopDown>
                </template>
                <template #body>
                    <TileViewer />
                </template>
                <template #right> 右侧标签 </template>
            </CardHorizontal>
        </template>
        <template #footer> 我的自定义底部 </template>
    </CardVertical>
</template>

<script>
import TileViewer from '@/components/TileViewer.vue';
import CardVertical from '@/components/CardVertical.vue';
import CardHorizontal from '@/components/CardHorizontal.vue';
import CardTopDown from '@/components/CardTopDown.vue';

export default {
    name: 'App',
    components: { TileViewer, CardVertical, CardHorizontal, CardTopDown },
};
</script>

<style scoped></style>
