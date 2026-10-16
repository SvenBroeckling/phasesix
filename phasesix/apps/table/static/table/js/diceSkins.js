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
 * @property {number} [clearcoat]  a lacquer layer over the face (0…1), e.g. polished glass
 * @property {number} [clearcoatRoughness]
 * @property {"pips" | "numerals"} [glyph]  how the value is shown, pips by default
 * @property {(context: CanvasRenderingContext2D, size: number, random: () => number) => void} [paint]
 *   draws the face's material instead of the plain gradient; `random` is seeded per face
 * @property {(context: CanvasRenderingContext2D, size: number, text: string, color: string) => void} [numeral]
 *   draws a numeral face's value (centred on the face)
 */

/** @type {Record<string, DiceSkin>} */
const SKINS = {
  // Ivory with dark pips.
  light: { face: "#f3ecdc", edge: "#d2c6aa", pip: "#262019", oneColor: "#8c1d18", roughness: 0.5, metalness: 0 },
  // Black with light pips.
  dark: { face: "#1f1f25", edge: "#0d0d10", pip: "#efe8d6", roughness: 0.35, metalness: 0.1 },
  // Honey-coloured hardwood with its grain, the numbers burnt in.
  wood: {
    face: "#c99862",
    edge: "#7b4a22",
    pip: "#2a1509",
    oneColor: "#6e1610",
    roughness: 0.62,
    metalness: 0,
    glyph: "numerals",
    paint: paintWood,
    numeral: burntNumeral,
  },
  // Black volcanic glass: smoky depths, shell-like fracture ripples and a polished sheen.
  obsidian: {
    face: "#0f0d13",
    edge: "#040306",
    pip: "#ece6d8",
    oneColor: "#ee6a4f",
    roughness: 0.18,
    metalness: 0.05,
    clearcoat: 1,
    clearcoatRoughness: 0.08,
    glyph: "numerals",
    paint: paintObsidian,
    numeral: inlaidNumeral,
  },
};

/** Numerals in a book face, which every system has in some form. */
const NUMERAL_FONT = 'Georgia, "Times New Roman", "DejaVu Serif", serif';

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
export function faceCanvas(name, value, size = 256) {
  const { name: key, skin } = diceSkin(name);
  const cacheKey = `${key}:${value}:${size}`;
  let canvas = faceCache.get(cacheKey);
  if (canvas) return canvas;
  canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  // Face: lighter in the middle, towards the edge colour at the rounded rim.
  if (skin.paint) {
    context.save();
    skin.paint(context, size, seededRandom(`${key}:${value}`));
    context.restore();
  }
  const gradient = context.createRadialGradient(size / 2, size / 2, size * 0.2, size / 2, size / 2, size * 0.75);
  gradient.addColorStop(0, skin.paint ? "rgba(0, 0, 0, 0)" : skin.face);
  gradient.addColorStop(0.7, skin.paint ? "rgba(0, 0, 0, 0)" : skin.face);
  gradient.addColorStop(1, skin.edge);
  context.fillStyle = gradient;
  context.fillRect(0, 0, size, size);
  const color = value === 1 && skin.oneColor ? skin.oneColor : skin.pip;
  if (skin.glyph === "numerals") {
    if (value >= 1) {
      context.save();
      (skin.numeral || plainNumeral)(context, size, String(Math.round(value)), color);
      context.restore();
      // A bar under the 6, so that it never reads as a 9 upside down.
      if (Math.round(value) === 6) {
        context.fillStyle = color;
        context.beginPath();
        context.roundRect(size * 0.4, size * 0.82, size * 0.2, size * 0.04, size * 0.02);
        context.fill();
      }
    }
    faceCache.set(cacheKey, canvas);
    return canvas;
  }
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
    context.fillStyle = color;
    context.fill();
  }
  faceCache.set(cacheKey, canvas);
  return canvas;
}

/**
 * A small deterministic generator (mulberry32), so a face looks the same on every client.
 * @param {string} text
 */
