// @ts-check
import { hash, noise, paintGrain, paintNoise, scaledPattern, tile, wrapped } from "./textures.js";

/**
 * Age stains: brown where the noise is high, soft and patchy.
 * @param {number} seed
 * @param {number} strength  their highest alpha, 0..255
 */
const stains = (seed, strength) => (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed, period: 3, octaves: 5 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - 0.55) / 0.3));
    return [128, 88, 44, Math.round(t * t * strength)];
  });

/** The sheet's fine structure: grain, fibres and faint pencil lines, two to a repeat each way. */
const sheet = (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) => {
  paintGrain(ctx, size, { seed: 62, alpha: 0.09, colour: [92, 62, 30] });
  ctx.lineCap = "round";
  for (let i = 0; i < 90; i++) {
    const length = (0.01 + hash(i, 2, 63) * 0.03) * size;
    const angle = hash(i, 3, 63) * Math.PI;
    ctx.strokeStyle = hash(i, 4, 63) < 0.5 ? "rgba(255, 248, 228, 0.18)" : "rgba(96, 66, 32, 0.1)";
    ctx.lineWidth = 0.8;
    wrapped(size, hash(i, 0, 63) * size, hash(i, 1, 63) * size, length, (x, y) => {
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.quadraticCurveTo(x + Math.cos(angle) * length * 0.5 + length * 0.1, y + Math.sin(angle) * length * 0.5, x + Math.cos(angle) * length, y + Math.sin(angle) * length);
      ctx.stroke();
    });
  }
  ctx.strokeStyle = "rgba(104, 74, 40, 0.2)";
  ctx.lineWidth = 1;
  ctx.setLineDash([size / 64, size / 96]);
  for (const at of [size / 4, (size * 3) / 4]) {
    ctx.beginPath();
    ctx.moveTo(0, at);
    ctx.lineTo(size, at);
    ctx.moveTo(at, 0);
    ctx.lineTo(at, size);
    ctx.stroke();
  }
};

/**
 * "Uncharted": blank aged paper like the unfinished part of a map, with stains, fibres and a
 * faint pencilled grid. It stands still.
 * @type {import("./index.js").FogStyle}
 */
export default {
  id: "parchment",
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = "rgb(222, 205, 166)";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("parchment-stains-1", 256, stains(61, 120)), 18 * cell, scale);
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("parchment-stains-2", 256, stains(64, 70)), 7 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [{ texture: "parchment-sheet", size: 512, draw: sheet, cells: 8, motion: "still" }],
};
