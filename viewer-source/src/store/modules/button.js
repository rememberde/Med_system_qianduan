export default function createButtonModule() {
    return {
        namespaced: true,
        state: {
            mode: 'idle', // idle | rect | poly
            drawing: false,
        },
        getters: {

        },
        mutations: {
            SET_MODE(state, mode) {
                state.mode = mode;
                state.drawing = mode !== 'idle';
            },
        },
        actions: {
            setDrawMode(context, mode) {
                context.commit('SET_MODE', mode)
            },
            finishDraw(context) {
                context.commit('SET_MODE', 'idle')
            }
        },
        modules: {

        },
    }
}
