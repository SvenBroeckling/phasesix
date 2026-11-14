// @ts-check
import { battlemapAt, readGrid, toLocal } from "./grid.js";

/**
 * Fog of war on battlemaps, shared by the map overlay (`fogOverlay.js`) and the dev harness
 * (`OfflineSync`), which mirrors the server's `fog.py` and `operations.py`.
 *
 * - `data.fog` `{enabled, range, style}` holds a map's settings. `range` is in the grid's unit,
 *   missing means 6 cells; `style` is one of `FOG_STYLES`, missing means `plain`.
 * - The explored area is the server's: a mask of `cols × rows` samples over the map's local,
 *   unrotated frame (the long side has 256), sent as `fog` `{cols, rows, explored}` next to
 *   `data`, or null while nothing is explored. `explored` is the bitmask (row-major, 1 =
 *   explored, bit i in byte i >> 3 at position i & 7), zlib-compressed and base64-encoded.
 *   Sample (c, r) covers `[c * width / cols, (c + 1) * width / cols)` across, so a resized map
 *   stretches its mask.
 */

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").FogWire} FogWire */
/** @typedef {import("./grid.js").Grid} Grid */

/**
 * The looks of unexplored fog; the server checks the same ids (`FOG_STYLES`).
 * @type {readonly string[]}
 */
export const FOG_STYLES = ["plain", "fog", "clouds", "darkness", "stars", "parchment", "ink", "frost", "arcane", "static", "seachart", "deepwater"];
export const DEFAULT_FOG_STYLE = "plain";
/** Samples on the mask's longer side. */
export const MASK_SIDE = 256;
/** The reveal range of a map without one, in cells. */
export const DEFAULT_RANGE_CELLS = 6;
/** Largest reveal range, in the grid's unit (the server's limit). */
export const MAX_RANGE = 1000;

/**
 * A map's fog settings, completed.
 * @typedef {{enabled: boolean, range: number, style: string}} FogSettings
 */

/**
 * A decoded explored mask.
 * @typedef {{cols: number, rows: number, bits: Uint8Array}} FogMask
 */

/**
 * The validated fog settings of an object, or null when it has none. A missing or invalid
 * `range` is 6 cells of its grid, a missing or unknown `style` is `plain`.
 * @param {Record<string, any>} data  the object's `data` dict
 * @returns {FogSettings | null}
 */
export function readFog(data) {
  const raw = data && data.fog;
  if (!raw || typeof raw !== "object") return null;
  return {
    enabled: raw.enabled === true,
    range: validRange(raw.range) ? raw.range : DEFAULT_RANGE_CELLS * (readGrid(data)?.amount ?? 1),
    style: FOG_STYLES.includes(raw.style) ? raw.style : DEFAULT_FOG_STYLE,
  };
}

/**
 * Whether a value is a reveal range the server accepts.
 * @param {unknown} value
 * @returns {value is number}
 */
export function validRange(value) {
  return typeof value === "number" && Number.isFinite(value) && value > 0 && value <= MAX_RANGE;
}

/**
 * The reveal range in cells of the map's grid: `range / grid.amount`, 6 without a range
 * (`fog.range_cells`). A range "grows" when this grows, so a resize, which scales the grid,
 * reveals nothing.
 * @param {Record<string, any>} data  the map's `data` dict
 */
export function rangeCells(data) {
  const range = data?.fog?.range;
  return validRange(range) ? range / (readGrid(data)?.amount ?? 1) : DEFAULT_RANGE_CELLS;
}

/**
 * The reveal range of a battlemap (map layer, grid switched on) in world px, whether its fog is
 * on or not (`fog.range_px`; a reset reveals with it even while fog is off). Null for others.
 * @param {Pick<ObjectData, "layer" | "data">} map
 */
export function revealRangePx(map) {
  const grid = readGrid(map.data);
  return map.layer === "map" && grid?.enabled ? rangeCells(map.data) * grid.size : null;
}

/**
 * The fog a map hides with: its settings while fog is on and it is a battlemap (map layer,
 * grid switched on; `fog.is_active`), with its reveal range in cells and in world px. Null when
 * it hides nothing.
 * @param {Pick<ObjectData, "layer" | "data">} map
 * @returns {{fog: FogSettings, grid: Grid, cells: number, rangePx: number} | null}
 */
