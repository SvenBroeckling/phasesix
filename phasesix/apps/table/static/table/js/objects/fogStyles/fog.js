// @ts-check
import { noise, paintNoise, scaledPattern, tile } from "./textures.js";

/** Wisps of light grey mist: alpha rises where the noise is high. */
const mist = (/** @type {number} */ seed) => (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed, period: 4, octaves: 5 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - 0.36) / 0.36));
    return [206, 212, 218, Math.round(t * t * (3 - 2 * t) * 235)];
  });

/**
 * Drifting grey mist: a grey ground with two banks of mist sliding over it at different speeds.
 * @type {import("./index.js").FogStyle}
 */
export default {
  id: "fog",
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = "rgb(56, 61, 68)";
    ctx.fillRect(0, 0, width, height);
    ctx.globalAlpha = 0.5;
    ctx.fillStyle = scaledPattern(ctx, tile("fog-mist-1", 256, mist(11)), 12 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [
    { texture: "fog-mist-1", size: 256, draw: mist(11), cells: 12, motion: "drift", seconds: 150, direction: [1, 0], opacity: 0.45 },
    { texture: "fog-mist-2", size: 256, draw: mist(12), cells: 19, motion: "drift", seconds: 220, direction: [1, 1], opacity: 0.4 },
  ],
};
