// @ts-check
import { cleanNodes } from "./pathData.js";
import { roundNodes, scaleNodes } from "./pathGeometry.js";
import { clampEffectBox } from "./markerSize.js";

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
 * @property {Unit} unit  unit of the distance per cell
 * @property {number} amount  distance per cell, > 0
 * @property {boolean} snap  objects moved onto the map snap to its cells
 */

/** @typedef {"m" | "ft"} Unit */

/**
 * The table's settings for new battlemaps (`table.grid_defaults`).
 * @typedef {{size: number, color: string, opacity: number, unit: Unit, amount: number}} GridDefaults
 */

export const MIN_CELL = 8;
/** Units of the distance per cell. */
export const UNITS = /** @type {Unit[]} */ (["m", "ft"]);
const MAX_AMOUNT = 1000;

/** @type {GridDefaults} */
const BUILT_IN = { size: 64, color: "#000000", opacity: 0.4, unit: "m", amount: 1 };

/**
 * A new, enabled grid, from the table's defaults for new battlemaps when given.
 * @param {Partial<GridDefaults> | null} [defaults]
 * @returns {Grid}
 */
export function defaultGrid(defaults) {
  const base = readGrid({ grid: { ...BUILT_IN, ...(defaults || {}), enabled: true, offsetX: 0, offsetY: 0 } });
  return /** @type {Grid} */ (base);
}

/**
 * Validated defaults for new battlemaps; missing or bad values fall back to the built-in ones.
 * @param {any} value
 * @returns {GridDefaults}
 */
export function readGridDefaults(value) {
  const { size, color, opacity, unit, amount } = /** @type {Grid} */ (readGrid({ grid: { ...BUILT_IN, ...(value || {}) } }));
  return { size, color, opacity, unit, amount };
}

/**
 * Validated grid of an object, or null when it has none.
 * @param {Record<string, any>} data  the object's `data` dict
 * @returns {Grid | null}
 */