export function activeFog(map) {
  if (map.layer !== "map") return null;
  const grid = readGrid(map.data);
  if (!grid?.enabled) return null;
  const fog = readFog(map.data);
  if (!fog?.enabled) return null;
  const cells = rangeCells(map.data);
  return { fog, grid, cells, rangePx: cells * grid.size };
}

/**
 * Mask size for a map of this size: the long side has `MASK_SIDE` samples, the other side
 * rounded up, after rounding to 6 decimals like `fog.Mask.for_box`.
 * @param {number} width
 * @param {number} height
 * @returns {{cols: number, rows: number}}
 */
export function maskSize(width, height) {
  const long = Math.max(width, height);
  if (!(long > 0)) return { cols: 1, rows: 1 };
  const samples = (/** @type {number} */ side) => Math.max(1, Math.ceil(Math.round(((MASK_SIDE * side) / long) * 1e6) / 1e6));
  return { cols: samples(width), rows: samples(height) };
}

/**
 * A mask with nothing explored.
 * @param {{cols: number, rows: number}} size
 * @returns {FogMask}
 */
export function emptyMask({ cols, rows }) {
  return { cols, rows, bits: new Uint8Array(Math.ceil((cols * rows) / 8)) };
}

/**
 * @param {FogMask} mask
 * @param {number} c
 * @param {number} r
 */
export function isExplored(mask, c, r) {
  const i = r * mask.cols + c;
  return (mask.bits[i >> 3] & (1 << (i & 7))) !== 0;
}

/**
 * Whether the sample under a point of the map's local frame is explored; points off the map
 * are not.
 * @param {FogMask} mask
 * @param {number} width  the map's size now (the mask stretches with it)
 * @param {number} height
 * @param {number} x
 * @param {number} y
 */
export function exploredAt(mask, width, height, x, y) {
  if (!(x >= 0 && y >= 0 && x <= width && y <= height)) return false;
  const c = Math.min(mask.cols - 1, Math.floor((x * mask.cols) / width));
  const r = Math.min(mask.rows - 1, Math.floor((y * mask.rows) / height));
  return isExplored(mask, c, r);
}

/**
 * Explore every sample whose centre lies within `radius` of the segment from `a` to `b` (a
 * capsule; a == b is a circle), all in the map's local frame. Samples on the edge count, like
 * in `fog.Mask.reveal`.
 * @param {FogMask} mask
 * @param {number} width  the map's size
 * @param {number} height
 * @param {{x: number, y: number}} a
 * @param {{x: number, y: number}} b
 * @param {number} radius
 * @returns {boolean} whether a sample was newly explored
 */
export function revealCapsule(mask, width, height, a, b, radius) {
  const { cols, rows, bits } = mask;
  const sx = width / cols;
  const sy = height / rows;
  if (!(sx > 0 && sy > 0 && radius >= 0)) return false;
  const c0 = Math.max(0, Math.floor((Math.min(a.x, b.x) - radius) / sx));
  const c1 = Math.min(cols - 1, Math.floor((Math.max(a.x, b.x) + radius) / sx));
  const r0 = Math.max(0, Math.floor((Math.min(a.y, b.y) - radius) / sy));
  const r1 = Math.min(rows - 1, Math.floor((Math.max(a.y, b.y) + radius) / sy));
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const length2 = dx * dx + dy * dy;
  const radius2 = radius * radius;
  let changed = false;
  for (let r = r0; r <= r1; r++) {
    const py = (r + 0.5) * sy;
    for (let c = c0; c <= c1; c++) {
      const px = (c + 0.5) * sx;
      const t = length2 > 0 ? Math.min(1, Math.max(0, ((px - a.x) * dx + (py - a.y) * dy) / length2)) : 0;
      const ex = px - (a.x + t * dx);
      const ey = py - (a.y + t * dy);
      if (ex * ex + ey * ey > radius2) continue;
      const i = r * cols + c;
      const bit = 1 << (i & 7);
      if (bits[i >> 3] & bit) continue;
      bits[i >> 3] |= bit;
      changed = true;
    }
  }
  return changed;
}

/**
 * Whether a character is a player character. The server counts a character with a campaign
 * (`fog.PC_TOKENS`); NPCs (plot characters) have none. Clients see only `character_id`, so the
 * caller decides, e.g. from its token sources.
 * @typedef {(characterId: number) => boolean} IsPc
 */

