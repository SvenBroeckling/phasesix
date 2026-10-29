// @ts-check

/**
 * The table cloth's bundled patterns: seamless SVG tiles in `../patterns/`, white with alpha, so
 * they take any colour (`patternImage`). `size` is the tile in world px at scale 1; `detail` the size of its
 * features (a board, a hexagon, a motif), which decides when it fades out as the table zooms
 * out (see `ClothPattern.js`). The server keeps the same
 * keys in `table_settings.PATTERNS`, plus `image` (the uploaded cloth image, see `Cloth.js`).
 * Sources and licences: `../patterns/LICENSE.md`.
 *
 * @typedef {{label: import("./i18n.js").LabelKey, size: [number, number], detail: number}} ClothPattern
 */

/** @type {Record<string, ClothPattern>} */
export const PATTERNS = {
  grain: { label: "pattern.grain", size: [200, 200], detail: 200 },
  linen: { label: "pattern.linen", size: [64, 64], detail: 64 },
  marble: { label: "pattern.marble", size: [256, 256], detail: 128 },
  planks: { label: "pattern.planks", size: [256, 256], detail: 64 },
  flagstones: { label: "pattern.flagstones", size: [256, 256], detail: 64 },
  cobbles: { label: "pattern.cobbles", size: [128, 128], detail: 32 },
  hex: { label: "pattern.hex", size: [60, 34.641], detail: 34.641 },
  argyle: { label: "pattern.argyle", size: [96, 128], detail: 64 },
  scales: { label: "pattern.scales", size: [40, 24], detail: 24 },
  damask: { label: "pattern.damask", size: [140, 200], detail: 100 },
  stars: { label: "pattern.stars", size: [256, 256], detail: 128 },
  topo: { label: "pattern.topo", size: [320, 320], detail: 160 },
  circuit: { label: "pattern.circuit", size: [192, 192], detail: 48 },
};

/** The uploaded cloth image as a pattern, repeated at its own size. */
export const IMAGE_PATTERN = "image";

/**
 * @typedef {Object} PatternSettings
 * @property {boolean} enabled
 * @property {string} key  a key of `PATTERNS` or `IMAGE_PATTERN`
 * @property {string | null} color  `#rrggbb`; null derives it from the background colour
 * @property {number} opacity  0…1
 * @property {number} scale  0.25…4
 */

/** @type {PatternSettings} */
export const PATTERN_DEFAULTS = { enabled: false, key: "linen", color: null, opacity: 0.3, scale: 1 };

/**
 * A table's pattern, complete (like the server's `table_settings.pattern`).
 * @param {Partial<PatternSettings> | null | undefined} pattern
 * @returns {PatternSettings}
 */
export function readPattern(pattern) {
  return { ...PATTERN_DEFAULTS, ...(pattern || {}) };
}

/** @param {string} key */
export function patternUrl(key) {
  return new URL(`../patterns/${key}.svg`, import.meta.url).href;
}

/**
 * The pattern's colour when none is chosen: the background colour, lightened on a dark cloth
 * and darkened on a light one, so the pattern reads as part of the cloth.
 * @param {string | null | undefined} background  `#rrggbb`
 */
export function derivedPatternColor(background) {
  const match = /^#([0-9a-f]{6})$/i.exec(background || "");
  const value = match ? parseInt(match[1], 16) : 0x1b1d22;
  const rgb = [(value >> 16) & 255, (value >> 8) & 255, value & 255];
  const luminance = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255;
  const [target, amount] = luminance < 0.5 ? [255, 0.55] : [0, 0.45];
  return `#${rgb
    .map((channel) => Math.round(channel + (target - channel) * amount).toString(16).padStart(2, "0"))
    .join("")}`;
}

/** `patternSource` results by key and colour. @type {Map<string, Promise<{url: string, tile: string, filtered: boolean}>>} */
const sources = new Map();
/** Bitmaps of filtered tiles (CSS images) by key, colour and size step. @type {Map<string, Promise<string>>} */
const bitmaps = new Map();
/**
 * Bitmap sizes (the tile's longer side, device px) lie within these, in steps of 2^(1/8): a
 * bitmap is at most 9 % larger than the tile it shows (fine noise would look finer otherwise),
 * and there are at most 8 sizes per doubling of the zoom.
 */
