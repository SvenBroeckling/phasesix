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
 *
 * @typedef {Object} PatternLayer  one sliding layer of a tiled texture (`driftingPatterns`)
 * @property {HTMLCanvasElement} tile  square, repeats seamlessly
 * @property {number} size  table px one tile covers at zoom 1
 * @property {number} angle  direction the texture travels in, radians
 * @property {number} speed  table px per second along `angle`
 * @property {number} alpha
 */
import { clamp, mod, parkMiller } from "../math.js";

// Wrap a value into 0..size.
export { mod as wrap };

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

/**
 * A seeded random generator, so a texture looks the same every time.
 * @param {number} seed
 */
export function seeded(seed) {
  return parkMiller((seed * 7919 + 17) % 2147483647);
}

/**
 * Build something the first time it is needed and keep it: textures take a moment to compute, and
 * an effect is created again for every change of its intensity.
 * @template T
 * @param {() => T} make
 * @returns {() => T}
 */
export function once(make) {
  /** @type {T | undefined} */
  let value;
  return () => (value ??= make());
}

/**
 * A small canvas painted once.
 * @param {number} width
 * @param {number} height
 * @param {(ctx: CanvasRenderingContext2D) => void} paint
 */
export function sprite(width, height, paint) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  paint(/** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d")));
  return canvas;
}

/** The zoom tiled textures follow; beyond it they stop shrinking or growing with the table. */
export const ZOOM_RANGE = [0.4, 2.5];

/**
 * Tiled textures filled over the view as patterns, anchored to the table (camera offset and
 * zoom), so panning moves over them. Each layer slides along its own direction; a whole tile
 * later it is the same again.
 * @param {PatternLayer[]} layers
 * @param {number} [sway]  sideways drift per texel of slide, so the layers also drift apart
 * @returns {(ctx: CanvasRenderingContext2D, time: number, view: EffectView, strength: number) => void}
 *   fills the view with every layer at `layer.alpha * strength`; it leaves `globalAlpha` changed
 */
export function driftingPatterns(layers, sway = 0) {
  /** @type {(CanvasPattern | null)[]} */
  let patterns = [];
  /** @type {CanvasRenderingContext2D | null} */
  let patternsFor = null;
  return (ctx, time, view, strength) => {
    if (patternsFor !== ctx) {
      patterns = layers.map((layer) => ctx.createPattern(layer.tile, "repeat"));
      patternsFor = ctx;
    }
    const zoom = clamp(view.zoom ?? 1, ZOOM_RANGE[0], ZOOM_RANGE[1]);
    for (let i = 0; i < layers.length; i++) {
      const layer = layers[i];
      const pattern = patterns[i];
      if (!pattern) continue;
      const tile = layer.tile.width;
      const scale = (layer.size / tile) * zoom;
      const shift = mod((time * layer.speed * tile) / layer.size, tile);
      pattern.setTransform(
        new DOMMatrix()
          .translateSelf(view.camX, view.camY)
          .scaleSelf(scale, scale)
          .rotateSelf((layer.angle * 180) / Math.PI)
          .translateSelf(shift, shift * sway),
      );
      ctx.globalAlpha = layer.alpha * strength;
      ctx.fillStyle = pattern;
      ctx.fillRect(0, 0, view.width, view.height);
    }
  };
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
