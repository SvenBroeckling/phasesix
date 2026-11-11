// @ts-check
import { hash, noise, paintGrain, paintNoise, scaledPattern, tile } from "./textures.js";

/** Ink of the chart: sepia lines, a faded red for the main rhumbs. */
const INK = "74, 52, 30";
const RED = "150, 52, 36";

/**
 * Watercolour washes of the sea: pale teal where the noise is high, soft at the edges.
 * @param {number} seed
 * @param {number} strength  their highest alpha, 0..255
 */
const wash = (seed, strength) => (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed, period: 2, octaves: 5 }), (v) => {
    const t = Math.min(1, Math.max(0, (v - 0.45) / 0.35));
    return [96, 150, 146, Math.round(t * t * strength)];
  });

/**
 * Draw on a tile and on its copies across every edge, so whatever reaches over one continues on
 * the other side.
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} size
 * @param {() => void} draw
 */
function seamless(ctx, size, draw) {
  for (const dx of [-size, 0, size]) {
    for (const dy of [-size, 0, size]) {
      ctx.save();
      ctx.translate(dx, dy);
      draw();
      ctx.restore();
    }
  }
}

/**
 * A compass rose: a ring with degree ticks, sixteen points (the cardinal ones long, shaded on one
 * side) and a fleur-de-lis for north.
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} x
 * @param {number} y
 * @param {number} r
 */
