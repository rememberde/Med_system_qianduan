export default function createLabelModule() {
    return {
        namespaced: true,
        state: {
            labels: [],
        },
        getters: {
            getLabels(state) {
                return state.labels;
            },
            getUnsubmittedLabels(state) {
                return state.labels.filter(label => !label.submitted);
            }
        },
        mutations: {
            UPDATE_LABEL(state, label) {
                const idx = state.labels.findIndex(labelItem => labelItem.id === label.id)
                if (idx > -1) {
                    const currentSubmitted = state.labels[idx].submitted;
                    state.labels[idx] = {
                        ...label,
                        submitted: label.submitted !== undefined ? label.submitted : currentSubmitted
                    }
                }
            },
            ADD_LABEL(state, label) {
                // 去重：若同 ID 的标签已存在则跳过
                if (label.id && state.labels.some(l => l.id === label.id)) return;
                state.labels.push({
                    ...label,
                    submitted: false
                });
            },
            ADD_LABELS(state, labels = []) {
                if (!Array.isArray(labels) || labels.length === 0) return;
                const existingIds = new Set(state.labels.map(label => label.id));
                const nextLabels = [];
                labels.forEach(label => {
                    if (!label || existingIds.has(label.id)) return;
                    existingIds.add(label.id);
                    nextLabels.push({
                        ...label,
                        submitted: label.submitted !== undefined ? label.submitted : false
                    });
                });
                if (nextLabels.length) {
                    state.labels = state.labels.concat(nextLabels);
                }
            },
            DELETE_LABEL(state, labelId) {
                state.labels = state.labels.filter(l => l.id !== labelId);
            },
            DELETE_LABELS(state, labelIds = []) {
                if (!Array.isArray(labelIds) || labelIds.length === 0) return;
                const deleteIds = new Set(labelIds.map(id => String(id)));
                state.labels = state.labels.filter(label => !deleteIds.has(String(label.id)));
            },

            SET_LABEL_HOVER(state, { featureId, isHovered }) {
                const label = state.labels.find(labelItem => labelItem.id === featureId)
                if (label) {
                    label.isHovered = isHovered
                }
            },

            DELETE_ALL_LABELS(state) {
                state.labels = [];
            },

            MARK_AS_SUBMITTED(state, labelId) {
                const label = state.labels.find(l => l.id === labelId);
                if (label) {
                    label.submitted = true;
                }
            },

            UPDATE_LABEL_REGION(state, { id, regionId }) {
                const label = state.labels.find(l => l.id === id);
                if (label) {
                    label.regionId = regionId;
                }
            }

        },
        actions: {
            updateLabel(context, label) {
                context.commit('UPDATE_LABEL', label)
            },
            addLabel(context, label) {
                context.commit('ADD_LABEL', label)
            },
            addLabels(context, labels) {
                context.commit('ADD_LABELS', labels)
            },
            deleteLabel(context, labelId) {
                context.commit('DELETE_LABEL', labelId)
            },
            deleteLabels(context, labelIds) {
                context.commit('DELETE_LABELS', labelIds)
            },

            setLabelHover(context, { featureId, isHovered }) {
                context.commit('SET_LABEL_HOVER', {
                    featureId,
                    isHovered,
                })
            },

            deleteAllLabels(context) {
                context.commit('DELETE_ALL_LABELS');
            },

            markAsSubmitted(context, labelId) {
                context.commit('MARK_AS_SUBMITTED', labelId);
            },

            updateLabelRegion(context, { id, regionId }) {
                context.commit('UPDATE_LABEL_REGION', { id, regionId });
            }


        },
        modules: {

        },
    }
}