export function readGrid(data) {
  const raw = data && data.grid;
  if (!raw || typeof raw !== "object") return null;
  const base = BUILT_IN;
  const size = Math.max(MIN_CELL, finite(raw.size, base.size));
  const amount = finite(raw.amount, base.amount);
  return {
    enabled: raw.enabled !== false,
    size,
    offsetX: mod(finite(raw.offsetX, 0), size),
    offsetY: mod(finite(raw.offsetY, 0), size),
    color: /^#[0-9a-f]{6}$/i.test(raw.color) ? raw.color : base.color,
    opacity: Math.min(1, Math.max(0, finite(raw.opacity, base.opacity))),
    // Existing maps without a measurement count as 1 m per cell.
    unit: UNITS.includes(raw.unit) ? raw.unit : base.unit,
    amount: amount > 0 ? Math.min(MAX_AMOUNT, round(amount)) : base.amount,
    // Maps from before the switch snap.
    snap: raw.snap !== false,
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
 * Snapped position for a moved object landing on `box`: the grid of the topmost battlemap under
 * its centre, unless that map's `grid.snap` is off (then nothing snaps there, whatever lies
 * below). The map decides for everyone at the table. Objects on the map layer and battlemaps
 * themselves never snap.
 * @param {Iterable<ObjectData>} objects
 * @param {ObjectData} object  the moved object
 * @param {Transform} box  where it lands
 * @returns {{x: number, y: number} | null}
 */
export function snapMove(objects, object, box) {
  if (object.layer === "map" || readGrid(object.data)) return null;
  const centreX = box.x + box.width / 2;
  const centreY = box.y + box.height / 2;
  const found = battlemapAt(objects, centreX, centreY, (other) => other.id === object.id);
  return found?.grid.snap ? snapPosition(found.map, found.grid, box) : null;
}

/**
 * The centre of a new token dropped at a world point onto a battlemap that snaps: the server
 * makes it one cell of that map (`protocol.grid_cell_at`), so it snaps like a moved token of
 * that size, into the cell under the point. Null when the point is on no battlemap, the map
 * there does not snap, or that cell's centre lies off the map (the token would get another
 * size there).
 * @param {Iterable<ObjectData>} objects
 * @param {{x: number, y: number}} at  the drop point
 * @returns {{x: number, y: number} | null}
 */
export function snapDrop(objects, at) {
  const all = [...objects];
  const found = battlemapAt(all, at.x, at.y);
  if (!found?.grid.snap) return null;
  const size = found.grid.size;
  const box = { x: at.x - size / 2, y: at.y - size / 2, width: size, height: size, rotation: 0 };
  const snapped = snapPosition(found.map, found.grid, box);
  const centre = { x: snapped.x + size / 2, y: snapped.y + size / 2 };
  return battlemapAt(all, centre.x, centre.y)?.map.id === found.map.id ? centre : null;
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

/** Kinds a battlemap carries along; paths only when they lie completely on it. */
const CARRIED_KINDS = new Set(["token", "measure", "prop", "path", "marker"]);

/**
 * Whether a battlemap carries the object like a measure: never rounded to cells, scaled by the
 * grid's size on a map resize so it keeps its metres. Measures, 3D props, paths and markers (an
 * effect scales with the map; a position marker keeps its size, see `carriedPatch`).
 * @param {{kind: string}} object
 */
export function carriedLikeMeasure(object) {
  return object.kind === "measure" || object.kind === "prop" || object.kind === "path" || object.kind === "marker";
}

/**
 * Whether the object is a position marker: fixed size, upright, carried without turning.
 * @param {{kind: string, data?: Record<string, any>}} object
 */
export function isPositionMarker(object) {
  return object.kind === "marker" && object.data?.group !== "effect";
}

/**
 * The battlemap holding a whole box (all four corners of the rotated box), by the battlemap
 * rule: the topmost gridded map-layer object. A path rides along with a map only when it lies
 * completely on it; its box is fitted to the curve. The server's `protocol.battlemap_under_box`.
 * @param {Iterable<ObjectData>} objects
 * @param {Transform} box
 * @param {(object: ObjectData) => boolean} [skip]
 * @returns {{map: ObjectData, grid: Grid} | null}
 */
export function battlemapUnderBox(objects, box, skip) {
  const corners = [
    [0, 0],
    [box.width, 0],
    [0, box.height],
    [box.width, box.height],
  ].map(([x, y]) => toWorld(box, x, y));
  /** @type {{map: ObjectData, grid: Grid} | null} */
  let found = null;
  for (const object of objects) {
    if (object.layer !== "map" || (found && object.z <= found.map.z) || skip?.(object)) continue;
    const grid = readGrid(object.data);
    if (grid && grid.enabled && corners.every((corner) => contains(object, corner.x, corner.y))) found = { map: object, grid };
  }
  return found;
}

/**
 * The patch that carries an object along with its battlemap: its box (`carriedTokenBox`), and
 * for a path whose size changes its nodes scaled along (they are box-local px).
 * @param {Transform & {kind: string, locked: boolean, data: Record<string, any>}} object  as it was
 * @param {Transform & {data: Record<string, any>}} before  the map before the change
 * @param {Transform & {data: Record<string, any>}} after  the map after the change
 * @returns {Transform & {data?: {nodes: import("./pathData.js").PathNode[]}}}
 */
export function carriedPatch(object, before, after) {
  const position = isPositionMarker(object);
  let box = carriedTokenBox(object, before, after, {
    locked: object.locked || position, measure: carriedLikeMeasure(object), turn: !position,
  });
  // A map scaled a lot keeps its effects within their bounds (the server's `carry_tokens_on`).
  if (object.kind === "marker" && !position) box = clampEffectBox(box);
  if (object.kind !== "path" || (box.width === object.width && box.height === object.height)) return box;
  const nodes = roundNodes(scaleNodes(cleanNodes(object.data.nodes), box.width / object.width, box.height / object.height));
  return { ...box, data: { nodes } };
}

/**
 * Whether a carried object stays as it is when only the map's grid changed (no box change):
 * locked tokens, and measures and props, which are never rescaled by a grid change alone.
 * @param {ObjectData} object
 */
export function keptOnGridChange(object) {
  return object.locked || carriedLikeMeasure(object);
}

/** Largest absolute coordinate the server keeps. */
const MAX_COORDINATE = 1e6;

/**
 * Whether a change of a map-layer object carries the tokens on it (the server's rule): its new
 * grid is enabled and its box (x, y, width, height, rotation) or its grid size changed, which
 * includes switching the grid on. Offset, colour or opacity alone, or switching it off, carry
 * nothing.
 * @param {Transform & {layer: string, data: Record<string, any>}} before
 * @param {Transform & {layer: string, data: Record<string, any>}} after
 * @returns {{box: boolean, grid: boolean} | null}  what changed, or null when nothing is carried
 */
export function carryChange(before, after) {
  if (after.layer !== "map") return null;
  const to = readGrid(after.data);
  if (!to?.enabled) return null;
  const from = readGrid(before.data);
  const box = /** @type {(keyof Transform)[]} */ (["x", "y", "width", "height", "rotation"]).some(
    (key) => before[key] !== after[key],
  );
  const grid = (from?.enabled ? from.size : null) !== to.size;
  return box || grid ? { box, grid } : null;
}

/**
 * The tokens, measures, props and paths a map carries: those whose battlemap under their centre
 * is this map (for a path: the battlemap under its whole box, see `battlemapUnderBox`), judged
 * with the map's old state and the map counted as gridded even if its grid was off.
 * @param {Iterable<ObjectData>} objects  the table, with the map in its old state
 * @param {ObjectData} map  the map before the change
 * @returns {ObjectData[]}
 */
export function tokensOn(objects, map) {
  const gridded = { ...map, data: { ...map.data, grid: { ...(readGrid(map.data) || defaultGrid()), enabled: true } } };
  const all = [...objects].map((object) => (object.id === map.id ? gridded : object));
  return all.filter((token) => {
    if (!CARRIED_KINDS.has(token.kind)) return false;
    const skip = (/** @type {ObjectData} */ other) => other.id === token.id;
    const on =
      token.kind === "path"
        ? battlemapUnderBox(all, token, skip)
        : battlemapAt(all, token.x + token.width / 2, token.y + token.height / 2, skip);
    return on?.map.id === map.id;
  });
}

/**
 * A token carried along with its battlemap (the server's `protocol.carried_token_box`). Its
 * centre keeps its place in the grid, measured in the map's local frame: `cellpos = (centre -
 * offset) / size` on the old grid, `centre' = offset' + cellpos * size'` on the new one; without
 * an old enabled grid it keeps its relative place on the map instead. So a move translates it and
 * a rotation turns it around the map, adding the map's rotation to its own. Only when the grid
 * size changed does an unlocked token take the new grid (`scaledTokenBox`) and stay inside the
 * map's box (a bigger grid has fewer cells); otherwise, and for locked tokens, its size stays.
 * A measure (`measure: true`) is scaled by new size / old size instead, never rounded to cells
 * or clamped, so it keeps the distance it measures; a locked one keeps its size. Without `turn`
 * it keeps its own rotation (a position marker stands upright).
 * @param {Transform} token
 * @param {Transform & {data: Record<string, any>}} before  the map before the change
 * @param {Transform & {data: Record<string, any>}} after  the map after the change
 * @param {{locked?: boolean, measure?: boolean, turn?: boolean}} [options]
 * @returns {{x: number, y: number, width: number, height: number, rotation: number}}
 */
export function carriedTokenBox(token, before, after, { locked = false, measure = false, turn = true } = {}) {
  const from = readGrid(before.data);
  const to = /** @type {Grid} */ (readGrid(after.data));
  const fromSize = from?.enabled ? from.size : null;
  let local = toLocal(before, token.x + token.width / 2, token.y + token.height / 2);
  if (from?.enabled) {
    local = {
      x: to.offsetX + ((local.x - from.offsetX) / from.size) * to.size,
      y: to.offsetY + ((local.y - from.offsetY) / from.size) * to.size,
    };
  } else {
    local = { x: (local.x * after.width) / before.width, y: (local.y * after.height) / before.height };
  }
  let { width, height } = token;
  if (measure) {
    if (!locked && fromSize && fromSize !== to.size) {
      width = round((width * to.size) / fromSize);
      height = round((height * to.size) / fromSize);
    }
  } else if (!locked && fromSize !== to.size) {
    ({ width, height } = scaledTokenBox(token, fromSize, to.size));
    const inside = (/** @type {number} */ c, /** @type {number} */ extent, /** @type {number} */ size) => {
      const half = Math.min(extent, size) / 2;
      return Math.max(half, Math.min(c, size - half));
    };
    local = { x: inside(local.x, width, after.width), y: inside(local.y, height, after.height) };
  }
  const centre = toWorld(after, local.x, local.y);
  const clamp = (/** @type {number} */ v) => Math.max(-MAX_COORDINATE, Math.min(MAX_COORDINATE, v));
  return {
    x: round(clamp(centre.x - width / 2)),
    y: round(clamp(centre.y - height / 2)),
    width,
    height,
    rotation: mod(round(token.rotation + (turn ? after.rotation - before.rotation : 0)), 360),
  };
}

/**
 * The scale of the battlemap under a world point: how far one world px is in its units, or null
 * when there is no gridded map there.
 * @param {Iterable<ObjectData>} objects
 * @param {{x: number, y: number}} at
 * @returns {{perPixel: number, unit: Unit} | null}
 */
export function distanceScale(objects, at) {
  const found = battlemapAt(objects, at.x, at.y);
  return found ? { perPixel: found.grid.amount / found.grid.size, unit: found.grid.unit } : null;
}

/**
 * Straight distance between two world points in the units of the battlemap under `from`
 * (`pixels / size * amount`), or null without a gridded map there.
 * @param {Iterable<ObjectData>} objects
 * @param {{x: number, y: number}} from
 * @param {{x: number, y: number}} to
 * @returns {{value: number, unit: Unit} | null}
 */
export function measureDistance(objects, from, to) {
  const scale = distanceScale(objects, from);
  return scale ? { value: Math.hypot(to.x - from.x, to.y - from.y) * scale.perPixel, unit: scale.unit } : null;
}

/**
 * A distance for labels: one decimal at most, in the page's language ("4,5 m" in German).
 * @param {number} value
 * @param {Unit} unit
 */
export function formatDistance(value, unit) {
  return `${formatNumber(value)} ${unit}`;
}

/**
 * A number with at most one decimal, in the page's language.
 * @param {number} value
 */
export function formatNumber(value) {
  const lang = typeof document !== "undefined" ? document.documentElement.lang || undefined : undefined;
  return new Intl.NumberFormat(lang, { maximumFractionDigits: 1 }).format(value);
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
