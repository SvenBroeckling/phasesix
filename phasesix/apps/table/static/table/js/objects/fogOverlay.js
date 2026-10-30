// @ts-check
import { decodeMask, isExplored, maskSize } from "./fog.js";
import { fogStyle } from "./fogStyles/index.js";
import { tileUrl } from "./fogStyles/textures.js";

/** @typedef {import("../types.js").FogWire} FogWire */
/** @typedef {import("./fog.js").FogMask} FogMask */
/** @typedef {import("./fogStyles/index.js").FogStyle} FogStyle */
/** @typedef {import("./fogStyles/index.js").FogLayer} FogLayer */

/** The soft edge, as a share of a grid cell, and its limits in mask samples. */
const FEATHER_CELLS = 0.5;
const MIN_FEATHER = 1.5;
const MAX_FEATHER = 8;
/** Frames to wait for the layer to join the page before giving up on a drawing. */
const CONNECT_FRAMES = 30;
/** Moving layers change at most this often a second (the steps of their CSS animations). */
const STEPS_PER_SECOND = 12;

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
 * and its grid, below its frame), so it pans, zooms and turns with the map for free.
 *
 * - The **base** is a canvas of one pixel per mask sample: the style's still picture
 *   (`FogStyle.paint`) with the explored area cut out, the edge softened once per change. The
 *   browser scales it up smoothly, so nothing is drawn per camera frame or zoom step. Until the
 *   first drawing, the layer's CSS background covers the whole map.
 * - A style's moving **layers** (`.table-fog__motion`) lie above the base, cut out by the base
 *   itself as a CSS mask. They are generated tiles moved by stepped CSS animations of transform
 *   and opacity, which the compositor runs; CSS pauses them while the camera moves, with reduced
 *   motion, "reduce effects" and the `fog-styles` switch. They only add to the base, so they can
 *   never show what lies in the fog.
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
    /** @type {HTMLElement | null} the moving layers, if the style has any */
    this._motion = null;
    this._motionKey = "";
    /** The object URL of the base as the moving layers' mask. */
    this._maskUrl = "";
  }

  /** @param {FogView} view */
  update(view) {
    const style = fogStyle(view.style);
    const cell = Math.round(view.cell * 100) / 100;
    this._syncLayers(style, cell);
    const { cols, rows } = view.wire || maskSize(view.width, view.height);
    const feather = Math.round(Math.min(MAX_FEATHER, Math.max(MIN_FEATHER, (FEATHER_CELLS * cell * cols) / view.width)) * 2) / 2;
    const key = `${view.wire?.explored ?? ""} ${cols}x${rows} ${style.id} ${cell} ${feather}`;
    if (key === this._key) return;
    this._key = key;
    const version = ++this._version;
    /** @type {Drawing} */
    const drawing = { version, mask: null, cols, rows, style, scale: cols / view.width, cell, feather };
    const wire = view.wire;
    if (!wire) {
      this._draw(drawing, 0);
      return;
    }
    if (wire.explored === this._decodedFrom && this._decoded?.cols === cols && this._decoded.rows === rows) {
      this._draw({ ...drawing, mask: this._decoded }, 0);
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
        this._draw({ ...drawing, mask }, 0);
      });
  }

  /** The layer leaves the map for good: let go of its mask image. */
  destroy() {
    this._version += 1;
    if (this._maskUrl) URL.revokeObjectURL(this._maskUrl);
    this._maskUrl = "";
  }

  /**
   * @param {Drawing} drawing
   * @param {number} attempt  frames waited for the layer to be on the page (it has no theme colours before)
   */
  _draw(drawing, attempt) {
    const { version, mask, cols, rows, style, scale, cell, feather } = drawing;
    if (version !== this._version) return;
    if (!this.element.isConnected) {
      if (attempt < CONNECT_FRAMES) requestAnimationFrame(() => this._draw(drawing, attempt + 1));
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
    ctx.globalAlpha = 1;
    ctx.clearRect(0, 0, cols, rows);
    // Fail closed: the style paints over black, and black goes behind whatever it left
    // translucent, so unexplored fog is opaque even if a style misbehaves.
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, cols, rows);
    ctx.save();
    try {
      style.paint({ ctx, width: cols, height: rows, scale, cell, colors });
    } catch (error) {
      console.warn("[table] fog style failed", style.id, error);
    }
    ctx.restore();
    ctx.globalCompositeOperation = "destination-over";
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, cols, rows);
    if (mask) {
      ctx.globalCompositeOperation = "destination-out";
      ctx.drawImage(clearedArea(mask, feather), 0, 0, cols, rows);
    }
    ctx.globalCompositeOperation = "source-over";
    this.element.classList.add("is-drawn");
    this._updateMask(version);
  }

  /**
   * The moving layers of a style, built again when the style or the cell size changes. A new
   * set stays hidden until it has its mask.
   * @param {FogStyle} style
   * @param {number} cell
   */
  _syncLayers(style, cell) {
    const layers = style.layers || [];
    const key = layers.length ? `${style.id} ${cell}` : "";
    if (key === this._motionKey) return;
    this._motionKey = key;
    this._motion?.remove();
    this._motion = null;
    if (!layers.length) return;
    const motion = document.createElement("div");
    motion.className = "table-fog__motion";
    for (const layer of layers) motion.append(layerElement(layer, cell));
    this.element.append(motion);
    this._motion = motion;
  }

  /**
   * Give the moving layers the base as their mask, once it is decoded (so they never show
   * unmasked over explored ground). The previous mask's URL is let go afterwards.
   * @param {number} version
   */
  _updateMask(version) {
    const motion = this._motion;
    if (!motion) return;
    this.canvas.toBlob((blob) => {
      if (!blob || version !== this._version || motion !== this._motion) return;
      const url = URL.createObjectURL(blob);
      const image = new Image();
      image.src = url;
      image
        .decode()
        .catch(() => {})
        .then(() => {
          if (version !== this._version || motion !== this._motion) {
            URL.revokeObjectURL(url);
            return;
          }
          const value = `url("${url}")`;
          motion.style.setProperty("-webkit-mask-image", value);
          motion.style.setProperty("mask-image", value);
          motion.classList.add("is-masked");
          if (this._maskUrl) URL.revokeObjectURL(this._maskUrl);
          this._maskUrl = url;
        });
    });
  }
}

