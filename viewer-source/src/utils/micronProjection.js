import { get as getProjection } from 'ol/proj';
import Projection from 'ol/proj/Projection';

// 仅创建一次，任何地方直接 import
const code = 'EPSG:900913-μm';   // 随意起，只要唯一
let proj = getProjection(code);
if (!proj) {
    proj = new Projection({
        code,
        units: 'm',          // OL 没有 μm，用 m 并把 1 μm 当成 1e-6 m
        metersPerUnit: 1e-6, // 告诉 OL 1 个内部单位 = 1e-6 米
        extent: [-Infinity, -Infinity, Infinity, Infinity] // 按需给
    });
}
export default proj;