// @ts-check
import { paintNoise, scaledPattern, tile, warpedNoise } from "./textures.js";

/**
 * Swirling ink: warped noise, coloured where it is high.
 * @param {number} seed
 * @param {[number, number, number]} colour
 * @param {number} strength  the highest alpha, 0..255
 */
const swirl = (seed, colour, strength) => (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, warpedNoise(size, { seed, warp: 0.18 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - 0.48) / 0.32));
    return [colour[0], colour[1], colour[2], Math.round(t * t * (3 - 2 * t) * strength)];
  });

/**
 * "Ink wash": dark ink in water, its clouds slowly swirling past each other in two directions.
 * @type {import("./index.js").FogStyle}
 */
export default {
  id: "ink",
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = "rgb(10, 12, 22)";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("ink-wash", 256, swirl(71, [44, 54, 92], 170)), 16 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [
    { texture: "ink-swirl-1", size: 256, draw: swirl(72, [52, 64, 108], 190), cells: 16, motion: "drift", seconds: 240, direction: [1, 0], opacity: 0.75 },
    { texture: "ink-swirl-2", size: 256, draw: swirl(73, [4, 5, 10], 230), cells: 22, motion: "drift", seconds: 300, direction: [-1, 1], opacity: 0.8 },
  ],
};
