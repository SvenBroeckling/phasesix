// @ts-check
/**
 * Textures generated in code, once per page: seamless noise and grain in small canvases, for the
 * fog styles and the smog effect. A copy of what Taflor's sea-pack uses for its fog, since a
 * plugin imports only `@taflor/api` and its own files.
 */

/**
 * What a fog style is (Taflor's registry `fogStyles`), as far as this pack uses it.
 * @typedef {Object} FogPaint
 * @property {CanvasRenderingContext2D} ctx
 * @property {number} width  canvas px
 * @property {number} height
 * @property {number} scale  canvas px per world px
 * @property {number} cell  the grid cell in world px
 *
 * @typedef {Object} FogLayer  a tile repeated over the map, `cells` grid cells per repeat
 * @property {string} texture  the tile's key
 * @property {number} size  the tile's px per side
 * @property {(ctx: CanvasRenderingContext2D, size: number) => void} draw
 * @property {number} cells
 * @property {"drift" | "twinkle" | "still"} motion
 * @property {number} [seconds]  one loop
 * @property {[number, number]} [direction]  repeats per loop
 * @property {number} [opacity]
 * @property {number} [phase]
 *
 * @typedef {Object} FogStyle
 * @property {(paint: FogPaint) => void} paint  the still base, opaque
 * @property {FogLayer[]} [layers]
 */

/** @type {Map<string, HTMLCanvasElement>} */
const tiles = new Map();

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
