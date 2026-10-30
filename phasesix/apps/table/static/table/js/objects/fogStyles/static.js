// @ts-check
import { noise, paintGrain, paintNoise, scaledPattern, tile } from "./textures.js";

/** Dim blotches on the dark screen. */
const glow = (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed: 101, period: 4, octaves: 4 }), (v) => [54, 84, 92, Math.round(v * v * 140)]);

/** Scanlines: a dark line through the lower part of every eighth of the tile. */
const scanlines = (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) => {
  const step = size / 8;
  for (let line = 0; line < 8; line++) {
    ctx.fillStyle = "rgba(0, 0, 0, 0.32)";
    ctx.fillRect(0, line * step + step * 0.55, size, step * 0.3);
    ctx.fillStyle = "rgba(0, 0, 0, 0.14)";
    ctx.fillRect(0, line * step + step * 0.45, size, step * 0.5);
  }
};

/** A soft, faintly bright bar across the tile, which rolls down the screen. */
const bar = (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) => {
  const gradient = ctx.createLinearGradient(0, 0, 0, size);
  gradient.addColorStop(0, "rgba(150, 230, 240, 0)");
  gradient.addColorStop(0.35, "rgba(150, 230, 240, 0)");
  gradient.addColorStop(0.5, "rgba(150, 230, 240, 0.13)");
  gradient.addColorStop(0.65, "rgba(150, 230, 240, 0)");
  gradient.addColorStop(1, "rgba(150, 230, 240, 0)");
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, size, size);
};

/**
 * "Signal static": a dark sci-fi screen with scanlines, faint noise and a soft bar rolling
 * down. It never flashes: the noise only fades in and out over 3 s and the bar takes 14 s.
 * @type {import("./index.js").FogStyle}
 */
export default {
  id: "static",
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = "rgb(14, 20, 24)";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("static-glow", 256, glow), 6 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [
    {
      texture: "static-grain",
      size: 256,
      draw: (ctx, size) => paintGrain(ctx, size, { seed: 102, alpha: 0.22, colour: [200, 230, 236] }),
      cells: 2,
      motion: "twinkle",
      seconds: 3,
      phase: 0,
    },
    { texture: "static-lines", size: 64, draw: scanlines, cells: 1, motion: "still" },
    { texture: "static-bar", size: 256, draw: bar, cells: 8, motion: "drift", seconds: 14, direction: [0, 1], opacity: 1 },
  ],
};
