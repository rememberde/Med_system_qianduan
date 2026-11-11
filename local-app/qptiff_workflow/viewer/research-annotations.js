(function () {
    'use strict';

    const caseId = new URLSearchParams(location.search).get('case_id');
    if (!caseId) return;
    const api = `/api/qptiff_workflow/cases/${encodeURIComponent(caseId)}/research_annotations`;
    let panel;
    let selectedRegion;
    let placement = null;
    let viewerBackup = null, activeSnapshot = null, loadingSnapshot = false, viewerNotice;

    function store() { return window.__vuex_store__; }
    function imageGeometry() {
        const meta = store()?.state?.areaShape?.shapeDrawController?.mapViewer?.meta;
        const widthUm = Number(meta?.dimensions?.[0]);
        const heightUm = Number(meta?.dimensions?.[1]);
        const widthPx = Number(meta?.level_dimensions?.[0]?.[0]);
        const heightPx = Number(meta?.level_dimensions?.[0]?.[1]);
        if (![widthUm, heightUm, widthPx, heightPx].every(Number.isFinite) ||
            Math.min(widthUm, heightUm, widthPx, heightPx) <= 0) {
            throw new Error('切片 L0 尺寸尚未加载完成');
        }
        return { widthUm, heightUm, widthPx, heightPx,
            xUmPerPx: widthUm / widthPx, yUmPerPx: heightUm / heightPx };
    }
    function regionPixelBounds(region) {
        const image = imageGeometry();
        const extent = region.getGeometry?.()?.getExtent?.();
        if (!extent || extent.length !== 4) throw new Error('区域轮廓无效');
        return {
            left: extent[0] / image.xUmPerPx,
            top: (image.heightUm - extent[3]) / image.yUmPerPx,
            width: (extent[2] - extent[0]) / image.xUmPerPx,
            height: (extent[3] - extent[1]) / image.yUmPerPx,
        };
    }
    function regions() {
        return store()?.state?.areaShape?.shapeDrawController?.getAllRegions?.() || [];
    }
    function regionName(feature) {
        const id = feature.getId();
        const labels = store()?.getters?.['areaLabel/getLabels'] || [];
        const label = labels.find(item => String(item.id) === String(id));
        return String(label?.labelName || label?.label || feature.get?.('label') || id);
    }
    function serialize(feature) {
        const properties = { ...(feature.getProperties?.() || {}) };
        delete properties.geometry;
        delete properties.centerGeometry;
        return {
            id: feature.getId(),
            geometry: feature.getGeometry()?.getCoordinates(),
            properties,
        };
    }
    function cellsForRegion(region) {
        const controller = store()?.state?.drawShape?.shapeDrawController;
        if (!controller) return [];
        const id = region.getId();
        if (typeof controller.getFeaturesInRegion === 'function') {
            return controller.getFeaturesInRegion(region, id);
        }
        throw new Error('当前查看器不支持按区域提取标注');
    }
    function researchType() { return panel?.querySelector('.research-type')?.value || 'segmentation'; }
    function typeName(type) { return type === 'detection' ? '荧光点检测' : '细胞分割'; }
    function researchFeatures(region) {
        const labels = store().getters['drawLabel/getLabels'] || [];
        return cellsForRegion(region).filter(feature => {
            const label = labels.find(item => String(item.id) === String(feature.getId()));
            const signal = String(label?.signalClass || feature.get('signalClass') || label?.labelName || feature.get('label') || '').toLowerCase();
            const detection = feature.get('cellMode') === 'fluorescence_only' || ['red','green','yellow','红','绿','黄'].includes(signal);
            return researchType() === 'detection' ? detection : !detection;
        });
    }
    function stateForRegion(region) {
        const id = String(region.getId());
        const currentStore = store();
        const cells = researchFeatures(region);
        const byId = new Set(cells.map(cell => String(cell.getId())));
        const areaLabels = currentStore.getters['areaLabel/getLabels'] || [];
        const drawLabels = currentStore.getters['drawLabel/getLabels'] || [];
        return {
            areaFeatures: [serialize(region)],
            drawFeatures: cells.map(serialize),
            areaLabels: areaLabels.filter(label => String(label.id) === id),
            drawLabels: drawLabels.filter(label => byId.has(String(label.id))),
        };
    }
    function status(message, isError) {
        const output = panel?.querySelector('.research-status');
        if (output) {
            output.textContent = message;
            output.style.color = isError ? '#b42318' : '#286849';
        }
    }
    function refreshRegions() {
        const select = panel.querySelector('.research-region');
        const previous = selectedRegion || select.value;
        select.replaceChildren();
        for (const region of regions()) {
            const option = document.createElement('option');
            option.value = String(region.getId());
            option.textContent = regionName(region);
            select.appendChild(option);
        }
        if ([...select.options].some(option => option.value === previous)) select.value = previous;
        selectedRegion = select.value;
        status(activeSnapshot ? snapshotDescription(activeSnapshot) :
            (select.options.length ? '先保存原始模型预测，再保存医生复核结果。' : '请先在查看器中绘制研究区域。'));
    }
    async function refreshRecords() {
        const response = await fetch(api, { credentials: 'same-origin' });
        const data = await readApiResponse(response);
        const list = panel.querySelector('.research-records');
        list.replaceChildren();
        for (const record of data.records.filter(item => (item.research_type || 'segmentation') === researchType()).slice(0, 30)) {
            const row = document.createElement('li');
            const type = record.source === 'model' ? '模型预测' : '医生复核';
            row.textContent = `${record.region_name} · ${typeName(record.research_type)} · ${type} · ${record.cell_count} 个 · ${new Date(record.saved_at).toLocaleString()}${record.model_note ? ` · ${record.model_note}` : ''}`;
            const preview = makeButton('可视化', () => openPreview(record.id));
            preview.className = 'research-record-preview';
            const load = makeButton('加载并定位', () => loadSnapshot(record.id));
            load.className = 'research-record-load';load.dataset.snapshotId = record.id;
            const remove = makeButton('删除', async () => {
                if (!window.confirm(`确认删除 ${record.region_name} 的${type}快照？只删除此快照，不改变当前画布或日常标注。`)) return;
                remove.disabled = true;
                try {
                    await readApiResponse(await fetch(`${api}/${encodeURIComponent(record.id)}`, {
                        method: 'DELETE', credentials: 'same-origin', signal: AbortSignal.timeout(30000),
                    }));
                    await refreshRecords();
                    status('研究标注快照已删除');
                } catch (error) { status(error.message, true); }
                finally { remove.disabled = false; }
            });
            remove.className = 'research-record-delete';
            remove.style.color = '#c0392b';
            row.append(' ', preview, ' ', load, ' ', remove);
            list.appendChild(row);
        }
        updateLoadControls();
    }
    const copy = value => JSON.parse(JSON.stringify(value));
    function snapshotDescription(record) {
        return `当前加载：${record.region_name} · ${record.source === 'model' ? '模型预测' : '医生复核'} · ${record.cell_count} 个（如需写入服务器，请手动保存标注）`;
    }
    function viewerContext() {
        const s=store(),area=s?.state?.areaShape?.shapeDrawController,draw=s?.state?.drawShape?.shapeDrawController;
        if(!area?.map || !draw || ![area,draw].every(c=>typeof c.clearAll==='function' && typeof c.restoreSavedFeatures==='function')) {
            throw new Error('切片查看器尚未就绪，请等待图像加载完成');
        }
        return {s,area,draw,map:area.map,mapViewer:area.mapViewer};
    }
    function captureViewer() {
        const {s,area,draw,map,mapViewer}=viewerContext(),view=map.getView();
        const state=copy({areaFeatures:area.source.getFeatures().map(serialize),drawFeatures:draw.source.getFeatures().map(serialize),
            areaLabels:s.getters['areaLabel/getLabels'] || [],drawLabels:s.getters['drawLabel/getLabels'] || [],
            cellSummaryAdjustments:s.getters['cellSummary/getAdjustments'] || {},
            cellSummaryBaselinesByRegion:s.getters['cellSummary/getBaselinesByRegion'] || {}});
        return {state,selectedRegion,activeSnapshot,imageMd5:currentImageMd5(),
            view:{center:view.getCenter()?.slice(),resolution:view.getResolution(),rotation:view.getRotation()},
            filters:copy(mapViewer?.regionFilters || []),
            visibility:[area.layer?.getVisible?.(),draw.layer?.getVisible?.()]};
    }
    function currentImageMd5() {
        const meta=store()?.state?.areaShape?.shapeDrawController?.mapViewer?.meta;
        return String(meta?.ufs || store()?.getters?.['fileHash/getMd5'] || '').toLowerCase().slice(0,24);
    }
    function validateState(state) {
        for(const field of ['areaFeatures','drawFeatures']) {
            if(!Array.isArray(state?.[field]))throw new Error('快照缺少有效的区域或细胞轮廓');
            const ids=new Set();
            for(const f of state[field]) {
                if(f?.id==null || ids.has(String(f.id)))throw new Error('快照包含缺失或重复的实例编号');
                ids.add(String(f.id));
                if(!Array.isArray(f.geometry) || !f.geometry.length || !f.geometry.every(ring=>Array.isArray(ring) && ring.length>=3 &&
                    ring.every(p=>Array.isArray(p) && p.length>=2 && p.every(Number.isFinite))))throw new Error('快照轮廓坐标无效');
            }
        }
    }
    async function replaceViewer(state, backupState=false) {
        validateState(state);
        const {s,area,draw,mapViewer}=viewerContext();
        cancelPlacement();
        await s.dispatch('drawButton/setDrawMode','idle');await s.dispatch('areaButton/setDrawMode','idle');
        s.commit('buttonGroupExists/SET_EXISTS',null);area.stop();draw.stop();
        draw.clearAll();area.clearAll();await s.dispatch('cellSummary/clearAll');
        for(const [controller,features,labels] of [[area,state.areaFeatures,state.areaLabels],[draw,state.drawFeatures,state.drawLabels]]) {
            const labelMap=new Map((labels || []).map(l=>[l.id,l]));
            controller.restoreSavedFeatures(copy(features),labelMap);
            if(controller.source.getFeatures().length!==features.length)throw new Error('部分轮廓还原失败');
            if(backupState)for(const f of features) {
                const feature=controller.source.getFeatureById(f.id),props=copy(f.properties || {});
                for(const key of Object.keys(feature.getProperties())) {
                    if(!['geometry','centerGeometry'].includes(key) && !Object.prototype.hasOwnProperty.call(props,key))feature.unset(key,true);
                }
                feature.setProperties(props);
            }
        }
        if(backupState) {
            for(const [namespace,labels] of [['areaLabel',state.areaLabels],['drawLabel',state.drawLabels]]) {
                await s.dispatch(`${namespace}/deleteAllLabels`);await s.dispatch(`${namespace}/addLabels`,copy(labels || []));
            }
        }
        await s.dispatch('cellSummary/setAdjustments',copy(state.cellSummaryAdjustments || {}));
        await s.dispatch('cellSummary/setBaselinesByRegion',copy(state.cellSummaryBaselinesByRegion || {}));
        const filters=area.source.getFeatures().filter(f=>f.get('regionFilter')).map(f=>({id:f.getId(),filter:f.get('regionFilter'),
            coordinates:f.getGeometry().getCoordinates()[0].slice(0,-1),extent:f.getGeometry().getExtent()}));
        mapViewer?.setRegionFilters?.(filters);
        area.layer?.setVisible?.(true);draw.layer?.setVisible?.(true);
    }
    function restoreView(backup) {
        const {map,area,draw,mapViewer}=viewerContext(),view=map.getView();view.cancelAnimations?.();
        if(backup.view.center)view.setCenter(backup.view.center);
        if(Number.isFinite(backup.view.resolution))view.setResolution(backup.view.resolution);
        if(Number.isFinite(backup.view.rotation))view.setRotation(backup.view.rotation);
        mapViewer?.setRegionFilters?.(copy(backup.filters));
        if(typeof backup.visibility[0]==='boolean')area.layer?.setVisible?.(backup.visibility[0]);
        if(typeof backup.visibility[1]==='boolean')draw.layer?.setVisible?.(backup.visibility[1]);
        selectedRegion=backup.selectedRegion;activeSnapshot=backup.activeSnapshot;
    }
    function updateLoadControls() {
        panel?.querySelectorAll('button').forEach(b=>{b.disabled=loadingSnapshot;});
        panel?.querySelectorAll('.research-restore-viewer').forEach(b=>{b.disabled=loadingSnapshot || !viewerBackup;});
        viewerNotice?.querySelector('button')?.toggleAttribute('disabled',loadingSnapshot || !viewerBackup);
        if(viewerNotice) {
            viewerNotice.hidden=!activeSnapshot;
            viewerNotice.querySelector('span').textContent=activeSnapshot?snapshotDescription(activeSnapshot):'';
        }
    }
    async function loadSnapshot(id) {
        if(loadingSnapshot)return;
        loadingSnapshot=true;updateLoadControls();let before=null;
        try {
            const {record}=await readApiResponse(await fetch(`${api}/${encodeURIComponent(id)}`,{credentials:'same-origin',signal:AbortSignal.timeout(30000)}));
            viewerContext();imageGeometry();
            if(!record || String(record.case_id)!==String(caseId) || record.id!==id || !['model','doctor'].includes(record.source))throw new Error('快照与当前病例不一致');
            if(!currentImageMd5() || record.image_md5.toLowerCase().slice(0,24)!==currentImageMd5())throw new Error('快照所属切片与当前图像不同');
            validateState(record.state);
            if(record.cell_count!==record.state.drawFeatures.length)throw new Error('快照细胞数量与轮廓不一致');
            if(record.state.areaFeatures.length!==1 || String(record.state.areaFeatures[0].id)!==String(record.region_id))throw new Error('快照区域信息不一致');
            const message=`将加载 ${record.region_name} 的${record.source==='model'?'模型预测':'医生复核'}结果（${record.cell_count} 个）。\n\n`+
                '当前画布中的所有区域与细胞标注将被替换为该快照的一个区域。不会自动覆盖服务器已保存的数据。\n可用“恢复加载前状态”返回本次首次加载前的画布；刷新页面后临时备份会清除。\n\n确认加载并定位？';
            if(!window.confirm(message))return;
            before=captureViewer();status('正在加载快照…');
            await replaceViewer(copy(record.state));
            const {area,map}=viewerContext(),feature=area.source.getFeatureById(record.state.areaFeatures[0].id);
            if(!feature)throw new Error('区域轮廓还原失败');
            map.updateSize?.();map.getView().cancelAnimations?.();
            map.getView().fit(feature.getGeometry().getExtent(),{padding:[40,40,40,40],duration:250});
            if(!viewerBackup)viewerBackup=before;
            activeSnapshot={id:record.id,region_name:record.region_name,source:record.source,cell_count:record.state.drawFeatures.length};
            selectedRegion=String(record.region_id);refreshRegions();setPanelOpen(false);
        } catch(error) {
            if(before) {
                try {await replaceViewer(before.state,true);restoreView(before);refreshRegions();}
                catch(rollbackError) {
                    if(!viewerBackup)viewerBackup=before;
                    status(`加载失败，自动恢复也未完成：${rollbackError.message}。请点击“恢复加载前状态”重试。`,true);return;
                }
            }
            status(error.message || '快照加载失败',true);
        } finally {loadingSnapshot=false;updateLoadControls();}
    }
    async function restoreViewer() {
        if(!viewerBackup || loadingSnapshot)return;
        if(viewerBackup.imageMd5!==currentImageMd5())return status('图像已改变，不能恢复其他切片的临时状态',true);
        if(!window.confirm('将替换当前画布，恢复本次首次加载快照前的区域、细胞及统计状态。确认恢复？'))return;
        loadingSnapshot=true;updateLoadControls();let before;
        try {
            before=captureViewer();await replaceViewer(viewerBackup.state,true);restoreView(viewerBackup);
            viewerBackup=null;refreshRegions();status('已恢复加载前状态，未写入服务器。');
        } catch(error) {
            if(before)try {await replaceViewer(before.state,true);restoreView(before);refreshRegions();}catch{/* Keep the original backup for retry. */}
            status(`恢复失败：${error.message}。临时备份仍保留，请重试。`,true);
        } finally {loadingSnapshot=false;updateLoadControls();}
    }
    function openPreview(snapshotId) {
        if (!window.ResearchSnapshotPreview) return status('可视化组件尚未加载，请刷新页面。', true);
        window.ResearchSnapshotPreview.open(api, snapshotId).catch(error => status(error.message, true));
    }
    async function save(source) {
        const region = regions().find(item => String(item.getId()) === selectedRegion);
        if (!region) return status('请先选择区域。', true);
        let pixelBounds;
        try {
            pixelBounds = regionPixelBounds(region);
            if (Math.abs(pixelBounds.width - 512) > 0.01 ||
                Math.abs(pixelBounds.height - 512) > 0.01) {
                throw new Error(`所选区域在 L0 为 ${pixelBounds.width.toFixed(1)}×${pixelBounds.height.toFixed(1)} 像素，请使用“512×512 固定区域”重新绘制。`);
            }
        } catch (error) { return status(error.message, true); }
        const message = source === 'model'
            ? '确认当前区域尚未经过医生修正？此操作将保存不可覆盖的原始模型预测快照。'
            : '确认医生已检查整个区域，包括漏检、误检及轮廓？';
        const cellCount = researchFeatures(region).length;
        const regionSummary = `区域：${regionName(region)}（ID ${region.getId()}）\n` +
            `L0 坐标：(${Math.round(pixelBounds.left)}, ${Math.round(pixelBounds.top)})，512×512\n` +
            `当前细胞数：${cellCount}\n\n`;
        if (!window.confirm(regionSummary + message)) return;
        const buttons = panel.querySelectorAll('button');
        buttons.forEach(button => { button.disabled = true; });
        status('正在保存快照…');
        try {
            const imageMd5 = store()?.getters?.['fileHash/getMd5'];
            if (!imageMd5) throw new Error('当前切片尚未加载完成');
            const payload = {
                source,
                research_type: researchType(),
                region_id: String(region.getId()),
                region_name: regionName(region),
                image_md5: imageMd5,
                model_note: source === 'model' ? panel.querySelector('.research-model-note').value.trim() : '',
                roi_l0_bounds: pixelBounds,
                pixel_size_um: {
                    x: imageGeometry().xUmPerPx,
                    y: imageGeometry().yUmPerPx,
                },
                state: stateForRegion(region),
            };
            const response = await fetch(api, {
                method: 'POST', credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const data = await readApiResponse(response);
            status(`已保存 ${data.record.region_name} 的${source === 'model' ? '模型预测' : '医生复核'}快照：${data.record.cell_count} 个实例。`);
            await refreshRecords();
        } catch (error) {
            status(error.message || '保存失败', true);
        } finally {
            buttons.forEach(button => { button.disabled = false; });
            updateLoadControls();
        }
    }
    const PANEL_MARGIN = 12;
    let panelDragState = null;

    function clampPanelPosition(x, y) {
        const width = panel?.offsetWidth || 380;
        const height = panel?.offsetHeight || 320;
        const maxX = Math.max(PANEL_MARGIN, window.innerWidth - width - PANEL_MARGIN);
        const maxY = Math.max(PANEL_MARGIN, window.innerHeight - height - PANEL_MARGIN);
        return {
            x: Math.min(Math.max(PANEL_MARGIN, x), maxX),
            y: Math.min(Math.max(PANEL_MARGIN, y), maxY),
        };
    }

    function setPanelPosition(x, y) {
        if (!panel) return;
        const next = clampPanelPosition(
            Number.isFinite(x) ? x : PANEL_MARGIN,
            Number.isFinite(y) ? y : PANEL_MARGIN
        );
        panel.style.left = `${next.x}px`;
        panel.style.top = `${next.y}px`;
    }

    function placePanelNearTrigger() {
        const trigger = document.querySelector('.research-trigger');
        if (!panel || !trigger) { setPanelPosition(PANEL_MARGIN, 96); return; }
        const rect = trigger.getBoundingClientRect();
        setPanelPosition(rect.left, rect.bottom + 10);
    }

    function handlePanelDragMove(event) {
        if (!panelDragState) return;
        setPanelPosition(
            event.clientX - panelDragState.offsetX,
            event.clientY - panelDragState.offsetY
        );
    }

    function handlePanelDragEnd() {
        panelDragState = null;
        window.removeEventListener('pointermove', handlePanelDragMove);
        window.removeEventListener('pointerup', handlePanelDragEnd);
    }

    function handlePanelDragStart(event) {
        if (!panel || (event.button !== undefined && event.button !== 0)) return;
        const rect = panel.getBoundingClientRect();
        panelDragState = {
            offsetX: event.clientX - rect.left,
            offsetY: event.clientY - rect.top,
        };
        window.addEventListener('pointermove', handlePanelDragMove);
        window.addEventListener('pointerup', handlePanelDragEnd);
    }

    function setPanelOpen(open) {
        if (!panel) return;
        panel.hidden = !open;
        document.querySelector('.research-trigger')?.classList.toggle('is-open', open);
        if (!open) return;
        if (panel.dataset.placed === '1') {
            setPanelPosition(parseFloat(panel.style.left), parseFloat(panel.style.top));
        } else {
            placePanelNearTrigger();
            panel.dataset.placed = '1';
        }
    }

    window.addEventListener('resize', () => {
        if (!panel || panel.hidden) return;
        setPanelPosition(parseFloat(panel.style.left), parseFloat(panel.style.top));
    });

    function makeButton(label, callback) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = label;
        button.addEventListener('click', callback);
        return button;
    }
    async function readApiResponse(response) {
        const body = await response.text();
        let data;
        try { data = JSON.parse(body); } catch { data = null; }
        if (!response.ok) {
            if (response.status === 502 || response.status === 503 || response.status === 504) {
                throw new Error(`标注服务暂时不可用（HTTP ${response.status}），请稍后重试。`);
            }
            throw new Error(data?.error || data?.message || `请求失败（HTTP ${response.status}）`);
        }
        if (!data || typeof data !== 'object') {
            throw new Error('标注服务返回了非 JSON 内容，请检查后端是否已更新。');
        }
        return data;
    }
    function cancelPlacement() {
        if (!placement) return;
        placement.map.un('singleclick', placement.handler);
        placement.map.getViewport().style.cursor = placement.previousCursor;
        placement.button.textContent = '4. 512×512 固定区域';
        placement = null;
    }
    function attachFixedRegionButton() {
        const brush = [...document.querySelectorAll('.el-collapse-item')]
            .find(item => item.querySelector('.panel-title')?.textContent?.includes('区域画笔'));
        const buttons = brush?.querySelector('.sub-btns');
        if (!buttons || buttons.querySelector('.research-fixed-512')) return;
        const button = makeButton('4. 512×512 固定区域', async () => {
            if (placement) { cancelPlacement(); return; }
            const controller = store()?.state?.areaShape?.shapeDrawController;
            const map = controller?.map;
            if (!controller || !map) return window.alert('切片或区域画笔尚未就绪。');
            let image;
            try {
                image = imageGeometry();
                if (image.widthPx < 512 || image.heightPx < 512) {
                    throw new Error('切片 L0 尺寸小于 512×512 像素');
                }
            } catch (error) { return window.alert(error.message); }
            await store().dispatch('areaButton/setDrawMode', 'idle');
            store().commit('buttonGroupExists/SET_EXISTS', null);
            controller.stop();
            const viewport = map.getViewport();
            const previousCursor = viewport.style.cursor;
            viewport.style.cursor = 'crosshair';
            button.textContent = '点击切片放置（再点取消）';
            const handler = async (event) => {
                cancelPlacement();
                const coordinate = event.coordinate;
                const centerX = Math.floor(coordinate[0] / image.xUmPerPx);
                const centerY = Math.floor((image.heightUm - coordinate[1]) / image.yUmPerPx);
                const left = Math.max(0, Math.min(image.widthPx - 512, centerX - 256));
                const top = Math.max(0, Math.min(image.heightPx - 512, centerY - 256));
                const x0 = left * image.xUmPerPx;
                const x1 = (left + 512) * image.xUmPerPx;
                const y1 = image.heightUm - top * image.yUmPerPx;
                const y0 = image.heightUm - (top + 512) * image.yUmPerPx;
                const existing = new Set(regions().map(regionName));
                try {
                    const response = await fetch(api, { credentials: 'same-origin' });
                    const data = await readApiResponse(response);
                    for (const record of data.records || []) existing.add(record.region_name);
                } catch (error) {
                    window.alert(`无法读取已有区域名称：${error.message}`);
                    return;
                }
                let counter = 1;
                for (const label of existing) {
                    const match = /^ROI512_(\d+)$/.exec(label);
                    if (match) counter = Math.max(counter, Number(match[1]) + 1);
                }
                const name = `ROI512_${counter}`;
                const geojson = { type: 'FeatureCollection', features: [{
                    type: 'Feature',
                    properties: { shapeType: 'rectangle', researchFixedSizePx: 512 },
                    geometry: { type: 'Polygon', coordinates: [[
                        [x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0],
                    ]] },
                }] };
                try {
                    const previousIds = new Set(regions().map(region => String(region.getId())));
                    await controller.addFeatures(geojson, {}, [name], null);
                    controller._createModifyInteraction?.();
                    const created = regions().find(region => !previousIds.has(String(region.getId())));
                    if (created) selectedRegion = String(created.getId());
                    if (panel && !panel.hidden) refreshRegions();
                    status(`已创建并选中 ${name}，L0 区域为 512×512。`);
                } catch (error) { window.alert(`固定区域创建失败：${error.message}`); }
            };
            placement = { map, handler, button, previousCursor };
            map.on('singleclick', handler);
        });
        button.className = 'el-button is-text research-fixed-512';
        buttons.appendChild(button);
    }
    function attach() {
        if (panel || !store()) return;
        const toolbar = document.querySelector('.function-toolbar');
        if (!toolbar) return;
        const trigger = makeButton('研究标注', () => {
            const open = panel.hidden;
            setPanelOpen(open);
            if (open) {
                refreshRegions();
                refreshRecords().catch(error => status(error.message, true));
            }
        });
        trigger.className = 'el-button is-text research-trigger';
        trigger.setAttribute('aria-label', '研究标注');
        // 与「3 W/L滤镜」等原生入口同构：序号块 + 文字标签
        const triggerIndex = document.createElement('span');
        triggerIndex.className = 'toolbar-index';
        triggerIndex.textContent = '10';
        const triggerLabel = document.createElement('span');
        triggerLabel.className = 'toolbar-label';
        triggerLabel.textContent = '研究标注';
        trigger.replaceChildren(triggerIndex, triggerLabel);
        toolbar.querySelector('.sub-btns')?.appendChild(trigger);

        panel = document.createElement('section');
        panel.className = 'research-panel';
        panel.hidden = true;
        panel.setAttribute('role', 'dialog');
        panel.setAttribute('aria-label', '研究标注快照');
        // 与 W/L 滤镜面板同款：可拖动的标题栏 + 右上关闭
        const header = document.createElement('div');
        header.className = 'research-panel-header';
        const headText = document.createElement('div');
        headText.className = 'research-panel-headtext';
        const title = document.createElement('div');
        title.className = 'research-panel-title';
        title.textContent = '研究标注快照';
        const subtitle = document.createElement('div');
        subtitle.className = 'research-panel-subtitle';
        subtitle.textContent = '按所选区域追加保存，不影响日常标注';
        headText.append(title, subtitle);
        const closeButton = document.createElement('button');
        closeButton.type = 'button';
        closeButton.className = 'research-panel-close';
        closeButton.setAttribute('aria-label', '关闭研究标注');
        closeButton.textContent = '\u00d7';
        closeButton.addEventListener('pointerdown', (event) => event.stopPropagation());
        closeButton.addEventListener('click', () => setPanelOpen(false));
        header.append(headText, closeButton);
        header.addEventListener('pointerdown', handlePanelDragStart);
        const typeSelect = document.createElement('select');
        typeSelect.className = 'research-type';
        typeSelect.setAttribute('aria-label', '研究类型');
        for (const value of ['segmentation','detection']) {
            const option = document.createElement('option');option.value=value;option.textContent=typeName(value);typeSelect.appendChild(option);
        }
        typeSelect.addEventListener('change', () => refreshRecords().catch(error => status(error.message,true)));
        const select = document.createElement('select');
        select.className = 'research-region';
        select.setAttribute('aria-label', '选择研究区域');
        select.addEventListener('change', () => { selectedRegion = select.value; });
        const actions = document.createElement('div');
        actions.className = 'research-actions';
        const modelNote = document.createElement('input');
        modelNote.className = 'research-model-note';
        modelNote.placeholder = '模型版本或权重备注（可选）';
        modelNote.maxLength = 200;
        actions.append(
            makeButton('保存模型预测', () => save('model')),
            makeButton('保存医生复核', () => save('doctor')),
            makeButton('导出全部快照', () => { location.href = `${api}/export`; }),
            makeButton('可视化快照', () => openPreview()),
        );
        const restore=makeButton('恢复加载前状态',restoreViewer);restore.className='research-restore-viewer';restore.disabled=true;actions.appendChild(restore);
        const help = document.createElement('p');
        help.textContent = '每次只保存所选区域；快照追加保存，不会覆盖日常标注或已有快照。';
        const notice = document.createElement('p');
        notice.className = 'research-status';
        const records = document.createElement('ul');
        records.className = 'research-records';
        panel.append(header, typeSelect, select, modelNote, actions, help, notice, records);
        document.body.appendChild(panel);
        viewerNotice=document.createElement('aside');viewerNotice.className='research-loaded-notice';viewerNotice.hidden=true;
        const loadedText=document.createElement('span');
        viewerNotice.append(loadedText,makeButton('恢复加载前状态',restoreViewer));document.body.appendChild(viewerNotice);
    }
    const style = document.createElement('style');
    style.textContent = `
      .research-panel[hidden] { display:none; }
      .research-panel { position:fixed; z-index:2100; top:112px; left:24px;
        width:min(380px, calc(100vw - 24px)); max-height:min(72vh, calc(100vh - 24px)); overflow:auto;
        margin:0; padding:12px 12px 14px; background:rgba(248,250,250,.97);
        backdrop-filter:blur(8px); -webkit-backdrop-filter:blur(8px);
        border:1px solid var(--viewer-border-soft, #dfe6e9); border-radius:12px;
        box-shadow:0 16px 34px rgba(15,23,27,.24); box-sizing:border-box;
        color:var(--viewer-text, #1f2d33); font-family:inherit; }
      .research-panel-header { display:flex; align-items:flex-start; justify-content:space-between;
        gap:10px; margin:-2px -2px 12px; padding:2px 2px 9px;
        border-bottom:1px solid var(--viewer-border-soft, #dfe6e9);
        cursor:move; user-select:none; touch-action:none; }
      .research-panel-headtext { min-width:0; }
      .research-panel-title { color:var(--viewer-text, #1f2d33); font-size:15px; font-weight:700; line-height:1.2; }
      .research-panel-subtitle { margin-top:3px; color:var(--viewer-text-muted, #5b6b73);
        font-size:11px; font-weight:600; line-height:1.2; }
      .research-panel-close { flex:0 0 auto; width:24px; height:24px; margin:0; padding:0;
        border:0; border-radius:6px; background:transparent; color:var(--viewer-text-muted, #5b6b73);
        font-family:inherit; font-size:17px; line-height:1; cursor:pointer; }
      .research-panel-close:hover { background:var(--viewer-accent-soft, rgba(15,118,110,.12));
        color:var(--viewer-accent, #0f766e); }
      .research-panel select, .research-model-note { display:block; width:100%; height:32px; margin:0 0 8px;
        padding:0 8px; box-sizing:border-box; border:1px solid var(--viewer-border-soft, #dfe6e9);
        border-radius:8px; background:#fff; color:var(--viewer-text, #1f2d33);
        font-family:inherit; font-size:13px; font-weight:600; }
      .research-model-note { font-weight:500; }
      .research-model-note::placeholder { color:var(--viewer-text-muted, #95a5a6); font-weight:500; }
      .research-actions { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px; margin-top:10px; }
      .research-actions button { min-height:32px; margin:0; padding:6px 10px; border-radius:8px;
        border:1px solid var(--viewer-border-soft, #dfe6e9); background:#fff; color:var(--viewer-text, #1f2d33);
        font-family:inherit; font-size:13px; font-weight:600; cursor:pointer;
        transition:background .16s ease, color .16s ease, border-color .16s ease; }
      .research-actions button:hover:not(:disabled) { background:var(--viewer-accent-soft, rgba(15,118,110,.12));
        border-color:var(--viewer-accent, #0f766e); color:var(--viewer-accent, #0f766e); }
      .research-actions button:disabled { cursor:default; opacity:.5; }
      .research-actions .research-restore-viewer { grid-column:1 / -1; }
      .research-panel p { margin:10px 0 4px; color:var(--viewer-text-muted, #5b6b73); font-size:12px; line-height:1.5; }
      .research-records { margin:6px 0 0; padding-left:18px; color:var(--viewer-text, #1f2d33);
        font-size:12px; line-height:1.6; }
      .research-record-preview, .research-record-load { margin:2px 0; padding:2px 6px; cursor:pointer; }
      .research-loaded-notice[hidden] { display:none; }
      .research-loaded-notice { position:fixed;bottom:18px;right:18px;z-index:2100;max-width:min(640px,85vw);
        display:flex;flex-wrap:wrap;align-items:center;gap:10px;padding:10px 14px;background:#fff8e7;color:#573d13;
        border:1px solid #d8ba72;border-radius:8px;font-size:13px;box-shadow:0 4px 15px #0002; }
      .research-loaded-notice button { padding:5px 8px;cursor:pointer; }
      .function-toolbar .sub-btns .research-trigger { display:inline-flex; align-items:center; justify-content:center;
        height:30px; min-height:30px; margin:0 !important; padding:4px 8px; border-radius:8px;
        color:var(--viewer-text, #1f2d33); font-family:inherit; font-size:13px; font-weight:600;
        letter-spacing:normal; line-height:1; }
      .function-toolbar .sub-btns .research-trigger:hover:not(.is-disabled) {
        background:var(--viewer-accent-soft, rgba(15,118,110,.12)) !important; color:var(--viewer-accent, #0f766e) !important; }
      .function-toolbar .sub-btns .research-trigger.is-open {
        background:var(--viewer-accent-soft, rgba(15,118,110,.12)) !important; color:var(--viewer-accent, #0f766e) !important; }
      .research-trigger .toolbar-index { display:inline-flex; align-items:center; justify-content:center;
        width:17px; min-width:17px; height:17px; margin-right:4px; padding:0; border-radius:5px;
        background:var(--viewer-surface-muted, #f5f7f8); color:var(--viewer-text-muted, #5b6b73);
        font-size:11px; font-weight:700; line-height:1; }
      .research-trigger .toolbar-label { white-space:nowrap; }
      .research-trigger.is-open .toolbar-index { background:rgba(255,255,255,.8); color:var(--viewer-accent, #0f766e); }
      .function-toolbar .sub-btns { gap: 2px; padding-left: 4px; padding-right: 4px; }
    `;
    document.head.appendChild(style);
    const observer = new MutationObserver(() => {
        if (!panel) attach();
        attachFixedRegionButton();
    });
    observer.observe(document.body, { childList: true, subtree: true });
    attach();
    attachFixedRegionButton();
})();
