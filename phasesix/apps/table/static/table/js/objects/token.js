// @ts-check
/**
 * Token appearance in `data`: `border {color, width}`, `shape`, `frame` (see tokenFrames.js),
 * `health`, a Sternlos character's `civic {score, stars}` and a character's `status_effects` (both
 * written by the server only), and the GM's switches `hide_status` / `hide_civic` (players never get
 * them nor what they hide). Values come from other users, so they are validated before they reach CSS. The colour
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

/** Colours a status effect may have (`StatusEffect.color_class` without `text-`). */
export const STATUS_COLORS = ["white", "info", "success", "primary", "secondary", "warning", "danger"];
const STATUS_ICON = /^(fas|far|fab) fa-[a-z0-9-]+$/;

/**
 * @typedef {Object} StatusEffect
 * @property {string} name  in the page's language
 * @property {string} icon  Font Awesome classes, e.g. "fas fa-tint"
 * @property {string} color  one of STATUS_COLORS
 * @property {number} value  how often it stacks, at least 1
 */

/**
 * A character token's status effects, checked; [] for none.
 * @param {Record<string, any>} data
 * @returns {StatusEffect[]}
 */
export function readStatusEffects(data) {
  const raw = data && data.status_effects;
  if (!Array.isArray(raw)) return [];
  const lang = (document.documentElement.lang || "en").slice(0, 2);
  return raw
    .filter((effect) => effect && typeof effect === "object" && STATUS_ICON.test(effect.icon))
    .map((effect) => {
      const names = effect.name && typeof effect.name === "object" ? effect.name : {};
      const name = names[lang] || names.en || Object.values(names).find((n) => typeof n === "string" && n) || "";
      const value = Math.max(1, Math.min(99, Math.trunc(Number(effect.value)) || 1));
      return {
        name: String(name),
        icon: effect.icon,
        color: STATUS_COLORS.includes(effect.color) ? effect.color : "white",
        value,
      };
    });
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
