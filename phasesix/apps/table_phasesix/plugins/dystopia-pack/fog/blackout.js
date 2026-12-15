// @ts-check
import { hash, scaledPattern, tile } from "./textures.js";

/** @typedef {CanvasRenderingContext2D} Ctx */
/** @typedef {{x: number, y: number, w: number, h: number, wall: number, seed: number}} House  in shares of the tile */

/** Street lines of the tile, in shares of it: the last block ends where the first begins. */
const AVENUES = [0, 0.29, 0.52, 0.8, 1];
const STREETS = [0, 0.22, 0.5, 0.71, 1];
const STREET = 0.03;

/**
 * The houses: every block cut into two to five plots, each a roof and, below it, the wall that
 * faces the viewer.
 * @type {House[]}
 */
const HOUSES = [];
/** @param {number} x @param {number} y @param {number} w @param {number} h @param {number} seed @param {number} depth */
function plots(x, y, w, h, seed, depth) {
  if (depth > 0 && (w > 0.1 || h > 0.12)) {
    const at = 0.38 + hash(seed, depth, 241) * 0.24;
    if (w > h) {
      plots(x, y, w * at, h, seed * 2 + 1, depth - 1);
      plots(x + w * at, y, w * (1 - at), h, seed * 2 + 2, depth - 1);
    } else {
      plots(x, y, w, h * at, seed * 2 + 1, depth - 1);
      plots(x, y + h * at, w, h * (1 - at), seed * 2 + 2, depth - 1);
    }
    return;
  }
  const gap = 0.004;
  const wall = Math.min(h * 0.42, 0.018 + hash(seed, 7, 242) ** 2 * 0.05);
  HOUSES.push({ x: x + gap, y: y + gap, w: w - gap * 2, h: h - gap * 2, wall, seed });
}
for (let row = 0; row < STREETS.length - 1; row++) {
  for (let column = 0; column < AVENUES.length - 1; column++) {
    const [x, y] = [AVENUES[column] + STREET / 2, STREETS[row] + STREET / 2];
    plots(x, y, AVENUES[column + 1] - x - STREET / 2, STREETS[row + 1] - y - STREET / 2, 1 + row * 37 + column * 101, 2);
  }
}

/** One window's size and the distance between two, in shares of the tile. */
const WINDOW = { w: 0.0052, h: 0.0058, stepX: 0.0105, stepY: 0.0115 };

/**
 * Every window of a wall.
 * @param {House} house
 * @param {(x: number, y: number, key: number) => void} each
 */
function windows(house, each) {
  const columns = Math.floor((house.w - 0.008) / WINDOW.stepX);
  const rows = Math.floor((house.wall - 0.005) / WINDOW.stepY);
  const left = house.x + (house.w - columns * WINDOW.stepX + WINDOW.stepX - WINDOW.w) / 2;
  const top = house.y + house.h - house.wall + 0.005;
  for (let row = 0; row < rows; row++) {
    for (let column = 0; column < columns; column++) each(left + column * WINDOW.stepX, top + row * WINDOW.stepY, house.seed * 131 + row * 17 + column);
  }
}

