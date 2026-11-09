import axios from 'axios'
import Map from 'ol/Map'
import View from 'ol/View'
import TileLayer from 'ol/layer/Tile'
import TileGrid from 'ol/tilegrid/TileGrid'
import XYZ from 'ol/source/XYZ'
import ZoomSlider from 'ol/control/ZoomSlider'
import MousePosition from 'ol/control/MousePosition'
import { defaults as defaultControls } from 'ol/control'

import VectorLayer from 'ol/layer/Vector'
import VectorSource from 'ol/source/Vector'
import Point from 'ol/geom/Point'
import Feature from 'ol/Feature'
import { Circle as CircleStyle, Fill, Stroke, Style } from 'ol/style'
import WindowLevelFilter from './WindowLevelFilter.js'


export default class MapViewer {
    constructor(rootEl, store) {
        this.rootEl = rootEl        // <div ref="mapRoot">
        this.store = store
        this.map = null          // ol.Map 实例
        this.meta = null          // 后端元数据
        this.overZoom = 3;
        this.parentImgCache = null; // 缓存父级图片，key 为 levelIdx
        this.tileCacheVersion = process.env.VUE_APP_QPTIFF_TILE_VERSION || 'clean-20260818';
        this.showDebugMarkers = process.env.VUE_APP_QPTIFF_DEBUG_MARKERS === '1';
        this.regionFilterLayer = null;
        this.regionFilters = [];
        this.windowLevelFilter = new WindowLevelFilter(
            store.state.filter.window,
            store.state.filter.level,
            store.state.filter.red,
            store.state.filter.green,
            store.state.filter.blue
        ); // Window/Level 滤镜实例
    }

    /* 1. 对外唯一入口：初始化整张地图 */
    async init() {
        this.meta = await this._fetchMeta()
        console.log('meta', this.meta)
        const resolutions = this._calcResolutions(this.meta, this.overZoom)
        const tileGrid = this._createTileGrid(this.meta, resolutions)
        const layer = this._createTileLayer(this.meta, tileGrid, resolutions)
        const regionFilterLayer = this._createRegionFilterLayer(this.meta, tileGrid, resolutions)
        const view = this._createView(this.meta, resolutions)
        const controls = this._createControls()

        this.regionFilterLayer = regionFilterLayer;
        this.map = this._createMap(this.rootEl, [layer, regionFilterLayer], view, controls)

        if (this.showDebugMarkers) {
            this._addStartEndMarkers()   // 画两个点
        }

        const style = document.createElement('style');
        style.textContent = '.white-coords{color:white!important;text-shadow:0 0 2px #000;}';
        document.head.appendChild(style);
    }

    /* 2. 销毁资源，防内存泄漏 */
    dispose() {
        if (!this.map) return
        this.map.getLayers().forEach(l => {
            const source = l.getSource();
            if (source) {
                source.tileCache?.clear?.();
                if (source.getUrls) {
                    source.clear();
                }
            }
        });
        this.parentImgCache?.clear?.();
        this.parentImgCache = null;
        this.regionFilters = [];
        this.regionFilterLayer = null;
        this.map.setTarget(null)
        this.map = null
        this.meta = null
    }

    getMd5() {
        return this.store.getters['fileHash/getMd5'].slice(0, 24);
    }

    getCurrentTileLevelInfo() {
        if (!this.map || !this.meta) return null;
        const levelCount = this.meta.level_count || this.meta.level_dimensions?.length || 1;
        const maxLevel = Math.max(0, levelCount - 1);
        const rawZoom = this.map.getView?.()?.getZoom?.() ?? 0;
        const z = Math.max(0, Math.round(rawZoom));
        const levelIdx = maxLevel - Math.min(z, maxLevel);
        const levelName = this.meta.level_map?.[levelIdx] ?? levelIdx;
        const numericMatch = String(levelName).match(/\d+/);
        const numericLevel = numericMatch ? Number(numericMatch[0]) : levelIdx;

        return {
            rawZoom,
            z,
            levelIdx,
            levelName,
            numericLevel,
            isOverZoom: z > maxLevel,
        };
    }