const BITMAP_MIN = 32;
const BITMAP_MAX = 2048;
const BITMAP_STEPS = 8;

/**
 * The pattern's tile in `color`, as a CSS image (`url(…)`): the tile drawn in the colour, keeping
 * its alpha. This looks the same as a layer of the colour masked by the tile, but a browser draws
 * a repeated background image natively, where a repeated mask made Firefox's (hardware) WebRender
 * pan and zoom several times slower. Tiles with filters of their own (the noise of grain,
 * marble and topo) come as a bitmap for `size` (see `BITMAP_STEPS`): an SVG image is rasterized
 * again for every size it is shown at, and their filters made each zoom step slow.
 * @param {string} key  a key of `PATTERNS`
 * @param {string} color  `#rrggbb`
 * @param {number} size  the tile's longer side on screen in device px
 * @returns {Promise<{image: string, size: number}>}  the image and the tile size it is sharp up to
 */
export async function patternImage(key, color, size) {
  const source = await patternSource(key, color);
  if (!source.filtered) return { image: `url("${source.url}")`, size: Infinity };
  const step = Math.round(Math.min(BITMAP_MAX, Math.max(BITMAP_MIN, 2 ** (Math.ceil(Math.log2(Math.max(1, size)) * BITMAP_STEPS) / BITMAP_STEPS))));
  const id = `${key} ${color} ${step}`;
  let bitmap = bitmaps.get(id);
  if (!bitmap) {
    const [width, height] = PATTERNS[key].size;
    const scale = step / Math.max(width, height);
    bitmap = rasterize(source.tile, color, Math.max(1, Math.round(width * scale)), Math.max(1, Math.round(height * scale))).then(
      (url) => `url("${url}")`,
      // Without a bitmap the SVG still shows, only slower to zoom.
      () => `url("${source.url}")`,
    );
    bitmaps.set(id, bitmap);
  }
  return { image: await bitmap, size: step };
}

/**
 * The tile in `color` as an SVG data URL (`url`): it draws the tile (an SVG used as an image can't
 * load other files, so it goes in as a data URL, `tile`) through a filter that fills it with the
 * colour. `filtered`: the tile has filters of its own.
 * @param {string} key
 * @param {string} color
 */
function patternSource(key, color) {
  const id = `${key} ${color}`;
  let source = sources.get(id);
  if (!source) {
    source = fetch(patternUrl(key))
      .then((response) => {
        if (!response.ok) throw new Error(`pattern ${key}: ${response.status}`);
        return response.text();
      })
      .then((tile) => {
        const [width, height] = PATTERNS[key].size;
        const source = `data:image/svg+xml,${encodeURIComponent(tile)}`;
        const svg =
          `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">` +
          `<filter id="c" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB">` +
          `<feFlood flood-color="${color}"/><feComposite in2="SourceGraphic" operator="in"/></filter>` +
          `<image href="${source}" width="${width}" height="${height}" filter="url(#c)"/></svg>`;
        return { url: `data:image/svg+xml,${encodeURIComponent(svg)}`, tile: source, filtered: tile.includes("<filter") };
      });
    sources.set(id, source);
    // A failed load may work next time.
    source.catch(() => sources.delete(id));
  }
  return source;
}

/**
 * The tile (an SVG data URL) drawn into a bitmap of `width` × `height` and filled with `color`
 * where it has alpha, as an object URL. (Drawn into a canvas, the recoloured SVG's nested image
 * stays empty, so the canvas does the colouring.)
 * @param {string} url
 * @param {string} color
 * @param {number} width
 * @param {number} height
 * @returns {Promise<string>}
 */
async function rasterize(url, color, width, height) {
  const image = new Image(width, height);
  image.src = url;
  await image.decode();
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("no canvas");
  context.drawImage(image, 0, 0, width, height);
  context.globalCompositeOperation = "source-in";
  context.fillStyle = color;
  context.fillRect(0, 0, width, height);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve));
  if (!blob) throw new Error("no bitmap");
  return URL.createObjectURL(blob);
}
