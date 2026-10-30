// @ts-check
import { decodeMask, isExplored, maskSize } from "./fog.js";

/** @typedef {import("../types.js").FogWire} FogWire */
/** @typedef {import("./fog.js").FogMask} FogMask */

/**
 * Colours of the table's theme a fill paints with, read from the fog layer's CSS.
 * @typedef {{fog: string, black: string}} FogColors  `fog`: the `--table-fog-rgb` triple,
 *   `black`: `--table-black-rgb`, both as "r, g, b"
 */

/**
 * The look of unexplored fog in one style. `paint` covers the whole canvas opaquely; the overlay
 * then cuts the explored area out of it.
 * @typedef {Object} FogFill
 * @property {(ctx: CanvasRenderingContext2D, width: number, height: number, colors: FogColors) => void} paint
 */

/**
 * The fills by style. Only `plain` exists so far; every other style shows as `plain`.
 * @type {Record<string, FogFill>}
 */
const FILLS = {
  plain: {
    // The theme's panel colour darkened, like `.table-fog` before its first drawing.
    paint(ctx, width, height, { fog, black }) {
      ctx.fillStyle = `rgb(${fog})`;
      ctx.fillRect(0, 0, width, height);
      ctx.fillStyle = `rgba(${black}, 0.38)`;
      ctx.fillRect(0, 0, width, height);
    },
  },
};

/**
 * @param {string} style
 * @returns {FogFill}
 */
export function fogFill(style) {
  return FILLS[style] || FILLS.plain;
}

/** The soft edge, as a share of a grid cell, and its limits in mask samples. */
const FEATHER_CELLS = 0.5;
const MIN_FEATHER = 1.5;
const MAX_FEATHER = 8;
/** Frames to wait for the layer to join the page before giving up on a drawing. */
const CONNECT_FRAMES = 30;

/**
 * What the overlay shows.
 * @typedef {Object} FogView
 * @property {FogWire | null} wire  the explored area, null while nothing is explored
 * @property {string} style
 * @property {number} width  the map's size in world px
 * @property {number} height
 * @property {number} cell  its grid's cell size in world px
 */

/**
 * The fog of war layer of one battlemap, inside the map's element (above the image, its effect
 * and its grid, below its frame), so it pans, zooms and turns with the map for free. It is a
 * canvas of one pixel per mask sample: the style's fill with the explored area cut out, the edge
 * softened once per change. The browser scales it up smoothly, so nothing is drawn per camera
 * frame or zoom step. Until the first drawing, the layer's CSS background covers the whole map.
 */
export class FogOverlay {
  constructor() {
    this.element = document.createElement("div");
    this.element.className = "table-fog";
    this.canvas = document.createElement("canvas");
    this.canvas.className = "table-fog__canvas";
    this.element.append(this.canvas);
    /** What the canvas shows (or is about to). */
    this._key = "";
    this._version = 0;
    /** The last decoded mask and the `explored` text it came from. */
    this._decodedFrom = "";
    /** @type {FogMask | null} */
    this._decoded = null;
  }

  /** @param {FogView} view */
  update(view) {
    const { cols, rows } = view.wire || maskSize(view.width, view.height);
    const feather = Math.round(Math.min(MAX_FEATHER, Math.max(MIN_FEATHER, (FEATHER_CELLS * view.cell * cols) / view.width)) * 2) / 2;
    const key = `${view.wire?.explored ?? ""} ${cols}x${rows} ${view.style} ${feather}`;
    if (key === this._key) return;
    this._key = key;
    const version = ++this._version;
    const wire = view.wire;
    if (!wire) {
      this._draw(version, null, cols, rows, view.style, feather, 0);
      return;
    }
    if (wire.explored === this._decodedFrom && this._decoded?.cols === cols && this._decoded.rows === rows) {
      this._draw(version, this._decoded, cols, rows, view.style, feather, 0);
      return;
    }
    // Until the new mask is decoded the old drawing stays; a broken mask shows all fog.
    decodeMask(wire)
      .catch((error) => {
        console.warn("[table] unreadable fog of war", error);
        return null;
      })
      .then((mask) => {
        if (version !== this._version) return;
        this._decoded = mask;
        this._decodedFrom = mask ? wire.explored : "";
        this._draw(version, mask, cols, rows, view.style, feather, 0);
      });
  }

