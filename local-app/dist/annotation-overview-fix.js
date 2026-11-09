/* Source-synchronized large-annotation display fix, 20261017. No annotation data is removed. */
(function () {
    const patched = new WeakSet();
    function patch(controller) {
        if (!controller || patched.has(controller) || !controller._isCellLayer?.()) return;
        patched.add(controller);
        // A future source build already contains this fix.
        if (controller.contourDetailVersion === 3) return;
        controller.renderRealContoursOnly = true;
        controller.contourDetailVersion = 3;
        controller.displayGeometryCache = new WeakMap();
        controller.summaryHighlightIds = new Set();
        controller.summaryHighlightFrame = null;
        controller._getCellDisplayMode = function _getCellDisplayMode() {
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
    };
        controller._refreshDisplayMode = function _refreshDisplayMode(forceModifyRefresh = false) {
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
    };
        controller._getDisplayGeometry = function _getDisplayGeometry(feature) {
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
    };
        controller._createMainLayerStyle = function _createMainLayerStyle() {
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
    };
        controller._getModifyFeatureCollection = function _getModifyFeatureCollection(featureCount) {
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
    };
        controller.highlightByIds = function highlightByIds(ids = [], highlight) {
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
    };
        controller.setSummaryHighlight = function setSummaryHighlight(ids = []) {
        const next = new Set(Array.isArray(ids) ? ids.map(String) : []);
        const previous = this.summaryHighlightIds;
        if (previous?.size === next.size && [...next].every(id => previous.has(id))) return;
        this.summaryHighlightIds = next;
        this._requestSummaryHighlightRender();
    };
        controller._requestSummaryHighlightRender = function _requestSummaryHighlightRender() {
        if (this.summaryHighlightFrame != null) return;
        const render = () => {
            this.summaryHighlightFrame = null;
            this.layer?.changed?.();
        };
        this.summaryHighlightFrame = typeof requestAnimationFrame === 'function'
            ? requestAnimationFrame(render)
            : window.setTimeout(render, 16);
    };

        function finish(previousMode) {
            controller.currentFeatureCount = controller.source.getFeatures().length;
            controller.currentCellDisplayMode = previousMode;
            controller._syncPerformanceVisibility();
            controller._refreshDisplayMode(true);
        }
        for (const name of ['addFeatures', 'restoreSavedFeatures']) {
            const original = controller[name];
            if (typeof original !== 'function') continue;
            controller[name] = function (...args) {
                const previousMode = this.currentCellDisplayMode;
                const result = original.apply(this, args);
                if (result && typeof result.then === 'function') {
                    return result.then(value => { finish(previousMode); return value; });
                }
                finish(previousMode);
                return result;
            };
        }
        const pointerMove = controller._boundPointerMove;
        if (pointerMove) {
            const guarded = event => {
                if (controller._isHeavyCellLayer() && controller.currentCellDisplayMode !== 'full') return;
                return pointerMove(event);
            };
            controller.map.un('pointermove', pointerMove);
            controller.map.on('pointermove', guarded);
            controller._boundPointerMove = guarded;
        }
        controller.currentFeatureCount = controller.source.getFeatures().length;
        controller.layer.setStyle(controller._createMainLayerStyle());
        controller._refreshDisplayMode(true);
        if (controller.draw && controller.currentCellDisplayMode !== 'full') controller._createModifyInteraction();
    }
    function attach() {
        const store = window.__vuex_store__;
        if (!store) { window.setTimeout(attach, 50); return; }
        const sync = (_mutation, state = store.state) => patch(state?.drawShape?.shapeDrawController);
        store.subscribe(sync);
        sync(null, store.state);
    }
    attach();
})();
