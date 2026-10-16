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
 * The battlemap under a world point: the topmost (highest z, first in order on a tie) object of
 * the map layer with an enabled grid whose bounds contain the point. The server's
 * `protocol.grid_cell_at` uses the same rule.
 * @param {Iterable<ObjectData>} objects
 * @param {number} x
 * @param {number} y
 * @param {(object: ObjectData) => boolean} [skip]  objects that do not count
 * @returns {{map: ObjectData, grid: Grid} | null}
 */
export function battlemapAt(objects, x, y, skip) {
  /** @type {{map: ObjectData, grid: Grid} | null} */
  let found = null;
  for (const object of objects) {
    if (object.layer !== "map" || (found && object.z <= found.map.z) || skip?.(object)) continue;
    const grid = readGrid(object.data);
    if (grid && grid.enabled && contains(object, x, y)) found = { map: object, grid };
  }
  return found;
}

/**
 * A token's box on another grid: it keeps its number of cells across, `n = max(1, round(width /
 * from))` (1 without a grid), becomes `n` cells of the new grid wide, keeps its aspect ratio and
 * its centre. The server's grid-change rescale uses the same rule.
 * @param {Transform} box
 * @param {number | null} from  cell size of the grid the token comes from, null for none
 * @param {number} to  cell size of the new grid
 * @returns {{x: number, y: number, width: number, height: number}}
 */
export function scaledTokenBox(box, from, to) {
  const cells = from ? Math.max(1, Math.round(box.width / from)) : 1;
  const width = cells * to;
  const height = box.width > 0 ? (box.height * width) / box.width : width;
  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  return { x: round(cx - width / 2), y: round(cy - height / 2), width: round(width), height: round(height) };
}

/**
 * A token's box after the grid or the box of its battlemap changed (the server's
 * `protocol.carried_token_box`): it keeps its cell count (`scaledTokenBox`) and its place in the
 * grid, measured in the map's local frame: `cellpos = (centre - offset) / size` on the old grid,
 * `centre' = offset' + cellpos * size'` on the new one. Without an old enabled grid the centre
 * keeps its relative place on the map instead. A token whose cell no longer lies on the map (the
 * grid grew) is kept inside the map's box.
 * @param {Transform} token
 * @param {Transform & {data: Record<string, any>}} before  the map before the change
 * @param {Transform & {data: Record<string, any>}} after  the map after the change
 * @returns {{x: number, y: number, width: number, height: number}}
 */
export function carriedTokenBox(token, before, after) {
  const from = readGrid(before.data);
  const to = /** @type {Grid} */ (readGrid(after.data));
  let local = toLocal(before, token.x + token.width / 2, token.y + token.height / 2);
  if (from?.enabled) {
    local = {
      x: to.offsetX + ((local.x - from.offsetX) / from.size) * to.size,
      y: to.offsetY + ((local.y - from.offsetY) / from.size) * to.size,
    };
  } else {
    local = { x: (local.x * after.width) / before.width, y: (local.y * after.height) / before.height };
  }
  const { width, height } = scaledTokenBox(token, from?.enabled ? from.size : null, to.size);
  // A bigger grid has fewer cells: tokens beyond them stay on the map's edge.
  const inside = (/** @type {number} */ c, /** @type {number} */ extent, /** @type {number} */ size) => {
    const half = Math.min(extent, size) / 2;
    return Math.max(half, Math.min(c, size - half));
  };
  const centre = toWorld(after, inside(local.x, width, after.width), inside(local.y, height, after.height));
  return { x: round(centre.x - width / 2), y: round(centre.y - height / 2), width, height };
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