/** The dark city: streets, roofs with their plant, walls with blind windows. */
const city = (/** @type {Ctx} */ ctx, /** @type {number} */ size) => {
  ctx.fillStyle = "rgb(7, 9, 15)";
  ctx.fillRect(0, 0, size, size);
  // Kerbs and a worn centre line.
  ctx.strokeStyle = "rgba(74, 84, 108, 0.3)";
  ctx.lineWidth = size * 0.0016;
  ctx.setLineDash([size * 0.012, size * 0.012]);
  for (const at of AVENUES.slice(0, -1)) line(ctx, at * size, 0, at * size, size);
  for (const at of STREETS.slice(0, -1)) line(ctx, 0, at * size, size, at * size);
  ctx.setLineDash([]);
  for (const house of HOUSES) {
    const [x, y, w, h, wall] = [house.x, house.y, house.w, house.h, house.wall].map((share) => share * size);
    const tone = hash(house.seed, 1, 243);
    const roof = [22 + tone * 16, 26 + tone * 17, 38 + tone * 20].map(Math.round);
    ctx.fillStyle = `rgb(${roof})`;
    ctx.fillRect(x, y, w, h - wall);
    // The parapet catches what light the sky has.
    ctx.strokeStyle = `rgba(${roof.map((value) => value + 34)}, 0.9)`;
    ctx.lineWidth = size * 0.002;
    ctx.strokeRect(x + ctx.lineWidth / 2, y + ctx.lineWidth / 2, w - ctx.lineWidth, h - wall - ctx.lineWidth);
    ctx.fillStyle = `rgb(${roof.map((value) => Math.round(value * 0.46))})`;
    ctx.fillRect(x, y + h - wall, w, wall);
    // Plant on the roof: boxes, a tank, a hatch.
    const roofHeight = h - wall;
    for (let i = 0; i < 4; i++) {
      const bw = w * (0.08 + hash(house.seed, 20 + i, 244) * 0.18);
      const bh = roofHeight * (0.08 + hash(house.seed, 30 + i, 244) * 0.18);
      const bx = x + w * 0.1 + hash(house.seed, 40 + i, 244) * (w * 0.8 - bw);
      const by = y + roofHeight * 0.12 + hash(house.seed, 50 + i, 244) * (roofHeight * 0.74 - bh);
      ctx.fillStyle = "rgba(2, 3, 7, 0.6)";
      ctx.fillRect(bx + size * 0.002, by + size * 0.003, bw, bh);
      if (i === 3) {
        const r = Math.min(bw, bh) * 0.6;
        ctx.fillStyle = `rgb(${roof.map((value) => value + 13)})`;
        ctx.beginPath();
        ctx.arc(bx + bw / 2, by + bh / 2, r, 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.fillStyle = `rgb(${roof.map((value) => value + 9)})`;
        ctx.fillRect(bx, by, bw, bh);
      }
    }
    ctx.fillStyle = "rgba(64, 78, 104, 0.4)";
    windows(house, (wx, wy) => ctx.fillRect(wx * size, wy * size, WINDOW.w * size, WINDOW.h * size));
  }
};

/** @param {Ctx} ctx @param {number} x0 @param {number} y0 @param {number} x1 @param {number} y1 */
function line(ctx, x0, y0, x1, y1) {
  ctx.beginPath();
  ctx.moveTo(x0, y0);
  ctx.lineTo(x1, y1);
  ctx.stroke();
}

/**
 * The few windows with light: candles, a torch, somebody with a generator.
 * @param {number} from  which of the windows, as a band of their random number
 * @param {number} to
 */
const lit = (from, to) => (/** @type {Ctx} */ ctx, /** @type {number} */ size) => {
  for (const house of HOUSES) {
    windows(house, (wx, wy, key) => {
      const chance = hash(key, 1, 245);
      if (chance < from || chance >= to) return;
      const rgb = hash(key, 2, 245) < 0.8 ? "255, 190, 96" : "150, 226, 255";
      const [x, y] = [(wx + WINDOW.w / 2) * size, (wy + WINDOW.h / 2) * size];
      const reach = size * 0.017;
      const glow = ctx.createRadialGradient(x, y, 0, x, y, reach);
      glow.addColorStop(0, `rgba(${rgb}, 0.5)`);
      glow.addColorStop(1, `rgba(${rgb}, 0)`);
      ctx.fillStyle = glow;
      ctx.fillRect(x - reach, y - reach, reach * 2, reach * 2);
      ctx.fillStyle = `rgb(${rgb})`;
      ctx.fillRect(wx * size, wy * size, WINDOW.w * size, WINDOW.h * size);
    });
  }
};

const steady = lit(0, 0.03);
const wavering = lit(0.03, 0.055);

/**
 * "Blackout": the quarter from above on a night without power, roof beside roof, and a few
 * windows where somebody has a light of their own.
 * @type {import("./textures.js").FogStyle}
 */
export const blackout = {
  paint({ ctx, width, height, scale, cell }) {
    for (const [key, draw] of /** @type {const} */ ([["dystopia-blackout-city", city], ["dystopia-blackout-steady", steady]])) {
      ctx.fillStyle = scaledPattern(ctx, tile(key, 1024, draw), 10 * cell, scale);
      ctx.fillRect(0, 0, width, height);
    }
  },
  layers: [
    { texture: "dystopia-blackout-city", size: 1024, draw: city, cells: 10, motion: "still" },
    { texture: "dystopia-blackout-steady", size: 1024, draw: steady, cells: 10, motion: "still" },
    { texture: "dystopia-blackout-wavering", size: 1024, draw: wavering, cells: 10, motion: "twinkle", seconds: 11, phase: 0.4 },
  ],
};
