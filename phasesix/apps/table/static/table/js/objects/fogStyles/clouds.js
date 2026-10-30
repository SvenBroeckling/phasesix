// @ts-check
import { noise, paintNoise, scaledPattern, tile } from "./textures.js";

/**
 * Cloud tops: white where the noise is high, shading to blue-grey at their edges.
 * @param {number} seed
 * @param {number} low  noise value where a cloud begins
 */
const puffs = (seed, low) => (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed, period: 3, octaves: 6, persistence: 0.55 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - low) / 0.26));
    const shade = Math.round(196 + 52 * t);
    return [shade, shade + 2, Math.min(255, shade + 8), Math.round(t * t * (3 - 2 * t) * 255)];
  });

/** Their shadows on the cloud deck below, a little blurred by size. */
const shadows = (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed: 27, period: 3, octaves: 4 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - 0.5) / 0.25));
    return [52, 64, 84, Math.round(t * 150)];
  });

/**
 * A cloud cover seen from above: a pale deck with brighter cloud tops drifting over it.
 * @type {import("./index.js").FogStyle}
 */
export default {
  id: "clouds",
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = "rgb(150, 162, 180)";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("clouds-deck", 256, puffs(21, 0.34)), 16 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [
    { texture: "clouds-shadow", size: 256, draw: shadows, cells: 22, motion: "drift", seconds: 240, direction: [1, 0], opacity: 0.6 },
    { texture: "clouds-tops", size: 256, draw: puffs(23, 0.46), cells: 18, motion: "drift", seconds: 170, direction: [1, 0], opacity: 0.9 },
  ],
};
