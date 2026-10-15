// @ts-check
/**
 * Battlemap grid helpers. A grid lives in `data.grid` of an image object and is measured in the
 * object's own (unrotated) frame in world px, with the origin at the object's top left corner.
 */

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").Transform} Transform */

/**
 * @typedef {Object} Grid
 * @property {boolean} enabled
 * @property {number} size  cell size in world px
 * @property {number} offsetX  position of a grid line, 0 ≤ offset < size
 * @property {number} offsetY
 * @property {string} color  CSS hex colour
 * @property {number} opacity  0..1
 */

export const MIN_CELL = 8;

/** @returns {Grid} */
export function defaultGrid() {
  return { enabled: true, size: 64, offsetX: 0, offsetY: 0, color: "#000000", opacity: 0.4 };
}

/**
 * Validated grid of an object, or null when it has none.
 * @param {Record<string, any>} data  the object's `data` dict
 * @returns {Grid | null}
 */
export function readGrid(data) {
  const raw = data && data.grid;
  if (!raw || typeof raw !== "object") return null;
  const base = defaultGrid();
  const size = Math.max(MIN_CELL, finite(raw.size, base.size));
  return {
    enabled: raw.enabled !== false,
    size,
    offsetX: mod(finite(raw.offsetX, 0), size),
    offsetY: mod(finite(raw.offsetY, 0), size),
    color: /^#[0-9a-f]{6}$/i.test(raw.color) ? raw.color : base.color,
    opacity: Math.min(1, Math.max(0, finite(raw.opacity, base.opacity))),
  };
}

/**
 * Grid scaled along with its object, so it stays aligned with the map image after a resize.
 * @param {Grid} grid
 * @param {number} scaleX
 * @param {number} scaleY
 * @returns {Grid}
 */
export function scaleGrid(grid, scaleX, scaleY) {
  const size = Math.max(MIN_CELL, round(grid.size * Math.sqrt(scaleX * scaleY)));
  return {
    ...grid,
    size,
    offsetX: round(mod(grid.offsetX * scaleX, size)),
    offsetY: round(mod(grid.offsetY * scaleY, size)),
  };
}

/**
 * World point → the object's local frame (unrotated, origin top left).
 * @param {Transform} box
 * @param {number} x
 * @param {number} y
 */
export function toLocal(box, x, y) {
  const angle = (-box.rotation * Math.PI) / 180;
  const dx = x - (box.x + box.width / 2);
  const dy = y - (box.y + box.height / 2);
  return {
    x: dx * Math.cos(angle) - dy * Math.sin(angle) + box.width / 2,
    y: dx * Math.sin(angle) + dy * Math.cos(angle) + box.height / 2,
  };
}

/**
 * The object's local frame → world point.
 * @param {Transform} box
 * @param {number} x
 * @param {number} y
 */
export function toWorld(box, x, y) {
  const angle = (box.rotation * Math.PI) / 180;
  const dx = x - box.width / 2;
  const dy = y - box.height / 2;
  return {
    x: box.x + box.width / 2 + dx * Math.cos(angle) - dy * Math.sin(angle),
    y: box.y + box.height / 2 + dx * Math.sin(angle) + dy * Math.cos(angle),
  };
}

/**
 * Whether a world point lies on the object.
 * @param {Transform} box
 * @param {number} x
 * @param {number} y
 */
export function contains(box, x, y) {
  const local = toLocal(box, x, y);
  return local.x >= 0 && local.y >= 0 && local.x <= box.width && local.y <= box.height;
}

/**
 * Snap a transform to a map's grid: objects about one cell or larger align their edges with grid
 * lines, smaller ones are centred in a cell.
 * @param {Transform} map
 * @param {Grid} grid
 * @param {Transform} box
 * @returns {{x: number, y: number}}
 */
export function snapPosition(map, grid, box) {
  const center = toLocal(map, box.x + box.width / 2, box.y + box.height / 2);
  const { size, offsetX, offsetY } = grid;
  const snap = (/** @type {number} */ c, /** @type {number} */ extent, /** @type {number} */ offset) =>
    extent >= size * 0.75
      ? Math.round((c - extent / 2 - offset) / size) * size + offset + extent / 2
      : Math.floor((c - offset) / size) * size + offset + size / 2;
  const snapped = toWorld(map, snap(center.x, box.width, offsetX), snap(center.y, box.height, offsetY));
  return { x: round(snapped.x - box.width / 2), y: round(snapped.y - box.height / 2) };
}

/**
 * @param {number} value
 * @param {number} size
 */
export function mod(value, size) {
  return ((value % size) + size) % size;
}

/** @param {number} value */
function round(value) {
  return Math.round(value * 100) / 100;
}

/**
 * @param {unknown} value
 * @param {number} fallback
 */
function finite(value, fallback) {
  const number = Number(value);
  return Number.isFinite(number) ? number : fallback;
}
