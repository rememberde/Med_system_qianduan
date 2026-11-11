/* Read-only research snapshot previews. No Vuex mutations or annotation writes. */
(function () {
    'use strict';
    let ui, records = [], activeApi, generation = 0, aborter, currentPreview = null;
    const details = new Map(), crops = new Map(), metadata = new Map();
    // Figure callouts are kept only in this page session, separately from annotations.
    const comparisonBoxes = new Map();
    let boxDrawing = false, boxDrag = null, boxFrame = null;

    async function jsonResponse(response) {
        const data = await response.json().catch(() => null);
        if (!response.ok || !data) throw new Error(data?.error || `请求失败（HTTP ${response.status}）`);
        return data;
    }
    function option(select, value, text) {
        const item = document.createElement('option');
        item.value = value; item.textContent = text; select.appendChild(item);
    }
    function groupKey(record) {
        // A controller's numeric ID is local to one editing session and can be reused.
        const bounds=record.roi_l0_bounds;
        const keys=['left','top','width','height'];
        const position=keys.every(key=>Number.isFinite(bounds?.[key]))
            ? keys.map(key=>Math.round(bounds[key]*100)/100)
            : ['legacy',String(record.region_id)];
        return JSON.stringify([String(record.image_md5).toLowerCase(),String(record.region_name),position]);
    }
    function makeSelect(label, cls, values) {
        const wrapper = document.createElement('label');
        wrapper.textContent = label;
        const select = document.createElement('select'); select.className = cls;
        for (const [value, text] of values || []) option(select, value, text);
        wrapper.appendChild(select);
        return { wrapper, select };
    }
    function setStatus(text, error = false) {
        ui.status.textContent = text; ui.status.style.color = error ? '#b42318' : '#425466';
    }
    function button(text, action) {
        const b = document.createElement('button'); b.type = 'button'; b.textContent = text;
        b.addEventListener('click', action); return b;
    }
    function release() {
        generation++; aborter?.abort();
        cancelBoxDrag(); setBoxDrawing(false);
        for (const value of crops.values()) value.image.close?.();
        crops.clear(); metadata.clear(); details.clear();
        currentPreview = null;
        ui.cards.replaceChildren(); disableDownloads();
    }
    function disableDownloads() {
        [ui.rawDownload,ui.modelDownload,ui.doctorDownload].forEach(b=>{b.disabled=true;});
        updateBoxControls();
    }
    function build() {
        if (ui) return;
        const dialog = document.createElement('dialog'); dialog.className = 'research-preview';
        const header = document.createElement('header'); header.className = 'research-preview-head';
        const headMain = document.createElement('div'); headMain.className = 'research-preview-titles';
        const title = document.createElement('h2'); title.className = 'research-preview-title'; title.textContent = '研究快照可视化';
        const subtitle = document.createElement('p'); subtitle.className = 'research-preview-subtitle';
        subtitle.textContent = '只读预览 · 不写入标注 · 三列对照使用同一张原始切片底图';
        headMain.append(title, subtitle);
        const closeButton = button('\u00d7', () => dialog.close());
        closeButton.className = 'research-preview-close';
        closeButton.setAttribute('aria-label', '关闭');
        header.append(headMain, closeButton);
        const controls = document.createElement('div'); controls.className = 'research-preview-controls';
        const region = makeSelect('区域', 'preview-region');
        const model = makeSelect('模型预测快照', 'preview-model');
        const doctor = makeSelect('医生复核快照', 'preview-doctor');
        const mode = makeSelect('显示方式', 'preview-mode', [
            ['compare', '三列对照'], ['model', '系统自动分割结果'], ['doctor', '医生复核结果'], ['raw', '仅原图'],
        ]);
        const width = makeSelect('轮廓线宽', 'preview-width', [['1','1 像素'],['1.5','1.5 像素'],['2','2 像素']]);
        const colorWrapper = document.createElement('label'); colorWrapper.textContent = '轮廓颜色';
        const color = document.createElement('input'); color.type = 'color'; color.value = '#00ff66'; colorWrapper.appendChild(color);
        controls.append(region.wrapper, mode.wrapper, model.wrapper, doctor.wrapper, width.wrapper, colorWrapper);
        const boxTools=document.createElement('div'); boxTools.className='research-preview-box-tools';
        const addBox=button('添加对照框',()=>setBoxDrawing(!boxDrawing));
        addBox.setAttribute('aria-pressed','false');
        const undoBox=button('撤销对照框',()=>{
            cancelBoxDrag(); boxesForPreview().pop(); redrawPreview(); updateBoxControls();
        });
        const clearBoxes=button('清除对照框',()=>{
            cancelBoxDrag(); if (currentPreview) comparisonBoxes.delete(boxKey());
            redrawPreview(); updateBoxControls();
        });
        const boxColorLabel=document.createElement('label');boxColorLabel.textContent='框颜色 ';
        const boxColor=document.createElement('input');boxColor.type='color';boxColor.value='#ff4b4b';boxColor.setAttribute('aria-label','对照框颜色');boxColorLabel.appendChild(boxColor);
        const numbersLabel=document.createElement('label');
        const boxNumbers=document.createElement('input');boxNumbers.type='checkbox';boxNumbers.checked=true;
        numbersLabel.append(boxNumbers,' 显示框编号');
        const exportLabel=document.createElement('label');
        const exportBoxes=document.createElement('input');exportBoxes.type='checkbox';exportBoxes.checked=true;
        exportLabel.append(exportBoxes,' 导出包含对照框');
        const boxCount=document.createElement('span');boxCount.setAttribute('role','status');boxCount.className='research-box-count';
        boxTools.append(addBox,undoBox,clearBoxes,boxColorLabel,numbersLabel,exportLabel,boxCount);
        const help = document.createElement('p'); help.className = 'research-preview-help';
        help.textContent = '三列使用同一张原始切片底图，快照未记录历史 WL 参数。点击“添加对照框”后可在任一图上拖框，三列同步编号；对照框按区域临时保留，刷新页面后清除，不修改标注。';
        const status = document.createElement('p'); status.className = 'research-preview-status';
        status.setAttribute('role', 'status'); status.setAttribute('aria-live','polite');
        const cards = document.createElement('div'); cards.className = 'research-preview-cards';
        const footer = document.createElement('footer');
        const rawDownload = button('下载原图 PNG（2×）', () => downloadSnapshotPNG('raw')); rawDownload.disabled = true;
        const modelDownload = button('下载自动分割 PNG（2×）', () => downloadSnapshotPNG('model')); modelDownload.disabled = true;
        const doctorDownload = button('下载医生复核 PNG（2×）', () => downloadSnapshotPNG('doctor')); doctorDownload.disabled = true;
        const hide = button('隐藏操作栏，便于截图', () => {
            dialog.classList.toggle('research-preview-clean');
            hide.textContent = dialog.classList.contains('research-preview-clean') ? '显示操作栏' : '隐藏操作栏，便于截图';
        });
        hide.className = 'research-preview-hide';
        footer.className = 'research-preview-foot';
        footer.append(rawDownload, modelDownload, doctorDownload, hide);
        const body = document.createElement('div'); body.className = 'research-preview-body';
        body.append(controls, boxTools, help, status, cards);
        dialog.append(header, body, footer);
        document.body.appendChild(dialog);
        ui = { dialog, controls, region:region.select, model:model.select, doctor:doctor.select,
            mode:mode.select, width:width.select, color, cards, status, rawDownload, modelDownload, doctorDownload,
            addBox,undoBox,clearBoxes,boxColor,boxNumbers,exportBoxes,boxCount };
        boxColor.addEventListener('input',redrawPreview);
        boxNumbers.addEventListener('change',redrawPreview);
        cards.addEventListener('pointerdown',beginBoxDrag);
        cards.addEventListener('pointermove',moveBoxDrag);
        cards.addEventListener('pointerup',finishBoxDrag);
        cards.addEventListener('pointercancel',()=>{cancelBoxDrag();redrawPreview();});
        cards.addEventListener('lostpointercapture',()=>{if(boxDrag){cancelBoxDrag();redrawPreview();}});
        dialog.addEventListener('keydown',event=>{
            if(event.key==='Escape' && (boxDrag || boxDrawing)) {
                event.preventDefault();cancelBoxDrag();setBoxDrawing(false);redrawPreview();
            }
        });
        updateBoxControls();
        region.select.addEventListener('change', () => { fillVersions(); render(); });
        [model.select, doctor.select, mode.select, width.select, color].forEach(el => el.addEventListener('change', render));
        dialog.addEventListener('close', release);
        dialog.addEventListener('click', event => { if (event.target === dialog) {
            const rect = dialog.getBoundingClientRect();
            if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
        } });
    }
    function boxKey() { return `${activeApi}|${groupKey(currentPreview.record)}`; }
    function boxesForPreview() {
        if(!currentPreview)return [];
        const key=boxKey();if(!comparisonBoxes.has(key))comparisonBoxes.set(key,[]);
        return comparisonBoxes.get(key);
    }
    function updateBoxControls() {
        if(!ui?.addBox)return;
        const count=boxesForPreview().length;
        ui.addBox.disabled=!currentPreview;ui.undoBox.disabled=!currentPreview || !count;
        ui.clearBoxes.disabled=!currentPreview || !count;
        ui.boxCount.textContent=`当前区域 ${count} 个对照框`;
    }
    function setBoxDrawing(enabled) {
        boxDrawing=Boolean(enabled);if(!ui)return;
        if(!boxDrawing)cancelBoxDrag();
        ui.addBox.textContent=boxDrawing?'停止画框':'添加对照框';
        ui.addBox.setAttribute('aria-pressed',String(boxDrawing));
        ui.dialog.classList.toggle('research-box-drawing',boxDrawing);
        if(!boxDrawing)redrawPreview();
    }
    function cancelBoxDrag() {
        const previous=boxDrag;boxDrag=null;
        if(boxFrame!==null){cancelAnimationFrame(boxFrame);boxFrame=null;}
        if(previous?.canvas.hasPointerCapture?.(previous.pointerId))previous.canvas.releasePointerCapture(previous.pointerId);
    }
    function boxPoint(event,canvas) {
        const rect=canvas.getBoundingClientRect(),base=currentPreview.base;
        return [base.left+Math.max(0,Math.min(base.width,(event.clientX-rect.left)/rect.width*base.width)),
            base.top+Math.max(0,Math.min(base.height,(event.clientY-rect.top)/rect.height*base.height))];
    }
    function beginBoxDrag(event) {
        const canvas=event.target.closest?.('canvas');
        if(!boxDrawing || !currentPreview || !canvas || event.button!==0 || event.isPrimary===false)return;
        event.preventDefault();cancelBoxDrag();
        const start=boxPoint(event,canvas);
        boxDrag={canvas,pointerId:event.pointerId,start,end:start,key:boxKey()};
        canvas.setPointerCapture(event.pointerId);
    }
    function moveBoxDrag(event) {
        if(!boxDrag || event.pointerId!==boxDrag.pointerId)return;
        event.preventDefault();boxDrag.end=boxPoint(event,boxDrag.canvas);
        if(boxFrame===null)boxFrame=requestAnimationFrame(()=>{boxFrame=null;redrawPreview();});
    }
    function finishBoxDrag(event) {
        if(!boxDrag || event.pointerId!==boxDrag.pointerId || !currentPreview)return;
        event.preventDefault();boxDrag.end=boxPoint(event,boxDrag.canvas);
        const draft=boxDrag,box=normalizedBox(draft.start,draft.end);cancelBoxDrag();
        if(draft.key===boxKey() && box[2]-box[0]>=3 && box[3]-box[1]>=3)boxesForPreview().push(box);
        redrawPreview();updateBoxControls();
    }
    function normalizedBox(a,b) { return [Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])]; }
    function drawBoxes(ctx,base,includeDraft) {
        if(!currentPreview)return;
        const boxes=boxesForPreview();ctx.save();
        ctx.strokeStyle=ui.boxColor.value;ctx.lineWidth=2;
        const paint=(box,index,draft)=>{
            const [x0,y0,x1,y1]=[box[0]-base.left,box[1]-base.top,box[2]-base.left,box[3]-base.top];
            ctx.setLineDash(draft?[5,3]:[]);ctx.strokeRect(x0,y0,x1-x0,y1-y0);
            if(!ui.boxNumbers.checked)return;
            const label=index<20?String.fromCodePoint(0x2460+index):String(index+1);
            ctx.font='bold 16px "Segoe UI Symbol", "Microsoft YaHei", sans-serif';
            const width=Math.ceil(ctx.measureText(label).width)+6;
            const x=Math.max(0,Math.min(base.width-width,x0));
            const y=Math.max(0,Math.min(base.height-22,y0>=22?y0-22:y0+2));
            ctx.fillStyle=ui.boxColor.value;ctx.fillRect(x,y,width,22);
            ctx.fillStyle='#ffffff';ctx.textBaseline='middle';ctx.fillText(label,x+3,y+11);
        };
        boxes.forEach((box,index)=>paint(box,index,false));
        if(includeDraft && boxDrag && boxDrag.key===boxKey())paint(normalizedBox(boxDrag.start,boxDrag.end),boxes.length,true);
        ctx.restore();
    }
    function redrawPreview() {
        if(!currentPreview)return;
        for(const canvas of ui.cards.querySelectorAll('canvas')) {
            const source=canvas.dataset.source;
            draw(canvas,currentPreview.base,source==='raw'?null:currentPreview[source],2,true,true);
        }
    }
    function fillVersions(preferredId) {
        for (const [source, select] of [['model',ui.model],['doctor',ui.doctor]]) {
            select.replaceChildren();
            const matches = records.filter(r => groupKey(r) === ui.region.value && r.source === source);
            for (const r of matches) option(select, r.id, `${r.cell_count} 个 · ${new Date(r.saved_at).toLocaleString()}`);
            if (!matches.length) option(select, '', '暂无此类快照');
            select.disabled = !matches.length;
            if (matches.some(r => r.id === preferredId)) select.value = preferredId;
        }
    }
    async function detail(id, signal) {
        if (!id) return null;
        if (!details.has(id)) {
            const data = await jsonResponse(await fetch(`${activeApi}/${encodeURIComponent(id)}`, {credentials:'same-origin', signal}));
            if (!data.record?.state || data.record.id !== id) throw new Error('快照内容无效');
            details.set(id, data.record);
        }
        return details.get(id);
    }
    function assertComparable(a, b) {
        if (!a || !b) return;
        if (String(a.image_md5).toLowerCase() !== String(b.image_md5).toLowerCase() ||
            String(a.region_name) !== String(b.region_name)) throw new Error('两份快照不是同一切片的同一区域');
        for (const key of ['left','top','width','height']) {
            if (!Number.isFinite(a.roi_l0_bounds?.[key]) || !Number.isFinite(b.roi_l0_bounds?.[key]) ||
                Math.abs(a.roi_l0_bounds[key] - b.roi_l0_bounds[key]) > .01) throw new Error('两份快照的区域坐标不同，无法对照');
        }
        for (const key of ['x','y']) {
            if (!(a.pixel_size_um?.[key] > 0) || !(b.pixel_size_um?.[key] > 0) ||
                Math.abs(a.pixel_size_um[key] - b.pixel_size_um[key]) > 1e-8) throw new Error('两份快照的像素尺寸不同');
        }
    }
    async function crop(record, signal) {
        const ring = record.state.areaFeatures?.[0]?.geometry?.[0];
        if (!Array.isArray(ring) || ring.length < 4 || !ring.every(p => Array.isArray(p) && p.length >= 2 && p.every(Number.isFinite))) throw new Error('快照区域轮廓无效');
        const key = `${groupKey(record)}:${JSON.stringify(ring)}`;
        if (crops.has(key)) return crops.get(key);
        if (!metadata.has(record.image_md5)) {
            const info = await jsonResponse(await fetch(`/api/info/${encodeURIComponent(record.image_md5)}`, {credentials:'same-origin', signal}));
            metadata.set(record.image_md5, info);
        }
        const info = metadata.get(record.image_md5);
        const heightUm = Number(info.dimensions?.[1]);
        if (!(heightUm > 0)) throw new Error('无法读取切片坐标信息');
        const xs = ring.map(p => p[0]), ys = ring.map(p => p[1]);
        const response = await fetch(`/api/${encodeURIComponent(record.image_md5)}/crop_region`, {
            method:'POST', credentials:'same-origin', signal,
            headers:{'Content-Type':'application/json'},
            body:JSON.stringify({level:0,start_x:Math.floor(Math.min(...xs)),start_y:Math.floor(Math.min(...ys)),
                width:Math.floor(Math.max(...xs)-Math.min(...xs)),height:Math.floor(Math.max(...ys)-Math.min(...ys)),
                polygon:ring.slice(0,-1).map(p => p.map(Math.round)),polygon_type:'rect',
                filter_enable:false,filter_window:255,filter_level:128,filter_red:100,filter_green:100,filter_blue:100}),
        });
        if (!response.ok) throw new Error(`原图裁剪失败（HTTP ${response.status}）`);
        const names = ['X-Region-Start-X','X-Region-Start-Y','X-Region-Width','X-Region-Height'];
        const values = names.map(name => response.headers.get(name));
        if (values.some(v => v === null || v.trim() === '' || !Number.isFinite(Number(v)))) throw new Error('裁剪接口缺少精确坐标，请检查服务版本');
        const [left,top,width,height] = values.map(Number);
        const image = await createImageBitmap(await response.blob());
        if (signal.aborted) { image.close(); throw new DOMException('Aborted','AbortError'); }
        if (width <= 0 || height <= 0 || image.width !== width || image.height !== height) {
            image.close(); throw new Error('裁剪图片尺寸与坐标元数据不一致');
        }
        const result = {image,left,top,width,height,heightUm}; crops.set(key,result); return result;
    }
    function draw(canvas, base, record, scale, includeBoxes=true, includeDraft=false) {
        canvas.width = base.width * scale; canvas.height = base.height * scale;
        const ctx = canvas.getContext('2d'); ctx.scale(scale,scale); ctx.drawImage(base.image,0,0);
        if (!record) {if(includeBoxes)drawBoxes(ctx,base,includeDraft);return;}
        const sx = Number(record.pixel_size_um?.x), sy = Number(record.pixel_size_um?.y);
        if (!(sx > 0 && sy > 0)) throw new Error('快照缺少有效像素尺寸');
        ctx.strokeStyle = ui.color.value; ctx.lineWidth = Number(ui.width.value); ctx.lineJoin='round';
        for (const feature of record.state.drawFeatures || []) {
            const rings = feature.geometry;
            if (!Array.isArray(rings)) throw new Error('细胞轮廓格式无效');
            ctx.beginPath();
            for (const ring of rings) {
                if (!Array.isArray(ring) || ring.length < 3) throw new Error('细胞轮廓点数不足');
                ring.forEach((p,i) => {
                    if (!Array.isArray(p) || !p.slice(0,2).every(Number.isFinite)) throw new Error('细胞轮廓坐标无效');
                    const x=p[0]/sx-base.left, y=(base.heightUm-p[1])/sy-base.top;
                    if (!i) ctx.moveTo(x,y); else ctx.lineTo(x,y);
                });
                ctx.closePath();
            }
            ctx.stroke();
        }
        if(includeBoxes)drawBoxes(ctx,base,includeDraft);
    }
    async function render() {
        const token = ++generation; aborter?.abort(); aborter = new AbortController();
        cancelBoxDrag();
        const signal = aborter.signal; currentPreview = null;
        ui.cards.replaceChildren(); disableDownloads();
        setStatus('正在读取快照和对应原图…');
        try {
            const mode=ui.mode.value;
            const [model,doctor] = await Promise.all([
                detail(ui.model.value,signal), detail(ui.doctor.value,signal),
            ]);
            if (token !== generation) return;
            if (mode === 'model' && !model) throw new Error('该区域没有模型预测快照');
            if (mode === 'doctor' && !doctor) throw new Error('该区域没有医生复核快照');
            const anchor=model || doctor;
            if (!anchor) throw new Error('该区域没有可视化快照');
            assertComparable(model,doctor);
            const base=await crop(mode === 'doctor' ? doctor : anchor,signal);
            if (token !== generation) return;
            currentPreview = { base, record: mode === 'doctor' ? doctor : anchor, model, doctor };
            const views = mode === 'compare' ? [['原始图像',null],['系统自动分割结果',model],['医生复核结果',doctor]] :
                [[mode === 'raw' ? '原始图像' : mode === 'model' ? '系统自动分割结果' : '医生复核结果',mode === 'raw' ? null : mode === 'model' ? model : doctor]];
            for (const [title,record] of views) {
                const card=document.createElement('figure');const heading=document.createElement('figcaption');
                heading.textContent=title + (record ? ` · ${record.state.drawFeatures.length} 个` : '');
                card.appendChild(heading);
                if (mode === 'compare' && title !== '原始图像' && !record) {
                    const empty=document.createElement('p');empty.textContent='暂无此类快照';card.appendChild(empty);
                } else {
                    const canvas=document.createElement('canvas');canvas.setAttribute('aria-label',`${anchor.region_name} ${title}`);
                    canvas.dataset.source=record?.source || 'raw';
                    draw(canvas,base,record,2);card.appendChild(canvas);
                }
                ui.cards.appendChild(card);
            }
            const incompleteComparison = mode === 'compare' && (!model || !doctor);
            currentPreview = { base, record: mode === 'doctor' ? doctor : anchor, model, doctor };
            ui.rawDownload.disabled=false;
            ui.modelDownload.disabled=!model;
            ui.doctorDownload.disabled=!doctor;
            updateBoxControls();
            setStatus(`${anchor.region_name} · 实际裁剪 ${base.width}×${base.height} px · 轮廓按保存坐标叠加 · ` +
                (incompleteComparison ? '可分别下载原图及已有快照，另一类快照尚未保存' : '三类图像可分别下载，PNG 不含操作栏和文字'));
        } catch (error) {
            if (token === generation && error.name !== 'AbortError') {
                currentPreview=null;disableDownloads();
                ui.cards.replaceChildren();setStatus(error.message || '可视化失败',true);
            }
        }
    }
    function downloadSnapshotPNG(source) {
        const control={raw:ui.rawDownload,model:ui.modelDownload,doctor:ui.doctorDownload}[source];
        if (!currentPreview || !control || control.disabled) return;
        const {base} = currentPreview;
        const record=source==='raw' ? currentPreview.record : currentPreview[source];
        if (!record) return;
        const canvas=document.createElement('canvas');
        const includeBoxes=ui.exportBoxes.checked && boxesForPreview().length>0;
        draw(canvas,base,source==='raw' ? null : record,2,includeBoxes);
        savePNG(canvas,record,source+(includeBoxes?'_boxed':''));
    }
    function savePNG(canvas,rec,mode) {
        const safeName=String(rec?.region_name || 'region').replace(/[^a-zA-Z0-9_\u4e00-\u9fff-]/g,'_');
        const filename=`case_${rec?.case_id || new URLSearchParams(location.search).get('case_id')}_${safeName}_${mode}.png`;
        canvas.toBlob(blob=>{
            if (!blob) return setStatus('PNG 导出失败',true);
            const link=document.createElement('a');const url=URL.createObjectURL(blob);link.href=url;
            link.download=filename;
            link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
        },'image/png');
    }
    async function open(api, snapshotId) {
        build();release();activeApi=api;
        if (!ui.dialog.open) ui.dialog.showModal();
        setStatus('正在读取快照列表…');ui.region.replaceChildren();ui.model.replaceChildren();ui.doctor.replaceChildren();
        const token=++generation;aborter=new AbortController();
        try {
            const data=await jsonResponse(await fetch(api,{credentials:'same-origin',signal:aborter.signal}));
            if (token !== generation) return;
            records=(data.records || []).slice().sort((a,b)=>String(b.saved_at).localeCompare(String(a.saved_at)));
            if (!records.length) throw new Error('当前切片尚未保存研究快照');
            const seen=new Set();for (const r of records) {
                if (!seen.has(groupKey(r))) {option(ui.region,groupKey(r),r.region_name);seen.add(groupKey(r));}
            }
            const preferred=records.find(r=>r.id===snapshotId);
            if (preferred) ui.region.value=groupKey(preferred);
            fillVersions(snapshotId);ui.mode.value=preferred?.source || 'compare';
            await render();
        } catch (error) { if (token === generation && error.name !== 'AbortError') setStatus(error.message,true); }
    }
    const style=document.createElement('style');style.textContent=`
      .research-preview { width:min(1480px,95vw); max-width:95vw; max-height:92vh; box-sizing:border-box;
        padding:0; border:0; border-radius:16px; overflow:hidden; display:flex; flex-direction:column;
        color:#1f2d33; background:#fff; box-shadow:0 30px 80px rgba(11,18,22,.42); font-family:inherit; }
      .research-preview::backdrop { background:rgba(12,20,24,.6); backdrop-filter:blur(3px); -webkit-backdrop-filter:blur(3px); }
      .research-preview-head { display:flex; align-items:center; justify-content:space-between; gap:16px;
        padding:15px 20px; border-bottom:1px solid #e7edf0; background:linear-gradient(180deg,#fff,#f7fafb); }
      .research-preview-titles { min-width:0; }
      .research-preview-title { margin:0; font-size:18px; font-weight:700; line-height:1.25; letter-spacing:.2px; }
      .research-preview-subtitle { margin:4px 0 0; color:#6f8089; font-size:12px; font-weight:500; line-height:1.4; }
      .research-preview button.research-preview-close { flex:0 0 auto; display:inline-flex; align-items:center; justify-content:center;
        width:34px; height:34px; padding:0; border:1px solid #dde5e9; border-radius:10px; background:#fff;
        color:#5b6b73; font-size:20px; font-weight:400; line-height:1; }
      .research-preview button.research-preview-close:hover { background:#eff5f5; border-color:#b6d8d3; color:#0f766e; }
      .research-preview-body { flex:1 1 auto; min-height:0; overflow:auto; padding:16px 20px 6px; }
      .research-preview button { cursor:pointer; height:34px; padding:0 14px; border-radius:9px; border:1px solid #dde5e9;
        background:#fff; color:#33454d; font-family:inherit; font-size:13px; font-weight:600;
        transition:background .16s ease, border-color .16s ease, color .16s ease; }
      .research-preview button:hover:not(:disabled) { background:rgba(15,118,110,.08); border-color:#0f766e; color:#0f766e; }
      .research-preview button:disabled { cursor:default; opacity:.45; background:#f7f9fa; }
      .research-preview button:focus { outline:none; }
      .research-preview button:focus-visible { outline:2px solid rgba(15,118,110,.4); outline-offset:2px; }
      .research-preview-controls { display:grid; grid-template-columns:repeat(auto-fit,minmax(148px,1fr));
        gap:12px; margin:0 0 14px; }
      .research-preview-controls label { display:flex; flex-direction:column; gap:6px; min-width:0;
        color:#6f8089; font-size:11px; font-weight:700; letter-spacing:.3px; }
      .research-preview select { width:100%; max-width:none; height:34px; padding:0 10px; box-sizing:border-box;
        border:1px solid #dde5e9; border-radius:9px; background:#fff; color:#1f2d33;
        font-family:inherit; font-size:13px; font-weight:600; cursor:pointer; }
      .research-preview select:focus { outline:none; border-color:#0f766e; box-shadow:0 0 0 3px rgba(15,118,110,.14); }
      .research-preview-controls input[type=color] { width:64px; height:34px; padding:3px; box-sizing:border-box;
        border:1px solid #dde5e9; border-radius:9px; background:#fff; cursor:pointer; }
      .research-preview-box-tools { display:flex; flex-wrap:wrap; align-items:center; gap:10px;
        margin:0 0 12px; padding:10px 12px; background:#f6f9f9; border:1px solid #e7edf0; border-radius:12px; }
      .research-preview-box-tools label { display:inline-flex; align-items:center; gap:6px;
        color:#44545c; font-size:12px; font-weight:600; }
      .research-preview-box-tools input[type=checkbox] { width:15px; height:15px; margin:0; accent-color:#0f766e; }
      .research-preview-box-tools input[type=color] { width:36px; height:26px; padding:2px; border-radius:7px; }
      .research-preview-box-tools button[aria-pressed="true"] { background:#0f766e; border-color:#0f766e; color:#fff; }
      .research-box-count { color:#6f8089; font-size:12px; font-weight:600; }
      .research-box-drawing canvas { cursor:crosshair; touch-action:none; }
      .research-preview-help { margin:0 0 8px; color:#7b8b93; font-size:12px; line-height:1.65; }
      .research-preview-status { margin:0 0 12px; color:#425466; font-size:12px; font-weight:600; line-height:1.6; }
      .research-preview-cards { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:14px; align-items:start; }
      .research-preview-cards figure { min-width:0; margin:0;
        display:flex; flex-direction:column; gap:8px; padding:10px; background:#fff;
        border:1px solid #e4ebee; border-radius:14px; box-shadow:0 2px 10px rgba(15,23,27,.06); }
      .research-preview-cards figcaption { display:flex; align-items:center; gap:8px; margin:0;
        color:#2c3e46; font-size:13px; font-weight:700; line-height:1.35; }
      .research-preview-cards figcaption::before { content:''; flex:0 0 auto; width:6px; height:6px;
        border-radius:50%; background:#0f766e; }
      .research-preview-cards canvas { width:100%; height:auto; display:block; background:#0b0f11; border-radius:9px; }
      .research-preview-cards figure > p { margin:0; padding:18px 8px; color:#8b9aa1; font-size:12px; text-align:center; }
      .research-preview-cards figure:only-child { grid-column:1 / -1; width:min(760px,100%); margin:0 auto; }
      .research-preview-foot { display:flex; flex-wrap:wrap; align-items:center; gap:10px;
        padding:13px 20px; border-top:1px solid #e7edf0; background:#f8fafb; }
      .research-preview-foot .research-preview-hide { margin-left:auto; }
      .research-preview-clean .research-preview-body { padding-top:14px; }
      .research-preview-clean .research-preview-controls,
      .research-preview-clean .research-preview-box-tools,
      .research-preview-clean .research-preview-help,
      .research-preview-clean .research-preview-status { display:none; }
      @media(max-width:1100px) { .research-preview-cards { grid-template-columns:repeat(2,minmax(0,1fr)); } }
      @media(max-width:720px) { .research-preview-cards { grid-template-columns:1fr; } }
    `;document.head.appendChild(style);
    window.ResearchSnapshotPreview={open};
})();
