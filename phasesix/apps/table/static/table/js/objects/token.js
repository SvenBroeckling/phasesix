// @ts-check
/**
 * Token appearance in `data`: `border {color, width, style, glow}`, `shape` and `health`. Values
 * come from other users, so they are validated before they reach CSS.
 */

/**
 * @typedef {"solid" | "double" | "dashed" | "glow"} BorderStyle
 * @typedef {"round" | "square"} TokenShape
 * @typedef {Object} Border
 * @property {string} color  #rrggbb
 * @property {number} width  world px
 * @property {BorderStyle} style
 * @property {number} glow  glow radius in world px
 */

export const BORDER_STYLES = /** @type {const} */ (["solid", "double", "dashed", "glow"]);
export const SHAPES = /** @type {const} */ (["round", "square"]);
export const MAX_BORDER_WIDTH = 24;
export const MAX_GLOW = 48;

/** @type {Border} */
export const DEFAULT_BORDER = Object.freeze({ color: "#c9a227", width: 4, style: "solid", glow: 0 });

/**
 * @param {Record<string, any>} data
 * @returns {Border}
 */
export function readBorder(data) {
  const raw = data && typeof data.border === "object" && data.border ? data.border : {};
  return {
    color: /^#[0-9a-f]{6}$/i.test(raw.color) ? raw.color : DEFAULT_BORDER.color,
    width: clamp(raw.width, 0, MAX_BORDER_WIDTH, DEFAULT_BORDER.width),
    style: BORDER_STYLES.includes(raw.style) ? raw.style : DEFAULT_BORDER.style,
    glow: clamp(raw.glow, 0, MAX_GLOW, DEFAULT_BORDER.glow),
  };
}

/**
 * @param {Record<string, any>} data
 * @returns {TokenShape}
 */
export function readShape(data) {
  return data && data.shape === "square" ? "square" : "round";
}

/**
 * @param {Record<string, any>} data
 * @returns {{value: number, max: number} | null}
 */
export function readHealth(data) {
  const raw = data && data.health;
  if (!raw || typeof raw !== "object") return null;
  const max = Number(raw.max);
  const value = Number(raw.value);
  if (!Number.isFinite(max) || max <= 0 || !Number.isFinite(value)) return null;
  return { value: Math.max(0, Math.min(value, max)), max };
}

/**
 * @param {unknown} value
 * @param {number} min
 * @param {number} max
 * @param {number} fallback
 */
function clamp(value, min, max, fallback) {
  const number = Number(value);
  return Number.isFinite(number) ? Math.min(max, Math.max(min, number)) : fallback;
}
