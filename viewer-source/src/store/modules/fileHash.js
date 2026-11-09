const ModuleFileHash = {
    namespaced: true,
    state: {
        md5: null, // draw area null
    },
    getters: {
        getMd5(state) { return state.md5 },
    },
    mutations: {
        SET_MD5(state, val) { state.md5 = val },
    },
    actions: {
        updateMd5({ commit }, md5) {
            commit('SET_MD5', md5);
        },
    },
    modules: {

    },
}

export default ModuleFileHash