  /**
   * @param {number} version
   * @param {FogMask | null} mask
   * @param {number} cols
   * @param {number} rows
   * @param {string} style
   * @param {number} feather  width of the soft edge in samples
   * @param {number} attempt  frames waited for the layer to be on the page (it has no theme colours before)
   */
  _draw(version, mask, cols, rows, style, feather, attempt) {
    if (version !== this._version) return;
    if (!this.element.isConnected) {
      if (attempt < CONNECT_FRAMES) requestAnimationFrame(() => this._draw(version, mask, cols, rows, style, feather, attempt + 1));
      return;
    }
    const css = getComputedStyle(this.element);
    const colors = {
      fog: css.getPropertyValue("--table-fog-rgb").trim() || "22, 26, 34",
      black: css.getPropertyValue("--table-black-rgb").trim() || "0, 0, 0",
    };
    const canvas = this.canvas;
    if (canvas.width !== cols || canvas.height !== rows) {
      canvas.width = cols;
      canvas.height = rows;
    }
    const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
    ctx.globalCompositeOperation = "source-over";
    ctx.clearRect(0, 0, cols, rows);
    fogFill(style).paint(ctx, cols, rows, colors);
    if (mask) {
      ctx.globalCompositeOperation = "destination-out";
      ctx.drawImage(clearedArea(mask, feather), 0, 0, cols, rows);
      ctx.globalCompositeOperation = "source-over";
    }
    this.element.classList.add("is-drawn");
  }
}

/**
 * How much of the fog each sample clears (its alpha): 0 on unexplored samples, rising to 1 over
 * `feather` samples into the explored area, so the soft edge never shows what lies in the fog.
 * Off the map counts as explored, so a fully explored edge stays clear.
 * @param {FogMask} mask
 * @param {number} feather
 * @returns {HTMLCanvasElement}
 */
function clearedArea(mask, feather) {
  const { cols, rows } = mask;
  const distance = distanceToFog(mask);
  const canvas = document.createElement("canvas");
  canvas.width = cols;
  canvas.height = rows;
  const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  const image = ctx.createImageData(cols, rows);
  const pixels = image.data;
  for (let i = 0; i < cols * rows; i++) {
    const t = Math.min(1, Math.max(0, (Math.sqrt(distance[i]) - 0.5) / feather));
    pixels[i * 4 + 3] = Math.round(t * t * (3 - 2 * t) * 255);
  }
  ctx.putImageData(image, 0, 0);
  return canvas;
}

/**
 * The squared distance of every sample to the nearest unexplored one, in samples (an exact
 * Euclidean distance transform, Felzenszwalb & Huttenlocher, once down the columns, once along
 * the rows).
 * @param {FogMask} mask
 * @returns {Float64Array}
 */
function distanceToFog(mask) {
  const { cols, rows } = mask;
  const FAR = 1e20;
  const grid = new Float64Array(cols * rows);
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) grid[r * cols + c] = isExplored(mask, c, r) ? FAR : 0;
  }
  const n = Math.max(cols, rows);
  const f = new Float64Array(n);
  const d = new Float64Array(n);
  const v = new Int32Array(n);
  const z = new Float64Array(n + 1);
  for (let c = 0; c < cols; c++) {
    for (let r = 0; r < rows; r++) f[r] = grid[r * cols + c];
    transform1d(f, rows, d, v, z);
    for (let r = 0; r < rows; r++) grid[r * cols + c] = d[r];
  }
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) f[c] = grid[r * cols + c];
    transform1d(f, cols, d, v, z);
    for (let c = 0; c < cols; c++) grid[r * cols + c] = d[c];
  }
  return grid;
}

/**
 * One-dimensional squared distance transform of `f` (its first `n` values) into `d`.
 * @param {Float64Array} f
 * @param {number} n
 * @param {Float64Array} d
 * @param {Int32Array} v
 * @param {Float64Array} z
 */
function transform1d(f, n, d, v, z) {
  let k = 0;
  v[0] = 0;
  z[0] = -Infinity;
  z[1] = Infinity;
  for (let q = 1; q < n; q++) {
    let s = (f[q] + q * q - (f[v[k]] + v[k] * v[k])) / (2 * q - 2 * v[k]);
    while (s <= z[k]) {
      k--;
      s = (f[q] + q * q - (f[v[k]] + v[k] * v[k])) / (2 * q - 2 * v[k]);
    }
    k++;
    v[k] = q;
    z[k] = s;
    z[k + 1] = Infinity;
  }
  k = 0;
  for (let q = 0; q < n; q++) {
    while (z[k + 1] < q) k++;
    d[q] = (q - v[k]) * (q - v[k]) + f[v[k]];
  }
}
