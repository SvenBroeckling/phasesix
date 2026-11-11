// @ts-check

/**
 * The users' colours: what marks a user's pings, rulers, dice cards and the like for everyone.
 * A user may choose one (table preferences, `colors` of the server's `looks`); everyone else has
 * an automatic one from their id. An object's own colour (a token's border, a path, a note)
 * always wins over this.
 */

/**
 * The palette of the Appearance settings: bright enough on the dark table, apart from each other.
 * Among them the seafaring coral red, weathered brass and deep sea teal.
 */
export const PALETTE = /** @type {const} */ ([
  "#ff6b6b",
  "#d6453d",
  "#ff9f43",
  "#feca57",
  "#b8923a",
  "#c8e66b",
  "#4cd964",
  "#2ecc9a",
  "#3dd6d0",
  "#1f8ea0",
  "#4fb3ff",
  "#6c8cff",
  "#9b7bff",
  "#c77dff",
  "#ff6fcf",
  "#ff8fa3",
  "#d9b38c",
  "#e8e8e8",
  "#a0aab4",
]);

/** @type {Map<number, string>} user id -> chosen colour */
let chosen = new Map();

/**
 * Whether a value is a colour a user may choose (`#rrggbb`).
 * @param {unknown} value
 * @returns {value is string}
 */
export function isUserColor(value) {
  return typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value);
}

/**
 * The colours the members chose, from the server's `looks.colors` {user id: "#rrggbb"}.
 * @param {unknown} colors
 */
export function setUserColors(colors) {
  chosen = new Map(
    Object.entries(colors && typeof colors === "object" ? colors : {})
      .filter(([, color]) => isUserColor(color))
      .map(([id, color]) => [Number(id), color]),
  );
}

/**
 * Change one user's colour here (the user's own choice, before the server confirms it).
 * @param {number | null} userId
 * @param {string} color  blank: automatic
 */
export function setUserColor(userId, color) {
  if (userId == null) return;
  if (isUserColor(color)) chosen.set(userId, color);
  else chosen.delete(userId);
}

/**
 * A user's colour: the chosen one, else the automatic one.
 * @param {number | null} userId
 */
export function userColor(userId) {
  return (userId != null && chosen.get(userId)) || automaticColor(userId);
}

/**
 * The colour a member chose (the table's `looks`), if any.
 * @param {number | null} userId
 * @returns {string | null}
 */
export function chosenUserColor(userId) {
  return (userId != null && chosen.get(userId)) || null;
}

/**
 * The colour of a user who chose none: hues spread by the golden angle, so neighbouring ids differ.
 * @param {number | null} userId
 */
export function automaticColor(userId) {
  const hue = Math.round(((userId || 0) * 137.508) % 360);
  return `hsl(${hue} 85% 62%)`;
}
