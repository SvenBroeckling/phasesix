// @ts-check
import { noise, paintNoise, paintStars, scaledPattern, tile, warpedNoise } from "./textures.js";

/** The depths: darker and lighter blues, never bright. */
const depths = (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed: 101, period: 2, octaves: 5 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - 0.3) / 0.45));
    return [Math.round(8 + 14 * t), Math.round(26 + 28 * t), Math.round(40 + 34 * t), Math.round(150 + 80 * t)];
  });

/**
 * Swells: the light catches the flank of each long wave in a thin, ragged line where the warped
 * noise crosses its middle; dark troughs in between.
 * @param {number} seed
 * @param {number} strength  their highest alpha, 0..255
 */
const swells = (seed, strength) => (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, warpedNoise(size, { seed, period: 2, octaves: 3, warp: 0.1 }), (v) => {
    // Bands: a few broad crests per repeat, from the noise value's fraction; each brightens
    // softly towards its top and falls off into a dark trough.
    const band = (v * 4) % 1;
    const crest = Math.max(0, 1 - Math.abs(band - 0.5) * 3.2) ** 3;
    const trough = Math.max(0, 1 - Math.abs(band - 0.05) * 4) ** 2;
    if (crest > trough) return [96, 146, 166, Math.round(crest * strength)];
    return [0, 4, 10, Math.round(trough * strength * 0.8)];
  });

/** Flecks of foam on the crests, faint and cold. */
const foam = (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) => paintStars(ctx, size, { seed: 104, count: 60, bright: 0.04, warm: false });

/**
 * "Deep water": a dark, open sea at night. Long swells roll across it in two trains, their
 * flanks catching a little light, and flecks of foam come and go on the crests.
 * @type {import("./index.js").FogStyle}
 */
export default {
  id: "deepwater",
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = "rgb(6, 18, 28)";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("deepwater-depths", 256, depths), 22 * cell, scale);
    ctx.fillRect(0, 0, width, height);
    ctx.globalAlpha = 0.5;
    ctx.fillStyle = scaledPattern(ctx, tile("deepwater-swell-1", 256, swells(102, 110)), 16 * cell, scale);
    ctx.fillRect(0, 0, width, height);
    ctx.globalAlpha = 1;
  },
  // The trains roll at their own pace and angle, so their crossings keep changing.
  layers: [
    { texture: "deepwater-swell-1", size: 256, draw: swells(102, 110), cells: 16, motion: "drift", seconds: 90, direction: [1, 1], opacity: 0.55 },
    { texture: "deepwater-swell-2", size: 256, draw: swells(103, 80), cells: 11, motion: "drift", seconds: 70, direction: [1, -1], opacity: 0.4 },
    { texture: "deepwater-foam", size: 512, draw: foam, cells: 13, motion: "twinkle", seconds: 8, phase: 0.2 },
  ],
};
