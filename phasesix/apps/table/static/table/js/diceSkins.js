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
  // Brushed bronze, gone green in the engraved numbers and towards the edges.
  bronze: {
    face: "#a87a45",
    edge: "#4f6b55",
    pip: "#123a30",
    oneColor: "#6b1a0e",
    roughness: 0.38,
    metalness: 0.45,
    glyph: "numerals",
    paint: paintBronze,
    numeral: engravedNumeral,
  },
  // Polished green jade, mottled and faintly veined, with carved pale numerals.
  jade: {
    face: "#2f7b58",
    edge: "#174a34",
    pip: "#f4f0de",
    oneColor: "#ffb08a",
    roughness: 0.3,
    metalness: 0,
    clearcoat: 0.7,
    clearcoatRoughness: 0.15,
    glyph: "numerals",
    paint: paintJade,
    numeral: inlaidNumeral,
  },
  // Mother of pearl: soft iridescent bands, dark navy numerals.
  pearl: {
    face: "#f1ece6",
    edge: "#c9c0c8",
    pip: "#1c2340",
    oneColor: "#8c1d18",
    roughness: 0.25,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.1,
    glyph: "numerals",
    paint: paintPearl,
    numeral: inkNumeral,
  },
  // Deep cinnabar lacquer with gold-leaf numerals; the 1 in silver leaf.
  lacquer: {
    face: "#97201a",
    edge: "#4e0b08",
    pip: "#d9ad4a",
    oneColor: "#d8d8de",
    roughness: 0.22,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.06,
    glyph: "numerals",
    paint: paintLacquer,
    numeral: leafNumeral,
  },
  // Clear ice: crystal fractures, frost ferns from the edges, rime; deep navy numerals.
  frost: {
    face: "#cfe9f5",
    edge: "#e6f4fa",
    pip: "#0f2a4a",
    oneColor: "#b3122e",
    roughness: 0.15,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.05,
    glyph: "numerals",
    paint: paintFrost,
    numeral: inkNumeral,
  },
  // Deep space: nebula clouds and stars, numerals glowing like starlight.
  galaxy: {
    face: "#0a0820",
    edge: "#030210",
    pip: "#f4f1ff",
    oneColor: "#ff6fb0",
    roughness: 0.25,
    metalness: 0,
    clearcoat: 0.8,
    clearcoatRoughness: 0.1,
    glyph: "numerals",
    paint: paintGalaxy,
    numeral: glowNumeral({ "#f4f1ff": "#7fd8ff", "#ff6fb0": "#ff2f8a" }),
  },
  // A cooling lava crust with glowing cracks; the numerals still white-hot, the 1 gone cold.
  molten: {
    face: "#1d1612",
    edge: "#0b0806",
    pip: "#fff2c2",
    oneColor: "#a9c4dc",
    roughness: 0.7,
    metalness: 0,
    glyph: "numerals",
    paint: paintMolten,
    numeral: glowNumeral({ "#fff2c2": "#ff7a1a", "#a9c4dc": "#4f7fae" }),
  },
  // Leaded jewel-coloured panes around a pale medallion with the numeral in dark lead.
  glass: {
    face: "#e8dcc0",
    edge: "#2a2620",
    pip: "#1b1a1f",
    oneColor: "#7a0f14",
    roughness: 0.2,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.05,
    glyph: "numerals",
    paint: paintGlass,
    numeral: inkNumeral,
  },
  // Old bone, porous and stained, the numbers cut in and filled with hatched ink (scrimshaw).
  bone: {
    face: "#e2d2ab",
    edge: "#9c8358",
    pip: "#24180f",
    oneColor: "#6e1a12",
    roughness: 0.68,
    metalness: 0,
    glyph: "numerals",
    paint: paintBone,
    numeral: scrimshawNumeral,
  },
  // Polished brass with engraved gears and rivets, the number on a white enamel dial.
  clockwork: {
    face: "#c9a14c",
    edge: "#5e4316",
    pip: "#15110c",
    oneColor: "#8c1d18",
    roughness: 0.3,
    metalness: 0.75,
    glyph: "numerals",
    paint: paintClockwork,
    numeral: dialNumeral,
  },
  // A cut ruby: facets in deep reds around a flat table, glints, silver numerals; the 1 in gold.
  ruby: {
    face: "#a3111f",
    edge: "#3d020a",
    pip: "#fbf3f4",
    oneColor: "#ffd27a",
    roughness: 0.12,
    metalness: 0.1,
    clearcoat: 1,
    clearcoatRoughness: 0.04,
    glyph: "numerals",
    paint: paintRuby,
    numeral: inlaidNumeral,
  },
  // Synthwave: a glowing magenta grid running to a hot horizon, neon numerals.
  neon: {
    face: "#14061f",
    edge: "#05010a",
    pip: "#effcff",
    oneColor: "#ffd0f6",
    roughness: 0.35,
    metalness: 0,
    clearcoat: 0.6,
    clearcoatRoughness: 0.12,
    glyph: "numerals",
    paint: paintNeon,
    numeral: glowNumeral({ "#effcff": "#19e3ff", "#ffd0f6": "#ff2bd6" }),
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

/**
 * Soft round blots of one colour, e.g. patina or mottling.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 * @param {{count: number, rgb: string, alpha: [number, number], radius: [number, number],
 *   edgeBias?: number}} options  `edgeBias` 0…1: how much blots prefer the rim
 */
function blots(context, size, random, { count, rgb, alpha, radius, edgeBias = 0 }) {
  for (let i = 0; i < count; i++) {
    let x = random() * size;
    let y = random() * size;
    if (random() < edgeBias) {
      // Pushed out towards the nearest side.
      const side = Math.floor(random() * 4);
      const along = random() * size;
      const depth = random() * size * 0.18;
      [x, y] = [[along, depth], [along, size - depth], [depth, along], [size - depth, along]][side];
    }
    const r = size * (radius[0] + random() * (radius[1] - radius[0]));
    const blot = context.createRadialGradient(x, y, 0, x, y, r);
    blot.addColorStop(0, `rgba(${rgb}, ${alpha[0] + random() * (alpha[1] - alpha[0])})`);
    blot.addColorStop(1, `rgba(${rgb}, 0)`);
    context.fillStyle = blot;
    context.fillRect(0, 0, size, size);
  }
}

/**
 * A wandering line across the face (veins, growth lines).
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function wander(context, size, random) {
  let x = -size * 0.1;
  let y = random() * size;
  let angle = (random() - 0.5) * 1.2;
  context.beginPath();
  context.moveTo(x, y);
  while (x < size * 1.1 && y > -size * 0.1 && y < size * 1.1) {
    angle += (random() - 0.5) * 0.7;
    angle = Math.max(-1.1, Math.min(1.1, angle));
    x += Math.cos(angle) * size * 0.04;
    y += Math.sin(angle) * size * 0.04;
    context.lineTo(x, y);
  }
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintBronze(context, size, random) {
  const base = context.createRadialGradient(size * 0.4, size * 0.35, 0, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#d6b06e");
  base.addColorStop(0.6, "#b48d55");
  base.addColorStop(1, "#86643a");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Brushing: fine straight scratches, light and dark.
  for (let i = 0; i < size * 0.9; i++) {
    const y = random() * size;
    context.fillStyle = random() < 0.5 ? "rgba(255, 236, 200, 0.07)" : "rgba(60, 40, 15, 0.06)";
    context.fillRect(random() * size * 0.8, y, size * (0.05 + random() * 0.2), Math.max(1, size * 0.003));
  }
  // Verdigris: blots gathering at the rim, a few speckles on the face.
  blots(context, size, random, { count: 26, rgb: "86, 160, 136", alpha: [0.25, 0.55], radius: [0.05, 0.16], edgeBias: 0.85 });
  context.fillStyle = "rgba(120, 190, 165, 0.35)";
  for (let i = 0; i < size * 0.25; i++) {
    const r = size * (0.003 + random() * 0.006);
    context.beginPath();
    context.arc(random() * size, random() * size, r, 0, Math.PI * 2);
    context.fill();
  }
}

/**
 * Engraved, the cut gone dark with patina and crusted pale green verdigris along its rim.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function engravedNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.lineJoin = "round";
  // Verdigris crust around the cut, a polished bevel catching light below it.
  context.strokeStyle = "rgba(255, 232, 190, 0.5)";
  context.lineWidth = size * 0.06;
  context.strokeText(text, x, y + size * 0.012);
  context.strokeStyle = "rgba(120, 196, 170, 0.95)";
  context.lineWidth = size * 0.05;
  context.strokeText(text, x, y);
  context.fillStyle = color;
  context.fillText(text, x, y);
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintJade(context, size, random) {
  const base = context.createRadialGradient(size * 0.45, size * 0.45, 0, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#4c9a73");
  base.addColorStop(1, "#24684a");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Mottling: light milky clouds and darker inclusions.
  blots(context, size, random, { count: 14, rgb: "150, 210, 170", alpha: [0.12, 0.3], radius: [0.1, 0.3] });
  blots(context, size, random, { count: 10, rgb: "15, 60, 40", alpha: [0.15, 0.35], radius: [0.06, 0.2] });
  // Veins: a few fine, pale and dark threads.
  context.lineCap = "round";
  for (let i = 0; i < 3; i++) {
    wander(context, size, random);
    context.strokeStyle = i ? "rgba(10, 45, 30, 0.35)" : "rgba(220, 245, 225, 0.32)";
    context.lineWidth = size * (0.004 + random() * 0.006);
    context.stroke();
  }
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintPearl(context, size, random) {
  context.fillStyle = "#f1ece6";
  context.fillRect(0, 0, size, size);
  // Nacre: broad soft bands in shifting pastel hues.
  const hues = ["244, 190, 210", "180, 228, 226", "210, 200, 244", "244, 226, 178"];
  context.lineCap = "round";
  for (let i = 0; i < 9; i++) {
    wander(context, size, random);
    context.strokeStyle = `rgba(${hues[i % hues.length]}, ${0.35 + random() * 0.25})`;
    context.lineWidth = size * (0.08 + random() * 0.12);
    context.filter = `blur(${Math.round(size * 0.03)}px)`;
    context.stroke();
  }
  context.filter = "none";
  // Growth lines and a pearly sheen.
  for (let i = 0; i < 6; i++) {
    wander(context, size, random);
    context.strokeStyle = "rgba(140, 125, 135, 0.14)";
    context.lineWidth = Math.max(1, size * 0.004);
    context.stroke();
  }
  const sheen = context.createLinearGradient(0, 0, size, size);
  sheen.addColorStop(0.2, "rgba(255, 255, 255, 0)");
  sheen.addColorStop(0.4, "rgba(255, 255, 255, 0.35)");
  sheen.addColorStop(0.55, "rgba(255, 255, 255, 0)");
  context.fillStyle = sheen;
  context.fillRect(0, 0, size, size);
}

/**
 * Ink: a crisp dark numeral with a soft pressed edge.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function inkNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  context.shadowColor = "rgba(255, 255, 255, 0.7)";
  context.shadowOffsetY = size * 0.008;
  context.shadowBlur = size * 0.01;
  context.fillStyle = color;
  context.fillText(text, size / 2, size * 0.53);
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintLacquer(context, size, random) {
  const base = context.createRadialGradient(size * 0.42, size * 0.38, 0, size / 2, size / 2, size * 0.8);
  base.addColorStop(0, "#b52a20");
  base.addColorStop(0.65, "#8e1b15");
  base.addColorStop(1, "#5f0e0b");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Depth: faint darker clouds under the gloss.
  blots(context, size, random, { count: 8, rgb: "60, 6, 6", alpha: [0.1, 0.22], radius: [0.15, 0.35] });
  // A sprinkle of gold dust.
  for (let i = 0; i < size * 0.12; i++) {
    context.fillStyle = `rgba(240, 200, 110, ${0.25 + random() * 0.4})`;
    const r = size * (0.002 + random() * 0.004);
    context.fillRect(random() * size, random() * size, r, r);
  }
  const gloss = context.createLinearGradient(0, 0, size * 0.3, size);
  gloss.addColorStop(0, "rgba(255, 210, 200, 0.16)");
  gloss.addColorStop(0.35, "rgba(255, 210, 200, 0)");
  context.fillStyle = gloss;
  context.fillRect(0, 0, size, size);
}

/** Leaf metals: highlight to shade, from top to bottom of a numeral. */
const LEAF = {
  gold: ["#fbe9a6", "#e2b851", "#f6d77f", "#a97a22"],
  silver: ["#ffffff", "#c9cad3", "#f1f1f5", "#8d8f99"],
};

/**
 * Gold (or, for the 1, silver) leaf laid into the lacquer, with a thin dark border and a few
 * cracks in the leaf.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color  the skin's `pip` (gold) or `oneColor` (silver)
 */
function leafNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  const stops = color === "#d8d8de" ? LEAF.silver : LEAF.gold;
  const leaf = context.createLinearGradient(0, y - size * 0.25, 0, y + size * 0.25);
  stops.forEach((stop, index) => leaf.addColorStop(index / (stops.length - 1), stop));
  context.lineJoin = "round";
  context.strokeStyle = "rgba(45, 6, 4, 0.75)";
  context.lineWidth = size * 0.03;
  context.strokeText(text, x, y);
  context.fillStyle = leaf;
  context.fillText(text, x, y);
  context.globalCompositeOperation = "source-atop";
  context.strokeStyle = "rgba(90, 50, 10, 0.35)";
  context.lineWidth = Math.max(1, size * 0.004);
  for (let i = 0; i < 5; i++) {
    const t = (i + 0.5) / 5;
    context.beginPath();
    context.moveTo(size * 0.25, y - size * 0.2 + t * size * 0.4);
    context.lineTo(size * 0.75, y - size * 0.25 + t * size * 0.45);
    context.stroke();
  }
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintFrost(context, size, random) {
  const base = context.createRadialGradient(size * 0.4, size * 0.35, 0, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#e4f3fa");
  base.addColorStop(0.55, "#a9d4ea");
  base.addColorStop(1, "#78b0d2");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Deeper ice: a few bluish clouds inside.
  blots(context, size, random, { count: 6, rgb: "110, 170, 210", alpha: [0.12, 0.25], radius: [0.15, 0.3] });
  // Crystal fractures: long straight lines, bright with a soft shadow.
  context.lineCap = "round";
  for (let i = 0; i < 5; i++) {
    const angle = random() * Math.PI;
    const cx = random() * size;
    const cy = random() * size;
    const reach = size * (0.3 + random() * 0.5);
    context.beginPath();
    context.moveTo(cx - Math.cos(angle) * reach, cy - Math.sin(angle) * reach);
    context.lineTo(cx + Math.cos(angle) * reach, cy + Math.sin(angle) * reach);
    context.strokeStyle = "rgba(255, 255, 255, 0.55)";
    context.lineWidth = Math.max(1, size * 0.005);
    context.stroke();
  }
  // Frost ferns: little branching sprays growing in from the edges.
  context.strokeStyle = "rgba(255, 255, 255, 0.6)";
  context.lineWidth = Math.max(1, size * 0.004);
  for (let i = 0; i < 6; i++) {
    const side = i % 4;
    const along = size * (0.1 + random() * 0.8);
    let [x, y] = [[along, 0], [size, along], [along, size], [0, along]][side];
    let angle = [Math.PI / 2, Math.PI, -Math.PI / 2, 0][side] + (random() - 0.5) * 0.8;
    for (let step = 0; step < 6; step++) {
      const nx = x + Math.cos(angle) * size * 0.03;
      const ny = y + Math.sin(angle) * size * 0.03;
      context.beginPath();
      context.moveTo(x, y);
      context.lineTo(nx, ny);
      // Side needles at 60°.
      for (const turn of [-1.05, 1.05]) {
        const length = size * 0.025 * (1 - step / 7);
        context.moveTo(nx, ny);
        context.lineTo(nx + Math.cos(angle + turn) * length, ny + Math.sin(angle + turn) * length);
      }
      context.stroke();
      [x, y] = [nx, ny];
      angle += (random() - 0.5) * 0.3;
    }
  }
  // Rime: a soft frosted rim, thickest in the corners.
  const rim = context.createRadialGradient(size / 2, size / 2, size * 0.32, size / 2, size / 2, size * 0.72);
  rim.addColorStop(0, "rgba(255, 255, 255, 0)");
  rim.addColorStop(1, "rgba(255, 255, 255, 0.75)");
  context.fillStyle = rim;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 40, rgb: "255, 255, 255", alpha: [0.2, 0.4], radius: [0.05, 0.1], edgeBias: 1 });
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintGalaxy(context, size, random) {
  context.fillStyle = "#0a0820";
  context.fillRect(0, 0, size, size);
  // Nebula: violet, teal and rose clouds.
  blots(context, size, random, { count: 5, rgb: "120, 60, 200", alpha: [0.25, 0.45], radius: [0.2, 0.45] });
  blots(context, size, random, { count: 4, rgb: "40, 150, 190", alpha: [0.18, 0.35], radius: [0.15, 0.35] });
  blots(context, size, random, { count: 3, rgb: "230, 80, 150", alpha: [0.12, 0.25], radius: [0.1, 0.25] });
  // Dust: a thin bright band across the face.
  const band = context.createLinearGradient(0, size * (0.2 + random() * 0.2), size, size * (0.6 + random() * 0.2));
  band.addColorStop(0.35, "rgba(255, 255, 255, 0)");
  band.addColorStop(0.5, "rgba(210, 200, 255, 0.12)");
  band.addColorStop(0.65, "rgba(255, 255, 255, 0)");
  context.fillStyle = band;
  context.fillRect(0, 0, size, size);
  // Stars: many faint points, a few bright ones with a cross of light.
  for (let i = 0; i < size * 0.6; i++) {
    context.fillStyle = `rgba(255, 255, 255, ${0.25 + random() * 0.6})`;
    const r = size * (0.002 + random() * 0.004);
    context.fillRect(random() * size, random() * size, r, r);
  }
  for (let i = 0; i < 4; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (0.03 + random() * 0.03);
    const star = context.createRadialGradient(x, y, 0, x, y, r);
    star.addColorStop(0, "rgba(255, 255, 255, 0.95)");
    star.addColorStop(1, "rgba(200, 220, 255, 0)");
    context.fillStyle = star;
    context.fillRect(x - r, y - r, r * 2, r * 2);
    context.fillStyle = "rgba(255, 255, 255, 0.5)";
    context.fillRect(x - r * 1.6, y - 0.5, r * 3.2, 1);
    context.fillRect(x - 0.5, y - r * 1.6, 1, r * 3.2);
  }
}

/**
 * A numeral of light: a soft halo in the glow colour around a pale core.
 * @param {Record<string, string>} glows  glow colour per numeral colour
 * @returns {(context: CanvasRenderingContext2D, size: number, text: string, color: string) => void}
 */
function glowNumeral(glows) {
  return (context, size, text, color) => {
    setNumeralFont(context, size);
    const x = size / 2;
    const y = size * 0.53;
    const glow = glows[color] || color;
    context.shadowColor = glow;
    context.shadowBlur = size * 0.08;
    context.fillStyle = glow;
    context.fillText(text, x, y);
    context.shadowBlur = size * 0.03;
    context.fillStyle = color;
    context.fillText(text, x, y);
    // A dark rim keeps the glow readable on bright spots.
    context.shadowColor = "transparent";
    context.lineJoin = "round";
    context.strokeStyle = "rgba(0, 0, 0, 0.35)";
    context.lineWidth = Math.max(1, size * 0.006);
    context.strokeText(text, x, y);
  };
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintMolten(context, size, random) {
  context.fillStyle = "#1d1612";
  context.fillRect(0, 0, size, size);
  // Rough crust: dark and slightly lighter patches.
  blots(context, size, random, { count: 14, rgb: "60, 48, 42", alpha: [0.3, 0.6], radius: [0.06, 0.18] });
  blots(context, size, random, { count: 8, rgb: "5, 3, 2", alpha: [0.3, 0.6], radius: [0.08, 0.2] });
  // Cracks: a wide hot glow under a narrow white-hot seam.
  context.lineCap = "round";
  context.lineJoin = "round";
  for (let i = 0; i < 6; i++) {
    wander(context, size, random);
    context.save();
    context.shadowColor = "#ff5a0a";
    context.shadowBlur = size * 0.04;
    context.strokeStyle = "rgba(255, 100, 20, 0.85)";
    context.lineWidth = size * (0.012 + random() * 0.012);
    context.stroke();
    context.restore();
    context.strokeStyle = "rgba(255, 220, 120, 0.9)";
    context.lineWidth = Math.max(1, size * 0.004);
    context.stroke();
  }
  // Heat from below: a faint warm glow at the rim.
  const heat = context.createRadialGradient(size / 2, size / 2, size * 0.35, size / 2, size / 2, size * 0.75);
  heat.addColorStop(0, "rgba(255, 90, 20, 0)");
  heat.addColorStop(1, "rgba(255, 90, 20, 0.22)");
  context.fillStyle = heat;
  context.fillRect(0, 0, size, size);
  // The numeral sits on a darker cooled patch, so the cracks never cross it.
  const patch = context.createRadialGradient(size / 2, size * 0.53, size * 0.12, size / 2, size * 0.53, size * 0.34);
  patch.addColorStop(0, "rgba(20, 14, 11, 0.95)");
  patch.addColorStop(1, "rgba(20, 14, 11, 0)");
  context.fillStyle = patch;
  context.fillRect(0, 0, size, size);
}

/** Jewel colours of the glass panes. */
const PANES = [
  [168, 28, 40],
  [32, 70, 160],
  [30, 120, 70],
  [210, 150, 40],
  [110, 40, 140],
  [30, 130, 150],
];

/**
 * Leaded glass: Voronoi panes in jewel colours, each lit from its centre, with dark lead lines;
 * a pale round medallion in the middle carries the numeral.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintGlass(context, size, random) {
  /** @type {{x: number, y: number, rgb: number[]}[]} */
  const cells = [];
  for (let i = 0; i < 9; i++) {
    cells.push({ x: random() * size, y: random() * size, rgb: PANES[Math.floor(random() * PANES.length)] });
  }
  const image = context.createImageData(size, size);
  const lead = size * 0.018;
  const medallion = size * 0.3;
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const i = (y * size + x) * 4;
      const dx = x - size / 2;
      const dy = y - size * 0.53;
      const ring = Math.hypot(dx, dy) - medallion;
      let rgb;
      let light;
      if (ring < 0) {
        // The medallion: pale amber glass, brighter in the middle.
        rgb = [236, 222, 190];
        light = 1 + ring / medallion * 0.12;
      } else {
        let first = Infinity;
        let second = Infinity;
        let cell = cells[0];
        for (const candidate of cells) {
          const d = Math.hypot(x - candidate.x, y - candidate.y);
          if (d < first) {
            second = first;
            first = d;
            cell = candidate;
          } else if (d < second) {
            second = d;
          }
        }
        if (second - first < lead || ring < lead) {
          image.data.set([38, 34, 30, 255], i);
          continue;
        }
        rgb = cell.rgb;
        light = 1.25 - Math.min(1, first / (size * 0.45)) * 0.55;
      }
      image.data.set([Math.min(255, rgb[0] * light), Math.min(255, rgb[1] * light), Math.min(255, rgb[2] * light), 255], i);
    }
  }
  context.putImageData(image, 0, 0);
  // Ripples in the glass.
  context.lineCap = "round";
  for (let i = 0; i < 5; i++) {
    wander(context, size, random);
    context.strokeStyle = "rgba(255, 255, 255, 0.12)";
    context.lineWidth = size * 0.01;
    context.stroke();
  }
}