    async _fetchMeta() {
        const md5 = this.getMd5();
        const meta = (await axios.get(`/api/info/${md5.slice(0, 24)}`)).data
        const levelCount = Number(meta?.level_count)
        const isValidMeta =
            meta &&
            meta.status !== 'error' &&
            Array.isArray(meta.dimensions) &&
            meta.dimensions.length >= 2 &&
            Array.isArray(meta.level_dimensions) &&
            meta.level_dimensions.length > 0 &&
            Number.isFinite(levelCount) &&
            levelCount > 0

        if (!isValidMeta) {
            const rawMessage = meta?.message || '切片元数据不可用'
            const message = String(rawMessage).includes('Image not found')
                ? '当前文件的切片缓存已失效，请重新上传该 .qptiff 文件。'
                : rawMessage
            const error = new Error(message)
            error.responseData = meta
            throw error
        }

        return {
            ...meta,
            level_count: levelCount,
        }
    }

    _calcResolutions({ dimensions: [widthUm], level_dimensions: levelDims, level_count: levelCount }, overZoom) {
        const base = widthUm / levelDims[0][0]
        return Array.from({ length: levelCount + overZoom }, (_, i) =>
            base * 2 ** (levelCount - 1 - i)
        )
    }

    _createTileGrid({ tile_size, dimensions: [w, h] }, resolutions) {
        return new TileGrid({ resolutions, origin: [0, h], tileSize: tile_size, extent: [0, 0, w, h] })
    }

    _createTileLayer(meta, tileGrid, resolutions) {
        return new TileLayer({
            background: 'black',
            source: this._createSource(meta, tileGrid, resolutions),
            useInterimTilesOnError: false,
            imageSmoothing: true, // overZoom 时自动插值
        });
    }

    _createRegionFilterLayer(
        {
            level_map: levelMap,
            level_dimensions: levelDims,
            level_count: levelCount,
            tile_size: tileSize,
            dimensions: [, imageHeight],
        },
        tileGrid,
        resolutions
    ) {
        const maxLevel = levelCount - 1;
        const source = new XYZ({
            tileUrlFunction: ([z, x, y]) => {
                if (!this.regionFilters.length) return undefined;
                const levelIdx = maxLevel - Math.min(z, maxLevel);
                const [w, h] = levelDims[levelIdx];
                const cols = Math.ceil(w / tileSize);
                const rows = Math.ceil(h / tileSize);
                const factor = Math.pow(2, Math.max(0, z - maxLevel));
                const tileX = Math.floor(x / factor);
                const tileY = Math.floor(y / factor);

                if (tileX < 0 || tileX >= cols || tileY < 0 || tileY >= rows) {
                    return undefined;
                }
                const md5 = this.getMd5();
                return `/api/tiles/${md5}/${levelMap[levelIdx]}/${tileX}/${tileY}.jpg?v=${encodeURIComponent(this.tileCacheVersion)}`;
            },
            tileGrid,
            tileSize,
            maxZoom: resolutions.length - 1,
            wrapX: false,
            wrapY: false,
            transition: 0,
            tileLoadFunction: (tile, src) => {
                const [z, x, y] = tile.getTileCoord();
                const resolution = resolutions[z];
                const extent = [
                    x * tileSize * resolution,
                    imageHeight - (y + 1) * tileSize * resolution,
                    (x + 1) * tileSize * resolution,
                    imageHeight - y * tileSize * resolution,
                ];

                if (!this._hasRegionFilterForExtent(extent)) {
                    this._loadTransparentTile(tile, tileSize);
                    return;
                }

                const img = new Image();
                img.crossOrigin = 'anonymous';
                img.onload = () => {
                    try {
                        const factor = Math.pow(2, Math.max(0, z - maxLevel));
                        if (z > maxLevel) {
                            this._renderRegionFilterTileFromParent(
                                tile,
                                img,
                                factor,
                                x % factor,
                                y % factor,
                                tileSize,
                                extent,
                                resolution
                            );
                        } else {
                            this._renderRegionFilterTile(tile, img, tileSize, extent, resolution);
                        }
                    } catch (error) {
                        console.error('Error rendering region filter tile:', error);
                        this._loadTransparentTile(tile, tileSize);
                    }
                };
                img.onerror = () => this._loadTransparentTile(tile, tileSize);
                img.src = src;
            },
        });

        return new TileLayer({
            source,
            opacity: 1,
            zIndex: 1,
            useInterimTilesOnError: false,
            imageSmoothing: true,
        });
    }

