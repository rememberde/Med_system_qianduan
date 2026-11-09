<template>
    <div class="viewer">
        <h3>QPTIFF 瓦片地图（真实微服务）</h3>
        <div id="map" class="map-x"></div>
    </div>
</template>

<script>
import { onMounted } from 'vue';

import { Map, View } from 'ol';
import Tile from 'ol/layer/Tile';
import XYZ from 'ol/source/XYZ';
import TileGrid from 'ol/tilegrid/TileGrid';
import axios from 'axios';

// import OSM from 'ol/source/OSM';
onMounted(async () => {
    const { data } = await axios.get('/api/info');
    const [width, height] = data.dimensions;
    // const [width, height] = [1024, 1024];
    const levelDims = data.level_dimensions;
    const maxLevel = data.level_count - 1;
    const level_map = data.level_map;
    const tileSize = data.tile_size;
    console.log('width, height, maxLevel: ', width, height, maxLevel);
    console.log(levelDims);
    console.log('level_map: ', level_map);
    console.log('tileSize: ', tileSize);

    // 2. 计算每个层级的分辨率（使用相对比例值）
    // 使用更可靠的方法确保分辨率数组正确按降序排列
    const baseW = levelDims[0][0] || width;
    let resolutions = levelDims.map(([w, h]) => (w * h) / baseW);
    const tileGrid = new TileGrid({
        resolutions,
        origin: [0, height],
        tileSize,
    });
    new Map({
        target: 'map', // 绑定html元素
        layers: [
            // 图层
            new Tile({
                // source: new OSM(), // 图层数据源（OSM可以在练习时使用，千万别用在真实项目！！！）
                source: new XYZ({
                    // 新的XYZ数据源
                    tileUrlFunction: (tileCoord) => {
                        const [z, x, y] = tileCoord;

                        console.log('z, x, y ', z, x, y);
                        // return `/api/tiles/${level}/${x}/${tileY}.jpg`;
                        // return `/api/tiles/${z}/${x}/${y}.jpg`;
                        return `https://www.google.com/maps/vt?lyrs=y&gl=cn&x=${x}&y=${y}&z=${z}`;
                    },
                }),
            }),
        ],
        view: new View({
            // 地图视图
            projection: 'EPSG:3857', // 坐标系，有EPSG:4326和EPSG:3857
            center: [19677, 27796],
            zoom: 18, // 地图缩放级别（打开页面时默认级别）
            minZoom: 0, // 最小缩放级别对应最高分辨率
            maxZoom: resolutions.length - 1, // 最大缩放级别对应最低分辨率
            extent: [0, 0, 12800000, 7200000],
        }),
        tileGrid: tileGrid,
    });
});

export default {
    name: 'studyTile',
};
</script>

<style scoped>
.map-x {
    width: 640px;
    height: 640px;
}
</style>
