import { validateRegionName } from '@/utils/regionNameValidation';
import Draw from 'ol/interaction/Draw';
import { createBox } from 'ol/interaction/Draw';
import Modify from 'ol/interaction/Modify';
import Pointer from 'ol/interaction/Pointer';
import Feature from 'ol/Feature';
import VectorSource from 'ol/source/Vector';
import VectorLayer from 'ol/layer/Vector';
import { Style, Circle as CircleStyle, Fill, Stroke } from 'ol/style';
import { nextId, ensureMinId } from '@/utils/idGenerator.js';
import LabelContextMenu from '@/utils/LabelContextMenu';
import Collection from 'ol/Collection';
import GeoJSON from 'ol/format/GeoJSON.js';
import Point from 'ol/geom/Point';
import LabelDialog from '@/utils/LabelDialog';
import { featureBelongsToRegion, isRegionFeature } from '@/utils/regionMembership';
import { buildSignalLabel, normalizeSignalClass } from '@/utils/cellSummaryParse';

export default class ShapeDrawController {
    constructor(mapViewer, store, namespace, lineColor) {
        this.mapViewer = mapViewer;
        this.map = mapViewer.map;
        this.store = store;
        this.lineColor = lineColor;
        this.namespace = namespace + 'Label';
        this.heavyFeatureThreshold = 1500;
        this.largeModifyThreshold = 800;
        this.hoveredPointSize = 5;
        this.cellFullTileLevelThreshold = 4;
        this.cellThinTileLevelThreshold = 8;
        this.currentFeatureCount = 0;
        this.currentCellDisplayMode = 'full';
        this.displayModeRefreshTimer = null;
        this.renderRealContoursOnly = true;
        this.contourDetailVersion = 3;
        this.displayGeometryCache = new WeakMap();
        this.summaryHighlightIds = new Set();
        this.summaryHighlightFrame = null;

        this.source = new VectorSource();
        this.styleCache = this._createStyleCache();
        this.signalStyleCache = this._createSignalStyleCache();
        const layerZIndex = this.namespace.includes('area') ? 20 : 30;
        this.layer = new VectorLayer({
            source: this.source,
            style: this._createMainLayerStyle(),
            zIndex: layerZIndex,
            filter: (feature) => feature.get('isSelected') !== false,
            updateWhileAnimating: false,
            updateWhileInteracting: false,
        });
        this.map.addLayer(this.layer);
        this.rectangleHandleSource = new VectorSource();
        this.rectangleHandleLayer = new VectorLayer({
            source: this.rectangleHandleSource,
            style: this.styleCache.modifyPoint,
            zIndex: layerZIndex + 1,
        });
        this.map.addLayer(this.rectangleHandleLayer);

        // 简化状态
        this.draw = null;
        this.modify = null;
        this.rectangleModify = null;
        this.currentGeometry = null;
        this.geometryChangeListener = null;
        this.currentHoveredFeature = null;

        this.showImage = false;

        this._boundPointerMove = this._handlePointerMove.bind(this);
        this._boundPointerLeave = this._handlePointerLeave.bind(this);
        this.map.on('pointermove', this._boundPointerMove);
        this.map.getViewport().addEventListener('pointerleave', this._boundPointerLeave);
        this.contextMenu = new LabelContextMenu(this.map, this.source, this.store, namespace);
        this._onContextMenu = (e) => {
            if (!this.currentHoveredFeature) return;
            if (this.currentHoveredFeature.get('isSelected') === false) return;
            e.preventDefault();
            const rect = this.map.getViewport().getBoundingClientRect();
            const x = e.clientX - rect.left;
            const y = e.clientY - rect.top;
            this.contextMenu.show(this.currentHoveredFeature, [x, y]);
        };
        this.map.getViewport().addEventListener('contextmenu', this._onContextMenu);
        this._onMoveEnd = () => this._scheduleDisplayModeRefresh();
        this._onViewResolutionChange = () => this._scheduleDisplayModeRefresh();
        this.map.on('moveend', this._onMoveEnd);
        this.map.getView?.()?.on?.('change:resolution', this._onViewResolutionChange);
        this._handleKeyDown = this._handleKeyDown.bind(this);
        this.map.getViewport().addEventListener('keydown', this._handleKeyDown);
        this.isDrawingPolygon = false; // 标记是否正在绘制多边形
        this.tempCoordinates = null; // 临时保存坐标

        // 初始化标签对话框
        this.labelDialog = new LabelDialog();
    }

    /* ===== 静态样式工厂 ===== */
    static #ALLOW_FEATURE_ATTRS = ['id', 'label', 'isSelected', 'isHovered', 'submitted', 'regionId', 'regionFilter', 'cellMode', 'signalClass', 'shapeType'];
    static _styleStroke(color, width = 2) { return new Stroke({ color, width }); }
    static _styleFill(color, opacity = 1) { return new Fill({ color: opacity === 1 ? color : `${color}${Math.round(opacity * 255).toString(16).padStart(2, '0')}` }); }
    static _styleCircle(radius, fill, stroke) { return new CircleStyle({ radius, fill, stroke }); }
    static _styleLine(strokeColor, width = 2) { return new Style({ stroke: this._styleStroke(strokeColor, width) }); }
    static _stylePolygon(strokeColor, fillColor, width = 2, fillOpacity = 0.2) {
        return new Style({
            stroke: this._styleStroke(strokeColor, width),
            fill: fillColor ? this._styleFill(fillColor, fillOpacity) : undefined
        });
    }

