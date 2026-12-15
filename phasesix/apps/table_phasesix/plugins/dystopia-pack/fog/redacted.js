// @ts-check
import { hash, noise, paintNoise, scaledPattern, tile, wrapped } from "./textures.js";

/** @typedef {CanvasRenderingContext2D} Ctx */

/** The sheet: greyish official paper with darker, handled patches. */
const sheet = (/** @type {Ctx} */ ctx, /** @type {number} */ size) =>
  paintNoise(ctx, size, noise(size, { seed: 221, period: 2, octaves: 6 }), (v) => {
    const t = 0.82 + v * 0.18;
    return [Math.round(212 * t), Math.round(206 * t), Math.round(190 * t), 255];
  });

/** Lines of type in a tile, and how many of them make a paragraph. */
const LINES = 26;

/**
 * The file's text: lines of greeked type, most passages blacked out with a broad pen, and two
 * stamps. Every word that shows is made up.
 * @param {Ctx} ctx
 * @param {number} size
 */
const text = (ctx, size) => {
  // The sheet belongs to the tile, so the base's blurred bars don't show between the lines.
  ctx.drawImage(tile("dystopia-redacted-sheet", 256, sheet), 0, 0, size, size);
  const step = size / LINES;
  for (let line = 0; line < LINES; line++) {
    const y = line * step;
    // A blank line between the paragraphs.
    if (line % 9 === 8) continue;
    const indent = line % 9 === 0 ? size * 0.07 : 0;
    const end = line % 9 === 7 ? size * (0.35 + hash(line, 1, 222) * 0.3) : size * 0.97;
    for (let x = size * 0.03 + indent, word = 0; x < end; word++) {
      const length = Math.min(end - x, size * (0.02 + hash(line, 10 + word, 222) * 0.07));
      // Letters as short upright strokes: type to the eye, nothing to read.
      ctx.fillStyle = "rgba(42, 42, 46, 0.78)";
      for (let at = 0, letter = 0; at < length - step * 0.2; letter++) {
        const tall = hash(letter, line * 40 + word, 223);
        const width = step * 0.22;
        const height = step * (tall > 0.7 ? 0.52 : 0.36);
        ctx.fillRect(x + at, y + step * 0.74 - height, width * 0.42, height);
        ctx.fillRect(x + at, y + step * (tall > 0.4 ? 0.66 : 0.4), width * 0.9, step * 0.08);
        at += width * 1.25;
      }
      x += length + size * 0.014;
    }
    // The black bars: one or two per line, some lines whole.
    const bars = hash(line, 2, 224) < 0.22 ? 0 : hash(line, 2, 224) < 0.75 ? 1 : 2;
    for (let i = 0; i < bars; i++) {
      const whole = hash(line, 3 + i, 224) > 0.82;
      const from = whole ? size * 0.03 : size * (0.04 + hash(line, 5 + i, 224) * 0.6);
      const length = whole ? end - from : Math.min(end - from, size * (0.12 + hash(line, 7 + i, 224) * 0.36));
      if (length < size * 0.03) continue;
      ctx.fillStyle = "rgb(14, 14, 16)";
      ctx.beginPath();
      // Drawn by hand with a ruler: the ends aren't quite square.
      ctx.moveTo(from, y + step * 0.14);
      ctx.lineTo(from + length, y + step * (0.1 + hash(line, 9 + i, 224) * 0.08));
      ctx.lineTo(from + length + step * 0.1, y + step * 0.88);
      ctx.lineTo(from - step * 0.08, y + step * (0.84 + hash(line, 11 + i, 224) * 0.08));
      ctx.closePath();
      ctx.fill();
    }
  }
  stampMark(ctx, size, { x: 0.72, y: 0.31, turn: -0.2, text: "NOTICE 14-B", seed: 225 });
  stampMark(ctx, size, { x: 0.27, y: 0.8, turn: 0.13, text: "WITHHELD", seed: 226 });
};

/**
 * A red rubber stamp, its ink patchy.
 * @param {Ctx} ctx
 * @param {number} size
 * @param {{x: number, y: number, turn: number, text: string, seed: number}} options
 */
function stampMark(ctx, size, { x, y, turn, text: words, seed }) {
  const height = size * 0.062;
  const width = height * (words.length * 0.72 + 1);
  wrapped(size, x * size, y * size, width / 2 + height, (cx, cy) => {
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(turn);
    ctx.strokeStyle = ctx.fillStyle = "rgba(186, 26, 30, 0.82)";
    ctx.lineWidth = size * 0.007;
    ctx.strokeRect(-width / 2, -height, width, height * 2);
    ctx.lineWidth = size * 0.0025;
    ctx.strokeRect(-width / 2 + size * 0.01, -height + size * 0.01, width - size * 0.02, height * 2 - size * 0.02);
    ctx.font = `bold ${Math.round(height * 1.15)}px "Courier New", "Liberation Mono", monospace`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(words, 0, size * 0.003, width - size * 0.04);
    // Where the rubber didn't touch the paper.
    ctx.fillStyle = "rgba(206, 200, 186, 0.75)";
    for (let i = 0; i < 46; i++) {
      const r = size * (0.001 + hash(i, 3, seed) * 0.0026);
      ctx.fillRect((hash(i, 1, seed) - 0.5) * width, (hash(i, 2, seed) - 0.5) * height * 2, r * 2, r * 1.4);
    }
    ctx.restore();
  });
}

/** A lamp passing over the sheet. */
const sheen = (/** @type {Ctx} */ ctx, /** @type {number} */ size) => {
  const gradient = ctx.createLinearGradient(0, 0, size, 0);
  gradient.addColorStop(0.2, "rgba(255, 252, 236, 0)");
  gradient.addColorStop(0.5, "rgba(255, 252, 236, 0.22)");
  gradient.addColorStop(0.8, "rgba(255, 252, 236, 0)");
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, size, size);
};

/**
 * "Redacted file": the map is a page of an official file whose interesting passages are blacked
 * out.
 * @type {import("./textures.js").FogStyle}
 */
export const redacted = {
  paint({ ctx, width, height, scale, cell }) {
    ctx.fillStyle = scaledPattern(ctx, tile("dystopia-redacted-text", 1024, text), 9 * cell, scale);
    ctx.fillRect(0, 0, width, height);
  },
  layers: [
    { texture: "dystopia-redacted-text", size: 1024, draw: text, cells: 9, motion: "still" },
    { texture: "dystopia-redacted-sheen", size: 128, draw: sheen, cells: 24, motion: "drift", seconds: 40, direction: [1, 0], opacity: 1 },
  ],
};