function compassRose(ctx, x, y, r) {
  ctx.save();
  ctx.translate(x, y);
  ctx.strokeStyle = `rgba(${INK}, 0.75)`;
  ctx.lineWidth = Math.max(0.6, r * 0.018);
  for (const ring of [1, 0.92, 0.36]) {
    ctx.beginPath();
    ctx.arc(0, 0, r * ring, 0, Math.PI * 2);
    ctx.stroke();
  }
  for (let i = 0; i < 64; i++) {
    const angle = (i / 64) * Math.PI * 2;
    const inner = i % 4 ? 0.95 : 0.92;
    ctx.beginPath();
    ctx.moveTo(Math.cos(angle) * r * inner, Math.sin(angle) * r * inner);
    ctx.lineTo(Math.cos(angle) * r, Math.sin(angle) * r);
    ctx.stroke();
  }
  // Points from the shortest (by-points) to the cardinal ones, each half light and half shaded.
  for (const [count, length, width, offset] of /** @type {const} */ ([
    [8, 0.5, 0.07, Math.PI / 8],
    [4, 0.7, 0.1, Math.PI / 4],
    [4, 0.9, 0.13, 0],
  ])) {
    for (let i = 0; i < count; i++) {
      const angle = offset + (i / count) * Math.PI * 2 - Math.PI / 2;
      ctx.save();
      ctx.rotate(angle);
      for (const side of [-1, 1]) {
        ctx.beginPath();
        ctx.moveTo(0, 0);
        ctx.lineTo(r * length, 0);
        ctx.lineTo(r * 0.16, side * r * width);
        ctx.closePath();
        ctx.fillStyle = side < 0 ? `rgba(${INK}, 0.78)` : "rgba(240, 226, 192, 0.95)";
        ctx.fill();
        ctx.stroke();
      }
      ctx.restore();
    }
  }
  // North: a small fleur-de-lis beyond the ring.
  ctx.fillStyle = `rgba(${RED}, 0.85)`;
  ctx.beginPath();
  ctx.moveTo(0, -r * 1.02);
  ctx.quadraticCurveTo(r * 0.09, -r * 1.12, 0, -r * 1.24);
  ctx.quadraticCurveTo(-r * 0.09, -r * 1.12, 0, -r * 1.02);
  ctx.fill();
  for (const side of [-1, 1]) {
    ctx.beginPath();
    ctx.moveTo(0, -r * 1.04);
    ctx.quadraticCurveTo(side * r * 0.14, -r * 1.06, side * r * 0.1, -r * 1.18);
    ctx.quadraticCurveTo(side * r * 0.06, -r * 1.1, 0, -r * 1.04);
    ctx.fill();
  }
  ctx.fillStyle = `rgba(${INK}, 0.9)`;
  ctx.beginPath();
  ctx.arc(0, 0, r * 0.05, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

/**
 * A sea serpent in the old engravers' manner: coils rising out of the waves, a finned back, a
 * curled tail and a head with an open jaw; hatched in ink.
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} x  where it starts (its tail)
 * @param {number} y  the waterline
 * @param {number} s  scale (about its length / 160)
 * @param {number} flip  1 faces right, -1 left
 */
function seaSerpent(ctx, x, y, s, flip) {
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(s * flip, s);
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.strokeStyle = `rgba(${INK}, 0.82)`;
  ctx.fillStyle = "rgba(118, 136, 112, 0.55)";
  ctx.lineWidth = 1.4;
  // Three humps, each an arch above the water.
  for (const [from, to, rise] of [
    [0, 34, 22],
    [44, 84, 28],
    [94, 124, 20],
  ]) {
    ctx.beginPath();
    ctx.moveTo(from, 0);
    ctx.bezierCurveTo(from, -rise * 1.3, to, -rise * 1.3, to, 0);
    ctx.lineTo(to - 8, 0);
    ctx.bezierCurveTo(to - 8, -rise * 0.75, from + 8, -rise * 0.75, from + 8, 0);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    // Scales: short hatching across the hump.
    ctx.lineWidth = 0.6;
    for (let i = 1; i < 6; i++) {
      const u = from + ((to - from) * i) / 6;
      ctx.beginPath();
      ctx.moveTo(u, -rise * 0.62);
      ctx.lineTo(u + 2, -rise * 0.9);
      ctx.stroke();
    }
    ctx.lineWidth = 1.4;
    // A fin on its top.
    const mid = (from + to) / 2;
    ctx.beginPath();
    ctx.moveTo(mid - 7, -rise * 0.98);
    ctx.lineTo(mid - 2, -rise * 1.35);
    ctx.lineTo(mid + 1, -rise * 1.0);
    ctx.lineTo(mid + 5, -rise * 1.25);
    ctx.lineTo(mid + 8, -rise * 0.92);
    ctx.stroke();
  }
  // The tail curling up behind the first hump.
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.bezierCurveTo(-10, -8, -16, -24, -6, -28);
  ctx.bezierCurveTo(2, -30, 2, -20, -4, -20);
  ctx.stroke();
  // The neck and head rising from the water, jaws open.
  ctx.beginPath();
  ctx.moveTo(126, 0);
  ctx.bezierCurveTo(130, -26, 140, -42, 152, -46);
  ctx.lineTo(166, -44);
  ctx.lineTo(156, -40);
  ctx.lineTo(166, -34);
  ctx.lineTo(150, -36);
  ctx.bezierCurveTo(142, -30, 138, -16, 136, 0);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = `rgba(${INK}, 0.9)`;
  ctx.beginPath();
  ctx.arc(151, -43, 1.3, 0, Math.PI * 2);
  ctx.fill();
  // A plume of breath and the waves around it.
  ctx.strokeStyle = `rgba(${INK}, 0.6)`;
  ctx.lineWidth = 0.9;
  for (let i = 0; i < 3; i++) {
    ctx.beginPath();
    ctx.moveTo(168, -42 + i * 3);
    ctx.quadraticCurveTo(176 + i * 4, -50 - i * 2, 182 + i * 6, -44 + i * 3);
    ctx.stroke();
  }
  ctx.restore();
}

/**
 * The little wave marks engravers filled empty seas with: a row of small arcs.
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} x
 * @param {number} y
 * @param {number} count
 * @param {number} w  width of one arc
 */
function waveMarks(ctx, x, y, count, w) {
  ctx.beginPath();
  for (let i = 0; i < count; i++) {
    const left = x + i * w * 1.1;
    ctx.moveTo(left, y);
    ctx.quadraticCurveTo(left + w / 2, y - w * 0.45, left + w, y);
  }
  ctx.stroke();
}

/**
 * The chart's drawing, one repeat of it: rhumb lines radiating from two compass roses across the
 * whole tile, rows of wave marks, a sea serpent, a sailing ship and "hic sunt dracones".
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} size
 */
function chart(ctx, size) {
  paintGrain(ctx, size, { seed: 91, alpha: 0.07, colour: [92, 62, 30] });
  const roses = [
    [size * 0.27, size * 0.3, size * 0.09],
    [size * 0.76, size * 0.74, size * 0.065],
  ];
  // Rhumb lines first, under everything: 32 per rose, the eight main winds in red.
  seamless(ctx, size, () => {
    for (const [x, y] of roses) {
      for (let i = 0; i < 32; i++) {
        const angle = (i / 32) * Math.PI * 2;
        ctx.strokeStyle = i % 4 ? `rgba(${INK}, 0.2)` : `rgba(${RED}, 0.32)`;
        ctx.lineWidth = i % 4 ? 0.6 : 0.9;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(x + Math.cos(angle) * size * 1.5, y + Math.sin(angle) * size * 1.5);
        ctx.stroke();
      }
    }
  });
  ctx.lineCap = "round";
  ctx.strokeStyle = `rgba(${INK}, 0.38)`;
  ctx.lineWidth = 0.8;
  seamless(ctx, size, () => {
    for (let i = 0; i < 26; i++) {
      const x = hash(i, 1, 92) * size;
      const y = hash(i, 2, 92) * size;
      waveMarks(ctx, x, y, 2 + Math.floor(hash(i, 3, 92) * 4), size * 0.016);
    }
  });
  seamless(ctx, size, () => {
    for (const [x, y, r] of roses) compassRose(ctx, x, y, r);
    seaSerpent(ctx, size * 0.5, size * 0.47, size / 900, 1);
    seaSerpent(ctx, size * 0.18, size * 0.86, size / 1300, -1);
    ship(ctx, size * 0.66, size * 0.2, size / 1100);
  });
  ctx.fillStyle = `rgba(${INK}, 0.72)`;
  ctx.font = `italic ${Math.round(size * 0.026)}px Georgia, "Times New Roman", serif`;
  ctx.textAlign = "center";
  seamless(ctx, size, () => {
    ctx.fillText("hic sunt dracones", size * 0.61, size * 0.55);
    ctx.save();
    ctx.translate(size * 0.12, size * 0.6);
    ctx.rotate(-0.12);
    ctx.font = `italic ${Math.round(size * 0.019)}px Georgia, "Times New Roman", serif`;
    ctx.fillText("Mare Incognitum", 0, 0);
    ctx.restore();
  });
}

/**
 * A small galleon under sail, as charts put them on the sea lanes.
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} x
 * @param {number} y
 * @param {number} s
 */
function ship(ctx, x, y, s) {
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(s, s);
  ctx.lineJoin = "round";
  ctx.strokeStyle = `rgba(${INK}, 0.85)`;
  ctx.lineWidth = 1.3;
  ctx.fillStyle = "rgba(120, 82, 46, 0.55)";
  ctx.beginPath();
  ctx.moveTo(-40, -6);
  ctx.lineTo(42, -6);
  ctx.lineTo(32, 8);
  ctx.lineTo(-32, 8);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "rgba(244, 234, 206, 0.95)";
  for (const [mast, height, width] of [
    [-18, 46, 15],
    [6, 58, 18],
    [28, 40, 12],
  ]) {
    ctx.beginPath();
    ctx.moveTo(mast, -6);
    ctx.lineTo(mast, -6 - height);
    ctx.stroke();
    for (const level of [0.32, 0.68]) {
      const top = -6 - height * (level + 0.26);
      const bottom = -6 - height * level + 4;
      ctx.beginPath();
      ctx.moveTo(mast - width / 2, top);
      ctx.quadraticCurveTo(mast + 4, (top + bottom) / 2, mast - width / 2, bottom);
      ctx.lineTo(mast + width / 2, bottom);
      ctx.quadraticCurveTo(mast + width / 2 + 6, (top + bottom) / 2, mast + width / 2, top);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    }
  }
  ctx.fillStyle = `rgba(${RED}, 0.85)`;
  ctx.beginPath();
  ctx.moveTo(6, -64);
  ctx.lineTo(18, -61);
  ctx.lineTo(6, -58);
  ctx.closePath();
  ctx.fill();
  ctx.strokeStyle = `rgba(${INK}, 0.5)`;
  waveMarks(ctx, -46, 14, 8, 11);
  ctx.restore();
}

/**
 * "Old sea chart": the unknown sea of a portolan chart, aged paper washed in pale teal, criss-
 * crossed by rhumb lines from its compass roses, with wave marks, a galleon and a sea serpent
 * where the knowledge ends. It stands still.
 * @type {import("./index.js").FogStyle}
 */
export default {
  id: "seachart",
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = "rgb(226, 212, 176)";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("seachart-wash-1", 256, wash(93, 110)), 20 * cell, scale);
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = scaledPattern(ctx, tile("seachart-wash-2", 256, wash(94, 60)), 9 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [{ texture: "seachart-chart", size: 1024, draw: chart, cells: 16, motion: "still" }],
};
