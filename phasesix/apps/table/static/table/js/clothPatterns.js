// @ts-check

/**
 * The table cloth's bundled patterns: seamless SVG tiles in `../patterns/`, used as alpha masks
 * so they take any colour. `size` is the tile in world px at scale 1; `detail` the size of its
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