    _createStyleCache() {
        const normal = ShapeDrawController._stylePolygon(this.lineColor, null, 2, 1);
        const thin = ShapeDrawController._stylePolygon(this.lineColor, null, 1, 1);
        const hover = new Style({
            stroke: new Stroke({ color: 'red', width: 4 }),
            // Filled regions remain hit-testable in their interior and latch hover.
            fill: this._isCellLayer() ? new Fill({ color: 'rgba(255,0,0,0.12)' }) : undefined,
        });
        const centerPoint = new Style({
            geometry: (feature) => feature.get('centerGeometry') || feature.getGeometry(),
            image: ShapeDrawController._styleCircle(
                3,
                ShapeDrawController._styleFill(this.lineColor),
                ShapeDrawController._styleStroke(this.lineColor, 1)
            )
        });
        const centerPointHover = new Style({
            geometry: (feature) => feature.get('centerGeometry') || feature.getGeometry(),
            image: ShapeDrawController._styleCircle(
                5,
                ShapeDrawController._styleFill('red'),
                ShapeDrawController._styleStroke('white', 1)
            )
        });
        const modifyPoint = new Style({
            image: ShapeDrawController._styleCircle(
                this.hoveredPointSize,
                ShapeDrawController._styleFill('red'),
                ShapeDrawController._styleStroke('white', 2)
            )
        });
        const modifyPolygon = ShapeDrawController._stylePolygon(
            this.lineColor,
            'rgba(255,255,0)',
            3,
            0.3
        );
        const drawPoint = ShapeDrawController._styleCircle(
            5,
            ShapeDrawController._styleFill('red'),
            ShapeDrawController._styleStroke('white', 2)
        );
        return {
            normal,
            thin,
            hover,
            centerPoint,
            centerPointHover,
            modifyPoint,
            modifyPolygon,
            drawPoint,
        };
    }

    _createSignalStyleCache() {
        const colors = {
            red: '#ff3b30',
            green: '#00d084',
            yellow: '#ffe500',
        };
        return Object.fromEntries(
            Object.entries(colors).map(([signalClass, color]) => [
                signalClass,
                {
                    full: [
                        ShapeDrawController._styleLine('#020617', 4),
                        ShapeDrawController._styleLine(color, 2.5),
                    ],
                    thin: [
                        ShapeDrawController._styleLine('#020617', 3),
                        ShapeDrawController._styleLine(color, 1.5),
                    ],
                    point: new Style({
                        geometry: (feature) => feature.get('centerGeometry') || feature.getGeometry(),
                        image: ShapeDrawController._styleCircle(
                            4,
                            ShapeDrawController._styleFill(color),
                            ShapeDrawController._styleStroke('#fff', 1.5)
                        ),
                    }),
                },
            ])
        );
    }

    _isCellLayer() {
        return !String(this.namespace || '').includes('area');
    }

    _isHeavyCellLayer() {
        return this._isCellLayer() && this.currentFeatureCount > this.heavyFeatureThreshold;
    }

    _syncPerformanceVisibility() {
        if (!this._isCellLayer()) return;
        if (!this.layer.getVisible()) this.layer.setVisible(true);
    }

    _getFeatureCollection() {
        return this.source.getFeatures();
    }

    _scheduleDisplayModeRefresh() {
        if (!this._isCellLayer()) return;
        window.clearTimeout(this.displayModeRefreshTimer);
        this.displayModeRefreshTimer = window.setTimeout(() => {
            this._refreshDisplayMode(true);
        }, 80);
    }

    _refreshDisplayMode(forceModifyRefresh = false) {
        const nextMode = this._getCellDisplayMode();
        if (nextMode === this.currentCellDisplayMode) {
            if (
                forceModifyRefresh &&
                this.draw &&
                this._isCellLayer() &&
                !this.isDrawingPolygon &&
                nextMode === 'full'
            ) {
                this._createModifyInteraction();
            }
            return;
        }
        this.currentCellDisplayMode = nextMode;
        this._clearHoveredFeature();
        this.layer.changed();
        if (this.draw && this._isCellLayer()) {
            this._createModifyInteraction();
        }
        console.info(`[ShapeDrawController] 细胞显示模式切换为 ${nextMode}`);
    }

    _getCellDisplayMode() {
        if (!this._isHeavyCellLayer()) return 'full';
        const levelInfo = this.mapViewer?.getCurrentTileLevelInfo?.();
        if (levelInfo) {
            if (levelInfo.numericLevel <= this.cellFullTileLevelThreshold) return 'full';
            if (levelInfo.numericLevel <= this.cellThinTileLevelThreshold) return 'thin';
            return 'overview';
        }

        const zoom = this.map?.getView?.()?.getZoom?.() ?? 0;
        if (zoom < 4) return 'overview';
        if (zoom < 8) return 'thin';
        return 'full';
    }

    _getDisplayGeometry(feature) {
        const geometry = feature.getGeometry();
        if (!geometry || this.currentCellDisplayMode === 'full') return geometry;
        const type = geometry.getType();
        if (type !== 'Polygon' && type !== 'MultiPolygon') return geometry;
        const resolution = this.map.getView()?.getResolution?.();
        if (!(resolution > 0)) return geometry;
        // Cache half-octave levels rather than recomputing during every frame.
        const level = Math.floor(Math.log2(resolution) * 2);
        const revision = geometry.getRevision();
        const cache = this.displayGeometryCache || (this.displayGeometryCache = new WeakMap());
        const previous = cache.get(geometry);
        const mode = this.currentCellDisplayMode;
        if (previous?.revision === revision && previous.level === level && previous.mode === mode) {
            return previous.geometry;
        }
        const extent = geometry.getExtent();
        const minimumSide = Math.min(extent[2] - extent[0], extent[3] - extent[1]);
        let tolerance = Math.min(2 ** (level / 2) * (mode === 'overview' ? 1.5 : 0.75), minimumSide * 0.3);
        const originalArea = geometry.getArea();
        const rings = value => type === 'Polygon' ? value.getCoordinates() : value.getCoordinates().flat();
        const originalRings = rings(geometry);
        let displayGeometry = geometry;
        for (let attempt = 0; attempt < 4 && tolerance > 0; attempt += 1) {
            const candidate = geometry.simplify(tolerance);
            const candidateRings = rings(candidate);
            const area = candidate.getArea();
            const valid = candidateRings.length === originalRings.length
                && candidateRings.every(ring => ring.length >= 4
                    && ring[0][0] === ring[ring.length - 1][0]
                    && ring[0][1] === ring[ring.length - 1][1]
                    && Math.abs(ring.slice(1).reduce((sum, point, index) =>
                        sum + ring[index][0] * point[1] - point[0] * ring[index][1], 0)) > 0)
                && area > 0 && area >= originalArea * 0.5 && area <= originalArea * 1.5;
            if (valid) {
                displayGeometry = candidate;
                break;
            }
            tolerance /= 2;
        }
        cache.set(geometry, { revision, level, mode, geometry: displayGeometry });
        return displayGeometry;
    }

