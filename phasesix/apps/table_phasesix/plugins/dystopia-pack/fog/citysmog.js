// @ts-check
import { hash, noise, paintNoise, scaledPattern, tile, warpedNoise, wrapped } from "./textures.js";

/** @typedef {CanvasRenderingContext2D} Ctx */

/** The thick of it: ochre and soot, always opaque. */
const body = (/** @type {Ctx} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, warpedNoise(size, { seed: 211, period: 2, octaves: 5, warp: 0.12 }), (v) => [
    Math.round(58 + 78 * v),
    Math.round(52 + 66 * v),
    Math.round(34 + 22 * v),
    255,
  ]);

/**
 * A bank that slides over it.
 * @param {number} seed
 * @param {[number, number, number]} rgb
 * @param {number} strength  its highest alpha, 0..255
 */
const bank = (seed, rgb, strength) => (/** @type {Ctx} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed, period: 2, octaves: 5 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - 0.4) / 0.4));
    return [...rgb, Math.round(t * t * strength)];
  });

const pale = bank(212, [196, 178, 112], 150);
const sooty = bank(213, [34, 31, 24], 170);

/** Street lamps somewhere below: wide sodium halos, no lamp to be seen. */
const lamps = (/** @type {Ctx} */ ctx, /** @type {number} */ size) => {
  for (let i = 0; i < 7; i++) {
    const radius = size * (0.07 + hash(i, 3, 214) * 0.08);
    const rgb = hash(i, 4, 214) < 0.75 ? "255, 176, 74" : "210, 232, 214";
    wrapped(size, hash(i, 1, 214) * size, hash(i, 2, 214) * size, radius, (x, y) => {
      const halo = ctx.createRadialGradient(x, y, 0, x, y, radius);
      halo.addColorStop(0, `rgba(${rgb}, 0.5)`);
      halo.addColorStop(0.18, `rgba(${rgb}, 0.26)`);
      halo.addColorStop(1, `rgba(${rgb}, 0)`);
      ctx.fillStyle = halo;
      ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2);
    });
  }
};

/**
 * "City smog": a lid of ochre haze over the streets, sooty banks sliding through it, and the glow
 * of street lamps from below.
 * @type {import("./textures.js").FogStyle}
 */
export const citysmog = {
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = scaledPattern(ctx, tile("dystopia-citysmog-body", 256, body), 18 * cell, scale);
    ctx.fillRect(0, 0, width, height);
    ctx.globalAlpha = 0.6;
    ctx.fillStyle = scaledPattern(ctx, tile("dystopia-citysmog-sooty", 256, sooty), 13 * cell, scale);
    ctx.fillRect(0, 0, width, height);
    ctx.globalAlpha = 1;
  },
  layers: [
    { texture: "dystopia-citysmog-lamps", size: 256, draw: lamps, cells: 15, motion: "twinkle", seconds: 14, phase: 0.3 },
    { texture: "dystopia-citysmog-sooty", size: 256, draw: sooty, cells: 13, motion: "drift", seconds: 110, direction: [1, 0], opacity: 0.6 },
    { texture: "dystopia-citysmog-pale", size: 256, draw: pale, cells: 17, motion: "drift", seconds: 90, direction: [-1, 1], opacity: 0.55 },
  ],
};