    _loadTransparentTile(tile, tileSize) {
        const canvas = document.createElement('canvas');
        canvas.width = tileSize;
        canvas.height = tileSize;
        canvas.toBlob((blob) => {
            const url = URL.createObjectURL(blob);
            if (tile.getImage()) {
                tile.getImage().src = url;
                tile.setState('loaded');
            }
            setTimeout(() => URL.revokeObjectURL(url), 300_000);
        }, 'image/png');
    }

    _hasRegionFilterForExtent(extent) {
        return this.regionFilters.some((item) =>
            this._isRegionFilterVisibleInExtent(item, extent)
        );
    }

    _isRegionFilterVisibleInExtent(item, extent) {
        const filter = item?.filter || {};
        const regionExtent = item?.extent;
        if (!filter.enabled || !regionExtent) return false;
        return !(
            regionExtent[2] < extent[0] ||
            regionExtent[0] > extent[2] ||
            regionExtent[3] < extent[1] ||
            regionExtent[1] > extent[3]
        );
    }

    _drawRegionPath(ctx, coordinates, tileExtent, resolution) {
        const [minX, , , maxY] = tileExtent;
        ctx.beginPath();
        coordinates.forEach(([x, y], index) => {
            const px = (x - minX) / resolution;
            const py = (maxY - y) / resolution;
            if (index === 0) {
                ctx.moveTo(px, py);
            } else {
                ctx.lineTo(px, py);
            }
        });
        ctx.closePath();
    }

    _renderRegionFilterTileFromParent(
        tile,
        parentImg,
        factor,
        offsetX,
        offsetY,
        tileSize,
        tileExtent,
        resolution
    ) {
        const baseCanvas = document.createElement('canvas');
        baseCanvas.width = tileSize;
        baseCanvas.height = tileSize;
        const ctx = baseCanvas.getContext('2d');
        const subTileSize = tileSize / factor;
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';
        ctx.drawImage(
            parentImg,
            offsetX * subTileSize,
            offsetY * subTileSize,
            subTileSize,
            subTileSize,
            0,
            0,
            tileSize,
            tileSize
        );
        this._renderRegionFilterTile(tile, baseCanvas, tileSize, tileExtent, resolution);
    }

    _renderRegionFilterTile(tile, sourceImage, tileSize, tileExtent, resolution) {
        const outputCanvas = document.createElement('canvas');
        outputCanvas.width = tileSize;
        outputCanvas.height = tileSize;
        const outputCtx = outputCanvas.getContext('2d');

        this.regionFilters.forEach((item) => {
            const filterConfig = item?.filter || {};
            if (!Array.isArray(item?.coordinates)) return;
            if (!this._isRegionFilterVisibleInExtent(item, tileExtent)) return;

            const filteredCanvas = document.createElement('canvas');
            filteredCanvas.width = tileSize;
            filteredCanvas.height = tileSize;
            const filteredCtx = filteredCanvas.getContext('2d');
            filteredCtx.drawImage(sourceImage, 0, 0, tileSize, tileSize);

            const filter = new WindowLevelFilter(
                filterConfig.window,
                filterConfig.level,
                filterConfig.red,
                filterConfig.green,
                filterConfig.blue
            );
            filter.setEnabled(true);
            filter.applyToCanvas(filteredCanvas);

            outputCtx.save();
            this._drawRegionPath(outputCtx, item.coordinates, tileExtent, resolution);
            outputCtx.clip();
            outputCtx.drawImage(filteredCanvas, 0, 0);
            outputCtx.restore();
        });

        outputCanvas.toBlob((blob) => {
            const url = URL.createObjectURL(blob);
            if (tile.getImage()) {
                tile.getImage().src = url;
                tile.setState('loaded');
            }
            setTimeout(() => URL.revokeObjectURL(url), 300_000);
        }, 'image/png');
    }

