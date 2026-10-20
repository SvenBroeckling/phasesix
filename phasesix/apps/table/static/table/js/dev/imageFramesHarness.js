// @ts-check

/**
 * Stand-in for the image frame registry (objects/imageFrames.js) until it lands: the thickness
 * and the layer as the rendering contract describes them (set 2 carries the id prefix for now).
 * Dropped once the real registry is merged.
 */

/** @param {number} width @param {number} height */
export function frameThickness(width, height) {
  return Math.min(128, Math.max(6, Math.round(0.07 * Math.min(width, height))));
}

/**
 * Put a frame's layer on an image element of `width` × `height` world px.
 * @param {HTMLElement} object
 * @param {{name: string, placement: string, render: (layer: HTMLElement, box: {width: number, height: number, thickness: number}) => void}} frame
 * @param {number} width
 * @param {number} height
 */
export function mountFrame(object, frame, width, height) {
  const thickness = frameThickness(width, height);
  const layer = document.createElement("div");
  layer.className = `table-image-frame if-${frame.name}`;
  layer.dataset.placement = frame.placement;
  layer.setAttribute("aria-hidden", "true");
  layer.style.setProperty("--if-w", `${width}px`);
  layer.style.setProperty("--if-h", `${height}px`);
  layer.style.setProperty("--if-t", `${thickness}px`);
  object.append(layer);
  frame.render(layer, { width, height, thickness });
  return layer;
}