/**
 * Old bone: a yellowed base with brown stains, pores along the grain and a few hairline cracks.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintBone(context, size, random) {
  const base = context.createRadialGradient(size * 0.45, size * 0.4, 0, size / 2, size / 2, size * 0.78);
  base.addColorStop(0, "#efe3c4");
  base.addColorStop(0.6, "#dcc79a");
  base.addColorStop(1, "#bfa271");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Age: tea-coloured stains, strongest towards the rim.
  blots(context, size, random, { count: 12, rgb: "150, 108, 58", alpha: [0.12, 0.3], radius: [0.08, 0.24], edgeBias: 0.6 });
  // Grain: faint pale streaks, all leaning one way.
  const lean = (random() - 0.5) * 0.5;
  context.lineCap = "round";
  for (let i = 0; i < 26; i++) {
    const x = random() * size;
    const y = random() * size;
    const length = size * (0.15 + random() * 0.35);
    context.beginPath();
    context.moveTo(x, y);
    context.lineTo(x + Math.cos(lean) * length, y + Math.sin(lean) * length);
    context.strokeStyle = random() < 0.5 ? "rgba(255, 248, 228, 0.22)" : "rgba(150, 118, 70, 0.14)";
    context.lineWidth = Math.max(1, size * (0.003 + random() * 0.006));
    context.stroke();
  }
  // Pores: tiny dark ovals along the grain.
  context.fillStyle = "rgba(96, 66, 30, 0.35)";
  for (let i = 0; i < size * 0.5; i++) {
    context.save();
    context.translate(random() * size, random() * size);
    context.rotate(lean);
    context.beginPath();
    context.ellipse(0, 0, size * (0.004 + random() * 0.008), size * 0.0025, 0, 0, Math.PI * 2);
    context.fill();
    context.restore();
  }
  // Hairline cracks.
  for (let i = 0; i < 2; i++) {
    wander(context, size, random);
    context.strokeStyle = "rgba(70, 48, 22, 0.35)";
    context.lineWidth = Math.max(1, size * 0.003);
    context.stroke();
  }
}

/**
 * Scrimshaw: the numeral cut into the bone, its outline inked and its body shaded with fine
 * diagonal hatching.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function scrimshawNumeral(context, size, text, color) {
  const x = size / 2;
  const y = size * 0.53;
  // The hatched body, drawn apart and laid in through the glyph's shape.
  const body = document.createElement("canvas");
  body.width = body.height = size;
  const ink = /** @type {CanvasRenderingContext2D} */ (body.getContext("2d"));
  setNumeralFont(ink, size);
  ink.fillStyle = "#000";
  ink.fillText(text, x, y);
  ink.globalCompositeOperation = "source-in";
  ink.strokeStyle = color;
  ink.lineWidth = Math.max(1, size * 0.011);
  ink.beginPath();
  for (let offset = -size; offset < size; offset += size * 0.024) {
    ink.moveTo(offset, size);
    ink.lineTo(offset + size, 0);
  }
  ink.stroke();
  // A soft cut shadow below, then the hatching, then the inked outline.
  setNumeralFont(context, size);
  context.fillStyle = "rgba(90, 60, 25, 0.28)";
  context.fillText(text, x, y + size * 0.01);
  context.drawImage(body, 0, 0);
  context.lineJoin = "round";
  context.strokeStyle = color;
  context.lineWidth = size * 0.016;
  context.strokeText(text, x, y);
}

