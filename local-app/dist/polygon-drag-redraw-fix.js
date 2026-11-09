(function () {
    const patchedControllers = new WeakSet();
    const attachedInteractions = new WeakSet();
    const guardedHoverControllers = new WeakSet();
    const activeDragControllers = new WeakSet();
    const previousLayerSettings = new WeakMap();

    function setLayerInteracting(layer, enabled) {
        if (!layer) return;

        if (enabled) {
            if (!previousLayerSettings.has(layer)) {
                previousLayerSettings.set(
                    layer,
                    layer.getUpdateWhileInteracting?.() ?? layer.updateWhileInteracting_ ?? false
                );
            }
            layer.updateWhileInteracting_ = true;
        } else {
            const previous = previousLayerSettings.get(layer) ?? false;
            layer.updateWhileInteracting_ = previous;
            previousLayerSettings.delete(layer);
        }

        layer.changed?.();
    }

    function guardHoverDuringDrag(controller) {
        if (guardedHoverControllers.has(controller)) return;

        const map = controller.map;
        const viewport = map?.getViewport?.();
        if (!map?.on || !map?.un || !viewport || !controller._boundPointerMove || !controller._boundPointerLeave) return;

        const pointerMove = controller._boundPointerMove;
        const pointerLeave = controller._boundPointerLeave;
        const guardedPointerMove = (event) => {
            if (!activeDragControllers.has(controller)) pointerMove(event);
        };
        const guardedPointerLeave = (event) => {
            if (!activeDragControllers.has(controller)) pointerLeave(event);
        };

        map.un("pointermove", pointerMove);
        map.on("pointermove", guardedPointerMove);
        viewport.removeEventListener("pointerleave", pointerLeave);
        viewport.addEventListener("pointerleave", guardedPointerLeave);
        controller._boundPointerMove = guardedPointerMove;
        controller._boundPointerLeave = guardedPointerLeave;
        guardedHoverControllers.add(controller);
    }

    function attachModifyEvents(controller) {
        const modify = controller?.modify;
        if (!modify || typeof modify.on !== "function" || attachedInteractions.has(modify)) return;

        activeDragControllers.delete(controller);
        attachedInteractions.add(modify);
        modify.on("modifystart", () => setLayerInteracting(controller.layer, true));
        modify.on("modifyend", () => setLayerInteracting(controller.layer, false));

        if (typeof modify.handleDownEvent === "function") {
            const handleDownEvent = modify.handleDownEvent;
            modify.handleDownEvent = function (event) {
                const grabbed = handleDownEvent.call(this, event);
                if (grabbed) activeDragControllers.add(controller);
                return grabbed;
            };
        }

        if (typeof modify.handleUpEvent === "function") {
            const handleUpEvent = modify.handleUpEvent;
            modify.handleUpEvent = function (event) {
                const wasDragging = activeDragControllers.has(controller);
                try {
                    // Apply the release position if a fast move missed its last drag event.
                    if (wasDragging && this.featuresBeingModified_ && this.dragSegments_?.length && Array.isArray(event?.coordinate)) {
                        this.handleDragEvent(event);
                    }
                    return handleUpEvent.call(this, event);
                } finally {
                    activeDragControllers.delete(controller);
                    if (wasDragging) controller._clearHoveredFeature?.();
                }
            };
        }
    }

    function syncWindowLevelFilter(state) {
        const filter = state?.filter;
        const mapViewer = filter?.mapViewer;
        if (!filter || !mapViewer) return;

        try {
            // The viewer can finish its async initialization after the user has
            // already changed the W/L scope. Replay the current store values
            // when it is registered so that first change is not lost.
            mapViewer.setWindowLevelFilterParams?.(
                filter.window,
                filter.level,
                filter.red,
                filter.green,
                filter.blue
            );
            mapViewer.setWindowLevelFilterEnabled?.(Boolean(filter.enabled));
        } catch (error) {
            console.warn("[W/L filter] Failed to sync state to map viewer:", error);
        }
    }

    function getNextRegionDefaultName(controller) {
        const usedNames = new Set();
        const addName = (value) => {
            const name = String(value ?? "").trim().toLocaleLowerCase();
            if (name) usedNames.add(name);
        };

        (controller.getAllRegions?.() || []).forEach((feature) => addName(feature?.get?.("label")));
        (controller.store?.getters?.["areaLabel/getLabels"] || []).forEach((label) => {
            addName(label?.labelName || label?.label);
        });

        let name = "region";
        let suffix = 1;
        while (usedNames.has(name.toLocaleLowerCase())) name = `region${suffix++}`;
        return name;
    }

    function patchController(controller) {
        if (!controller) return;

        if (!patchedControllers.has(controller)) {
            const createModifyInteraction = controller._createModifyInteraction;
            if (typeof createModifyInteraction !== "function") return;

            guardHoverDuringDrag(controller);

            if (controller.namespace?.includes?.("area") && typeof controller._askLabel === "function") {
                const askLabel = controller._askLabel;
                controller._askLabel = function (...args) {
                    const dialog = this.labelDialog;
                    if (typeof dialog?.show !== "function") return askLabel.apply(this, args);

                    const originalShow = dialog.show;
                    const defaultLabel = getNextRegionDefaultName(this);
                    dialog.show = function (options, ...showArgs) {
                        return originalShow.call(this, { ...options, defaultLabel }, ...showArgs);
                    };
                    try {
                        // _askLabel calls show() synchronously before awaiting its result.
                        return askLabel.apply(this, args);
                    } finally {
                        dialog.show = originalShow;
                    }
                };
            }

            controller._createModifyInteraction = function (...args) {
                const result = createModifyInteraction.apply(this, args);
                attachModifyEvents(this);
                return result;
            };
            patchedControllers.add(controller);
        }

        // The interaction may have been created before this compatibility script ran.
        attachModifyEvents(controller);
    }

    function enableLiveContourRedraw() {
        const store = window.__vuex_store__;
        if (!store) {
            window.setTimeout(enableLiveContourRedraw, 50);
            return;
        }

        const syncShapeControllers = (_mutation, state = store.state) => {
            // Cell/label outlines (drawShape) and user-drawn regions (areaShape) are
            // separate OpenLayers layers, so both need live redraw during vertex edits.
            patchController(state?.drawShape?.shapeDrawController);
            patchController(state?.areaShape?.shapeDrawController);

            if (!_mutation || _mutation.type === "filter/SET_MAP_VIEWER") {
                syncWindowLevelFilter(state);
            }
        };

        store.subscribe(syncShapeControllers);
        syncShapeControllers(null, store.state);
    }

    enableLiveContourRedraw();
})();
