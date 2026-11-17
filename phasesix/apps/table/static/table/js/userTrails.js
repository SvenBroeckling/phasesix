// @ts-check
import { TRAIL_STYLE_NAMES } from "./tokenMotion.js";

/**
 * The users' movement trails: what the tokens a user moves leave behind, for everyone at the
 * table. A user chooses one under "Appearance" (table preferences, `trails` of the server's
 * `looks`); everyone else, and a move nobody is known to have made (the server gathering the
 * tokens), has the default. Whether trails show at all is each device's own matter: the
 * "token-motion" switch and "reduce effects" (`effectSettings.js`).
 */

/** The choices, in the order the settings offer them (`preferences.TRAIL_STYLES`). */
export const TOKEN_TRAIL_STYLES = Object.freeze(["none", ...TRAIL_STYLE_NAMES]);
/** Footsteps in the mover's colour: quiet enough for everyone who never chose. */
export const DEFAULT_TOKEN_TRAIL_STYLE = "steps";

/** @type {Map<number, string>} user id -> chosen trail style */
let chosen = new Map();

/**
 * A trail style, the default for a missing or retired name.
 * @param {unknown} value
 */
export function readTrailStyle(value) {
  return typeof value === "string" && TOKEN_TRAIL_STYLES.includes(value) ? value : DEFAULT_TOKEN_TRAIL_STYLE;
}

/**
 * The trails the members chose, from the server's `looks.trails` {user id: style}.
 * @param {unknown} trails
 */
export function setUserTrails(trails) {
  chosen = new Map(
    Object.entries(trails && typeof trails === "object" ? trails : {})
      .filter(([, style]) => typeof style === "string" && TOKEN_TRAIL_STYLES.includes(style))
      .map(([id, style]) => [Number(id), style]),
  );
}

/**
 * Change one user's trail here (the user's own choice, before the server confirms it).
 * @param {number | null} userId
 * @param {string} style
 */
export function setUserTrail(userId, style) {
  if (userId == null) return;
  chosen.set(userId, readTrailStyle(style));
}

/**
 * The trail behind the tokens a user moves; the default for an unknown mover.
 * @param {number | null} userId
 */
export function userTrail(userId) {
  return (userId != null && chosen.get(userId)) || DEFAULT_TOKEN_TRAIL_STYLE;
}
