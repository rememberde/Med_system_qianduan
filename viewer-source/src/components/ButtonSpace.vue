<template>
    <div class="button-space">
        <div class="tool-bar">
            <LeftPopBrush :type="type" />
        </div>
    </div>
</template>

<script>
import { useStore } from 'vuex';
import LeftPopBrush from './LeftPopBrush.vue';
export default {
    name: 'ButtonSpace',
    components: {
        LeftPopBrush,
    },
    props: {
        type: {
            type: String,
            required: true,
            validator: (val) => ['draw', 'area'].includes(val),
        },
    },
    setup() {
        const store = useStore();
        const drawRect = () => store.dispatch('button/setDrawMode', 'rect');
        const drawPoly = () => store.dispatch('button/setDrawMode', 'poly');
        const stopDraw = () => store.dispatch('button/setDrawMode', 'idle');

        return {
            drawRect,
            drawPoly,
            stopDraw,
        };
    },
};
</script>

<style scoped>
.tool-bar {
    padding: 4px 2px;
    overflow-x: hidden;
}

.button-space {
    display: flex;
    flex-direction: column;
    min-width: 0;
    overflow-x: hidden;
}
</style>