/**
 * A player character's token (pets, NPCs and foes are none).
 * @param {Pick<ObjectData, "kind" | "character_id">} object
 * @param {IsPc} isPc
 */
export function isPcToken(object, isPc) {
  return object.kind === "token" && object.character_id != null && isPc(object.character_id);
}

/**
 * A token that explores the fog: a player character's token that is not hidden (`fog.reveals`).
 * @param {Pick<ObjectData, "kind" | "character_id" | "hidden">} object
 * @param {IsPc} isPc
 */
export function revealsFog(object, isPc) {
  return isPcToken(object, isPc) && !object.hidden;
}

/**
 * Whether the fog hides an object (the server's `fogged`): players don't know it already (no
 * map-layer object, no player character's or pet's token, no controllers), and its centre lies
 * on a battlemap with fog on (the topmost one there) at an unexplored sample.
 * @param {Iterable<ObjectData>} objects  the table
 * @param {ObjectData} object
 * @param {(mapId: string) => FogMask | null | undefined} maskOf  a fog map's explored mask
 * @param {IsPc} isPc
 */
export function isFogged(objects, object, maskOf, isPc) {
  // GM info is never fogged (fog.is_fogged): players never see it anyway.
  if (object.kind === "gminfo") return false;
  if (object.layer === "map" || object.character_foe_id != null || object.controlled_by.length > 0) return false;
  if (isPcToken(object, isPc)) return false;
  const x = object.x + object.width / 2;
  const y = object.y + object.height / 2;
  const found = battlemapAt(objects, x, y, (other) => other.id === object.id);
  if (!found || !activeFog(found.map)) return false;
  const mask = maskOf(found.map.id);
  if (!mask) return true;
  const local = toLocal(found.map, x, y);
  return !exploredAt(mask, found.map.width, found.map.height, local.x, local.y);
}

/**
 * The explored mask of the wire format.
 * @param {FogWire} wire
 * @returns {Promise<FogMask>}
 */
export async function decodeMask(wire) {
  const { cols, rows } = wire;
  if (!Number.isInteger(cols) || !Number.isInteger(rows) || cols < 1 || rows < 1 || cols * rows > 1 << 20) {
    throw new Error("bad fog mask size");
  }
  const compressed = fromBase64(wire.explored);
  const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream("deflate"));
  const raw = new Uint8Array(await new Response(stream).arrayBuffer());
  const length = Math.ceil((cols * rows) / 8);
  if (raw.length < length) throw new Error("fog mask too short");
  return { cols, rows, bits: raw.slice(0, length) };
}

/**
 * The wire format of a mask. It is a valid zlib stream of stored (uncompressed) blocks, made
 * synchronously so the dev harness answers in order; the server compresses for real.
 * @param {FogMask} mask
 * @returns {FogWire}
 */
export function encodeMask(mask) {
  return { cols: mask.cols, rows: mask.rows, explored: toBase64(zlibStored(mask.bits)) };
}

/** @param {Uint8Array} data */
function zlibStored(data) {
  const BLOCK = 0xffff;
  const blocks = Math.max(1, Math.ceil(data.length / BLOCK));
  const out = new Uint8Array(2 + blocks * 5 + data.length + 4);
  // CMF 0x78 (deflate, 32 KB window), FLG 0x01: no preset dictionary, fastest level.
  out[0] = 0x78;
  out[1] = 0x01;
  let at = 2;
  for (let block = 0; block < blocks; block++) {
    const start = block * BLOCK;
    const length = Math.min(BLOCK, data.length - start);
    out[at++] = block === blocks - 1 ? 1 : 0;
    out[at++] = length & 0xff;
    out[at++] = length >> 8;
    out[at++] = ~length & 0xff;
    out[at++] = (~length >> 8) & 0xff;
    out.set(data.subarray(start, start + length), at);
    at += length;
  }
  let a = 1;
  let b = 0;
  for (const byte of data) {
    a = (a + byte) % 65521;
    b = (b + a) % 65521;
  }
  const adler = ((b << 16) | a) >>> 0;
  out[at++] = adler >>> 24;
  out[at++] = (adler >>> 16) & 0xff;
  out[at++] = (adler >>> 8) & 0xff;
  out[at] = adler & 0xff;
  return out;
}

/** @param {string} text */
function fromBase64(text) {
  const binary = atob(text);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

/** @param {Uint8Array} bytes */
function toBase64(bytes) {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}
