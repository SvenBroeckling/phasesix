// @ts-check

/**
 * The table cloth's bundled patterns: seamless SVG tiles in `../patterns/`, white with alpha, so
 * they take any colour (`patternImage`). `size` is the tile in world px at scale 1; `detail` the size of its
 * features (a board, a hexagon, a motif), which decides when it fades out as the table zooms
 * out (see `ClothPattern.js`). The server keeps the same
 * keys in `table_settings.PATTERNS`, plus `image` (the uploaded cloth image, see `Cloth.js`).
 * Sources and licences: `../patterns/LICENSE.md`.
 *
 * `noise`: the tile draws noise with filters of its own (feTurbulence), which Firefox draws slowly
 * at large sizes; up to this many device px on screen it stays an SVG there, above it shows as a
 * bitmap (see `bakePattern`, `ClothPattern.js`). The limit follows how fast the filters are: one
 * draw in Firefox at 512 px takes grain 20 ms, marble 38 ms and topo 50 ms (about 4× that in the
 * page, at every new size), at 256 px 7–12 ms.
 *
 * @typedef {{label: import("./i18n.js").LabelKey, size: [number, number], detail: number, noise?: number}} ClothPattern
 */

/** @type {Record<string, ClothPattern>} */
export const PATTERNS = {
  grain: { label: "pattern.grain", size: [200, 200], detail: 200, noise: 512 },
  linen: { label: "pattern.linen", size: [64, 64], detail: 64 },
  marble: { label: "pattern.marble", size: [256, 256], detail: 128, noise: 256 },
  planks: { label: "pattern.planks", size: [256, 256], detail: 64 },
  flagstones: { label: "pattern.flagstones", size: [256, 256], detail: 64 },
  cobbles: { label: "pattern.cobbles", size: [128, 128], detail: 32 },
  hex: { label: "pattern.hex", size: [60, 34.641], detail: 34.641 },
  argyle: { label: "pattern.argyle", size: [96, 128], detail: 64 },
  scales: { label: "pattern.scales", size: [40, 24], detail: 24 },
  damask: { label: "pattern.damask", size: [140, 200], detail: 100 },
  stars: { label: "pattern.stars", size: [256, 256], detail: 128 },
  topo: { label: "pattern.topo", size: [320, 320], detail: 160, noise: 256 },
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

/** The tiles' SVG source by key. @type {Map<string, Promise<string>>} */
const tiles = new Map();
/** `patternImage` results by key and colour. @type {Map<string, Promise<string>>} */
const images = new Map();
/**
 * `bakePattern` draws a tile in strips of at most this many pixels, each in a task of its own:
 * the slowest noise tile (topo) costs Firefox up to about 0.4 ms per 1000 px, so a strip takes up
 * to about 30 ms.
 */
const STRIP_PIXELS = 2048 * 32;

/**
 * The tile's SVG source.
 * @param {string} key
 */
function tileSource(key) {
  let tile = tiles.get(key);
  if (!tile) {
    tile = fetch(patternUrl(key)).then((response) => {
      if (!response.ok) throw new Error(`pattern ${key}: ${response.status}`);
      return response.text();
    });
    tiles.set(key, tile);
    // A failed load may work next time.
    tile.catch(() => tiles.delete(key));
  }
  return tile;
}

/**
 * The pattern's tile in `color`, as a CSS image (`url("data:…")`): an SVG that draws the tile and
 * fills its shapes with the colour, keeping their alpha. This looks the same as a layer of the
 * colour masked by the tile, but a browser draws a repeated background image natively, where a
 * repeated mask made Firefox's (hardware) WebRender pan and zoom several times slower.
 * @param {string} key  a key of `PATTERNS`
 * @param {string} color  `#rrggbb`
 * @returns {Promise<string>}
 */
export function patternImage(key, color) {
  const id = `${key} ${color}`;
  let image = images.get(id);
  if (!image) {
    image = tileSource(key).then((tile) => {
      const [width, height] = PATTERNS[key].size;
      // An SVG used as an image can't load other files, so the tile goes in as a data URL.
      const source = `data:image/svg+xml,${encodeURIComponent(tile)}`;
      const svg =
        `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">` +
        `<filter id="c" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB">` +
        `<feFlood flood-color="${color}"/><feComposite in2="SourceGraphic" operator="in"/></filter>` +
        `<image href="${source}" width="${width}" height="${height}" filter="url(#c)"/></svg>`;
      return `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;
    });
    images.set(id, image);
    // A failed load may work next time.
    image.catch(() => images.delete(id));
  }
  return image;
}

/**
 * A noise tile (see `noise`) in `color` as a bitmap of `size` px on its longer side, as an object URL
 * (the caller revokes it). Firefox draws an SVG image again on the main thread at every size it is
 * shown at, and a noise tile's filters make that slow (up to 0.9 s for a large tile, at every
 * camera settle and zoom step); a bitmap only has to be scaled. The tile is drawn in strips (each
 * an SVG of its own whose viewBox shows only that strip, so the filters work on the strip alone;
 * the pixels are the same as in one draw), one task each, then filled with the colour where it
 * has alpha and encoded. `cancelled` is asked between the strips.
 * @param {string} key  a key of `PATTERNS`
 * @param {string} color  `#rrggbb`
 * @param {number} size
 * @param {() => boolean} cancelled
 * @returns {Promise<string | null>}  null when cancelled
 */
export async function bakePattern(key, color, size, cancelled) {
  const tile = await tileSource(key);
  const [tileWidth, tileHeight] = PATTERNS[key].size;
  const scale = size / Math.max(tileWidth, tileHeight);
  const width = Math.max(1, Math.round(tileWidth * scale));
  const height = Math.max(1, Math.round(tileHeight * scale));
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("no canvas");
  const root = /<svg[^>]*>/.exec(tile)?.[0];
  if (!root) throw new Error(`pattern ${key}: no svg`);
  const rows = Math.max(1, Math.floor(STRIP_PIXELS / width));
  for (let top = 0; top < height; top += rows) {
    if (cancelled()) return null;
    const bottom = Math.min(height, top + rows);
    const viewTop = top / scale;
    const viewHeight = (bottom - top) / scale;
    const strip = tile.replace(
      root,
      `<svg xmlns="http://www.w3.org/2000/svg" width="${tileWidth}" height="${viewHeight}" viewBox="0 ${viewTop} ${tileWidth} ${viewHeight}" preserveAspectRatio="none">`,
    );
    const image = new Image();
    image.src = `data:image/svg+xml,${encodeURIComponent(strip)}`;
    await image.decode();
    if (cancelled()) return null;
    context.drawImage(image, 0, top, width, bottom - top);
    await new Promise((resolve) => setTimeout(resolve));
  }
  context.globalCompositeOperation = "source-in";
  context.fillStyle = color;
  context.fillRect(0, 0, width, height);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve));
  if (!blob) throw new Error("no bitmap");
  return cancelled() ? null : URL.createObjectURL(blob);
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
