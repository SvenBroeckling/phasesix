// @ts-check
import { hash, noise, paintNoise, scaledPattern, tile, warpedNoise, wrapped } from "./textures.js";

/** @typedef {CanvasRenderingContext2D} Ctx */

/** Drifts of settled ash: cold greys, lighter on their crests. */
const drifts = (/** @type {Ctx} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, warpedNoise(size, { seed: 231, period: 2, octaves: 6, warp: 0.09 }), (v) => {
    const ridge = 1 - Math.abs(((v * 3) % 1) - 0.5) * 2;
    const t = v * 0.55 + ridge * ridge * 0.45;
    return [Math.round(44 + 66 * t), Math.round(42 + 62 * t), Math.round(44 + 60 * t), 255];
  });

/** What still smoulders under it. */
const embers = (/** @type {Ctx} */ ctx, /** @type {number} */ size) => {
  const veins = noise(size, { seed: 232, period: 5, octaves: 5 });
  const places = noise(size, { seed: 235, period: 4, octaves: 2 });
  // Both in one value: thin veins, kept only where the second noise is high.
  const glow = veins.map((v, i) => {
    const place = Math.min(1, Math.max(0, (places[i] - 0.56) / 0.2));
    const vein = Math.max(0, 1 - Math.abs(v - 0.52) / 0.035);
    return place * (vein ** 2 * 0.85 + 0.15);
  });
  paintNoise(ctx, size, glow, (v) => [255, Math.round(70 + 130 * v), Math.round(16 + 60 * v * v), Math.round(Math.min(1, v * 1.2) * 235)]);
};

/**
 * Falling flakes: curled, flat bits of burnt paper, seen small.
 * @param {number} seed
 * @param {number} count
 * @param {number} reach  the largest flake, as a share of the tile
 */
const flakes = (seed, count, reach) => (/** @type {Ctx} */ ctx, /** @type {number} */ size) => {
  for (let i = 0; i < count; i++) {
    const radius = size * reach * (0.35 + hash(i, 3, seed) * 0.65);
    const tone = Math.round(120 + hash(i, 4, seed) * 100);
    const turn = hash(i, 5, seed) * Math.PI;
    wrapped(size, hash(i, 1, seed) * size, hash(i, 2, seed) * size, radius * 2, (x, y) => {
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(turn);
      ctx.fillStyle = `rgba(${tone}, ${tone - 3}, ${tone - 5}, ${0.45 + hash(i, 6, seed) * 0.45})`;
      ctx.beginPath();
      for (let corner = 0; corner < 7; corner++) {
        const angle = (corner / 7) * Math.PI * 2;
        const r = radius * (0.55 + hash(i, 10 + corner, seed) * 0.6);
        ctx.lineTo(Math.cos(angle) * r, Math.sin(angle) * r * 0.55);
      }
      ctx.closePath();
      ctx.fill();
      ctx.restore();
    });
  }
};

const near = flakes(233, 46, 0.016);
const far = flakes(234, 120, 0.007);

/**
 * "Ashfall": the ground lies under grey ash that keeps coming down, with a vein of fire glowing
 * through here and there.
 * @type {import("./textures.js").FogStyle}
 */
export const ashfall = {
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = scaledPattern(ctx, tile("dystopia-ashfall-drifts", 512, drifts), 14 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [
    { texture: "dystopia-ashfall-drifts", size: 512, draw: drifts, cells: 14, motion: "still" },
    { texture: "dystopia-ashfall-embers", size: 512, draw: embers, cells: 17, motion: "twinkle", seconds: 9, phase: 0.35 },
    { texture: "dystopia-ashfall-far", size: 512, draw: far, cells: 9, motion: "drift", seconds: 46, direction: [0, 1], opacity: 0.75 },
    { texture: "dystopia-ashfall-near", size: 512, draw: near, cells: 12, motion: "drift", seconds: 40, direction: [-1, 1], opacity: 0.9 },
  ],
};
