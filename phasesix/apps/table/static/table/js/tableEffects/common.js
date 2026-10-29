// @ts-check
/**
 * Shared parts of the animated table effects (TableEffects.js).
 *
 * An effect draws in screen space on one 2D canvas, in CSS px (the context is already scaled
 * to the canvas resolution). It is created for a viewport size and intensity and gets one
 * `frame` call per animation frame; `still` draws one unmoving rendition for reduced motion.
 *
 * @typedef {Object} EffectView
 * @property {number} width  viewport width in CSS px
 * @property {number} height
 * @property {number} intensity  0.1–1
 * @property {number} camX  the camera's offset in screen px (for a slight parallax)
 * @property {number} camY
 * @property {number} [zoom]  the camera's zoom, for effects anchored to the table (default 1)
 * @property {"below" | "above"} [layer]  whether the effect is drawn under or over the objects
 *
 * @typedef {Object} TableEffect
 * @property {(view: EffectView) => void} resize  (re)create particles for a new size or intensity
 * @property {(ctx: CanvasRenderingContext2D, time: number, dt: number, view: EffectView) => void} frame
 *   `time` in seconds since the effect started, `dt` seconds since the last frame (≤ 0.05)
 * @property {(ctx: CanvasRenderingContext2D, view: EffectView) => void} still  no motion, no flashes
 *
 * @typedef {Object} EffectDef
 * @property {string} label  i18n key
 * @property {string} group  the picker's group (`EFFECT_GROUPS` in TableEffects.js)
 * @property {number} [resolution]  canvas resolution factor (soft effects render smaller)
 * @property {number} [fps]  at most this many frames per second (slow effects redraw less often;
 *   every canvas change makes the browser recomposite the whole table)
 * @property {(intensity: number, layer: "below" | "above") => string} [tint]  a still colour veil
 *   behind the particles, painted as the canvas' CSS background so it costs nothing per frame
 * @property {() => TableEffect} create
 */

/** The viewport area particle counts are tuned for. */
const REFERENCE_AREA = 1920 * 1080;

/**
 * How many particles a view gets: `base` on a full-HD screen at full intensity, scaled with
 * the area (phones get fewer) and the intensity, at least `min`.
 * @param {number} base
 * @param {EffectView} view
 * @param {number} [min]
 */
export function particleCount(base, view, min = 4) {
  const area = (view.width * view.height) / REFERENCE_AREA;
  return Math.max(min, Math.round(base * Math.min(area, 1.6) * view.intensity));
}

/** @param {number} low @param {number} high */
export function between(low, high) {
  return low + Math.random() * (high - low);
}

/** @param {number} value @param {number} size  wrap into 0..size */
export function wrap(value, size) {
  return ((value % size) + size) % size;
}

/**
 * A soft round sprite: a radial gradient from `color` to transparent, drawn once and then
 * stamped with drawImage (much cheaper than a gradient per particle).
 * @param {number} radius  in canvas px
 * @param {string} rgb  "r, g, b"
 * @param {number} [core]  0–1, how far the full colour reaches before fading
 */
export function softSprite(radius, rgb, core = 0) {
  const size = Math.ceil(radius * 2);
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  const gradient = ctx.createRadialGradient(radius, radius, 0, radius, radius, radius);
  gradient.addColorStop(0, `rgba(${rgb}, 1)`);
  if (core > 0) gradient.addColorStop(core, `rgba(${rgb}, 0.6)`);
  gradient.addColorStop(1, `rgba(${rgb}, 0)`);
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, size, size);
  return canvas;
}

/**
 * A thin falling streak (rain, blown sand): a line from the top right to the bottom left
 * (or, with `slant` 0 and `horizontal`, from left to right), fading towards its tail.
 * @param {number} length  in CSS px
 * @param {number} width
 * @param {string} rgb  "r, g, b"
 * @param {number} slant  horizontal run per px of fall
 * @param {boolean} [horizontal]
 */
export function streakSprite(length, width, rgb, slant, horizontal = false) {
  const canvas = document.createElement("canvas");
  const run = horizontal ? length : length * slant;
  const fall = horizontal ? length * slant : length;
  canvas.width = Math.ceil(run + width * 2);
  canvas.height = Math.ceil(fall + width * 2);
  const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  const [x0, y0, x1, y1] = horizontal ? [width, width, width + run, width + fall] : [width + run, width, width, width + fall];
  const gradient = ctx.createLinearGradient(x0, y0, x1, y1);
  gradient.addColorStop(0, `rgba(${rgb}, 0.15)`);
  gradient.addColorStop(1, `rgba(${rgb}, 1)`);
  ctx.strokeStyle = gradient;
  ctx.lineWidth = width;
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(x0, y0);
  ctx.lineTo(x1, y1);
  ctx.stroke();
  return canvas;
}

/**
 * Draw a sprite centred on x/y with the given CSS px radius.
 * @param {CanvasRenderingContext2D} ctx
 * @param {HTMLCanvasElement} sprite
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 */
export function stamp(ctx, sprite, x, y, radius) {
  ctx.drawImage(sprite, x - radius, y - radius, radius * 2, radius * 2);
}
