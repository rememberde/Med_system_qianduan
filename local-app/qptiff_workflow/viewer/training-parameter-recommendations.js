(function(){
// Shared by source components and the compatibility build; accepts Vue primitives.
function installTrainingParameterRecommendations({ watch, onUnmounted, form, visible, getPayload, kind }) {
    let timer;
    let sequence = 0;
    let controller;
    let lastKey = '';
    const keyForSelection = () => {
        if (!visible.value) return '';
        const payload = getPayload();
        if (!payload.md5 || !payload.regions?.length || !payload.regions.some(region => region.annotations?.length)) return '';
        return JSON.stringify({md5:payload.md5, regions:payload.regions, base_model_id:payload.base_model_id,
            slice_size:payload.slice_size, overlap:payload.overlap});
    };
    const schedule = (key) => {
        lastKey = key;
        clearTimeout(timer);
        controller?.abort();
        const token = ++sequence;
        form.parameterRecommendationLoading = Boolean(key);
        form.parameterRecommendationMessage = key ? '正在计算推荐参数…' : '请选择训练区域，系统将自动推荐参数。';
        if (!key) return;
        timer = setTimeout(async () => {
            controller = new AbortController();
            try {
                const response = await fetch(`/api/${kind === 'seg' ? 'segmentation' : 'fluorescence'}_feedback/parameters`, {
                    method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json'},
                    body:key, signal:controller.signal,
                });
                const data = await response.json();
                if (!response.ok || !data.parameters) throw new Error('recommendation failed');
                if (token !== sequence || !visible.value) return;
                for (const field of ['epochs','lr0','patience']) {
                    const value = Number(data.parameters[field]);
                    if (!Object.prototype.hasOwnProperty.call(form.parameterOverrides || {}, field) && Number.isFinite(value)) {
                        form[field] = value;
                    }
                }
                form.parameterRecommendationMessage = '已自动推荐，可按需修改。';
            } catch (error) {
                if (token === sequence && error.name !== 'AbortError') {
                    form.parameterRecommendationMessage = '暂时无法获取推荐参数，可重试或手动设置。';
                }
            } finally {
                if (token === sequence) form.parameterRecommendationLoading = false;
            }
        }, 500);
    };
    const stop = watch(keyForSelection, schedule, { immediate:true });
    const reset = () => {
        form.parameterOverrides = null;
        schedule(keyForSelection() || lastKey);
    };
    onUnmounted(() => { ++sequence; clearTimeout(timer); controller?.abort(); stop(); });
    return reset;
}

window.installTrainingParameterRecommendations=installTrainingParameterRecommendations;
})();
