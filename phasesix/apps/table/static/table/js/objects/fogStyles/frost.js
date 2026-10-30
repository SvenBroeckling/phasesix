// @ts-check
import { noise, paintCrystals, paintNoise, paintStars, scaledPattern, tile } from "./textures.js";

/**
 * Rime: white frost over the ice where the noise is high.
 * @param {number} seed
 * @param {number} period
 * @param {number} strength  its highest alpha, 0..255
 */
const rime = (seed, period, strength) => (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed, period, octaves: 5, persistence: 0.6 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - 0.35) / 0.45));
    return [244, 250, 255, Math.round(t * strength)];
  });

/**
 * @param {number} seed
 * @param {number} count
 */
const glints = (seed, count) => (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintStars(ctx, size, { seed, count, bright: 0.35, warm: false });

/**
 * Frost: a sheet of rime and ice crystals; glints on the ice catch the light now and then.
 * @type {import("./index.js").FogStyle}
 */
export default {
  id: "frost",
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = "rgb(164, 190, 208)";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("frost-rime-1", 256, rime(81, 4, 170)), 12 * cell, scale);
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("frost-rime-2", 256, rime(85, 4, 120)), 5 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [
    { texture: "frost-crystals", size: 512, draw: (ctx, size) => paintCrystals(ctx, size, { seed: 82, count: 70 }), cells: 7, motion: "still" },
    { texture: "frost-glints-1", size: 512, draw: glints(83, 26), cells: 11, motion: "twinkle", seconds: 6, phase: 0 },
    { texture: "frost-glints-2", size: 512, draw: glints(84, 20), cells: 15, motion: "twinkle", seconds: 9, phase: 0.5 },
  ],
};
