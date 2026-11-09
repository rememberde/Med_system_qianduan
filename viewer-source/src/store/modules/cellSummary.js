import { aggregateGroupsFromLabelNames } from '@/utils/cellSummaryParse';

export default {
    namespaced: true,
    state: {
        adjustments: {},
        /** 按区域保存提交成功时的分类计数快照：regionId -> { capturedAt, groups } */
        baselinesByRegion: {},
    },
    getters: {
        getAdjustments(state) {
            return state.adjustments || {};
        },
        getBaselinesByRegion(state) {
            return state.baselinesByRegion || {};
        },
        getBaselineCount(state) {
            return (groupKey) => {
                let total = 0;
                Object.values(state.baselinesByRegion || {}).forEach((entry) => {
                    const raw = entry?.groups?.[groupKey];
                    const count = Number.isFinite(Number(raw))
                        ? Number(raw)
                        : Number(raw?.count);
                    if (Number.isFinite(count)) {
                        total += count;
                    }
                });
                return total;
            };
        },
        getAdjustedCount(state) {
            return (groupKey, fallbackCount = 0) => {
                const record = state.adjustments?.[groupKey];
                return Number.isFinite(Number(record?.adjustedCount))
                    ? Number(record.adjustedCount)
                    : fallbackCount;
            };
        },
    },
    mutations: {
        SET_ADJUSTED_COUNT(state, { groupKey, adjustedCount, originalCount }) {
            if (!groupKey) return;
            state.adjustments = {
                ...state.adjustments,
                [groupKey]: {
                    groupKey,
                    originalCount: Number(originalCount) || 0,
                    adjustedCount: Math.max(0, Number(adjustedCount) || 0),
                    updatedAt: Date.now(),
                },
            };
        },
        RESET_GROUP(state, groupKey) {
            if (!groupKey || !state.adjustments?.[groupKey]) return;
            const next = { ...state.adjustments };
            delete next[groupKey];
            state.adjustments = next;
        },
        SET_ADJUSTMENTS(state, adjustments = {}) {
            state.adjustments = adjustments && typeof adjustments === 'object'
                ? { ...adjustments }
                : {};
        },
        CLEAR_ADJUSTMENTS(state) {
            state.adjustments = {};
        },
        SET_REGION_BASELINE(state, { regionId, groups }) {
            if (regionId === undefined || regionId === null) return;
            const key = String(regionId);
            state.baselinesByRegion = {
                ...state.baselinesByRegion,
                [key]: {
                    capturedAt: Date.now(),
                    groups: groups && typeof groups === 'object' ? { ...groups } : {},
                },
            };
        },
        DELETE_REGION_BASELINE(state, regionId) {
            if (regionId === undefined || regionId === null) return;
            const key = String(regionId);
            if (!Object.prototype.hasOwnProperty.call(state.baselinesByRegion || {}, key)) return;
            const next = { ...state.baselinesByRegion };
            delete next[key];
            state.baselinesByRegion = next;
        },
        SET_BASELINES_BY_REGION(state, baselinesByRegion = {}) {
            state.baselinesByRegion = baselinesByRegion && typeof baselinesByRegion === 'object'
                ? { ...baselinesByRegion }
                : {};
        },
        CLEAR_BASELINES(state) {
            state.baselinesByRegion = {};
        },
        CLEAR_ALL(state) {
            state.adjustments = {};
            state.baselinesByRegion = {};
        },
    },
    actions: {
        setAdjustedCount({ commit }, payload) {
            commit('SET_ADJUSTED_COUNT', payload);
        },
        resetGroup({ commit }, groupKey) {
            commit('RESET_GROUP', groupKey);
        },
        setAdjustments({ commit }, adjustments) {
            commit('SET_ADJUSTMENTS', adjustments);
        },
        clearAdjustments({ commit }) {
            commit('CLEAR_ADJUSTMENTS');
        },
        captureRegionBaseline({ commit }, { regionId, labels }) {
            const groups = aggregateGroupsFromLabelNames(
                Array.isArray(labels) ? labels : []
            );
            commit('SET_REGION_BASELINE', { regionId, groups });
        },
        deleteRegionBaseline({ commit }, regionId) {
            commit('DELETE_REGION_BASELINE', regionId);
        },
        setBaselinesByRegion({ commit }, baselinesByRegion) {
            commit('SET_BASELINES_BY_REGION', baselinesByRegion);
        },
        clearBaselines({ commit }) {
            commit('CLEAR_BASELINES');
        },
        clearAll({ commit }) {
            commit('CLEAR_ALL');
        },
    },
};