/**
 * The outline of a gear: `teeth` square teeth around a ring, a hub hole and spokes.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius  to the tips of the teeth
 * @param {number} teeth
 * @param {number} turn  radians
 */
function gearPath(context, x, y, radius, teeth, turn) {
  const inner = radius * 0.84;
  const step = (Math.PI * 2) / teeth;
  context.beginPath();
  for (let i = 0; i < teeth; i++) {
    const a = turn + i * step;
    const points = [
      [inner, a],
      [radius, a + step * 0.12],
      [radius, a + step * 0.45],
      [inner, a + step * 0.57],
    ];
    for (const [r, angle] of points) {
      const px = x + Math.cos(angle) * r;
      const py = y + Math.sin(angle) * r;
      if (i === 0 && r === inner && angle === a) context.moveTo(px, py);
      else context.lineTo(px, py);
    }
  }
  context.closePath();
  context.moveTo(x + radius * 0.62, y);
  context.arc(x, y, radius * 0.62, 0, Math.PI * 2);
  context.moveTo(x + radius * 0.16, y);
  context.arc(x, y, radius * 0.16, 0, Math.PI * 2);
  for (let i = 0; i < 4; i++) {
    const angle = turn + (i * Math.PI) / 2;
    context.moveTo(x + Math.cos(angle) * radius * 0.16, y + Math.sin(angle) * radius * 0.16);
    context.lineTo(x + Math.cos(angle) * radius * 0.62, y + Math.sin(angle) * radius * 0.62);
  }
}