    _createMainLayerStyle() {
        const simplifiedContour = this.styleCache.thin.clone();
        simplifiedContour.setGeometry(feature => this._getDisplayGeometry(feature));
        const summaryHighlight = this.styleCache.hover.clone();
        summaryHighlight.setGeometry(feature => this._getDisplayGeometry(feature));
        summaryHighlight.setFill(null);
        summaryHighlight.getStroke()?.setWidth(2);
        return (feature) => {
            if (feature.get('isSelected') === false) return null;
            if (this.summaryHighlightIds?.has(String(feature.getId()))) return summaryHighlight;
            if (this._isCellLayer()) {
                if (this.currentCellDisplayMode !== 'full') return simplifiedContour;
            }
            return feature.get('isHovered') ? this.styleCache.hover : this.styleCache.normal;
        };
    }

    start_all(type) {
        this._cleanupBeforeStart();
        this._setupDrawing(type);
    }

    start(type) {
        this._setupDrawing(type);
    }

    stop_all() {
        this._removeAllInteractions();
        window.clearTimeout(this.displayModeRefreshTimer);
        this._clearHoveredFeature();
        if (this._boundPointerMove) this.map.un('pointermove', this._boundPointerMove);
        if (this._boundPointerLeave) {
            this.map.getViewport().removeEventListener('pointerleave', this._boundPointerLeave);
        }
        if (this._onMoveEnd) this.map.un('moveend', this._onMoveEnd);
        if (this._onViewResolutionChange) {
            this.map.getView?.()?.un?.('change:resolution', this._onViewResolutionChange);
        }
        this.map.removeLayer(this.layer);
        this.map.removeLayer(this.rectangleHandleLayer);
        this.store.dispatch(`${this.namespace}/deleteAllLabels`);

        // 销毁标签对话框
        if (this.labelDialog) {
            this.labelDialog.destroy();
            this.labelDialog = null;
        }
    }

    stop() {
        this._removeAllInteractions();
    }

    _cleanupBeforeStart() {
        this._removeAllInteractions();
        this.source.clear();
        this.currentFeatureCount = 0;
        this.currentCellDisplayMode = 'full';
    }

    _setupDrawing(type) {

        if (type === 'rect') {
            this.stop();
            this._cleanupPolygon();
            this._setupRectangleDrawing();
        } else if (type === 'poly') {
            this.stop();
            this._setupPolygonDrawing();
        }
        if (this.source.getFeatures().length > 0) {
            this._createModifyInteraction();
        }
    }

    _setupRectangleDrawing() {
        this.draw = new Draw({
            source: null,
            type: 'Circle',
            geometryFunction: createBox(),
            style: ShapeDrawController._styleLine(this.lineColor, 2),
            condition: (e) => e.originalEvent.button === 0
        });

        this.draw.on('drawend', (event) => {
            const sketchFeature = event.feature;
            sketchFeature.set('shapeType', 'rectangle', true);
            this._askLabel(sketchFeature);
        });

        this.map.addInteraction(this.draw);
    }

    _setupPolygonDrawing() {
        this.draw = new Draw({
            source: null,
            type: 'Polygon',
            style: (feature) => {
                const geom = feature.getGeometry();
                const geomType = geom.getType();
                if (geomType === 'Polygon') return null;
                return new Style({
                    stroke: this.styleCache.normal.getStroke(), // 线
                    image: this.showImage ? this.styleCache.drawPoint : null, // 顶点圆点
                    fill: null                       // 无填充
                });
            },
            condition: (e) => e.originalEvent.button === 0
        });

        this.draw.on('drawstart', () => {
            this._removeModifyInteraction();
            this.showImage = true;
            this.isDrawingPolygon = true; // 标记开始绘制
            this.tempCoordinates = null;
        });

        this.draw.on('drawend', (event) => {
            const sketchFeature = event.feature;
            const geom = sketchFeature.getGeometry();
            const coords = geom.getCoordinates()[0];
            if (coords.length > 2) {
                this.tempCoordinates = coords.slice(0, -1); // 移除最后一个闭合点
            }
            this._askLabel(sketchFeature);
            this.showImage = false;
            this.isDrawingPolygon = false; // 标记结束绘制
        });

        this.map.addInteraction(this.draw);
    }

    _setLabel(labelName, isSelected, id, isHovered, submitted = false, regionId = -1) {
        return {
            labelName,
            isSelected,
            id,
            isHovered,
            submitted,
            regionId,
        }
    }

    /**
     * 询问用户输入标签和所属区域
     * @param {Object} feature - 要添加标签的要素
     * @description 显示对话框让用户输入标签名称和选择所属区域
     */
    async _askLabel(feature) {
        // 根据当前控制器类型确定默认标签
        const isRegion = this.namespace.includes('area');
        const defaultLabel = isRegion ? 'region' : 'cell';
        const previewId = `preview-${Date.now()}-${Math.random().toString(16).slice(2)}`;

        feature.setId(previewId);
        feature.setProperties({
            label: defaultLabel,
            isSelected: true,
            isHovered: false,
            submitted: false,
            regionId: -1,
        }, true);
        if (!this.source.getFeatureById(previewId)) {
            this.source.addFeature(feature);
        }

        let regions = [];
        let defaultRegionId = -1;
        if (!isRegion) {
            // 绘制画笔时，从store获取区域画笔控制器
            const areaShapeController = this.store.state.areaShape.shapeDrawController;
            if (areaShapeController) {
                const regionFeatures = areaShapeController.getAllRegions();
                regions = regionFeatures.map(region => ({
                    id: region.getId(),
                    label: region.get('label')
                }));

                const center = this._createCenterGeometry(feature.getGeometry());
                const centerCoordinate = center?.getCoordinates?.();
                if (centerCoordinate) {
                    const containingRegions = regionFeatures.filter(region =>
                        region.getGeometry()?.intersectsCoordinate(centerCoordinate)
                    );
                    if (containingRegions.length === 1) {
                        defaultRegionId = containingRegions[0].getId();
                    }
                }
            }
        }

        // 显示标签对话框
        // 绘制画笔时使用数字输入模式，区域画笔时使用文本输入模式
        const result = await this.labelDialog.show({
            defaultLabel: defaultLabel,
            validateLabel: isRegion ? (name) => validateRegionName(this.store, name) : undefined,
            regions: regions,
            regionId: defaultRegionId,
            showRegionSelect: !isRegion, // 只有非区域画笔才显示区域选择
            useNumberMode: !isRegion // 绘制画笔时使用数字输入模式
        });

        if (result) {
            const { label, regionId } = result;
            // 区域的regionId将在_labelAndCommit中设置为自身的ID，细胞使用用户选择的区域ID
            const finalRegionId = isRegion ? null : regionId;
            this._labelAndCommit(feature, label, finalRegionId);   // 写入
            this._createModifyInteraction();
            this.getCoordinates();
        } else {
            this.source.removeFeature(feature);
            this.resumeDrawing();
        }
    }

