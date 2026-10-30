// @ts-check
import { noise, paintNoise, paintRunes, scaledPattern, tile } from "./textures.js";

/**
 * A violet veil: colour where the noise is high.
 * @param {number} seed
 * @param {[number, number, number]} colour
 * @param {number} strength  the highest alpha, 0..255
 */
const veil = (seed, colour, strength) => (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed, period: 3, octaves: 5 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - 0.45) / 0.35));
    return [colour[0], colour[1], colour[2], Math.round(t * t * (3 - 2 * t) * strength)];
  });

/**
 * "Arcane veil": a deep violet veil that shimmers, with faint runes drifting up through it.
 * @type {import("./index.js").FogStyle}
 */
export default {
  id: "arcane",
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = "rgb(30, 12, 48)";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("arcane-veil", 256, veil(91, [104, 52, 168], 190)), 14 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [
    { texture: "arcane-shimmer", size: 256, draw: veil(92, [178, 120, 255], 150), cells: 12, motion: "twinkle", seconds: 8, phase: 0.25 },
    {
      texture: "arcane-runes",
      size: 512,
      draw: (ctx, size) => paintRunes(ctx, size, { seed: 93, count: 22, colour: "214, 178, 255" }),
      cells: 10,
      motion: "drift",
      seconds: 260,
      direction: [0, -1],
      opacity: 0.5,
    },
  ],
};