    _createSource(
        {
            level_map: levelMap,
            level_dimensions: levelDims,
            level_count: levelCount,
            tile_size: tileSize,
        },
        tileGrid,
        resolutions
    ) {
        const maxLevel = levelCount - 1;
        this.parentImgCache = this.parentImgCache || new Map();

        return new XYZ({
            tileUrlFunction: ([z, x, y]) => {
                const levelIdx = maxLevel - Math.min(z, maxLevel);
                const [w, h] = levelDims[levelIdx];
                const cols = Math.ceil(w / tileSize);
                const rows = Math.ceil(h / tileSize);

                const factor = Math.pow(2, Math.max(0, z - maxLevel));
                const tileX = Math.floor(x / factor);
                const tileY = Math.floor(y / factor);

                if (tileX < 0 || tileX >= cols || tileY < 0 || tileY >= rows) {
                    return undefined;
                }
                const md5 = this.getMd5();
                return `/api/tiles/${md5}/${levelMap[levelIdx]}/${tileX}/${tileY}.jpg?v=${encodeURIComponent(this.tileCacheVersion)}`;
            },
            tileGrid,
            tileSize,
            maxZoom: resolutions.length - 1,
            wrapX: false,
            wrapY: false,
            transition: 0,
            tileLoadFunction: (tile, src) => {
                const tileCoord = tile.getTileCoord();
                const z = tileCoord[0];
                const x = tileCoord[1];
                const y = tileCoord[2];

                const factor = Math.pow(2, Math.max(0, z - maxLevel));
                const tileX = Math.floor(x / factor);
                const tileY = Math.floor(y / factor);

                if (z > maxLevel) {
                    const cacheKey = `${tileX}-${tileY}`;
                    const offsetX = x % factor;
                    const offsetY = y % factor;
                    this._loadInterpolatedTile(tile, src, cacheKey, factor, offsetX, offsetY, tileSize);
                } else {
                    this._loadNormalTile(tile, src, tileSize);
                }
            },
        });
    }

    _loadNormalTile(tile, src, tileSize) {
        const img = new Image();
        img.crossOrigin = 'anonymous';
        img.onload = () => {
            try {
                const tileImage = tile.getImage();
                if (!tileImage) {
                    return;
                }

                const canvas = document.createElement('canvas');
                canvas.width = tileSize;
                canvas.height = tileSize;
                const ctx = canvas.getContext('2d');
                ctx.drawImage(img, 0, 0);

                if (this.windowLevelFilter.isEnabled()) {
                    this.windowLevelFilter.applyToCanvas(canvas);
                }

                canvas.toBlob((blob) => {
                    const url = URL.createObjectURL(blob);
                    if (tile.getImage()) {
                        tile.getImage().src = url;
                        tile.setState('loaded');
                    }
                    setTimeout(() => URL.revokeObjectURL(url), 300_000);
                }, 'image/jpeg', 0.9);
            } catch (error) {
                console.error('Error applying filter to tile:', error);
                tile.setState('error');
            }
        };
        img.onerror = () => {
            try {
                if (tile.getImage()) {
                    tile.getImage().src = src;
                    tile.setState('loaded');
                }
            } catch (error) {
                console.error('Error loading tile:', error);
                tile.setState('error');
            }
        };
        img.src = src;
    }

    _loadInterpolatedTile(tile, parentUrl, cacheKey, factor, offsetX, offsetY, tileSize) {
        const cache = this.parentImgCache;
        let parentImg = cache.get(cacheKey);

        const loadAndInterpolate = () => {
            if (!parentImg) {
                parentImg = new Image();
                parentImg.crossOrigin = 'anonymous';
                parentImg.onload = () => {
                    this._createInterpolatedTile(tile, parentImg, factor, offsetX, offsetY, tileSize);
                };
                parentImg.onerror = () => {
                    tile.setState('error');
                };
                parentImg.src = parentUrl;
                cache.set(cacheKey, parentImg);
            } else if (parentImg.complete) {
                this._createInterpolatedTile(tile, parentImg, factor, offsetX, offsetY, tileSize);
            } else {
                parentImg.onload = () => {
                    this._createInterpolatedTile(tile, parentImg, factor, offsetX, offsetY, tileSize);
                };
            }
        };

        loadAndInterpolate();
    }