    resumeDrawing() {
        if (!this.tempCoordinates || this.tempCoordinates.length < 2) return;

        const rect = this.map.getViewport().getBoundingClientRect();
        const coords = this.tempCoordinates;

        const run = () => {
            coords.forEach((coordinate, idx) => {
                const px = this.map.getPixelFromCoordinate(coordinate);
                ['pointerdown', 'pointerup'].forEach(type =>
                    this.map.getViewport().dispatchEvent(
                        new PointerEvent(type, {
                            clientX: px[0] + rect.left,
                            clientY: px[1] + rect.top,
                            bubbles: true,
                            pointerId: 1,
                            isPrimary: true,
                            buttons: type === 'pointerdown' ? 1 : 0
                        })
                    )
                );

                if (idx === coords.length - 1) {
                    const lastPx = this.map.getPixelFromCoordinate(coordinate);
                    this.map.getViewport().dispatchEvent(
                        new PointerEvent('pointermove', {
                            clientX: lastPx[0] + rect.left,
                            clientY: lastPx[1] + rect.top,
                            bubbles: true,
                            pointerId: 1,
                            isPrimary: true
                        })
                    );
                    this.map.getViewport().dispatchEvent(
                        new MouseEvent('dblclick', {
                            clientX: lastPx[0] + rect.left,
                            clientY: lastPx[1] + rect.top,
                            bubbles: true
                        })
                    );
                }
            });
        };

        setTimeout(run, 0);
    }

    _removeModifyInteraction() {
        const interactions = new Set([this.modify, this.rectangleModify].filter(Boolean));
        interactions.forEach((interaction) => this.map.removeInteraction(interaction));
        this.modify = null;
        this.rectangleModify = null;
        this.rectangleDragState = null;
        this.rectangleHandleSource?.clear(true);
        if (this.map?.getTargetElement?.()) this.map.getTargetElement().style.cursor = '';
    }

    _isAxisAlignedRectangle(geometry) {
        if (geometry?.getType?.() !== 'Polygon') return false;
        const ring = geometry.getCoordinates()?.[0] || [];
        if (ring.length !== 5) return false;
        const points = ring.slice(0, 4);
        const [minX, minY, maxX, maxY] = geometry.getExtent();
        if (maxX - minX <= 0 || maxY - minY <= 0) return false;
        const tolerance = Math.max(maxX - minX, maxY - minY) * 1e-8;
        const expectedCorners = [
            [minX, minY],
            [minX, maxY],
            [maxX, minY],
            [maxX, maxY],
        ];
        return expectedCorners.every(([x, y]) => points.some(([px, py]) =>
            Math.abs(px - x) <= tolerance && Math.abs(py - y) <= tolerance
        ));
    }

    _isRectangleFeature(feature) {
        const geometry = feature?.getGeometry?.();
        if (geometry?.getType?.() !== 'Polygon') return false;
        return feature.get('shapeType') === 'rectangle' ||
            feature.get('cellMode') === 'fluorescence_only' ||
            Boolean(normalizeSignalClass(feature.get('signalClass') || feature.get('label'))) ||
            this._isAxisAlignedRectangle(geometry);
    }

    _isRectangleCornerHit(event, features, tolerance = 10) {
        const pixel = event?.pixel;
        if (!pixel) return false;
        const maxDistanceSquared = tolerance * tolerance;
        return features.some((feature) => {
            const ring = feature.getGeometry?.()?.getCoordinates?.()?.[0] || [];
            return ring.slice(0, -1).some((coordinate) => {
                const cornerPixel = this.map.getPixelFromCoordinate(coordinate);
                const dx = cornerPixel[0] - pixel[0];
                const dy = cornerPixel[1] - pixel[1];
                return dx * dx + dy * dy <= maxDistanceSquared;
            });
        });
    }

    _findRectangleCorner(event, features, tolerance = 10) {
        const pixel = event?.pixel;
        if (!pixel) return null;
        const maxDistanceSquared = tolerance * tolerance;
        let nearest = null;
        features.forEach((feature) => {
            const ring = feature.getGeometry?.()?.getCoordinates?.()?.[0] || [];
            ring.slice(0, -1).forEach((coordinate, cornerIndex) => {
                const cornerPixel = this.map.getPixelFromCoordinate(coordinate);
                const dx = cornerPixel[0] - pixel[0];
                const dy = cornerPixel[1] - pixel[1];
                const distanceSquared = dx * dx + dy * dy;
                if (distanceSquared <= maxDistanceSquared &&
                    (!nearest || distanceSquared < nearest.distanceSquared)) {
                    nearest = { feature, cornerIndex, distanceSquared };
                }
            });
        });
        return nearest;
    }

    _setRectangleHandle(feature, cornerIndex) {
        this.rectangleHandleSource.clear(true);
        const coordinate = feature?.getGeometry?.()?.getCoordinates?.()?.[0]?.[cornerIndex];
        if (!coordinate) return;
        this.rectangleHandleSource.addFeature(new Feature({
            geometry: new Point(coordinate),
        }));
    }

    _normalizeRectangleFeature(feature) {
        const geometry = feature?.getGeometry?.();
        if (geometry?.getType?.() !== 'Polygon') return;
        const [minX, minY, maxX, maxY] = geometry.getExtent();
        geometry.setCoordinates([[
            [minX, minY],
            [minX, maxY],
            [maxX, maxY],
            [maxX, minY],
            [minX, minY],
        ]]);
        feature.set('shapeType', 'rectangle', true);
    }

    _getPaddedViewportExtent(paddingRatio = 0.08) {
        const view = this.map?.getView?.();
        const size = this.map?.getSize?.();
        if (!view || !size) return null;
        const extent = view.calculateExtent(size);
        const width = extent[2] - extent[0];
        const height = extent[3] - extent[1];
        const padX = width * paddingRatio;
        const padY = height * paddingRatio;
        return [
            extent[0] - padX,
            extent[1] - padY,
            extent[2] + padX,
            extent[3] + padY,
        ];
    }

