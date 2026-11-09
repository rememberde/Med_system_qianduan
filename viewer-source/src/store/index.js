import { createStore } from 'vuex'
import createButtonModule from './modules/button'
import createLabelModule from './modules/label'
import createShapeDrawModule from './modules/shapeDraw'
import paint from './modules/paint'
import fileHash from './modules/fileHash'
import filter from './modules/filter'
import cellSummary from './modules/cellSummary'



export default createStore({
    state: {
    },
    getters: {
    },
    mutations: {
    },
    actions: {
    },
    modules: {
        // button: ModuleButton,
        // label: ModuleLabel,
        // shapeDraw: ModuleShapeDraw,
        buttonGroupExists: paint,
        fileHash,
        // 绘制模块
        drawButton: createButtonModule(),
        drawLabel: createLabelModule(),
        drawShape: createShapeDrawModule(),

        // 区域模块
        areaButton: createButtonModule(),
        areaLabel: createLabelModule(),
        areaShape: createShapeDrawModule(),

        // 滤镜模块
        filter,

        // 细胞分类汇总模块
        cellSummary,
    },
})