function seededRandom(text) {
  let seed = 2166136261;
  for (let i = 0; i < text.length; i++) seed = Math.imul(seed ^ text.charCodeAt(i), 16777619);
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 */
function setNumeralFont(context, size) {
  context.font = `bold ${Math.round(size * 0.56)}px ${NUMERAL_FONT}`;
  context.textAlign = "center";
  context.textBaseline = "middle";
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function plainNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  context.fillStyle = color;
  context.fillText(text, size / 2, size * 0.53);
}

/**
 * Flat-sawn hardwood: bands of early and late wood that wander across the face, fine pores
 * and a few darker streaks.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintWood(context, size, random) {
  const base = context.createLinearGradient(0, 0, size, size);
  base.addColorStop(0, "#d3a46c");
  base.addColorStop(0.5, "#c4915a");
  base.addColorStop(1, "#b98451");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Growth rings: long wavy lines, darker and wider at random.
  const phase = random() * Math.PI * 2;
  const tilt = (random() - 0.5) * 0.25;
  for (let y = -size * 0.2; y < size * 1.2; y += size * (0.035 + random() * 0.05)) {
    const wide = random() < 0.3;
    context.beginPath();
    for (let x = -4; x <= size + 4; x += 4) {
      const wave =
        Math.sin(x / size * 3.2 + phase + y * 0.02) * size * 0.035 + Math.sin(x / size * 11 + y) * size * 0.006;
      const yy = y + wave + (x - size / 2) * tilt;
      if (x === -4) context.moveTo(x, yy);
      else context.lineTo(x, yy);
    }
    context.strokeStyle = `rgba(110, 62, 26, ${wide ? 0.38 + random() * 0.15 : 0.16 + random() * 0.14})`;
    context.lineWidth = wide ? size * (0.012 + random() * 0.01) : size * 0.005;
    context.stroke();
  }
  // Pores: short dark dashes along the grain.
  context.fillStyle = "rgba(85, 45, 18, 0.22)";
  for (let i = 0; i < size * 1.4; i++) {
    context.fillRect(random() * size, random() * size, size * (0.01 + random() * 0.03), size * 0.003);
  }
  // A soft sheen of oil.
  const sheen = context.createLinearGradient(0, 0, size, size * 0.6);
  sheen.addColorStop(0, "rgba(255, 236, 200, 0.16)");
  sheen.addColorStop(0.45, "rgba(255, 236, 200, 0)");
  context.fillStyle = sheen;
  context.fillRect(0, 0, size, size);
}

/**
 * Burnt in: a scorched halo around a dark, slightly charred numeral.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function burntNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.shadowColor = "rgba(70, 30, 8, 0.75)";
  context.shadowBlur = size * 0.06;
  context.fillStyle = "rgba(80, 38, 12, 0.55)";
  context.fillText(text, x, y);
  context.shadowBlur = size * 0.02;
  context.shadowColor = "rgba(40, 16, 4, 0.9)";
  context.fillStyle = color;
  context.fillText(text, x, y);
  // The burn's edge catches a little light at the top.
  context.shadowColor = "transparent";
  context.globalCompositeOperation = "source-atop";
  const glint = context.createLinearGradient(0, y - size * 0.25, 0, y + size * 0.25);
  glint.addColorStop(0, "rgba(255, 200, 150, 0.12)");
  glint.addColorStop(0.4, "rgba(255, 200, 150, 0)");
  context.fillStyle = glint;
  context.fillText(text, x, y);
}

/**
 * Volcanic glass: near-black with smoky clouds, concentric fracture ripples around an
 * off-centre point (conchoidal) and a diagonal polish highlight.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintObsidian(context, size, random) {
  context.fillStyle = "#0f0d13";
  context.fillRect(0, 0, size, size);
  // Smoke: a few large, faint clouds, cool grey to violet.
  for (let i = 0; i < 5; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (0.25 + random() * 0.35);
    const cloud = context.createRadialGradient(x, y, 0, x, y, r);
    const tint = random() < 0.5 ? "130, 120, 150" : "105, 115, 125";
    cloud.addColorStop(0, `rgba(${tint}, ${0.07 + random() * 0.06})`);
    cloud.addColorStop(1, `rgba(${tint}, 0)`);
    context.fillStyle = cloud;
    context.fillRect(0, 0, size, size);
  }
  // Conchoidal ripples: concentric arcs around a point near a corner.
  const cx = (random() < 0.5 ? -0.1 : 1.1) * size;
  const cy = (random() < 0.5 ? -0.1 : 1.1) * size;
  for (let r = size * 0.25; r < size * 1.5; r += size * (0.05 + random() * 0.06)) {
    context.beginPath();
    context.arc(cx, cy, r, 0, Math.PI * 2);
    context.strokeStyle = `rgba(200, 205, 225, ${0.035 + random() * 0.05})`;
    context.lineWidth = size * (0.004 + random() * 0.006);
    context.stroke();
  }
  // Polish: a soft diagonal highlight band.
  const sheen = context.createLinearGradient(0, 0, size, size);
  sheen.addColorStop(0.15, "rgba(255, 255, 255, 0)");
  sheen.addColorStop(0.32, "rgba(225, 230, 255, 0.10)");
  sheen.addColorStop(0.42, "rgba(255, 255, 255, 0)");
  context.fillStyle = sheen;
  context.fillRect(0, 0, size, size);
}

/**
 * Engraved and filled with pale gold-white: a dark cut line around a light numeral.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function inlaidNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.lineJoin = "round";
  context.strokeStyle = "rgba(0, 0, 0, 0.85)";
  context.lineWidth = size * 0.03;
  context.strokeText(text, x, y);
  context.shadowColor = color;
  context.shadowBlur = size * 0.035;
  context.fillStyle = color;
  context.fillText(text, x, y);
}
