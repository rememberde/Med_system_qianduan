/**
 * 滤镜状态管理模块
 * @description 管理 Window/Level 滤镜的状态和操作
 */
const ModuleFilter = {
    namespaced: true,
    state: {
        enabled: false,
        window: 80,
        level: 40,
        red: 100,
        green: 100,
        blue: 100,
        mapViewer: null,
    },
    getters: {
        /**
         * 获取滤镜启用状态
         * @param {Object} state
         * @returns {boolean}
         */
        getEnabled: (state) => state.enabled,
        /**
         * 获取窗口宽度
         * @param {Object} state
         * @returns {number}
         */
        getWindow: (state) => state.window,
        /**
         * 获取窗口中心
         * @param {Object} state
         * @returns {number}
         */
        getLevel: (state) => state.level,
        getRed: (state) => state.red,
        getGreen: (state) => state.green,
        getBlue: (state) => state.blue,
        /**
         * 获取 mapViewer 实例
         * @param {Object} state
         * @returns {Object|null}
         */
        getMapViewer: (state) => state.mapViewer,
    },
    mutations: {
        /**
         * 设置滤镜启用状态
         * @param {Object} state
         * @param {boolean} enabled
         */
        SET_ENABLED(state, enabled) {
            state.enabled = enabled;
        },
        /**
         * 设置窗口宽度
         * @param {Object} state
         * @param {number} window
         */
        SET_WINDOW(state, window) {
            state.window = window;
        },
        /**
         * 设置窗口中心
         * @param {Object} state
         * @param {number} level
         */
        SET_LEVEL(state, level) {
            state.level = level;
        },
        SET_RED(state, red) {
            state.red = red;
        },
        SET_GREEN(state, green) {
            state.green = green;
        },
        SET_BLUE(state, blue) {
            state.blue = blue;
        },
        /**
         * 设置 mapViewer 实例
         * @param {Object} state
         * @param {Object} mapViewer
         */
        SET_MAP_VIEWER(state, mapViewer) {
            state.mapViewer = mapViewer;
        },
    },
    actions: {
        /**
         * 设置滤镜启用状态
         * @param {Object} context
         * @param {boolean} enabled
         */
        setEnabled(context, enabled) {
            context.commit('SET_ENABLED', enabled);
            const mapViewer = context.state.mapViewer;
            if (mapViewer && mapViewer.setWindowLevelFilterEnabled) {
                mapViewer.setWindowLevelFilterEnabled(enabled);
            }
        },
        /**
         * 设置窗口宽度
         * @param {Object} context
         * @param {number} window
         */
        setWindow(context, window) {
            context.commit('SET_WINDOW', window);
        },
        /**
         * 设置窗口中心
         * @param {Object} context
         * @param {number} level
         */
        setLevel(context, level) {
            context.commit('SET_LEVEL', level);
        },
        /**
         * 设置窗口和级别
         * @param {Object} context
         * @param {Object} payload
         * @param {number} payload.window
         * @param {number} payload.level
         */
        setWindowAndLevel(context, { window, level }) {
            context.commit('SET_WINDOW', window);
            context.commit('SET_LEVEL', level);
            const mapViewer = context.state.mapViewer;
            if (mapViewer && mapViewer.setWindowLevelFilterParams) {
                mapViewer.setWindowLevelFilterParams(
                    window,
                    level,
                    context.state.red,
                    context.state.green,
                    context.state.blue
                );
            }
        },
        setColorBalance(context, { red, green, blue }) {
            context.commit('SET_RED', red);
            context.commit('SET_GREEN', green);
            context.commit('SET_BLUE', blue);
            const mapViewer = context.state.mapViewer;
            if (mapViewer && mapViewer.setWindowLevelFilterParams) {
                mapViewer.setWindowLevelFilterParams(
                    context.state.window,
                    context.state.level,
                    red,
                    green,
                    blue
                );
            }
        },
    },
    modules: {},
};

export default ModuleFilter;