    _getModifyFeatureCollection(featureCount) {
        if (
            !this._isCellLayer() ||
            featureCount <= this.largeModifyThreshold ||
            this._getCellDisplayMode() !== 'full'
        ) {
            return this.source.getFeatures().filter(feature => feature.get('isSelected') !== false);
        }

        const viewportExtent = this._getPaddedViewportExtent();
        if (!viewportExtent) {
            return [];
        }

        return this.source.getFeaturesInExtent(viewportExtent).filter((feature) => {
            if (feature.get('isSelected') === false) return false;
            const geometry = feature.getGeometry?.();
            return geometry?.intersectsExtent?.(viewportExtent);
        });
    }

    _createModifyInteraction() {
        this._removeModifyInteraction();
        const featureCount = this.source.getFeatures().length;
        const shouldDelayHeavyModify = this._isCellLayer()
            && featureCount > this.largeModifyThreshold
            && this._getCellDisplayMode() !== 'full';
        if (shouldDelayHeavyModify) {
            console.info(
                `[ShapeDrawController] 当前细胞要素 ${featureCount} 个，缩放到完整轮廓后再启用 Modify 交互。`
            );
            return;
        }
        const modifyFeatures = this._getModifyFeatureCollection(featureCount);
        if (!modifyFeatures.length) return;

        const rectangleFeatures = modifyFeatures.filter((feature) => this._isRectangleFeature(feature));
        const rectangleFeatureSet = new Set(rectangleFeatures);
        const polygonFeatures = modifyFeatures.filter((feature) => !rectangleFeatureSet.has(feature));
        const buildFeatureCollection = (features) => {
            const collection = new Collection();
            features.forEach((feature) => collection.push(feature));
            return collection;
        };
        const modifyStyle = (feature) => {
                const geometry = feature.getGeometry();
                const isPoint = geometry?.getType() === 'Point';
                return isPoint
                    ? this.styleCache.modifyPoint
                    : this.styleCache.modifyPolygon;
        };

        if (polygonFeatures.length) {
            const polygonCollection = buildFeatureCollection(polygonFeatures);
            const polygonModify = new Modify({
                features: polygonCollection,
                style: modifyStyle,
            });
            polygonModify.on('modifyend', () => this.getCoordinates());
            this.map.addInteraction(polygonModify);
            this.modify = polygonModify;
        }

        if (rectangleFeatures.length) {
            rectangleFeatures.forEach((feature) => this._normalizeRectangleFeature(feature));
            const rectanglePointer = new Pointer({
                handleDownEvent: (event) => {
                    if (event.originalEvent?.button !== 0) return false;
                    const hit = this._findRectangleCorner(event, rectangleFeatures);
                    if (!hit) return false;
                    this.rectangleDragState = {
                        feature: hit.feature,
                        cornerIndex: hit.cornerIndex,
                    };
                    this._setRectangleHandle(hit.feature, hit.cornerIndex);
                    return true;
                },
                handleDragEvent: (event) => {
                    const drag = this.rectangleDragState;
                    if (!drag) return;
                    const ring = drag.feature.getGeometry().getCoordinates()[0];
                    const opposite = ring[(drag.cornerIndex + 2) % 4];
                    const xDirection = drag.cornerIndex === 0 || drag.cornerIndex === 1 ? -1 : 1;
                    const yDirection = drag.cornerIndex === 0 || drag.cornerIndex === 3 ? -1 : 1;
                    const minimumSize = Math.max(this.map.getView()?.getResolution?.() || 1, 1e-9);
                    const pointerCoordinate = event.coordinate;
                    const x = opposite[0] + xDirection * Math.max(
                        Math.abs(pointerCoordinate[0] - opposite[0]), minimumSize
                    );
                    const y = opposite[1] + yDirection * Math.max(
                        Math.abs(pointerCoordinate[1] - opposite[1]), minimumSize
                    );
                    const minX = Math.min(x, opposite[0]);
                    const maxX = Math.max(x, opposite[0]);
                    const minY = Math.min(y, opposite[1]);
                    const maxY = Math.max(y, opposite[1]);
                    drag.feature.getGeometry().setCoordinates([[
                        [minX, minY],
                        [minX, maxY],
                        [maxX, maxY],
                        [maxX, minY],
                        [minX, minY],
                    ]]);
                    this._setRectangleHandle(drag.feature, drag.cornerIndex);
                },
                handleMoveEvent: (event) => {
                    if (this.rectangleDragState) return;
                    const hit = this._findRectangleCorner(event, rectangleFeatures);
                    this.rectangleHandleSource.clear(true);
                    if (hit) {
                        this._setRectangleHandle(hit.feature, hit.cornerIndex);
                        this.map.getTargetElement().style.cursor = hit.cornerIndex === 0 || hit.cornerIndex === 2
                            ? 'nwse-resize'
                            : 'nesw-resize';
                    } else {
                        this.map.getTargetElement().style.cursor = '';
                    }
                },
                handleUpEvent: () => {
                    if (this.rectangleDragState) {
                        this.rectangleDragState.feature.set('shapeType', 'rectangle', true);
                        this.getCoordinates();
                    }
                    this.rectangleDragState = null;
                    this.rectangleHandleSource.clear(true);
                    return false;
                },
                stopDown: (handled) => handled,
            });
            this.map.addInteraction(rectanglePointer);
            this.rectangleModify = rectanglePointer;
            // Keep legacy interaction checks working when only fluorescence boxes exist.
            if (!this.modify) this.modify = rectanglePointer;
        }

        if (this._isCellLayer() && featureCount > this.largeModifyThreshold) {
            console.info(
                `[ShapeDrawController] 当前视野启用 ${modifyFeatures.length}/${featureCount} 个细胞 Modify 交互`
            );
        }
    }

