// @ts-check

/**
 * Dice skins: how a d6 looks. Each roll is drawn in its roller's skin (`skin` of the
 * `dice.rolled` payload). Face textures are drawn on canvases, so no image files are needed;
 * register more skins with `registerDiceSkin`.
 *
 * @typedef {Object} DiceSkin
 * @property {string} face  face colour
 * @property {string} edge  colour towards the rounded edges
 * @property {string} pip
 * @property {string} [oneColor]  pip colour of the 1, defaults to `pip`
 * @property {number} roughness  0 (glossy) … 1 (matte)
 * @property {number} metalness
 */

/** @type {Record<string, DiceSkin>} */
const SKINS = {
  // Ivory with dark pips.
  light: { face: "#f3ecdc", edge: "#d2c6aa", pip: "#262019", oneColor: "#8c1d18", roughness: 0.5, metalness: 0 },
  // Black with light pips.
  dark: { face: "#1f1f25", edge: "#0d0d10", pip: "#efe8d6", roughness: 0.35, metalness: 0.1 },
};

export const DEFAULT_SKIN = "light";

/** Pip centres on a 3×3 grid (0…2) for each face value; 0 is a blank face. */
const PIPS = {
  0: [],
  1: [[1, 1]],
  2: [[0, 0], [2, 2]],
  3: [[0, 0], [1, 1], [2, 2]],
  4: [[0, 0], [2, 0], [0, 2], [2, 2]],
  5: [[0, 0], [2, 0], [1, 1], [0, 2], [2, 2]],
  6: [[0, 0], [2, 0], [0, 1], [2, 1], [0, 2], [2, 2]],
};

/** @type {Map<string, HTMLCanvasElement>} */
const faceCache = new Map();

/**
 * @param {string} name
 * @param {DiceSkin} skin
 */
export function registerDiceSkin(name, skin) {
  SKINS[name] = skin;
  for (const key of [...faceCache.keys()]) if (key.startsWith(`${name}:`)) faceCache.delete(key);
}

/** Names of the registered skins. */
export function diceSkinNames() {
  return Object.keys(SKINS);
}

/**
 * @param {string | null | undefined} name
 * @returns {{name: string, skin: DiceSkin}}  the skin, or the default for unknown names
 */
export function diceSkin(name) {
  const key = name && Object.hasOwn(SKINS, name) ? name : DEFAULT_SKIN;
  return { name: key, skin: SKINS[key] };
}

/**
 * The face texture of one value in a skin (cached; do not draw on it).
 * @param {string | null | undefined} name
 * @param {number} value  1…6, or 0 for a blank face
 * @param {number} [size]  px
 */
export function faceCanvas(name, value, size = 128) {
  const { name: key, skin } = diceSkin(name);
  const cacheKey = `${key}:${value}:${size}`;
  let canvas = faceCache.get(cacheKey);
  if (canvas) return canvas;
  canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  // Face: lighter in the middle, towards the edge colour at the rounded rim.
  const gradient = context.createRadialGradient(size / 2, size / 2, size * 0.2, size / 2, size / 2, size * 0.75);
  gradient.addColorStop(0, skin.face);
  gradient.addColorStop(0.7, skin.face);
  gradient.addColorStop(1, skin.edge);
  context.fillStyle = gradient;
  context.fillRect(0, 0, size, size);
  // Pips: slightly sunken, with a soft shadow on the upper rim.
  const pips = PIPS[/** @type {0|1|2|3|4|5|6} */ (Math.min(6, Math.max(0, Math.round(value))))];
  const radius = size * (value === 1 ? 0.12 : 0.085);
  const step = size * 0.27;
  for (const [column, row] of pips) {
    const x = size / 2 + (column - 1) * step;
    const y = size / 2 + (row - 1) * step;
    context.beginPath();
    context.arc(x, y - size * 0.008, radius * 1.08, 0, Math.PI * 2);
    context.fillStyle = "rgba(0, 0, 0, 0.25)";
    context.fill();
    context.beginPath();
    context.arc(x, y, radius, 0, Math.PI * 2);
    context.fillStyle = value === 1 && skin.oneColor ? skin.oneColor : skin.pip;
    context.fill();
  }
  faceCache.set(cacheKey, canvas);
  return canvas;
}