    _createInterpolatedTile(tile, parentImg, factor, offsetX, offsetY, tileSize) {
        if (!parentImg.complete || parentImg.naturalWidth === 0) {
            const canvas = document.createElement('canvas');
            canvas.width = tileSize;
            canvas.height = tileSize;
            const ctx = canvas.getContext('2d');
            ctx.fillStyle = '#000';
            ctx.fillRect(0, 0, tileSize, tileSize);

            canvas.toBlob((blob) => {
                const blobUrl = URL.createObjectURL(blob);
                if (tile.getImage()) {
                    tile.getImage().src = blobUrl;
                    tile.setState('loaded');
                }
                setTimeout(() => URL.revokeObjectURL(blobUrl), 300_000);
            }, 'image/jpeg', 0.9);
            return;
        }

        const canvas = document.createElement('canvas');
        canvas.width = tileSize;
        canvas.height = tileSize;
        const ctx = canvas.getContext('2d');

        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';

        const subTileSize = tileSize / factor;
        const srcX = offsetX * subTileSize;
        const srcY = offsetY * subTileSize;
        const srcSize = subTileSize;

        ctx.drawImage(
            parentImg,
            srcX, srcY, srcSize, srcSize,
            0, 0, tileSize, tileSize
        );

        if (this.windowLevelFilter.isEnabled()) {
            this.windowLevelFilter.applyToCanvas(canvas);
        }

        canvas.toBlob((blob) => {
            const blobUrl = URL.createObjectURL(blob);
            if (tile.getImage()) {
                tile.getImage().src = blobUrl;
                tile.setState('loaded');
            }
            setTimeout(() => URL.revokeObjectURL(blobUrl), 300_000);
        }, 'image/jpeg', 0.9);
    }



    _createView({ dimensions: [w, h] }, resolutions) {
        return new View({
            center: [w / 2, h / 2],
            zoom: 0,
            minZoom: 0,
            maxZoom: resolutions.length - 1,
            constrainResolution: false,
            smoothResolutionConstraint: true,
            resolutions,
        })
    }

    _createControls() {
        return defaultControls().extend([new ZoomSlider(), new MousePosition({ className: 'ol-mouse-position white-coords', })])
    }

    _addStartEndMarkers() {
        const [w, h] = this.meta.dimensions
        const source = new VectorSource({
            features: [
                new Feature({ geometry: new Point([0, 0]), name: 'start' }),
                new Feature({ geometry: new Point([w, h]), name: 'end' }),
            ],
        })
        const style = (f) => {
            const color = f.get('name') === 'start' ? 'red' : 'blue'
            return new Style({
                image: new CircleStyle({
                    radius: 6,
                    fill: new Fill({ color }),
                    stroke: new Stroke({ color: '#000', width: 1 }),
                }),
            })
        }
        this.map.addLayer(new VectorLayer({ source, style }))
    }

    _createMap(target, layer, view, controls) {
        const layers = Array.isArray(layer) ? layer : [layer];
        const map = new Map({
            target,
            layers,
            view,
            loadTilesWhileAnimating: true,
            loadTilesWhileInteracting: true,
            imageSmoothing: false,
            controls,
        });

        const viewport = map.getViewport();
        viewport.setAttribute('tabindex', '0'); // 使元素可聚焦
        viewport.style.outline = 'none'; // 可选：移除焦点轮廓

        return map;
    }

    /**
     * 启用或禁用 Window/Level 滤镜
     * @param {boolean} enabled - 是否启用滤镜
     */
    setWindowLevelFilterEnabled(enabled) {
        this.windowLevelFilter.setEnabled(enabled);
        if (this.map) {
            this.map.getLayers().forEach(layer => {
                // 只处理瓦片图层，跳过矢量图层
                if (layer instanceof TileLayer) {
                    const source = layer.getSource();
                    if (source && source.refresh) {
                        source.tileCache?.clear?.();
                        source.refresh();
                    }
                }
            });
            this.parentImgCache?.clear?.();
        }
    }

    /**
     * 检查 Window/Level 滤镜是否启用
     * @returns {boolean}
     */
    isWindowLevelFilterEnabled() {
        return this.windowLevelFilter.isEnabled();
    }

    /**
     * 设置 Window/Level 滤镜参数
     * @param {number} window - 窗口宽度
     * @param {number} level - 窗口中心
     */
    setWindowLevelFilterParams(window, level, red = 100, green = 100, blue = 100) {
        this.windowLevelFilter.setWindow(window);
        this.windowLevelFilter.setLevel(level);
        this.windowLevelFilter.setColorBalance(red, green, blue);
        if (this.map) {
            this.map.getLayers().forEach(layer => {
                // 只处理瓦片图层，跳过矢量图层
                if (layer instanceof TileLayer) {
                    const source = layer.getSource();
                    if (source && source.refresh) {
                        source.tileCache?.clear?.();
                        source.refresh();
                    }
                }
            });
            this.parentImgCache?.clear?.();
        }
    }