    _handlePointerMove(event) {
        if (this._isHeavyCellLayer() && this.currentCellDisplayMode !== 'full') return;
        // 增加 hitTolerance 参数，扩大检测范围
        if (!this.draw && !this.modify && !this._isCellLayer()) return;
        if (this._isHeavyCellLayer() && !this.modify) return;
        const features = this.map.getFeaturesAtPixel(event.pixel, {
            hitTolerance: this.hoveredPointSize * 1.5,  // 增加5像素的容差
            layerFilter: (layer) => layer === this.layer,  // 只检测当前图层
        });

        // 更全面的要素类型检查
        const targetFeature = features.find(f => {
            const geometry = f.getGeometry();
            if (!geometry) return false;
            if (f.get('isSelected') === false) return false;
            const type = geometry.getType();
            return ['Polygon', 'Circle', 'LineString', 'Point'].includes(type);
        });

        if (targetFeature !== this.currentHoveredFeature) {
            this._clearHoveredFeature();

            if (targetFeature) {
                this.currentHoveredFeature = targetFeature;
                this._setHover(targetFeature, true);
                this._notifyLabelHover(targetFeature, true);
            } else {
                this.currentHoveredFeature = null;
            }
        }
    }

    _handlePointerLeave() {
        this._clearHoveredFeature();
    }

    _clearHoveredFeature() {
        if (!this.currentHoveredFeature) return;
        const feature = this.currentHoveredFeature;
        this.currentHoveredFeature = null;
        this._setHover(feature, false);
        this._notifyLabelHover(feature, false);
    }

    _notifyLabelHover(feature, isHovered) {
        const featureId = feature.getId();
        if (featureId) {
            this.store.dispatch(`${this.namespace}/setLabelHover`, {
                featureId: featureId,
                isHovered: isHovered
            });
        }
    }

    getCoordinates() {
        const features = this._getFeatureCollection();
        const allCoords = features.map((feature, idx) => {
            const geom = feature.getGeometry();
            const type = geom.getType();
            let coords;

            if (type === 'Polygon') {
                coords = geom.getCoordinates()[0];
            } else if (type === 'LineString') {
                coords = geom.getCoordinates();
            } else if (type === 'Point') {
                coords = geom.getCoordinates();
            } else {
                coords = geom.getCoordinates();
            }

            return {
                index: idx + 1,
                type,
                label: feature.get('label') || '未命名',
                coordinates: coords,
                extent: geom.getExtent(),
                regionId: feature.get('regionId') || -1,
            };
        });

        return allCoords;
    }

    _removeAllInteractions() {
        if (this.draw) {
            this.map.removeInteraction(this.draw);
            this.draw = null;
        }
        this._removeModifyInteraction();
        this.isDrawingPolygon = false;
    }

    highlightById(id, highlight) {
        const feature = this.getFeatureById(id);
        if (feature) this._setHover(feature, highlight);
    }

    highlightByIds(ids = [], highlight) {
        if (this._isCellLayer()) {
            this.setSummaryHighlight(highlight ? ids : []);
            return;
        }
        if (!Array.isArray(ids) || ids.length === 0) return;
        ids.forEach((id) => {
            const feature = this.getFeatureById(id);
            if (feature) {
                this._setFeatureAttrs(feature, { isHovered: highlight });
            }
        });
        this.layer?.changed?.();
    }

    setSummaryHighlight(ids = []) {
        const next = new Set(Array.isArray(ids) ? ids.map(String) : []);
        const previous = this.summaryHighlightIds;
        if (previous?.size === next.size && [...next].every(id => previous.has(id))) return;
        this.summaryHighlightIds = next;
        this._requestSummaryHighlightRender();
    }

    _requestSummaryHighlightRender() {
        if (this.summaryHighlightFrame != null) return;
        const render = () => {
            this.summaryHighlightFrame = null;
            this.layer?.changed?.();
        };
        this.summaryHighlightFrame = typeof requestAnimationFrame === 'function'
            ? requestAnimationFrame(render)
            : window.setTimeout(render, 16);
    }

    _setHover(feature, isHovered) {
        this._setFeatureAttrs(feature, { isHovered });
    }

    setIsSelected(id, isSelected) {
        const feature = this.getFeatureById(id);
        if (feature) {
            const oldValue = feature.get('isSelected');
            this._setFeatureAttrs(feature, { isSelected });
            // 当isSelected状态发生变化时，只有在绘制画笔处于活动状态时才重新创建Modify交互
            if (oldValue !== isSelected && this.modify) {
                this._createModifyInteraction();
            }
        }
    }

    setRegionFilter(id, regionFilter) {
        const feature = this.getFeatureById(id);
        if (feature) {
            this._setFeatureAttrs(feature, { regionFilter });
        }
    }

    deleteById(id) {
        const f = this.getFeatureById(id);
        if (f) {
            this.source.removeFeature(f);
            this.currentFeatureCount = this.source.getFeatures().length;
            this._refreshDisplayMode();
            // 删除要素后，如果Modify交互存在，需要重新创建以更新交互状态
            if (this.modify) {
                this._createModifyInteraction();
            }
        }
    }

    deleteByIds(ids = []) {
        if (!Array.isArray(ids) || ids.length === 0) return 0;
        const deleteIds = new Set(ids.map(id => String(id)));
        const beforeFeatures = this.source.getFeatures();
        const remainingFeatures = beforeFeatures.filter(feature => !deleteIds.has(String(feature.getId())));
        const deletedCount = beforeFeatures.length - remainingFeatures.length;
        if (deletedCount <= 0) return 0;

        this._removeModifyInteraction();
        this.source.clear(true);
        if (remainingFeatures.length) {
            this.source.addFeatures(remainingFeatures);
        }
        this.currentFeatureCount = remainingFeatures.length;
        this._refreshDisplayMode();

        if (this.modify) {
            this._createModifyInteraction();
        }
        return deletedCount;
    }

    deleteCellsByRegionId(regionId) {
        const regionFeature = this.store?.state?.areaShape?.shapeDrawController
            ?.getFeatureById?.(regionId);
        const ids = this.getFeaturesInRegion(regionFeature, regionId)
            .map(cell => cell.getId());
        const deletedCount = this.deleteByIds(ids);
        return { deletedCount, ids };
    }

    _handleKeyDown = (event) => {
        if (!this.isDrawingPolygon || !this.draw) return;
        const isUndo = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z';

        if (isUndo) {
            event.preventDefault(); // 阻止浏览器默认的撤销行为
            this.undoLastPoint();
        }
    }

    undoLastPoint() {
        if (!this.isDrawingPolygon || !this.draw) return false;
        return this._undoLastPoint();
    }

    _undoLastPoint() {
        try {
            this.draw.removeLastPoint();
            return true;
        } catch (error) {
            console.log('无法撤销:', error.message);
            return false;
        }
    }

    _cleanupPolygon() {
        this.tempCoordinates = null;
        this.isDrawingPolygon = false;
    }

