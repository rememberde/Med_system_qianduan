const SIGNAL_ORDER = ['red', 'green', 'yellow'];
const SIGNAL_LABELS = {
    red: '红点',
    green: '绿点',
    yellow: '黄点',
};

export const normalizeSignalClass = (value) => {
    if (value === 0 || value === '0') return 'red';
    if (value === 1 || value === '1') return 'green';
    if (value === 2 || value === '2') return 'yellow';
    const normalized = String(value || '')
        .trim()
        // 兼容历史推理标签，例如“绿点(0.17)”；类别名与置信度分开处理。
        .replace(/[（(]\s*(?:(?:confidence|置信度)\s*)?\d+(?:\.\d+)?\s*[）)]\s*$/i, '')
        .trim()
        .toLowerCase();
    if (SIGNAL_ORDER.includes(normalized)) return normalized;
    const aliasMap = {
        红: 'red',
        红点: 'red',
        redpoint: 'red',
        绿: 'green',
        绿点: 'green',
        greenpoint: 'green',
        黄: 'yellow',
        黄点: 'yellow',
        黄色: 'yellow',
        yellowpoint: 'yellow',
    };
    return aliasMap[normalized] || null;
};

export const buildSignalLabel = (signalClass) => {
    const normalized = normalizeSignalClass(signalClass);
    return normalized ? SIGNAL_LABELS[normalized] : '';
};

const parseSignalCount = (labelName, signalName) => {
    const patternMap = {
        red: /(\d+)\s*红/,
        green: /(\d+)\s*绿/,
        yellow: /(\d+)\s*黄/,
    };
    const match = String(labelName || '').match(patternMap[signalName]);
    return match ? Number(match[1]) || 0 : 0;
};

const parseChineseNumber = (text) => {
    const normalizedText = String(text || '').replace(/两/g, '二');
    const numberMap = {
        一: 1,
        二: 2,
        三: 3,
        四: 4,
        五: 5,
        六: 6,
        七: 7,
        八: 8,
        九: 9,
    };

    if (normalizedText === '十') return 10;
    if (normalizedText.includes('十')) {
        const [tenPart, onePart] = normalizedText.split('十');
        const tens = tenPart ? numberMap[tenPart] || 0 : 1;
        const ones = onePart ? numberMap[onePart] || 0 : 0;
        return tens * 10 + ones;
    }

    return numberMap[normalizedText] || 0;
};

const parseCellCount = (labelName) => {
    const match = String(labelName || '').match(/共\s*(\d+|[一二两三四五六七八九十]+)\s*个细胞/);
    if (!match) return 1;
    if (/^\d+$/.test(match[1])) return Math.max(1, Number(match[1]) || 1);
    return Math.max(1, parseChineseNumber(match[1]) || 1);
};

export const parseCellLabelName = (labelName) => {
    const name = String(labelName || '');
    if (!name.includes('共')) return null;

    const red = parseSignalCount(name, 'red');
    const green = parseSignalCount(name, 'green');
    const yellow = parseSignalCount(name, 'yellow');
    const cellCount = parseCellCount(name);
    const parts = [];

    if (red > 0) parts.push(`${red}红`);
    if (green > 0) parts.push(`${green}绿`);
    if (yellow > 0) parts.push(`${yellow}黄`);
    if (!parts.length) parts.push('无信号');

    return {
        key: SIGNAL_ORDER.map((signal) => `${signal}:${{ red, green, yellow }[signal]}`).join('|'),
        displayName: parts.join(''),
        red,
        green,
        yellow,
        cellCount,
    };
};