/**
 * Clockwork: lathe-turned brass, gears engraved round the corners, rivets, and a white
 * enamel dial with twelve ticks in the middle for the numeral.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintClockwork(context, size, random) {
  const base = context.createRadialGradient(size * 0.38, size * 0.32, 0, size / 2, size / 2, size * 0.8);
  base.addColorStop(0, "#f0d58a");
  base.addColorStop(0.5, "#c9a14c");
  base.addColorStop(1, "#7d5a1e");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Lathe marks: fine rings around the centre.
  for (let r = size * 0.05; r < size * 0.75; r += size * 0.012) {
    context.beginPath();
    context.arc(size / 2, size / 2, r, 0, Math.PI * 2);
    context.strokeStyle = random() < 0.5 ? "rgba(255, 240, 200, 0.08)" : "rgba(80, 55, 15, 0.07)";
    context.lineWidth = Math.max(1, size * 0.004);
    context.stroke();
  }
  // Gears in two or three corners, engraved: a dark cut with a bright lower edge.
  const corners = [
    [0.08, 0.1],
    [0.92, 0.12],
    [0.1, 0.9],
    [0.9, 0.9],
  ];
  context.lineJoin = "round";
  for (const [cx, cy] of corners) {
    if (random() < 0.3) continue;
    const radius = size * (0.2 + random() * 0.1);
    const teeth = 10 + Math.floor(random() * 6);
    const turn = random() * Math.PI;
    gearPath(context, cx * size, cy * size + size * 0.006, radius, teeth, turn);
    context.strokeStyle = "rgba(255, 238, 190, 0.45)";
    context.lineWidth = size * 0.008;
    context.stroke();
    gearPath(context, cx * size, cy * size, radius, teeth, turn);
    context.strokeStyle = "rgba(70, 45, 10, 0.75)";
    context.lineWidth = size * 0.007;
    context.stroke();
  }
  // Rivets: little domes.
  for (const [rx, ry] of [
    [0.5, 0.07],
    [0.07, 0.5],
    [0.93, 0.5],
  ]) {
    const x = rx * size;
    const y = ry * size;
    const r = size * 0.028;
    const dome = context.createRadialGradient(x - r * 0.3, y - r * 0.3, 0, x, y, r);
    dome.addColorStop(0, "#fff3c6");
    dome.addColorStop(0.5, "#c9a14c");
    dome.addColorStop(1, "#5e4316");
    context.fillStyle = dome;
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fill();
  }
  // The dial: a bezel, white enamel and twelve ticks.
  const cx = size / 2;
  const cy = size * 0.53;
  const dial = size * 0.32;
  const bezel = context.createLinearGradient(0, cy - dial, 0, cy + dial);
  bezel.addColorStop(0, "#fff0b8");
  bezel.addColorStop(0.5, "#a8802f");
  bezel.addColorStop(1, "#5e4316");
  context.fillStyle = bezel;
  context.beginPath();
  context.arc(cx, cy, dial + size * 0.025, 0, Math.PI * 2);
  context.fill();
  const enamel = context.createRadialGradient(cx - dial * 0.3, cy - dial * 0.35, 0, cx, cy, dial);
  enamel.addColorStop(0, "#fffdf6");
  enamel.addColorStop(1, "#e9e1cd");
  context.fillStyle = enamel;
  context.beginPath();
  context.arc(cx, cy, dial, 0, Math.PI * 2);
  context.fill();
  context.strokeStyle = "rgba(30, 24, 16, 0.75)";
  for (let i = 0; i < 12; i++) {
    const angle = (i / 12) * Math.PI * 2;
    const long = i % 3 === 0;
    context.lineWidth = Math.max(1, size * (long ? 0.008 : 0.004));
    context.beginPath();
    context.moveTo(cx + Math.cos(angle) * dial * 0.92, cy + Math.sin(angle) * dial * 0.92);
    context.lineTo(cx + Math.cos(angle) * dial * (long ? 0.78 : 0.84), cy + Math.sin(angle) * dial * (long ? 0.78 : 0.84));
    context.stroke();
  }
}

/**
 * A dial numeral: a little smaller than the others, so it sits inside the ticks.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function dialNumeral(context, size, text, color) {
  context.font = `bold ${Math.round(size * 0.4)}px ${NUMERAL_FONT}`;
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.fillStyle = color;
  context.fillText(text, size / 2, size * 0.545);
}

/**
 * A cut ruby seen from above: a ring of crown facets in deep to bright reds around a flat
 * octagonal table, thin bright facet edges and a few star glints.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintRuby(context, size, random) {
  context.fillStyle = "#6e0712";
  context.fillRect(0, 0, size, size);
  const cx = size / 2;
  const cy = size * 0.53;
  const table = size * 0.3;
  const facets = 8;
  const turn = Math.PI / facets;
  /** @param {number} i @param {number} r */
  const corner = (i, r) => {
    const angle = turn + (i / facets) * Math.PI * 2;
    return [cx + Math.cos(angle) * r, cy + Math.sin(angle) * r];
  };
  // Crown facets: from each table edge out past the face's corners, lit by their direction.
  for (let i = 0; i < facets; i++) {
    const [ax, ay] = corner(i, table);
    const [bx, by] = corner(i + 1, table);
    const [cx2, cy2] = corner(i + 1, size);
    const [dx, dy] = corner(i, size);
    const light = 0.5 + 0.5 * Math.cos(turn + (i + 0.5) * ((Math.PI * 2) / facets) + Math.PI * 1.25);
    const shade = 0.55 + light * 0.5 + (random() - 0.5) * 0.15;
    context.fillStyle = `rgb(${Math.min(255, 200 * shade)}, ${Math.min(255, 22 * shade)}, ${Math.min(255, 42 * shade)})`;
    context.beginPath();
    context.moveTo(ax, ay);
    context.lineTo(bx, by);
    context.lineTo(cx2, cy2);
    context.lineTo(dx, dy);
    context.closePath();
    context.fill();
    // A star facet splits each crown facet in two.
    const [mx, my] = corner(i + 0.5, size * 0.55);
    context.fillStyle = `rgba(${light > 0.5 ? "255, 120, 130" : "40, 0, 6"}, 0.18)`;
    context.beginPath();
    context.moveTo(ax, ay);
    context.lineTo(mx, my);
    context.lineTo(bx, by);
    context.closePath();
    context.fill();
  }
  // The table: a darker, clear window, so the numeral reads well.
  const pane = context.createRadialGradient(cx - table * 0.3, cy - table * 0.4, 0, cx, cy, table);
  pane.addColorStop(0, "#c21a2c");
  pane.addColorStop(1, "#7a0815");
  context.fillStyle = pane;
  context.beginPath();
  for (let i = 0; i < facets; i++) {
    const [px, py] = corner(i, table);
    if (i) context.lineTo(px, py);
    else context.moveTo(px, py);
  }
  context.closePath();
  context.fill();
  // Facet edges.
  context.strokeStyle = "rgba(255, 190, 195, 0.45)";
  context.lineWidth = Math.max(1, size * 0.005);
  context.stroke();
  for (let i = 0; i < facets; i++) {
    const [ax, ay] = corner(i, table);
    const [bx, by] = corner(i, size);
    context.beginPath();
    context.moveTo(ax, ay);
    context.lineTo(bx, by);
    context.stroke();
  }
  // Glints: a few four-pointed stars of light.
  for (let i = 0; i < 3; i++) {
    const x = size * (0.1 + random() * 0.8);
    const y = size * (0.08 + random() * 0.3);
    const r = size * (0.03 + random() * 0.04);
    const glow = context.createRadialGradient(x, y, 0, x, y, r);
    glow.addColorStop(0, "rgba(255, 255, 255, 0.95)");
    glow.addColorStop(1, "rgba(255, 200, 210, 0)");
    context.fillStyle = glow;
    context.fillRect(x - r, y - r, r * 2, r * 2);
    context.fillStyle = "rgba(255, 255, 255, 0.6)";
    context.fillRect(x - r * 1.8, y - 0.5, r * 3.6, 1);
    context.fillRect(x - 0.5, y - r * 1.8, 1, r * 3.6);
  }
}

