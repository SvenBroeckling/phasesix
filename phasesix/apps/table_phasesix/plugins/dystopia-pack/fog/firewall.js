// @ts-check
import { hash, noise, paintNoise, scaledPattern, tile } from "./textures.js";

/** @typedef {CanvasRenderingContext2D} Ctx */

/**
 * Hexagons across and down a tile. 8 rows of pointed hexagons are 6.93 widths high, so 7 columns
 * make the square tile with hexagons 1 % out of shape. The even number of rows closes the offset.
 */
const COLUMNS = 7;
const ROWS = 8;

/** The dark behind the wall, a little uneven. */
const depth = (/** @type {Ctx} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed: 251, period: 2, octaves: 4 }), (v) => [Math.round(10 + 20 * v), Math.round(7 + 12 * v), Math.round(28 + 38 * v), 255]);

/**
 * Every hexagon of the tile, the ones on its edges also on the other side.
 * @param {number} size
 * @param {(trace: (ctx: Ctx, inset: number) => void, index: number, x: number, y: number) => void} each
 */
function hexagons(size, each) {
  const width = size / COLUMNS;
  const pitch = size / ROWS;
  const radiusY = (pitch * 2) / 3;
  for (let row = -1; row <= ROWS; row++) {
    for (let column = -1; column <= COLUMNS; column++) {
      const x = (column + (row & 1 ? 1 : 0.5)) * width;
      const y = (row + 0.5) * pitch;
      const index = ((row + ROWS) % ROWS) * COLUMNS + ((column + COLUMNS) % COLUMNS);
      const trace = (/** @type {Ctx} */ ctx, /** @type {number} */ inset) => {
        const k = 1 - inset;
        ctx.beginPath();
        for (const [dx, dy] of [[0, -1], [0.5, -0.5], [0.5, 0.5], [0, 1], [-0.5, 0.5], [-0.5, -0.5]]) ctx.lineTo(x + dx * width * k, y + dy * radiusY * k);
        ctx.closePath();
      };
      each(trace, index, x, y);
    }
  }
}

/** The lattice on the dark: plates with a bevel, glowing joints, a node where three meet, a port on some. */
const lattice = (/** @type {Ctx} */ ctx, /** @type {number} */ size) => {
  ctx.drawImage(tile("dystopia-firewall-depth", 256, depth), 0, 0, size, size);
  hexagons(size, (trace, index, x, y) => {
    trace(ctx, 0.1);
    ctx.fillStyle = `rgba(70, 48, 138, ${(0.12 + hash(index, 1, 252) * 0.2).toFixed(3)})`;
    ctx.fill();
    ctx.strokeStyle = "rgba(150, 126, 236, 0.3)";
    ctx.lineWidth = size * 0.002;
    ctx.stroke();
    if (hash(index, 2, 252) < 0.3) {
      trace(ctx, 0.62);
      ctx.strokeStyle = "rgba(130, 226, 255, 0.42)";
      ctx.stroke();
      ctx.fillStyle = "rgba(130, 226, 255, 0.5)";
      ctx.fillRect(x - size * 0.004, y - size * 0.004, size * 0.008, size * 0.008);
    }
  });
  hexagons(size, (trace) => {
    trace(ctx, 0);
    ctx.strokeStyle = "rgba(255, 120, 60, 0.1)";
    ctx.lineWidth = size * 0.012;
    ctx.stroke();
    ctx.strokeStyle = "rgba(255, 150, 84, 0.42)";
    ctx.lineWidth = size * 0.0028;
    ctx.stroke();
  });
};

/**
 * Plates at work: filled and rimmed in one colour.
 * @param {number} seed
 * @param {string} rgb
 */
const active = (seed, rgb) => (/** @type {Ctx} */ ctx, /** @type {number} */ size) =>
  hexagons(size, (trace, index) => {
    if (hash(index, 3, seed) > 0.13) return;
    trace(ctx, 0.08);
    ctx.fillStyle = `rgba(${rgb}, 0.26)`;
    ctx.fill();
    ctx.strokeStyle = `rgba(${rgb}, 0.9)`;
    ctx.lineWidth = size * 0.006;
    ctx.stroke();
  });

/** A soft band that travels up the wall. */
const sweep = (/** @type {Ctx} */ ctx, /** @type {number} */ size) => {
  const gradient = ctx.createLinearGradient(0, 0, 0, size);
  gradient.addColorStop(0.25, "rgba(255, 140, 70, 0)");
  gradient.addColorStop(0.5, "rgba(255, 150, 80, 0.2)");
  gradient.addColorStop(0.56, "rgba(255, 150, 80, 0)");
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, size, size);
};

/**
 * "Firewall": a wall of hexagonal plates in violet dark with glowing joints. Now and then a plate
 * lights up as if it had stopped something.
 * @type {import("./textures.js").FogStyle}
 */
export const firewall = {
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = scaledPattern(ctx, tile("dystopia-firewall-lattice", 1024, lattice), 8 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [
    { texture: "dystopia-firewall-lattice", size: 1024, draw: lattice, cells: 8, motion: "still" },
    { texture: "dystopia-firewall-orange", size: 1024, draw: active(253, "255, 132, 62"), cells: 8, motion: "twinkle", seconds: 8, phase: 0.1 },
    { texture: "dystopia-firewall-cyan", size: 1024, draw: active(254, "96, 220, 255"), cells: 8, motion: "twinkle", seconds: 11, phase: 0.6 },
    { texture: "dystopia-firewall-sweep", size: 128, draw: sweep, cells: 20, motion: "drift", seconds: 26, direction: [0, -1], opacity: 1 },
  ],
};
