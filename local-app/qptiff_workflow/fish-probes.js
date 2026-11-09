(function () {
    const sourceProbes = [
        { name: '1p32/1q21探针FISH检测', type: '缺失', normalSignal: '2红2绿' },
        { name: 'AML1/ETO探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'API2/MALT1探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'BCR/ABL探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'CBFβ-MYH11探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'IGH/BCL2探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'IGH/MYC探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'MYC探针FISH检测', type: '分离', normalSignal: '2黄' },
        { name: 'PML/RARα探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'ATM探针FISH检测', type: '缺失', normalSignal: '2红' },
        { name: 'CEP12探针FISH检测', type: '扩增', normalSignal: '2绿' },
        { name: 'CEP8探针FISH检测', type: '扩增', normalSignal: '2绿' },
        { name: 'EGR1/D5S23,D5S721探针FISH检测', type: '缺失', normalSignal: '2红2绿' },
        { name: 'CSF1R/D5S23,D5S721探针FISH检测', type: '缺失', normalSignal: '2红2绿' },
        { name: 'D7S486/CEP7探针FISH检测', type: '缺失', normalSignal: '2红2绿' },
        { name: 'D7S522/CEP7探针FISH检测', type: '缺失', normalSignal: '2红2绿' },
        { name: 'D20S108探针FISH检测', type: '缺失', normalSignal: '2红' },
        { name: 'CRLF2探针FISH检测', type: '分离', normalSignal: '2黄' },
        { name: 'EP0R探针FISH检测', type: '分离', normalSignal: '2黄' },
        { name: 'FGFR1探针FISH检测', type: '分离', normalSignal: '2黄' },
        { name: 'PDGFRA探针FISH检测', type: '分离+缺失', normalSignal: '2黄' },
        { name: 'PDGFRB探针FISH检测', type: '分离', normalSignal: '2黄' },
        { name: 'IGH/CCND1探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'IGH/CCND3探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'IGH/FGFR3探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'IGH/MAFB探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'IGH/MAF探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: '1q21探针FISH检测', type: '扩增', normalSignal: '2红' },
        { name: 'D13S319探针FISH检测', type: '缺失', normalSignal: '2红' },
        { name: 'RB1探针FISH检测', type: '缺失', normalSignal: '2绿' },
        { name: 'p53/CEP17探针FISH检测', type: '缺失', normalSignal: '2红2绿' },
        { name: 'IGH探针FISH检测', type: '分离', normalSignal: '2黄' },
        { name: 'BCL2探针FISH检测', type: '分离', normalSignal: '2黄' },
        { name: 'BCL6探针FISH检测', type: '分离', normalSignal: '2黄' },
        { name: 'CEPX/CEPY探针FISH检测', type: '缺失', normalSignal: '1红1绿' },
        { name: 'ETV6/RUNX1探针FISH检测', type: '融合', normalSignal: '2红2绿' },
        { name: 'IRF4探针FISH检测', type: '分离', normalSignal: '2黄' },
        { name: 'HER-2', type: '扩增', normalSignal: '2红2绿(组织)' },
    ];

    const probeMap = new Map();
    sourceProbes.forEach((probe) => {
        if (probe?.name && !probeMap.has(probe.name)) {
            probeMap.set(probe.name, probe);
        }
    });
    const probes = Array.from(probeMap.values());

    function escapeHtml(value) {
        return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#39;',
        }[ch]));
    }

    function findFishProbe(name) {
        return probeMap.get(name) || null;
    }

    function renderFishProbeOptions(selectedName = '') {
        return [
            '<option value="">请选择探针名称</option>',
            ...probes.map((probe) => {
                const selected = probe.name === selectedName ? ' selected' : '';
                return `<option value="${escapeHtml(probe.name)}"${selected}>${escapeHtml(probe.name)}（${escapeHtml(probe.type)}，正常信号：${escapeHtml(probe.normalSignal)}）</option>`;
            }),
        ].join('');
    }

    function getFishProbePayloadByName(name) {
        const probe = findFishProbe(name);
        return {
            probeName: name || '',
            probeType: probe?.type || '',
            probeNormalSignal: probe?.normalSignal || '',
        };
    }

    function formatFishProbeText(input, type, normalSignal) {
        const name = typeof input === 'object'
            ? (input?.probe_name || input?.probeName || '')
            : (input || '');
        const probeType = typeof input === 'object'
            ? (input?.probe_type || input?.probeType || '')
            : (type || '');
        const signal = typeof input === 'object'
            ? (input?.probe_normal_signal || input?.probeNormalSignal || '')
            : (normalSignal || '');
        if (!name) return '未填写';
        if (!probeType && !signal) return name;
        return `${name}（${probeType || '-'}，正常信号：${signal || '-'}）`;
    }

    window.FISH_PROBES = probes;
    window.findFishProbe = findFishProbe;
    window.renderFishProbeOptions = renderFishProbeOptions;
    window.getFishProbePayloadByName = getFishProbePayloadByName;
    window.formatFishProbeText = formatFishProbeText;
})();
