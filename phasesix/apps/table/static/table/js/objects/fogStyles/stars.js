// @ts-check
import { noise, paintNoise, paintStars, scaledPattern, tile } from "./textures.js";

/** A faint nebula, deep blue to violet, over the night. */
const nebula = (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed: 41, period: 2, octaves: 5 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - 0.4) / 0.4));
    return [Math.round(30 + 40 * t), Math.round(26 + 10 * t), Math.round(70 + 40 * t), Math.round(t * 120)];
  });

/**
 * @param {number} seed
 * @param {number} count
 */
const field = (seed, count) => (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintStars(ctx, size, { seed, count });

/**
 * "Star sprinkles": a night sky whose stars twinkle, three fields at their own pace.
 * @type {import("./index.js").FogStyle}
 */
export default {
  id: "stars",
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = "rgb(6, 8, 18)";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("stars-nebula", 256, nebula), 24 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  // Repeats of 9, 13 and 17 cells, so the fields never line up.
  layers: [
    { texture: "stars-1", size: 512, draw: field(51, 70), cells: 9, motion: "twinkle", seconds: 5, phase: 0 },
    { texture: "stars-2", size: 512, draw: field(52, 55), cells: 13, motion: "twinkle", seconds: 7, phase: 0.35 },
    { texture: "stars-3", size: 512, draw: field(53, 45), cells: 17, motion: "twinkle", seconds: 11, phase: 0.7 },
  ],
};