    setRegionFilters(regionFilters = []) {
        this.regionFilters = Array.isArray(regionFilters) ? regionFilters : [];
        const source = this.regionFilterLayer?.getSource?.();
        if (source && source.refresh) {
            source.tileCache?.clear?.();
            source.refresh();
        }
    }

    /**
     * 等待指定地图渲染完成，并尽量等瓦片加载空闲（避免截到黑图）
     * @param {import('ol/Map').default} map
     * @param {number} timeoutMs
     * @param {number} idleMs
     */
    async _waitForMapReady(map, timeoutMs = 2500, idleMs = 120) {
        if (!map) return;

        const tileSources = [];
        map.getLayers().forEach((layer) => {
            const source = layer?.getSource?.();
            if (
                source &&
                typeof source.on === 'function' &&
                (source.tileCache || typeof source.getTileUrlFunction === 'function')
            ) {
                tileSources.push(source);
            }
        });

        await new Promise((resolve) => {
            let pending = 0;
            let idleTimer = null;
            let finished = false;

            const finish = () => {
                if (finished) return;
                finished = true;
                cleanup();
                resolve();
            };

            const scheduleIdle = () => {
                clearTimeout(idleTimer);
                idleTimer = setTimeout(() => {
                    if (pending <= 0) finish();
                }, idleMs);
            };

            const onStart = () => {
                pending += 1;
                clearTimeout(idleTimer);
            };
            const onEnd = () => {
                pending = Math.max(0, pending - 1);
                scheduleIdle();
            };

            const cleanup = () => {
                clearTimeout(idleTimer);
                clearTimeout(hardTimeout);
                tileSources.forEach((source) => {
                    source.un('tileloadstart', onStart);
                    source.un('tileloadend', onEnd);
                    source.un('tileloaderror', onEnd);
                });
            };

            tileSources.forEach((source) => {
                source.on('tileloadstart', onStart);
                source.on('tileloadend', onEnd);
                source.on('tileloaderror', onEnd);
            });

            const hardTimeout = setTimeout(finish, timeoutMs);
            try {
                map.once('rendercomplete', scheduleIdle);
                map.renderSync();
            } catch (e) {
                scheduleIdle();
            }
        });
    }

    _createOverlayStyle() {
        return (feature) => {
            const isRegion = feature.get('regionId') === feature.getId();
            return new Style({
                stroke: new Stroke({
                    color: isRegion ? '#22c55e' : '#38bdf8',
                    width: isRegion ? 2 : 1.5,
                }),
                fill: new Fill({
                    color: isRegion
                        ? 'rgba(34,197,94,0.08)'
                        : 'rgba(56,189,248,0.05)',
                }),
            });
        };
    }

    _cropMapCanvas(map, extent, maxWidth, maxHeight, type, quality) {
        const viewport = map.getViewport();
        const canvas = viewport?.querySelector('canvas');
        if (!canvas) return null;
        const size = map.getSize();
        if (!size) return null;

        const scaleX = canvas.width / size[0];
        const scaleY = canvas.height / size[1];
        const topLeft = map.getPixelFromCoordinate([extent[0], extent[3]]);
        const bottomRight = map.getPixelFromCoordinate([extent[2], extent[1]]);
        if (!topLeft || !bottomRight) return null;

        const x1Css = Math.max(0, Math.min(topLeft[0], bottomRight[0]));
        const y1Css = Math.max(0, Math.min(topLeft[1], bottomRight[1]));
        const x2Css = Math.min(size[0], Math.max(topLeft[0], bottomRight[0]));
        const y2Css = Math.min(size[1], Math.max(topLeft[1], bottomRight[1]));

        const x1 = Math.max(0, Math.floor(x1Css * scaleX));
        const y1 = Math.max(0, Math.floor(y1Css * scaleY));
        const x2 = Math.min(canvas.width, Math.ceil(x2Css * scaleX));
        const y2 = Math.min(canvas.height, Math.ceil(y2Css * scaleY));
        const cropW = Math.max(1, x2 - x1);
        const cropH = Math.max(1, y2 - y1);

        const scale = Math.min(maxWidth / cropW, maxHeight / cropH, 1);
        const outW = Math.max(1, Math.floor(cropW * scale));
        const outH = Math.max(1, Math.floor(cropH * scale));

        const outCanvas = document.createElement('canvas');
        outCanvas.width = outW;
        outCanvas.height = outH;
        const ctx = outCanvas.getContext('2d');
        if (!ctx) return null;
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';
        ctx.drawImage(canvas, x1, y1, cropW, cropH, 0, 0, outW, outH);
        return outCanvas.toDataURL(type, quality);
    }

