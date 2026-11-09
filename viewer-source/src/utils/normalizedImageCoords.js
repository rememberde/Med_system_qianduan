/**
 * Normalized [0,1] extent text aligned with MapViewer map coordinates:
 * bottom-left (minX, minY) → top-right (maxX, maxY), Y increases upward.
 */
export function formatNormalizedExtent(extent, imageBounds, precise = false) {
    if (!extent || !imageBounds) return '';
    const [imageMinX, imageMinY, imageMaxX, imageMaxY] = imageBounds;
    const imageWidth = imageMaxX - imageMinX;
    const imageHeight = imageMaxY - imageMinY;
    if (imageWidth <= 0 || imageHeight <= 0) return '';

    const clamp01 = (value) => Math.max(0, Math.min(1, value));
    const digits = precise ? 4 : 3;
    const formatter = (value) => clamp01(value).toFixed(digits);

    const xMin = (extent[0] - imageMinX) / imageWidth;
    const xMax = (extent[2] - imageMinX) / imageWidth;
    const yMin = (extent[1] - imageMinY) / imageHeight;
    const yMax = (extent[3] - imageMinY) / imageHeight;

    return `${formatter(xMin)},${formatter(yMin)} → ${formatter(xMax)},${formatter(yMax)}`;
}
