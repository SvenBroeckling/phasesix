// @ts-check
/**
 * Token appearance in `data`: `border {color, width}`, `shape`, `frame` (see tokenFrames.js),
 * `health` and a Sternlos character's `civic {score, stars}` (written by the server only). Values come from other users, so they are validated before they reach CSS. The colour
 * tints every frame; the width is the classic frame's. Older tokens may still carry a border
 * `style` and `glow`: they are ignored.
 */

/**
 * @typedef {"round" | "square"} TokenShape
 * @typedef {Object} Border
 * @property {string} color  #rrggbb
 * @property {number} width  world px
 */

export const SHAPES = /** @type {const} */ (["round", "square"]);
export const MAX_BORDER_WIDTH = 24;

/** @type {Border} */
export const DEFAULT_BORDER = Object.freeze({ color: "#c9a227", width: 4 });

/**
 * @param {Record<string, any>} data
 * @returns {Border}
 */
export function readBorder(data) {
  const raw = data && typeof data.border === "object" && data.border ? data.border : {};
  return {
    color: /^#[0-9a-f]{6}$/i.test(raw.color) ? raw.color : DEFAULT_BORDER.color,
    width: clamp(raw.width, 0, MAX_BORDER_WIDTH, DEFAULT_BORDER.width),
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

export const CIVIC_STARS = 5;

/**
 * A Sternlos character's civic score: 0 to 100, with 0 (unrated) to 5 stars. Null for every other
 * token (no stars shown).
 * @param {Record<string, any>} data
 * @returns {{score: number, stars: number} | null}
 */
export function readCivic(data) {
  const raw = data && data.civic;
  if (!raw || typeof raw !== "object") return null;
  const score = Number(raw.score);
  const stars = Number(raw.stars);
  if (!Number.isInteger(score) || !Number.isInteger(stars)) return null;
  return { score: Math.min(100, Math.max(0, score)), stars: Math.min(CIVIC_STARS, Math.max(0, stars)) };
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