/**
 * One drawing of the base.
 * @typedef {Object} Drawing
 * @property {number} version
 * @property {FogMask | null} mask
 * @property {number} cols
 * @property {number} rows
 * @property {FogStyle} style
 * @property {number} scale  canvas px per world px
 * @property {number} cell
 * @property {number} feather  width of the soft edge in samples
 */

/**
 * A layer: its tile as background, sized in world px, and its stepped animation unless it is
 * `still` (the keyframes are in table.css). A drifting layer reaches past the map on the side it
 * comes from by as many repeats as it travels, so it covers the map all the way.
 * @param {FogLayer} layer
 * @param {number} cell
 */
function layerElement(layer, cell) {
  const element = document.createElement("div");
  element.className = `table-fog__layer table-fog__layer--${layer.motion}`;
  const size = Math.max(1, layer.cells * cell);
  const style = element.style;
  style.backgroundSize = `${size}px ${size}px`;
  const seconds = layer.seconds ?? 0;
  if (layer.motion !== "still") style.animationDuration = `${seconds}s`;
  if (layer.motion === "drift") {
    const [dx, dy] = layer.direction || [1, 0];
    style.left = `${-Math.max(dx, 0) * size}px`;
    style.right = `${-Math.max(-dx, 0) * size}px`;
    style.top = `${-Math.max(dy, 0) * size}px`;
    style.bottom = `${-Math.max(-dy, 0) * size}px`;
    style.setProperty("--fog-dx", `${dx * size}px`);
    style.setProperty("--fog-dy", `${dy * size}px`);
    style.opacity = String(layer.opacity ?? 1);
    style.animationTimingFunction = `steps(${Math.max(1, Math.round(seconds * STEPS_PER_SECOND))}, end)`;
  } else if (layer.motion === "twinkle") {
    // Steps per half: the keyframes go up and down once per loop.
    style.animationTimingFunction = `steps(${Math.max(1, Math.round((seconds * STEPS_PER_SECOND) / 2))}, end)`;
    style.animationDelay = `${-(layer.phase ?? 0) * seconds}s`;
  }
  tileUrl(layer.texture, layer.size, layer.draw)
    .then((url) => {
      style.backgroundImage = `url("${url}")`;
    })
    .catch((error) => console.warn("[table] fog texture", error));
  return element;
}

/**
 * How much of the fog each sample clears (its alpha): 0 on unexplored samples and on explored
 * ones next to them (also diagonally), then rising to 1 over `feather` samples into the
 * explored area. So the smooth upscaling never blends an unexplored sample with a cleared one,
 * and the soft edge never shows what lies in the fog. Off the map counts as explored, so a
 * fully explored edge stays clear.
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
    const t = Math.min(1, Math.max(0, (Math.sqrt(distance[i]) - 1.5) / feather));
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