    setFeatureLabelName(id, label) {
        const feature = this.getFeatureById(id);
        if (feature) {
            const submitted = feature.get('submitted') !== undefined ? feature.get('submitted') : false;
            const attrs = { label, submitted };
            if (feature.get('cellMode') === 'fluorescence_only') {
                attrs.signalClass = normalizeSignalClass(label);
            }
            this._setFeatureAttrs(feature, attrs);
        }
    }

    getFeatureById(id) {
        return this.source.getFeatureById(id);
    }

    getAllCells() {
        return this._getFeatureCollection().filter(feature => !isRegionFeature(feature));
    }

    getAllRegions() {
        return this._getFeatureCollection().filter(isRegionFeature);
    }

    getFeaturesInRegion(regionFeature, regionId) {
        return this.getAllCells().filter((feature) =>
            featureBelongsToRegion(feature, regionFeature, regionId)
        );
    }

    /** 清空当前控制器下的全部要素与对应标签 */
    clearAll() {
        this.source.clear();
        this.currentFeatureCount = 0;
        this.currentCellDisplayMode = 'full';
        this.store.dispatch(`${this.namespace}/deleteAllLabels`);
    }

    /**
     * 按已保存快照还原要素，保留原始 id / regionId，避免重复叠画
     * @param {Array<{id:any, geometry:any, properties?:object}>} savedFeatures
     * @param {Map<any, object>|Record<any, object>} labelById
     */
    restoreSavedFeatures(savedFeatures = [], labelById = new Map()) {
        if (!Array.isArray(savedFeatures) || !savedFeatures.length) return;

        const startedAt = performance.now();
        const labelMap = labelById instanceof Map
            ? labelById
            : new Map(Object.entries(labelById || {}));
        const viewProj = this.map.getView().getProjection();
        const format = new GeoJSON({
            dataProjection: viewProj,
            featureProjection: viewProj,
        });
        const isRegion = this.namespace.includes('area');
        const nextLabels = [];
        const geojsonFeatures = [];

        savedFeatures.forEach((item) => {
            if (!item?.geometry) return;
            try {
                const props = item.properties ? { ...item.properties } : {};
                delete props.geometry;
                delete props.centerGeometry;

                const savedLabel = labelMap.get(item.id) || labelMap.get(String(item.id));
                let labelName = savedLabel?.labelName || props.label || (isRegion ? '区域' : '细胞');
                const signalClass = normalizeSignalClass(
                    savedLabel?.signalClass || props.signalClass || labelName
                );
                if (signalClass) labelName = buildSignalLabel(signalClass);
                const submitted = savedLabel?.submitted ?? props.submitted ?? false;
                const featureId = item.id ?? nextId();
                ensureMinId(featureId);
                const regionId = isRegion
                    ? featureId
                    : (savedLabel?.regionId ?? props.regionId ?? -1);
                const shapeType = props.shapeType || savedLabel?.shapeType ||
                    (props.cellMode === 'fluorescence_only' ||
                    Boolean(normalizeSignalClass(
                        props.signalClass || savedLabel?.signalClass || labelName
                    ))
                        ? 'rectangle'
                        : undefined);

                geojsonFeatures.push({
                    type: 'Feature',
                    id: featureId,
                    geometry: { type: 'Polygon', coordinates: item.geometry },
                    properties: {
                        ...props,
                        id: featureId,
                        label: labelName,
                        isSelected: true,
                        isHovered: false,
                        submitted,
                        regionId,
                        ...(signalClass ? { signalClass } : {}),
                        ...(shapeType ? { shapeType } : {}),
                    },
                });

                nextLabels.push({
                    ...(savedLabel || {}),
                    ...this._setLabel(labelName, true, featureId, false, submitted, regionId),
                    ...(signalClass ? { signalClass } : {}),
                });
            } catch (e) {
                console.warn('[ShapeDrawController] 还原要素预处理失败:', item?.id, e);
            }
        });

        if (!geojsonFeatures.length) return;

        const features = format.readFeatures({
            type: 'FeatureCollection',
            features: geojsonFeatures,
        });

        features.forEach((feature) => {
            const featureId = feature.getId();
            feature.setId(featureId);
            if (this._isRectangleFeature(feature)) {
                feature.set('shapeType', 'rectangle', true);
            }
            if (this._isCellLayer()) {
                const centerGeometry = this._createCenterGeometry(feature.getGeometry());
                if (centerGeometry) feature.set('centerGeometry', centerGeometry, true);
            }
        });

        this.source.addFeatures(features);
        this.store.dispatch(`${this.namespace}/addLabels`, nextLabels);
        this.currentFeatureCount = this.source.getFeatures().length;
        this._syncPerformanceVisibility();
        this._refreshDisplayMode(true);

        console.info(
            `[ShapeDrawController] 批量还原 ${isRegion ? '区域' : '细胞'}要素 ${features.length} 个，耗时 ${Math.round(performance.now() - startedAt)}ms`
        );
    }

    setCellRegion(cellId, regionId) {
        const cell = this.getFeatureById(cellId);
        if (cell) {
            cell.set('regionId', regionId);
            cell.changed();
        }
    }

    /**
     * 自动将细胞分配到包含它们的区域
     * @returns {number} 分配到区域的细胞数量
     */
    autoAssignCellsToRegions() {
        const cells = this.getAllCells();
        const regions = this.getAllRegions();
        let assignedCount = 0;

        cells.forEach(cell => {
            const cellGeometry = cell.getGeometry();
            const cellCenter = cellGeometry.getInteriorPoint ?
                cellGeometry.getInteriorPoint().getCoordinates() :
                cellGeometry.getCoordinates();

            // 查找包含该细胞的区域
            for (const region of regions) {
                const regionGeometry = region.getGeometry();
                if (regionGeometry.intersectsCoordinate(cellCenter)) {
                    this.setCellRegion(cell.getId(), region.getId());
                    assignedCount++;
                    break; // 每个细胞只能属于一个区域
                }
            }
        });

        return assignedCount;
    }