    /**
     * 批量离屏截图：复用同一张临时地图与瓦片缓存，显著快于逐个新建地图
     * @param {Array<{extent:number[], overlayFeatures?: any[]}>} items
     * @param {Object} [options]
     * @returns {Promise<Array<string|null>>}
     */
    async captureExtentsBatch(items = [], options = {}) {
        const {
            maxWidth = 420,
            maxHeight = 300,
            type = 'image/jpeg',
            quality = 0.85,
            fitPaddingPx = 20,
        } = options;

        if (!this.meta || !Array.isArray(items) || !items.length) {
            return items.map(() => null);
        }

        const width = Math.max(160, Math.floor(maxWidth));
        const height = Math.max(120, Math.floor(maxHeight));
        // 缩略图不走 overZoom，少拉很多插值瓦片
        const thumbMaxZoom = Math.max(0, (this.meta.level_count || 1) - 1);

        const host = document.createElement('div');
        host.style.cssText = [
            'position:fixed',
            'left:-10000px',
            'top:0',
            `width:${width}px`,
            `height:${height}px`,
            'opacity:0',
            'pointer-events:none',
            'overflow:hidden',
            'z-index:-1',
        ].join(';');
        document.body.appendChild(host);

        let offscreenMap = null;
        const results = new Array(items.length).fill(null);

        try {
            const resolutions = this._calcResolutions(this.meta, this.overZoom);
            const tileGrid = this._createTileGrid(this.meta, resolutions);
            const tileLayer = this._createTileLayer(this.meta, tileGrid, resolutions);
            const view = this._createView(this.meta, resolutions);
            const overlaySource = new VectorSource();
            const overlayLayer = new VectorLayer({
                source: overlaySource,
                style: this._createOverlayStyle(),
                zIndex: 10,
            });

            offscreenMap = new Map({
                target: host,
                layers: [tileLayer, overlayLayer],
                view,
                controls: [],
                interactions: [],
                loadTilesWhileAnimating: true,
                loadTilesWhileInteracting: true,
            });
            offscreenMap.updateSize();

            for (let i = 0; i < items.length; i += 1) {
                const item = items[i] || {};
                const extent = item.extent;
                if (!extent) continue;

                const overlays = Array.isArray(item.overlayFeatures)
                    ? item.overlayFeatures.filter(Boolean).map((f) =>
                        (typeof f.clone === 'function' ? f.clone() : f))
                    : [];
                overlaySource.clear(true);
                if (overlays.length) {
                    overlaySource.addFeatures(overlays);
                }

                try {
                    view.fit(extent, {
                        size: [width, height],
                        padding: [fitPaddingPx, fitPaddingPx, fitPaddingPx, fitPaddingPx],
                        nearest: true,
                        maxZoom: thumbMaxZoom,
                    });
                } catch (e) {
                    // ignore
                }

                // 首张稍等久一点，后续瓦片多半已在浏览器/源缓存里
                const timeoutMs = i === 0 ? 2800 : 1600;
                await this._waitForMapReady(offscreenMap, timeoutMs, 100);
                results[i] = this._cropMapCanvas(
                    offscreenMap,
                    extent,
                    maxWidth,
                    maxHeight,
                    type,
                    quality
                );
            }

            return results;
        } catch (e) {
            console.warn('[MapViewer] captureExtentsBatch failed:', e);
            return results;
        } finally {
            try {
                if (offscreenMap) {
                    offscreenMap.setTarget(null);
                    offscreenMap.dispose?.();
                }
            } catch (e) {
                // ignore
            }
            host.remove();
        }
    }

    /**
     * 单个离屏截图（内部走批量接口）
     */
    async captureExtentDataUrl(extent, options = {}) {
        const [dataUrl] = await this.captureExtentsBatch(
            [{ extent, overlayFeatures: options.overlayFeatures || [] }],
            options
        );
        return dataUrl || null;
    }
}
