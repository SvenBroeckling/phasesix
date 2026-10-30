// @ts-check
import { noise, paintNoise, scaledPattern, tile } from "./textures.js";

/**
 * Faint smoke, dark violet grey, only where the noise is high.
 * @param {number} seed
 * @param {number} strength  its highest alpha, 0..255
 */
const smoke = (seed, strength) => (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed, period: 3, octaves: 5 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - 0.45) / 0.3));
    return [46, 38, 64, Math.round(t * t * strength)];
  });

/**
 * "Nameless darkness": a near-black void in which faint smoke churns slowly.
 * @type {import("./index.js").FogStyle}
 */
export default {
  id: "darkness",
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = "rgb(5, 4, 8)";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("darkness-smoke-1", 256, smoke(31, 150)), 14 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [
    { texture: "darkness-smoke-1", size: 256, draw: smoke(31, 150), cells: 14, motion: "drift", seconds: 200, direction: [1, -1], opacity: 0.8 },
    { texture: "darkness-smoke-2", size: 256, draw: smoke(32, 130), cells: 21, motion: "drift", seconds: 260, direction: [-1, 0], opacity: 0.7 },
  ],
};