/** 仅荧光点、无「共 N 个细胞」的标签 */
export const parseFluorescenceLabelName = (labelName) => {
    const name = String(labelName || '');
    if (!name || name.includes('共')) return null;
    const directSignal = normalizeSignalClass(name);
    if (directSignal) {
        return {
            red: directSignal === 'red' ? 1 : 0,
            green: directSignal === 'green' ? 1 : 0,
            yellow: directSignal === 'yellow' ? 1 : 0,
            cellCount: 0,
            signalClass: directSignal,
        };
    }
    const red = parseSignalCount(name, 'red');
    const green = parseSignalCount(name, 'green');
    const yellow = parseSignalCount(name, 'yellow');
    if (!red && !green && !yellow) return null;
    const activeSignals = SIGNAL_ORDER.filter((signal) => ({ red, green, yellow }[signal] > 0));
    return {
        red,
        green,
        yellow,
        cellCount: 0,
        signalClass: activeSignals.length === 1 ? activeSignals[0] : null,
    };
};

export const parseLabelCounts = (labelName) => {
    const cell = parseCellLabelName(labelName);
    if (cell) {
        return {
            red: cell.red,
            green: cell.green,
            yellow: cell.yellow,
            cellCount: cell.cellCount,
        };
    }
    return parseFluorescenceLabelName(labelName);
};

/** 与新建细胞对话框一致的标签文案 */
export const buildLabelFromCounts = ({
    red = 0,
    green = 0,
    yellow = 0,
    cellCount = 0,
} = {}) => {
    const r = Math.max(0, Number(red) || 0);
    const g = Math.max(0, Number(green) || 0);
    const y = Math.max(0, Number(yellow) || 0);
    const cells = Math.max(0, Number(cellCount) || 0);

    if (cells === 0) {
        const points = [];
        if (r > 0) points.push(`${r}红点`);
        if (g > 0) points.push(`${g}绿点`);
        if (y > 0) points.push(`${y}黄点`);
        return points.join('，');
    }
    return `${r}红点，${g}绿点，${y}黄点，共${cells}个细胞`;
};

export const parseCellLabel = (label) => parseCellLabelName(label?.labelName);

export const isRegionAssigned = (regionId) => {
    if (regionId === undefined || regionId === null) return false;
    return String(regionId) !== '-1';
};

const normalizeBaselineGroupValue = (raw) => {
    if (Number.isFinite(Number(raw))) {
        return { count: Number(raw), displayName: null };
    }
    if (raw && typeof raw === 'object') {
        return {
            count: Math.max(0, Number(raw.count) || 0),
            displayName: raw.displayName || null,
        };
    }
    return { count: 0, displayName: null };
};

/** 从标签名列表聚合分类（区域提交快照用） */
export const aggregateGroupsFromLabelNames = (labelNames = []) => {
    const groups = {};
    labelNames.forEach((labelName) => {
        const parsed = parseCellLabelName(labelName);
        if (!parsed) return;
        if (!groups[parsed.key]) {
            groups[parsed.key] = {
                count: 0,
                displayName: parsed.displayName,
            };
        }
        groups[parsed.key].count += parsed.cellCount;
    });
    return groups;
};

/** 从 drawLabel 列表聚合当前分类汇总 */
export const aggregateGroupsFromDrawLabels = (drawLabels = []) => {
    const groupMap = new Map();

    drawLabels.forEach((label) => {
        if (!isRegionAssigned(label?.regionId)) return;
        const parsed = parseCellLabel(label);
        if (!parsed) return;

        if (!groupMap.has(parsed.key)) {
            groupMap.set(parsed.key, {
                key: parsed.key,
                displayName: parsed.displayName,
                red: parsed.red,
                green: parsed.green,
                yellow: parsed.yellow,
                currentCount: 0,
            });
        }
        const group = groupMap.get(parsed.key);
        group.currentCount += parsed.cellCount;
    });

    return groupMap;
};

export const sumBaselineCounts = (baselinesByRegion = {}, groupKey) => {
    let total = 0;
    Object.values(baselinesByRegion).forEach((entry) => {
        const { count } = normalizeBaselineGroupValue(entry?.groups?.[groupKey]);
        total += count;
    });
    return total;
};

export const getBaselineDisplayName = (baselinesByRegion = {}, groupKey) => {
    for (const entry of Object.values(baselinesByRegion)) {
        const { count, displayName } = normalizeBaselineGroupValue(
            entry?.groups?.[groupKey]
        );
        if (count > 0 && displayName) {
            return displayName;
        }
    }
    return null;
};