/**
 * Synthwave: a dark violet sky with a hot band at the horizon, and a glowing magenta grid
 * running towards it. The numeral sits on a darker haze so the grid never crosses it.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintNeon(context, size, random) {
  const horizon = size * 0.38;
  const sky = context.createLinearGradient(0, 0, 0, size);
  sky.addColorStop(0, "#0d0420");
  sky.addColorStop(0.36, "#3a0d4f");
  sky.addColorStop(0.39, "#ff5fa8");
  sky.addColorStop(0.42, "#2a0838");
  sky.addColorStop(1, "#10031a");
  context.fillStyle = sky;
  context.fillRect(0, 0, size, size);
  // Stars over the horizon.
  for (let i = 0; i < size * 0.12; i++) {
    context.fillStyle = `rgba(220, 230, 255, ${0.3 + random() * 0.5})`;
    const r = Math.max(1, size * 0.004);
    context.fillRect(random() * size, random() * horizon * 0.9, r, r);
  }
  // The grid: lines in perspective, glowing.
  context.save();
  context.shadowColor = "#ff2bd6";
  context.shadowBlur = size * 0.03;
  context.strokeStyle = "rgba(255, 70, 220, 0.85)";
  context.lineWidth = Math.max(1, size * 0.007);
  context.beginPath();
  for (let i = 1; i < 9; i++) {
    const t = i / 8;
    const y = horizon + (size - horizon) * t * t;
    context.moveTo(0, y);
    context.lineTo(size, y);
  }
  for (let i = -6; i <= 6; i++) {
    context.moveTo(size / 2 + i * size * 0.04, horizon);
    context.lineTo(size / 2 + i * size * 0.3, size);
  }
  context.stroke();
  context.restore();
  // The cyan horizon line.
  context.save();
  context.shadowColor = "#19e3ff";
  context.shadowBlur = size * 0.04;
  context.fillStyle = "rgba(160, 245, 255, 0.9)";
  context.fillRect(0, horizon - size * 0.004, size, Math.max(1, size * 0.008));
  context.restore();
  // Haze behind the numeral.
  const haze = context.createRadialGradient(size / 2, size * 0.53, size * 0.1, size / 2, size * 0.53, size * 0.34);
  haze.addColorStop(0, "rgba(12, 3, 22, 0.85)");
  haze.addColorStop(1, "rgba(12, 3, 22, 0)");
  context.fillStyle = haze;
  context.fillRect(0, 0, size, size);
}
