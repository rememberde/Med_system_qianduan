export default function createShapeDrawModule() {
    return {
        namespaced: true,
        state: {
            shapeDrawController: null, // 存储ShapeDrawController实例引用
        },
        getters: {
            getFeaturesByIds(state) {
                return (ids) => {
                    return ids.map(id => state.shapeDrawController.getFeatureById(id));
                }
            },
            getCellCountByRegionId(state, getters, rootState, rootGetters) {
                return (regionId) => {
                    if (!state.shapeDrawController) return 0;
                    const allCells = state.shapeDrawController.getAllCells();

                    // 获取所有标签，用于区分细胞和荧光点
                    const allLabels = rootGetters['drawLabel/getLabels'] || [];

                    // 统计真正的细胞数量（从标签名称中解析"共X个细胞"中的数字）
                    let totalCellCount = 0;

                    allCells.filter(cell => {
                        const cellId = cell.getId();
                        const label = allLabels.find(l => l.id === cellId);
                        // 只有标签存在且名称包含"共"字的才是细胞
                        return cell.get('regionId') === regionId &&
                            label &&
                            label.labelName &&
                            label.labelName.includes('共');
                    }).forEach(cell => {
                        const cellId = cell.getId();
                        const label = allLabels.find(l => l.id === cellId);
                        const labelName = label.labelName;

                        // 解析标签名称中的细胞数量，例如："0红点,0绿点,0黄点,共2个细胞" -> 2
                        const match = labelName.match(/共(\d+)个细胞/);
                        if (match) {
                            totalCellCount += parseInt(match[1]);
                        } else {
                            // 如果没有匹配到，默认算作1个细胞
                            totalCellCount += 1;
                        }
                    });

                    return totalCellCount;
                }
            }
        },
        mutations: {
            SET_SHAPE_DRAW_CONTROLLER(state, shapeDrawController) {
                state.shapeDrawController = shapeDrawController;
            }
        },
        actions: {
            setShapeDrawController(context, controller) {
                context.commit('SET_SHAPE_DRAW_CONTROLLER', controller);
            },

            setShapeDrawIsSelected(context, { id, isSelected }) {
                if (context.state.shapeDrawController) {
                    context.state.shapeDrawController.setIsSelected(id, isSelected);
                }
            },

            setRegionFilter(context, { ids = [], regionFilter }) {
                if (!context.state.shapeDrawController) return;
                ids.forEach(id => {
                    context.state.shapeDrawController.setRegionFilter(id, regionFilter);
                });
            },

            highlightById(context, { id, highlight }) {
                if (context.state.shapeDrawController) {
                    context.state.shapeDrawController.highlightById(id, highlight);
                }
            },

            highlightByIds(context, { ids = [], highlight }) {
                if (context.state.shapeDrawController) {
                    context.state.shapeDrawController.highlightByIds(ids, highlight);
                }
            },

            deleteById(context, id) {
                if (context.state.shapeDrawController) {
                    context.state.shapeDrawController.deleteById(id);
                }
            },

            deleteByIds(context, ids) {
                if (context.state.shapeDrawController) {
                    return context.state.shapeDrawController.deleteByIds(ids);
                }
                return 0;
            },

            deleteCellsByRegionId(context, regionId) {
                if (context.state.shapeDrawController) {
                    return context.state.shapeDrawController.deleteCellsByRegionId(regionId);
                }
                return { deletedCount: 0, ids: [] };
            },

            setFeatureLabelName(context, { id, label }) {
                if (context.state.shapeDrawController) {
                    context.state.shapeDrawController.setFeatureLabelName(id, label);
                }
            },

            addFeatures(context, { geojson, defaultProps, labels, regionId }) {
                if (context.state.shapeDrawController) {
                    context.state.shapeDrawController.addFeatures(geojson, defaultProps, labels, regionId);
                }
            },

            updateLabelRegion(context, { id, regionId }) {
                if (context.state.shapeDrawController) {
                    context.state.shapeDrawController.setCellRegion(id, regionId);
                }
            },

        },
        modules: {

        },
    }
}