    /**
     * 批量更新 feature 的受控字段（严格白名单）
     * @param {import('ol/Feature').default} feature
     * @param {Partial<Record<typeof ShapeDrawController.#ALLOW_FEATURE_ATTRS[number], any>>} attrs
     */
    _setFeatureAttrs(feature, attrs = {}) {
        for (const key of Object.keys(attrs)) {
            if (!ShapeDrawController.#ALLOW_FEATURE_ATTRS.includes(key)) {
                throw new Error(`字段 "${key}" 不在允许列表 ${ShapeDrawController.#ALLOW_FEATURE_ATTRS} 中`);
            }
            if (attrs[key] !== undefined) {
                key === 'id' ? feature.setId(attrs[key]) : feature.set(key, attrs[key]);
            }
        }
        feature.changed();
    }

    _createCenterGeometry(geometry) {
        if (!geometry) return null;
        if (geometry.getInteriorPoint) return geometry.getInteriorPoint();
        const extent = geometry.getExtent?.();
        if (!extent) return null;
        return new Point([
            (extent[0] + extent[2]) / 2,
            (extent[1] + extent[3]) / 2,
        ]);
    }

    /* ===== 新增：外部批量添加轮廓 ===== */
    /**
     * 将后端返回的 GeoJSON FeatureCollection 一次性绘制到画布
     * @param {Object} geojson - 标准 GeoJSON FeatureCollection
     * @param {Object} [defaultProps] - 默认属性（会合并到每个 feature）
     */
    async addFeatures(geojson, defaultProps = {}, labels = [], regionId = -1) {
        if (!geojson || geojson.type !== 'FeatureCollection') {
            console.warn('[ShapeDrawController] 需要 FeatureCollection');
            return;
        }
        const rawFeatures = Array.isArray(geojson.features) ? geojson.features : [];
        if (!rawFeatures.length) return;

        const viewProj = this.map.getView().getProjection();
        const format = new GeoJSON({
            dataProjection: viewProj,
            featureProjection: viewProj
        });
        const startedAt = performance.now();
        const features = format.readFeatures(geojson);
        const nextLabels = [];
        const isRegionLayer = !this._isCellLayer();
        features.forEach((f, idx) => {
            f.getProperties() && Object.keys(defaultProps).forEach(k => {
                if (f.get(k) === undefined) f.set(k, defaultProps[k]);
            });

            // 获取当前要素的标签，如果没有则使用默认标签
            const rawLabel = Array.isArray(labels) ? (labels[idx] || 'cell') : (labels || 'cell');
            let labelName = rawLabel && typeof rawLabel === 'object'
                ? (rawLabel.labelName ?? rawLabel.label ?? rawLabel.name ?? 'cell')
                : rawLabel;
            const signalClass = normalizeSignalClass(
                rawLabel?.signalClass ??
                rawLabel?.className ??
                rawLabel?.class ??
                f.get('signalClass') ??
                f.get('className') ??
                f.get('class') ??
                labelName
            );
            if (signalClass) labelName = buildSignalLabel(signalClass);
            const featureId = f.getId() ?? nextId();
            ensureMinId(featureId);
            const submitted = f.get('submitted') !== undefined ? f.get('submitted') : false;
            const finalRegionId = regionId === null ? featureId : regionId;
            const shapeType = f.get('shapeType') === 'rectangle' ||
                Boolean(signalClass) ||
                this._isAxisAlignedRectangle(f.getGeometry())
                ? 'rectangle'
                : f.get('shapeType');
            if (this._isCellLayer()) {
                const centerGeometry = this._createCenterGeometry(f.getGeometry());
                if (centerGeometry) f.set('centerGeometry', centerGeometry, true);
            }

            f.setId(featureId);
            f.setProperties({
                id: featureId,
                label: labelName,
                ...(signalClass ? { signalClass } : {}),
                isSelected: true,
                isHovered: false,
                submitted,
                regionId: finalRegionId,
                ...(shapeType ? { shapeType } : {}),
            }, true);

            nextLabels.push(
                {
                    ...this._setLabel(labelName, true, featureId, false, submitted, finalRegionId),
                    ...(defaultProps.cellMode ? { cellMode: defaultProps.cellMode } : {}),
                    ...(signalClass ? { signalClass } : {}),
                }
            );
        });

        this.source.addFeatures(features);
        this.currentFeatureCount = this.source.getFeatures().length;
        this.store.dispatch(`${this.namespace}/addLabels`, nextLabels);
        this._syncPerformanceVisibility();
        this._refreshDisplayMode(true);
        console.info(
            `[ShapeDrawController] 批量添加 ${isRegionLayer ? '区域' : '细胞'}要素 ${features.length} 个，显示模式 ${this.currentCellDisplayMode}，耗时 ${Math.round(performance.now() - startedAt)}ms`
        );
    }

    /* =============== 核心：标签 + 落库 =============== */
    /**
     * 为单个要素生成 id、写属性、进 Vuex、入库
     * @param {Feature} feature  OpenLayers 要素
     * @param {string?} label    可选标签，不传则默认 'cell'
     * @param {any} regionId
     * @param {any} preferredId  还原时传入已保存 id，避免重新分配
     * @param {boolean|undefined} preferredSubmitted
     */
    _labelAndCommit(feature, label = 'cell', regionId = -1, preferredId = null, preferredSubmitted = undefined) {
        const currentId = feature.getId();
        const featureId = preferredId ?? (String(currentId || '').startsWith('preview-') ? nextId() : currentId) ?? nextId();
        const wasInSource = Boolean(this.source.getFeatureById(currentId));
        ensureMinId(featureId);
        const submitted = preferredSubmitted !== undefined
            ? preferredSubmitted
            : (feature.get('submitted') !== undefined ? feature.get('submitted') : false);

        // 如果是区域，regionId 是null, 我们设置为自身的ID
        // 如果是细胞，使用传入的regionId或默认值-1
        const finalRegionId = (regionId === null) ? featureId : regionId;
        this._setFeatureAttrs(feature, {
            id: featureId,
            label,
            isSelected: true,
            isHovered: false,
            submitted,
            regionId: finalRegionId,
        });
        if (!wasInSource && !this.source.getFeatureById(featureId)) {
            this.source.addFeature(feature);
        }
        this.currentFeatureCount = this.source.getFeatures().length;
        if (this._isCellLayer()) {
            const centerGeometry = this._createCenterGeometry(feature.getGeometry());
            if (centerGeometry) feature.set('centerGeometry', centerGeometry, true);
            this._refreshDisplayMode();
        }
        this.store.dispatch(`${this.namespace}/addLabel`,
            this._setLabel(label, true, featureId, false, submitted, finalRegionId));
    }
}
