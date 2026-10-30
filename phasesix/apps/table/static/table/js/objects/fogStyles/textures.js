// @ts-check

/**
 * Textures of the fog styles, generated in code once per page: tileable noise and star fields
 * drawn into small canvases. A style's still base paints them as canvas patterns; its moving
 * layers show them as CSS backgrounds (`tileUrl`, a PNG object URL kept for the page's life:
 * there are only a few).
 */

/** @type {Map<string, HTMLCanvasElement>} */
const tiles = new Map();
/** @type {Map<string, Promise<string>>} */
const urls = new Map();

/**
 * A tile canvas, drawn once per key.
 * @param {string} key
 * @param {number} size  px per side
 * @param {(ctx: CanvasRenderingContext2D, size: number) => void} draw
 */
export function tile(key, size, draw) {
  let canvas = tiles.get(key);
  if (!canvas) {
    canvas = document.createElement("canvas");
    canvas.width = canvas.height = size;
    draw(/** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d")), size);
    tiles.set(key, canvas);
  }
  return canvas;
}

/**
 * The tile as an image URL for CSS.
 * @param {string} key
 * @param {number} size
 * @param {(ctx: CanvasRenderingContext2D, size: number) => void} draw
 * @returns {Promise<string>}
 */
export function tileUrl(key, size, draw) {
  let url = urls.get(key);
  if (!url) {
    const canvas = tile(key, size, draw);
    url = new Promise((resolve, reject) =>
      canvas.toBlob((blob) => (blob ? resolve(URL.createObjectURL(blob)) : reject(new Error("fog texture"))), "image/png"),
    );
    urls.set(key, url);
  }
  return url;
}

/**
 * Seamless fractal gradient (Perlin) noise, scaled to 0..1, `size × size` values row by row.
 * Octave `o` has a lattice of `period * 2^o` cells across the tile (at least 8 px each), so
 * every octave wraps around exactly.
 * @param {number} size
 * @param {{seed: number, period?: number, octaves?: number, persistence?: number}} options
 * @returns {Float32Array}
 */
export function noise(size, { seed, period = 4, octaves = 5, persistence = 0.5 }) {
  const values = new Float32Array(size * size);
  let amplitude = 1;
  for (let octave = 0; octave < octaves; octave++) {
    const cells = period << octave;
    if (cells * 8 > size) break;
    const gx = new Float32Array(cells * cells);
    const gy = new Float32Array(cells * cells);
    for (let i = 0; i < gx.length; i++) {
      const angle = hash(i, octave, seed) * Math.PI * 2;
      gx[i] = Math.cos(angle);
      gy[i] = Math.sin(angle);
    }
    const step = cells / size;
    for (let y = 0; y < size; y++) {
      const fy = y * step;
      const y0 = Math.floor(fy);
      const dy = fy - y0;
      const v = fade(dy);
      const row0 = y0 * cells;
      const row1 = ((y0 + 1) % cells) * cells;
      for (let x = 0; x < size; x++) {
        const fx = x * step;
        const x0 = Math.floor(fx);
        const x1 = (x0 + 1) % cells;
        const dx = fx - x0;
        const u = fade(dx);
        const a = gx[row0 + x0] * dx + gy[row0 + x0] * dy;
        const b = gx[row0 + x1] * (dx - 1) + gy[row0 + x1] * dy;
        const c = gx[row1 + x0] * dx + gy[row1 + x0] * (dy - 1);
        const d = gx[row1 + x1] * (dx - 1) + gy[row1 + x1] * (dy - 1);
        const top = a + (b - a) * u;
        values[y * size + x] += (top + (c + (d - c) * u - top) * v) * amplitude;
      }
    }
    amplitude *= persistence;
  }
  let low = Infinity;
  let high = -Infinity;
  for (const value of values) {
    if (value < low) low = value;
    if (value > high) high = value;
  }
  const range = high - low || 1;
  for (let i = 0; i < values.length; i++) values[i] = (values[i] - low) / range;
  return values;
}

/**
 * Noise sampled through two more noises (domain warping): swirling, ink-like structures, still
 * seamless. `warp` is the largest shift as a share of the tile.
 * @param {number} size
 * @param {{seed: number, period?: number, octaves?: number, warp?: number}} options
 * @returns {Float32Array}
 */
export function warpedNoise(size, { seed, period = 3, octaves = 5, warp = 0.15 }) {
  const base = noise(size, { seed, period, octaves });
  const wx = noise(size, { seed: seed + 101, period: 2, octaves: 3 });
  const wy = noise(size, { seed: seed + 202, period: 2, octaves: 3 });
  const shift = warp * size * 2;
  const values = new Float32Array(size * size);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const i = y * size + x;
      values[i] = sampleWrapped(base, size, x + (wx[i] - 0.5) * shift, y + (wy[i] - 0.5) * shift);
    }
  }
  return values;
}

/**
 * A value of a tileable field between its pixels (bilinear, wrapping around).
 * @param {Float32Array} values
 * @param {number} size
 * @param {number} x
 * @param {number} y
 */
function sampleWrapped(values, size, x, y) {
  const x0 = Math.floor(x);
  const y0 = Math.floor(y);
  const tx = x - x0;
  const ty = y - y0;
  const c0 = ((x0 % size) + size) % size;
  const c1 = (c0 + 1) % size;
  const r0 = (((y0 % size) + size) % size) * size;
  const r1 = ((((y0 + 1) % size) + size) % size) * size;
  const top = values[r0 + c0] + (values[r0 + c1] - values[r0 + c0]) * tx;
  const bottom = values[r1 + c0] + (values[r1 + c1] - values[r1 + c0]) * tx;
  return top + (bottom - top) * ty;
}

/**
 * Fine grain: every pixel a random alpha up to `alpha` of one colour.
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} size
 * @param {{seed: number, alpha: number, colour: [number, number, number]}} options
 */
export function paintGrain(ctx, size, { seed, alpha, colour }) {
  const image = ctx.createImageData(size, size);
  const pixels = image.data;
  for (let i = 0; i < size * size; i++) {
    pixels[i * 4] = colour[0];
    pixels[i * 4 + 1] = colour[1];
    pixels[i * 4 + 2] = colour[2];
    pixels[i * 4 + 3] = Math.round(hash(i, 21, seed) * alpha * 255);
  }
  ctx.putImageData(image, 0, 0);
}

/**
 * Draw `draw(x, y)` at a point and at its copies across the tile's edges, so a shape that
 * reaches over an edge continues on the other side.
 * @param {number} size
 * @param {number} x
 * @param {number} y
 * @param {number} reach  how far the shape reaches from its point
 * @param {(x: number, y: number) => void} draw
 */
export function wrapped(size, x, y, reach, draw) {
  for (const dx of [-size, 0, size]) {
    for (const dy of [-size, 0, size]) {
      const cx = x + dx;
      const cy = y + dy;
      if (cx < -reach || cy < -reach || cx > size + reach || cy > size + reach) continue;
      draw(cx, cy);
    }
  }
}

/**
 * Ice crystals: six-armed dendrites with two pairs of side branches per arm, thin and pale.
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} size
 * @param {{seed: number, count: number}} options
 */
export function paintCrystals(ctx, size, { seed, count }) {
  ctx.lineCap = "round";
  for (let i = 0; i < count; i++) {
    const radius = (0.012 + hash(i, 13, seed) ** 2 * 0.045) * size;
    const turn = (hash(i, 14, seed) * Math.PI) / 3;
    ctx.strokeStyle = `rgba(240, 248, 255, ${0.18 + hash(i, 15, seed) * 0.32})`;
    ctx.lineWidth = 0.7 + radius / 40;
    wrapped(size, hash(i, 11, seed) * size, hash(i, 12, seed) * size, radius, (x, y) => {
      ctx.beginPath();
      for (let arm = 0; arm < 6; arm++) {
        const angle = turn + (arm * Math.PI) / 3;
        const cos = Math.cos(angle);
        const sin = Math.sin(angle);
        ctx.moveTo(x, y);
        ctx.lineTo(x + cos * radius, y + sin * radius);
        for (const at of [0.4, 0.7]) {
          const bx = x + cos * radius * at;
          const by = y + sin * radius * at;
          const length = radius * (1 - at) * 0.6;
          for (const side of [-1, 1]) {
            const branch = angle + (side * Math.PI) / 3;
            ctx.moveTo(bx, by);
            ctx.lineTo(bx + Math.cos(branch) * length, by + Math.sin(branch) * length);
          }
        }
      }
      ctx.stroke();
    });
  }
}

/**
 * Runes: small glowing glyphs of straight and curved strokes on a stem, each slightly turned.
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} size
 * @param {{seed: number, count: number, colour: string}} options  `colour` as "r, g, b"
 */
export function paintRunes(ctx, size, { seed, count, colour }) {
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  for (let i = 0; i < count; i++) {
    const height = (0.035 + hash(i, 33, seed) * 0.025) * size;
    const half = height / 2;
    const strokes = [0, 1, 2, 3, 4, 5].filter((stroke) => hash(i, 40 + stroke, seed) < 0.38);
    const turn = (hash(i, 34, seed) - 0.5) * 0.5;
    wrapped(size, hash(i, 31, seed) * size, hash(i, 32, seed) * size, height, (x, y) => {
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(turn);
      ctx.strokeStyle = `rgba(${colour}, ${0.55 + hash(i, 35, seed) * 0.35})`;
      ctx.shadowColor = `rgba(${colour}, 0.9)`;
      ctx.shadowBlur = height * 0.35;
      ctx.lineWidth = Math.max(1, height * 0.08);
      ctx.beginPath();
      ctx.moveTo(0, -half);
      ctx.lineTo(0, half);
      const w = height * 0.32;
      for (const stroke of strokes.length ? strokes : [0]) {
        if (stroke === 0) {
          ctx.moveTo(0, -half);
          ctx.lineTo(w, -half * 0.3);
        } else if (stroke === 1) {
          ctx.moveTo(0, half * 0.2);
          ctx.lineTo(-w, half * 0.75);
        } else if (stroke === 2) {
          ctx.moveTo(-w * 0.8, 0);
          ctx.lineTo(w * 0.8, 0);
        } else if (stroke === 3) {
          ctx.moveTo(0, -half * 0.6);
          ctx.arc(0, -half * 0.15, half * 0.45, -Math.PI / 2, Math.PI / 2);
        } else if (stroke === 4) {
          ctx.moveTo(0, -half * 0.2);
          ctx.lineTo(-w, -half * 0.7);
        } else {
          ctx.moveTo(-w * 0.7, half);
          ctx.lineTo(0, half * 0.55);
          ctx.lineTo(w * 0.7, half);
        }
      }
      ctx.stroke();
      ctx.restore();
    });
  }
}

/**
 * Paint noise into a tile: `colour(value)` gives `[r, g, b, a]` (0..255) per pixel.
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} size
 * @param {Float32Array} values
 * @param {(value: number) => [number, number, number, number]} colour
 */
export function paintNoise(ctx, size, values, colour) {
  const image = ctx.createImageData(size, size);
  const pixels = image.data;
  for (let i = 0; i < values.length; i++) {
    const [r, g, b, a] = colour(values[i]);
    pixels[i * 4] = r;
    pixels[i * 4 + 1] = g;
    pixels[i * 4 + 2] = b;
    pixels[i * 4 + 3] = a;
  }
  ctx.putImageData(image, 0, 0);
}

/**
 * Stars on a transparent tile: small soft dots, a few brighter ones with a faint glow, wrapped
 * around the edges so the tile repeats seamlessly.
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} size
 * @param {{seed: number, count: number, bright?: number, warm?: boolean}} options  `bright`: share of
 *   glowing stars; `warm` false: no warm tints (ice glints)
 */
export function paintStars(ctx, size, { seed, count, bright = 0.08, warm = true }) {
  for (let i = 0; i < count; i++) {
    const x = hash(i, 1, seed) * size;
    const y = hash(i, 2, seed) * size;
    const glow = hash(i, 3, seed) < bright;
    const radius = glow ? 1.2 + hash(i, 4, seed) * 1.1 : 0.45 + hash(i, 4, seed) * 0.7;
    // Mostly white, some faintly blue or warm.
    const tint = hash(i, 5, seed);
    const colour = tint < 0.2 ? "200, 215, 255" : tint > 0.88 && warm ? "255, 228, 196" : "240, 244, 255";
    for (const dx of [-size, 0, size]) {
      for (const dy of [-size, 0, size]) {
        const cx = x + dx;
        const cy = y + dy;
        if (cx < -8 || cy < -8 || cx > size + 8 || cy > size + 8) continue;
        if (glow) {
          const halo = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius * 4);
          halo.addColorStop(0, `rgba(${colour}, 0.35)`);
          halo.addColorStop(1, `rgba(${colour}, 0)`);
          ctx.fillStyle = halo;
          ctx.fillRect(cx - radius * 4, cy - radius * 4, radius * 8, radius * 8);
        }
        ctx.fillStyle = `rgba(${colour}, ${glow ? 1 : 0.55 + hash(i, 6, seed) * 0.45})`;
        ctx.beginPath();
        ctx.arc(cx, cy, radius, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }
}

/**
 * A pattern of a tile at `worldSize` world px per repeat on a canvas with `scale` canvas px per
 * world px (a style's base paint).
 * @param {CanvasRenderingContext2D} ctx
 * @param {HTMLCanvasElement} canvas  the tile
 * @param {number} worldSize
 * @param {number} scale
 */
export function scaledPattern(ctx, canvas, worldSize, scale) {
  const pattern = /** @type {CanvasPattern} */ (ctx.createPattern(canvas, "repeat"));
  const factor = (worldSize * scale) / canvas.width;
  pattern.setTransform(new DOMMatrix([factor, 0, 0, factor, 0, 0]));
  return pattern;
}

/** Perlin's quintic fade, smooth up to the second derivative. @param {number} t */
function fade(t) {
  return t * t * t * (t * (t * 6 - 15) + 10);
}

/**
 * A repeatable pseudo-random number in [0, 1) for (i, j, seed).
 * @param {number} i
 * @param {number} j
 * @param {number} seed
 */
export function hash(i, j, seed) {
  let h = Math.imul(i, 0x27d4eb2d) ^ Math.imul(j + 0x165667b1, 0x85ebca6b) ^ Math.imul(seed + 0x9e3779b9, 0xc2b2ae35);
  h = Math.imul(h ^ (h >>> 15), 0x2c1b3c6d);
  h = Math.imul(h ^ (h >>> 12), 0x297a2d39);
  return ((h ^ (h >>> 15)) >>> 0) / 4294967296;
}
