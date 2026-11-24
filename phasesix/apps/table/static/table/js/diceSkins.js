// @ts-check
import { seededRandom } from "./math.js";

/**
 * Dice skins: how a d6 looks. Each roll is drawn in its roller's skin (`skin` of the
 * `dice.rolled` payload). Face textures are drawn on canvases, so no image files are needed.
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
 *   draws a numeral face's value (centred on the face); a pips skin's is for the other dice than the d6
 * @property {(context: CanvasRenderingContext2D, x: number, y: number, radius: number, color: string,
 *   value: number) => void} [pipShape]  draws one pip of a pips face instead of the round, sunken one
 * @property {DiceSkinFamily} [family]  the group the skin picker files it under, "classic" by default
 */

/** @typedef {"classic" | "gem" | "metal" | "nature" | "arcane" | "crafted" | "tech" | "seafaring"} DiceSkinFamily */

/** The skin picker's groups, in their order. @type {DiceSkinFamily[]} */
export const DICE_SKIN_FAMILIES = ["classic", "gem", "metal", "nature", "arcane", "crafted", "tech", "seafaring"];

/** @type {Record<string, DiceSkin>} */
const SKINS = {
  // Ivory with dark pips.
  light: { face: "#f3ecdc", edge: "#d2c6aa", pip: "#262019", oneColor: "#8c1d18", roughness: 0.5, metalness: 0, family: "classic" },
  // Black with light pips.
  dark: { face: "#1f1f25", edge: "#0d0d10", pip: "#efe8d6", roughness: 0.35, metalness: 0.1, family: "classic" },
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
    family: "nature",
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
    family: "nature",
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
    family: "metal",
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
    family: "gem",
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
    family: "gem",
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
    family: "crafted",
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
    family: "nature",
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
    family: "arcane",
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
    family: "nature",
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
    family: "crafted",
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
    family: "nature",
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
    family: "metal",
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
    family: "gem",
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
    family: "tech",
  },
  // White Carrara marble with soft grey veins and a thread of gold, charcoal numerals.
  marble: {
    face: "#f2f0ec",
    edge: "#c9c6c0",
    pip: "#2b2f36",
    oneColor: "#8c1d18",
    roughness: 0.25,
    metalness: 0,
    clearcoat: 0.8,
    clearcoatRoughness: 0.12,
    glyph: "numerals",
    paint: paintMarble,
    numeral: carvedNumeral,
    family: "nature",
  },
  // An amethyst geode: violet crystal points around the middle, pale quartz at the rim.
  amethyst: {
    face: "#6b3d9a",
    edge: "#2e1449",
    pip: "#fbf5ff",
    oneColor: "#ffd27a",
    roughness: 0.15,
    metalness: 0.05,
    clearcoat: 1,
    clearcoatRoughness: 0.06,
    glyph: "numerals",
    paint: paintAmethyst,
    numeral: inlaidNumeral,
    family: "gem",
  },
  // A step-cut sapphire: nested rectangles of deep blue facets, silver numerals; the 1 in gold.
  sapphire: {
    face: "#1d3f9e",
    edge: "#081640",
    pip: "#f2f6ff",
    oneColor: "#ffd27a",
    roughness: 0.12,
    metalness: 0.1,
    clearcoat: 1,
    clearcoatRoughness: 0.04,
    glyph: "numerals",
    paint: paintSapphire,
    numeral: inlaidNumeral,
    family: "gem",
  },
  // Hammered gold with embossed numerals; the 1 in red enamel.
  gold: {
    face: "#d8ae48",
    edge: "#7a5513",
    pip: "#5e400a",
    oneColor: "#a3141c",
    roughness: 0.28,
    metalness: 0.85,
    glyph: "numerals",
    paint: paintGold,
    numeral: embossedNumeral,
    family: "metal",
  },
  // Speckled grey granite with chiselled numerals.
  stone: {
    face: "#8d8a86",
    edge: "#4b4946",
    pip: "#1e1d1c",
    oneColor: "#7a1a12",
    roughness: 0.85,
    metalness: 0,
    glyph: "numerals",
    paint: paintStone,
    numeral: carvedNumeral,
    family: "nature",
  },
  // A polar night with green and violet curtains of light, numerals glowing like them.
  aurora: {
    face: "#06131f",
    edge: "#02070d",
    pip: "#f2fff8",
    oneColor: "#ffd6f6",
    roughness: 0.3,
    metalness: 0,
    clearcoat: 0.7,
    clearcoatRoughness: 0.1,
    glyph: "numerals",
    paint: paintAurora,
    numeral: glowNumeral({ "#f2fff8": "#3dffa8", "#ffd6f6": "#c46bff" }),
    family: "arcane",
  },
  // Woven carbon fibre under a clear coat, white numerals and a red racing stripe; the 1 in red.
  carbon: {
    face: "#1b1d20",
    edge: "#08090a",
    pip: "#eef1f4",
    oneColor: "#ff3b30",
    roughness: 0.3,
    metalness: 0.2,
    clearcoat: 1,
    clearcoatRoughness: 0.05,
    glyph: "numerals",
    paint: paintCarbon,
    numeral: inlaidNumeral,
    family: "tech",
  },
  // Bubbling acid: a dark green brew dripping from the rim, numerals glowing toxic green.
  toxic: {
    face: "#0f1f0a",
    edge: "#050a03",
    pip: "#f4ffd8",
    oneColor: "#ffe14d",
    roughness: 0.4,
    metalness: 0,
    clearcoat: 0.6,
    clearcoatRoughness: 0.15,
    glyph: "numerals",
    paint: paintToxic,
    numeral: glowNumeral({ "#f4ffd8": "#8cff1a", "#ffe14d": "#ff8a0a" }),
    family: "arcane",
  },
  // Old parchment with foxing and a singed rim, written in brown ink; the 1 in red ink.
  parchment: {
    face: "#e9d9b0",
    edge: "#8a6532",
    pip: "#3a2410",
    oneColor: "#8c1d18",
    roughness: 0.8,
    metalness: 0,
    glyph: "numerals",
    paint: paintParchment,
    numeral: inkNumeral,
    family: "crafted",
  },
  // A blood-red moon in a dark sky with drifting clouds, the numerals black against it.
  bloodmoon: {
    face: "#1a0508",
    edge: "#070102",
    pip: "#150307",
    oneColor: "#f4e7d0",
    roughness: 0.35,
    metalness: 0,
    clearcoat: 0.6,
    clearcoatRoughness: 0.12,
    glyph: "numerals",
    paint: paintBloodMoon,
    numeral: silhouetteNumeral,
    family: "arcane",
  },
  // Pale pink lacquer with cherry blossoms on a dark branch, plum numerals.
  sakura: {
    face: "#f7e1e6",
    edge: "#c99aa6",
    pip: "#3b1830",
    oneColor: "#b0122e",
    roughness: 0.3,
    metalness: 0,
    clearcoat: 0.8,
    clearcoatRoughness: 0.1,
    glyph: "numerals",
    paint: paintSakura,
    numeral: inkNumeral,
    family: "nature",
  },
  // Tiger's eye: golden and dark brown silky bands with a shifting shimmer, cream numerals.
  tigerseye: {
    face: "#a8701f",
    edge: "#3e2208",
    pip: "#fff4dc",
    oneColor: "#ffb08a",
    roughness: 0.2,
    metalness: 0.1,
    clearcoat: 1,
    clearcoatRoughness: 0.08,
    glyph: "numerals",
    paint: paintTigersEye,
    numeral: inlaidNumeral,
    family: "gem",
  },
  // Black opal: a dark body full of spectral fire, green and blue with flashes of red and gold.
  opal: {
    face: "#11152b",
    edge: "#05060f",
    pip: "#f6f8ff",
    oneColor: "#ffcf6a",
    roughness: 0.1,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.03,
    glyph: "numerals",
    paint: paintOpal,
    numeral: inlaidNumeral,
    family: "gem",
  },
  // Polished malachite: rings of light and dark green around several eyes, pale numerals.
  malachite: {
    face: "#1d7d4c",
    edge: "#073a22",
    pip: "#f2fff6",
    oneColor: "#ffd27a",
    roughness: 0.18,
    metalness: 0,
    clearcoat: 0.9,
    clearcoatRoughness: 0.08,
    glyph: "numerals",
    paint: paintMalachite,
    numeral: inlaidNumeral,
    family: "gem",
  },
  // Clear honey amber with frozen flow lines, bubbles and a small insect caught inside.
  amber: {
    face: "#f0a02a",
    edge: "#8a3a06",
    pip: "#3b1703",
    oneColor: "#7d0d06",
    roughness: 0.14,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.05,
    glyph: "numerals",
    paint: paintAmber,
    numeral: carvedNumeral,
    family: "gem",
  },
  // An etched iron meteorite: crossing lamellae at sixty degrees (Widmanstätten pattern).
  meteorite: {
    face: "#8e9297",
    edge: "#3c3f44",
    pip: "#121417",
    oneColor: "#8a1c12",
    roughness: 0.4,
    metalness: 0.7,
    glyph: "numerals",
    paint: paintMeteorite,
    numeral: etchedNumeral,
    family: "metal",
  },
  // Heat-tinted titanium: straw, bronze, violet and blue rings around a weld, laser-etched numerals.
  titanium: {
    face: "#7a6fa8",
    edge: "#2c3156",
    pip: "#101218",
    oneColor: "#7a0f14",
    roughness: 0.25,
    metalness: 0.8,
    glyph: "numerals",
    paint: paintTitanium,
    numeral: etchedNumeral,
    family: "metal",
  },
  // Rusted iron with chips of old teal paint, worn stencil-white numerals; the 1 in warning yellow.
  rust: {
    face: "#6e3417",
    edge: "#2a1206",
    pip: "#ece3cf",
    oneColor: "#f0b429",
    roughness: 0.92,
    metalness: 0.3,
    glyph: "numerals",
    paint: paintRust,
    numeral: paintedNumeral,
    family: "metal",
  },
  // A ribbed ammonite fossil curling out of pale limestone.
  ammonite: {
    face: "#d8cbb0",
    edge: "#8f7c5a",
    pip: "#33230f",
    oneColor: "#7a1a12",
    roughness: 0.75,
    metalness: 0,
    glyph: "numerals",
    paint: paintAmmonite,
    numeral: carvedNumeral,
    family: "nature",
  },
  // Honeycomb: wax cells, some capped and some full of honey, the pips dark hexagonal cells.
  honeycomb: {
    face: "#d4921f",
    edge: "#7a4508",
    pip: "#3a1c03",
    oneColor: "#7d0d06",
    roughness: 0.32,
    metalness: 0,
    clearcoat: 0.6,
    clearcoatRoughness: 0.15,
    paint: paintHoneycomb,
    pipShape: hexPip,
    family: "nature",
  },
  // Overlapping dragon scales shifting from emerald to teal and violet, golden numerals.
  dragonscale: {
    face: "#0b3a2c",
    edge: "#03140f",
    pip: "#ffe7a0",
    oneColor: "#ff7a52",
    roughness: 0.3,
    metalness: 0.35,
    clearcoat: 0.6,
    clearcoatRoughness: 0.12,
    glyph: "numerals",
    paint: paintDragonScale,
    numeral: inlaidNumeral,
    family: "arcane",
  },
  // A glowing azure circle of runes on dark slate, the numerals lit by it.
  sigil: {
    face: "#1d2229",
    edge: "#0a0c10",
    pip: "#eef9ff",
    oneColor: "#ffe2b0",
    roughness: 0.7,
    metalness: 0,
    glyph: "numerals",
    paint: paintSigil,
    numeral: glowNumeral({ "#eef9ff": "#3fb6ff", "#ffe2b0": "#ff9d2e" }),
    family: "arcane",
  },
  // Cloisonné: turquoise enamel with gold-wire scrolls and coral flowers, white enamel numerals.
  cloisonne: {
    face: "#159a9c",
    edge: "#0a4f62",
    pip: "#fbf6ea",
    oneColor: "#e2483a",
    roughness: 0.2,
    metalness: 0.1,
    clearcoat: 1,
    clearcoatRoughness: 0.06,
    glyph: "numerals",
    paint: paintCloisonne,
    numeral: wireNumeral,
    family: "crafted",
  },
  // Blue-and-white porcelain: cobalt brushwork borders and peony sprays on a glossy white glaze.
  porcelain: {
    face: "#f7f9fd",
    edge: "#c8d2e6",
    pip: "#1b3a8f",
    oneColor: "#a3141c",
    roughness: 0.15,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.04,
    glyph: "numerals",
    paint: paintPorcelain,
    numeral: inkNumeral,
    family: "crafted",
  },
  // Kintsugi: crazed celadon glaze, its cracks mended with gold.
  kintsugi: {
    face: "#b3c4ac",
    edge: "#6f8569",
    pip: "#22302a",
    oneColor: "#8a5a0a",
    roughness: 0.4,
    metalness: 0,
    clearcoat: 0.5,
    clearcoatRoughness: 0.2,
    glyph: "numerals",
    paint: paintKintsugi,
    numeral: inkNumeral,
    family: "crafted",
  },
  // A circuit board: green solder mask and copper traces, gold pads as pips; the 1 a red LED.
  circuit: {
    face: "#0f4a2c",
    edge: "#052012",
    pip: "#e8c25a",
    oneColor: "#ff3b30",
    roughness: 0.45,
    metalness: 0.15,
    paint: paintCircuit,
    pipShape: circuitPip,
    family: "tech",
  },
  // Pixel art: a dithered dusk sky in a bevelled 8-bit tile, square pixel pips.
  pixel: {
    face: "#2d3a9e",
    edge: "#11143a",
    pip: "#ffffff",
    oneColor: "#ff4f6d",
    roughness: 0.6,
    metalness: 0,
    paint: paintPixel,
    pipShape: pixelPip,
    numeral: pixelNumeral,
    family: "tech",
  },
  // Tumbled sea glass: frosted aqua-green, sand-pitted, numerals frosted into it.
  seaglass: {
    face: "#a9dccb",
    edge: "#5c9f8d",
    pip: "#1d4c43",
    oneColor: "#7c1f1a",
    roughness: 0.55,
    metalness: 0,
    glyph: "numerals",
    paint: paintSeaGlass,
    numeral: frostedNumeral,
    family: "seafaring",
  },
  // Driftwood bleached silver by sun and salt, with grooved grain, a knot and bored pips.
  driftwood: {
    face: "#b2aa98",
    edge: "#6f6656",
    pip: "#3a2e22",
    oneColor: "#8e2a1c",
    roughness: 0.85,
    metalness: 0,
    paint: paintDriftwood,
    pipShape: boredPip,
    family: "seafaring",
  },
  // A doubloon on every face: milled rim, beads and a worn cross, the numeral struck bright; the
  // 1 in base silver.
  doubloon: {
    face: "#d9ac45",
    edge: "#6e4c12",
    pip: "#ffe39a",
    oneColor: "#d4d6dc",
    roughness: 0.32,
    metalness: 0.7,
    glyph: "numerals",
    paint: paintDoubloon,
    numeral: struckNumeral,
    family: "seafaring",
  },
  // Polished whale ivory with an engraved rope border and inked compass-star pips.
  whalebone: {
    face: "#f3ead3",
    edge: "#c9b386",
    pip: "#1f1a15",
    oneColor: "#8e1f17",
    roughness: 0.3,
    metalness: 0,
    clearcoat: 0.6,
    clearcoatRoughness: 0.2,
    paint: paintWhalebone,
    pipShape: compassPip,
    family: "seafaring",
  },
  // Kraken ink: inky water with violet clouds and a curling tentacle, numerals glowing like
  // deep-sea light.
  krakenink: {
    face: "#140b22",
    edge: "#040208",
    pip: "#c9fff0",
    oneColor: "#ffa3b8",
    roughness: 0.2,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.1,
    glyph: "numerals",
    paint: paintKrakenInk,
    numeral: glowNumeral({ "#c9fff0": "#2fe0b0", "#ffa3b8": "#ff4f7a" }),
    family: "seafaring",
  },
  // Brain coral: a maze of warm ridges, polyps and the odd starfish; deep-sea blue numerals.
  coralreef: {
    face: "#ec7d62",
    edge: "#a3402f",
    pip: "#14304f",
    oneColor: "#fffaf2",
    roughness: 0.75,
    metalness: 0,
    glyph: "numerals",
    paint: paintCoralReef,
    numeral: outlinedNumeral,
    family: "seafaring",
  },
  // A weedy hull below the waterline, crusted with barnacles; the pips are barnacles too.
  barnacle: {
    face: "#46605a",
    edge: "#141e1d",
    pip: "#e9e3d1",
    oneColor: "#e8957a",
    roughness: 0.7,
    metalness: 0,
    clearcoat: 0.35,
    clearcoatRoughness: 0.4,
    paint: paintBarnacle,
    pipShape: barnaclePip,
    family: "seafaring",
  },
  // An old sea chart: waterlined coast, rhumb lines from a compass rose, soundings; sepia
  // numerals, the 1 in red.
  seachart: {
    face: "#ebe0c2",
    edge: "#a98b55",
    pip: "#3b2414",
    oneColor: "#9c2a1e",
    roughness: 0.85,
    metalness: 0,
    glyph: "numerals",
    paint: paintSeaChart,
    numeral: inkNumeral,
    family: "seafaring",
  },
  // The jolly roger: worn black flag cloth with skull pips; the 1 is skull and crossbones in red,
  // the flag of no quarter.
  jollyroger: {
    face: "#1b1a1d",
    edge: "#050505",
    pip: "#eee6d1",
    oneColor: "#c8382c",
    roughness: 0.9,
    metalness: 0,
    paint: paintJollyRoger,
    pipShape: skullPip,
    family: "seafaring",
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

/** Names of the skins. */
export function diceSkinNames() {
  return Object.keys(SKINS);
}

/**
 * The picker group of a skin.
 * @param {string} name
 * @returns {DiceSkinFamily}
 */
export function diceSkinFamily(name) {
  return (Object.hasOwn(SKINS, name) && SKINS[name].family) || "classic";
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
    if (skin.pipShape) {
      context.save();
      skin.pipShape(context, x, y, radius, color, value);
      context.restore();
      continue;
    }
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
 * One numeral on a face of another shape than the d6's square (see `polygonFaceCanvas`).
 * @typedef {Object} FaceGlyph
 * @property {number} value
 * @property {number} x  where the middle of the numeral's ink goes, cell px
 * @property {number} y
 * @property {number} size  drawn as the skin draws it on a square face of this many px
 * @property {number} angle  rad, clockwise; 0 is upright in the cell
 * @property {number} [stretch]  along the numeral's up direction (1 by default)
 *
 * @typedef {Object} FaceLayout
 * @property {number} size  of the square cell, px
 * @property {number[][]} outline  the face's sharp corners in order around it, cell px
 * @property {number[][]} flat  where its flat part ends and the rounded edge begins
 * @property {FaceGlyph[]} glyphs
 * @property {string} seed  of the material's pattern
 */

/** Height and gap of the bar under a 6 or a 9 on the other dice, of the numeral's size. */
const MARK_HEIGHT = 0.045;
const MARK_GAP = 0.04;

/** @type {Map<string, {left: number, right: number, top: number, bottom: number}>} */
const extentCache = new Map();

/**
 * The ink box of a numeral in the book font, as `numeral`s draw it on a square face of size 1,
 * the bar under a lone 6 or 9 included: dice of other shapes fit the widest one of a type into
 * their faces. The glow and outline of some skins reach a little beyond it.
 * @param {string} text
 */
export function numeralExtent(text) {
  let extent = extentCache.get(text);
  if (extent) return extent;
  const size = 200;
  const context = /** @type {CanvasRenderingContext2D} */ (document.createElement("canvas").getContext("2d"));
  setNumeralFont(context, size);
  const metrics = context.measureText(text);
  extent = {
    left: (size / 2 - metrics.actualBoundingBoxLeft) / size,
    right: (size / 2 + metrics.actualBoundingBoxRight) / size,
    top: (size * 0.53 - metrics.actualBoundingBoxAscent) / size,
    bottom: (size * 0.53 + metrics.actualBoundingBoxDescent) / size,
  };
  if (marked(text)) extent.bottom += MARK_GAP + MARK_HEIGHT;
  extentCache.set(text, extent);
  return extent;
}

/** Size of the canvas a skin's numeral is measured on, px. */
const INK_SIZE = 160;
/** A skin whose numerals are drawn smaller than this, of the book font, is scaled up to it. */
const SMALL_INK = 0.85;
/** Below this contrast ratio of numeral and face colour a numeral gets a halo. */
const LOW_CONTRAST = 2.5;

/** @type {Map<string, {left: number, right: number, top: number, bottom: number, scale: number}>} */
const glyphCache = new Map();

/**
 * Where a skin's numeral really puts its ink on a square face of size 1 (without the bar under a
 * 6 or 9), and how much to scale it so it is as big as the book font's (1 for most skins; the
 * clockwork's dial numerals are drawn smaller). Pixel numerals are measured by their blocks,
 * the others drawn once and scanned (cached).
 * @param {string} name  a skin
 * @param {string} text
 */
function glyphBox(name, text) {
  const { name: key, skin } = diceSkin(name);
  const cacheKey = `${key}:${text}`;
  let box = glyphCache.get(cacheKey);
  if (box) return box;
  if (skin.numeral === pixelNumeral) {
    // Blocks of PIXEL_BLOCK with a shadow a quarter block down and right.
    const width = (text.length * 4 - 1) * PIXEL_BLOCK;
    box = { left: 0.5 - width / 2, right: 0.5 + width / 2 + PIXEL_BLOCK / 4, top: 0.53 - PIXEL_BLOCK * 2.5, bottom: 0.53 + PIXEL_BLOCK * 2.75, scale: 1 };
  } else {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = INK_SIZE;
    const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d", { willReadFrequently: true }));
    numeralOf(skin)(context, INK_SIZE, text, skin.pip);
    const pixels = context.getImageData(0, 0, INK_SIZE, INK_SIZE).data;
    let [left, top, right, bottom] = [INK_SIZE, INK_SIZE, -1, -1];
    for (let y = 0; y < INK_SIZE; y++) {
      for (let x = 0; x < INK_SIZE; x++) {
        // Half opaque and more: the numeral, not its glow.
        if (pixels[(y * INK_SIZE + x) * 4 + 3] < 128) continue;
        left = Math.min(left, x);
        right = Math.max(right, x + 1);
        top = Math.min(top, y);
        bottom = Math.max(bottom, y + 1);
      }
    }
    const font = numeralExtent(text);
    const fontBottom = font.bottom - (marked(text) ? MARK_GAP + MARK_HEIGHT : 0);
    if (right < 0) {
      box = { ...font, bottom: fontBottom, scale: 1 };
    } else {
      box = { left: left / INK_SIZE, right: right / INK_SIZE, top: top / INK_SIZE, bottom: bottom / INK_SIZE, scale: 1 };
      const inkHeight = box.bottom - box.top;
      const fontHeight = fontBottom - font.top;
      if (inkHeight < fontHeight * SMALL_INK) {
        box.scale = Math.min(1.5, fontHeight / inkHeight, (font.right - font.left) / (box.right - box.left));
      }
    }
  }
  glyphCache.set(cacheKey, box);
  return box;
}

/**
 * How a skin draws a numeral: its own way, the book font for numeral skins, sunk in like the
 * pips for pips skins.
 * @param {DiceSkin} skin
 */
function numeralOf(skin) {
  return skin.numeral || (skin.glyph === "numerals" ? plainNumeral : pipNumeral);
}

/**
 * Whether a skin's numerals stand out too little from its face (bloodmoon's dark silhouettes,
 * doubloon's struck gold): on the small faces of the other dice they get a halo.
 * @param {DiceSkin} skin
 */
function needsHalo(skin) {
  if (skin.numeral === pixelNumeral) return false;
  const a = luminance(skin.pip);
  const b = luminance(skin.face);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) < LOW_CONTRAST;
}

/**
 * Relative luminance of a #rrggbb colour (WCAG).
 * @param {string} hex
 */
function luminance(hex) {
  const value = Number.parseInt(hex.slice(1, 7), 16);
  const [r, g, b] = [16, 8, 0].map((shift) => {
    const channel = ((value >> shift) & 255) / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** @param {string} text  a 6 or a 9 alone gets a bar, so it never reads as the other upside down */
function marked(text) {
  return text === "6" || text === "9";
}

/**
 * A face of a d4, d8, d10, d12 or d20 in a skin: the material over the whole cell, the face's
 * rim shaded towards the skin's edge colour, and its numerals in the skin's numeral style
 * (pips skins get plain numerals in their pip colour). Not cached: the dice models keep the
 * atlas they copy it into.
 * @param {string | null | undefined} name
 * @param {FaceLayout} layout
 */
export function polygonFaceCanvas(name, layout) {
  const { skin } = diceSkin(name);
  const { size, outline, flat, glyphs, seed } = layout;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  if (skin.paint) {
    // One of a few swatches of the material, turned and mirrored at random: painting every
    // face of every die anew took seconds for the elaborate skins.
    const random = seededRandom(seed);
    const swatch = materialSwatch(name, Math.floor(random() * SWATCHES));
    context.save();
    context.translate(size / 2, size / 2);
    context.rotate(Math.floor(random() * 4) * (Math.PI / 2));
    context.scale(random() < 0.5 ? -1 : 1, 1);
    context.drawImage(swatch, -size / 2, -size / 2, size, size);
    context.restore();
  } else {
    context.fillStyle = skin.face;
    context.fillRect(0, 0, size, size);
  }
  shadeRim(context, size, outline, flat, skin.edge);
  const halo = needsHalo(skin);
  for (const glyph of glyphs) {
    const text = String(glyph.value);
    const color = glyph.value === 1 && skin.oneColor ? skin.oneColor : skin.pip;
    const box = glyphBox(name || "", text);
    // The size the skin draws this numeral at, so its ink matches the book font's.
    const size = glyph.size * box.scale;
    const bottom = marked(text) ? box.bottom + (MARK_GAP + MARK_HEIGHT) / box.scale : box.bottom;
    context.save();
    context.translate(glyph.x, glyph.y);
    context.rotate(glyph.angle);
    context.scale(1, glyph.stretch || 1);
    // The middle of the ink (and bar) on the glyph's point; the numerals draw on a face of
    // `size` px, at their own scale, so their blurs and widths stay as on the d6.
    context.translate(-((box.left + box.right) / 2) * size, -((box.top + bottom) / 2) * size);
    if (halo) {
      // A soft rim in the opposite brightness, under the numeral.
      setNumeralFont(context, size);
      context.lineJoin = "round";
      context.lineWidth = size * 0.07;
      context.strokeStyle = luminance(color) > 0.3 ? "rgba(30, 18, 4, 0.75)" : "rgba(255, 226, 200, 0.7)";
      context.shadowColor = context.strokeStyle;
      context.shadowBlur = size * 0.04;
      context.strokeText(text, size / 2, size * 0.53);
      context.shadowColor = "transparent";
    }
    context.save();
    numeralOf(skin)(context, size, text, color);
    context.restore();
    if (marked(text)) {
      context.fillStyle = color;
      context.beginPath();
      const middle = (box.left + box.right) / 2;
      context.roundRect((middle - 0.1 / box.scale) * size, (box.bottom + MARK_GAP / box.scale) * size, (0.2 / box.scale) * size, (MARK_HEIGHT / box.scale) * size, (0.02 / box.scale) * size);
      if (halo) context.stroke();
      context.fill();
    }
    context.restore();
  }
  return canvas;
}

/** Material swatches per skin for the faces of the other dice, and their size in px. */
const SWATCHES = 3;
const SWATCH_SIZE = 256;

/** @type {Map<string, HTMLCanvasElement>} */
const swatchCache = new Map();

/**
 * A skin's material without a numeral (cached).
 * @param {string | null | undefined} name
 * @param {number} variant  0…SWATCHES - 1, each seeded on its own
 */
function materialSwatch(name, variant) {
  const { name: key, skin } = diceSkin(name);
  const cacheKey = `${key}:${variant}`;
  let canvas = swatchCache.get(cacheKey);
  if (canvas) return canvas;
  canvas = document.createElement("canvas");
  canvas.width = canvas.height = SWATCH_SIZE;
  // In memory, not on the GPU: the per-pixel painters read their canvas back.
  const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d", { willReadFrequently: true }));
  context.fillStyle = skin.face;
  context.fillRect(0, 0, SWATCH_SIZE, SWATCH_SIZE);
  skin.paint?.(context, SWATCH_SIZE, seededRandom(`${key}:swatch:${variant}`));
  swatchCache.set(cacheKey, canvas);
  return canvas;
}

/**
 * Towards each edge of the face the edge colour comes in, as on the d6 towards its rim; outside
 * the face (which only the filtering of far away dice reaches) it is the edge colour.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {number[][]} outline
 * @param {number[][]} flat
 * @param {string} edge
 */
function shadeRim(context, size, outline, flat, edge) {
  const centre = outline.reduce((sum, [x, y]) => [sum[0] + x / outline.length, sum[1] + y / outline.length], [0, 0]);
  const flatCentre = flat.reduce((sum, [x, y]) => [sum[0] + x / flat.length, sum[1] + y / flat.length], [0, 0]);
  context.save();
  context.beginPath();
  context.rect(0, 0, size, size);
  polygonPath(context, outline);
  context.fillStyle = edge;
  context.fill("evenodd");
  context.restore();
  outline.forEach((a, index) => {
    const b = outline[(index + 1) % outline.length];
    // Inward normal of the edge, and how far in the flat face starts.
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const normal = [(a[1] - b[1]) / length, (b[0] - a[0]) / length];
    if (normal[0] * (centre[0] - a[0]) + normal[1] * (centre[1] - a[1]) < 0) {
      normal[0] = -normal[0];
      normal[1] = -normal[1];
    }
    const flatA = flat[index];
    const inset = Math.max(1, normal[0] * (flatA[0] - a[0]) + normal[1] * (flatA[1] - a[1]));
    const reach = Math.min(inset * 1.6, Math.hypot(flatCentre[0] - a[0], flatCentre[1] - a[1]) * 0.5);
    const gradient = context.createLinearGradient(a[0], a[1], a[0] + normal[0] * reach, a[1] + normal[1] * reach);
    gradient.addColorStop(0, rgba(edge, 0.95));
    gradient.addColorStop(0.55, rgba(edge, 0.45));
    gradient.addColorStop(1, rgba(edge, 0));
    context.save();
    context.beginPath();
    context.moveTo(centre[0], centre[1]);
    context.lineTo(a[0], a[1]);
    context.lineTo(b[0], b[1]);
    context.closePath();
    context.clip();
    context.fillStyle = gradient;
    context.fillRect(0, 0, size, size);
    context.restore();
  });
}

/**
 * @param {CanvasRenderingContext2D} context
 * @param {number[][]} points
 */
function polygonPath(context, points) {
  points.forEach(([x, y], index) => (index ? context.lineTo(x, y) : context.moveTo(x, y)));
  context.closePath();
}

/**
 * @param {string} hex  #rrggbb
 * @param {number} alpha
 */
function rgba(hex, alpha) {
  const value = Number.parseInt(hex.slice(1, 7), 16);
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`;
}

/**
 * A pips skin's numeral: in the pip colour and sunk in like its pips, with a soft shadow on the
 * upper rim.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function pipNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.lineJoin = "round";
  context.strokeStyle = "rgba(0, 0, 0, 0.25)";
  context.lineWidth = size * 0.02;
  context.strokeText(text, x, y - size * 0.008);
  context.fillStyle = color;
  context.fillText(text, x, y);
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

/**
 * A soft pale patch behind the numeral, so the material's pattern never crosses it.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} rgb
 * @param {number} alpha
 */
function numeralPatch(context, size, rgb, alpha) {
  const patch = context.createRadialGradient(size / 2, size * 0.53, size * 0.1, size / 2, size * 0.53, size * 0.34);
  patch.addColorStop(0, `rgba(${rgb}, ${alpha})`);
  patch.addColorStop(1, `rgba(${rgb}, 0)`);
  context.fillStyle = patch;
  context.fillRect(0, 0, size, size);
}

/**
 * Carrara marble: white with faint grey clouds, soft branching grey veins and one fine gold thread.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintMarble(context, size, random) {
  const base = context.createLinearGradient(0, 0, size, size);
  base.addColorStop(0, "#f7f5f1");
  base.addColorStop(1, "#e7e4de");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 8, rgb: "170, 172, 178", alpha: [0.06, 0.14], radius: [0.15, 0.4] });
  context.lineCap = "round";
  context.lineJoin = "round";
  // Veins: a blurred wide stroke under a sharper thin one.
  for (let i = 0; i < 4; i++) {
    wander(context, size, random);
    context.filter = `blur(${Math.max(1, Math.round(size * 0.012))}px)`;
    context.strokeStyle = "rgba(120, 124, 132, 0.35)";
    context.lineWidth = size * (0.012 + random() * 0.02);
    context.stroke();
    context.filter = "none";
    context.strokeStyle = "rgba(90, 94, 104, 0.45)";
    context.lineWidth = Math.max(1, size * 0.003);
    context.stroke();
  }
  wander(context, size, random);
  context.strokeStyle = "rgba(196, 156, 70, 0.6)";
  context.lineWidth = Math.max(1, size * 0.004);
  context.stroke();
  numeralPatch(context, size, "246, 244, 240", 0.7);
}

/**
 * Carved: the numeral cut into the material, a dark fill with a lit lower edge and a shadowed upper one.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function carvedNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.fillStyle = "rgba(255, 255, 255, 0.45)";
  context.fillText(text, x, y + size * 0.012);
  context.fillStyle = "rgba(0, 0, 0, 0.35)";
  context.fillText(text, x, y - size * 0.008);
  context.fillStyle = color;
  context.fillText(text, x, y);
}

/**
 * An amethyst geode: violet crystal points pointing at the middle, darker deep inside, with
 * a ring of pale quartz at the rim.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintAmethyst(context, size, random) {
  const cx = size / 2;
  const cy = size * 0.53;
  const base = context.createRadialGradient(cx, cy, 0, cx, cy, size * 0.75);
  base.addColorStop(0, "#3a1660");
  base.addColorStop(0.55, "#7a45b0");
  base.addColorStop(0.8, "#b693dc");
  base.addColorStop(1, "#e9e0f2");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Crystal points: thin triangles from the rim towards the centre, light on one flank.
  for (let i = 0; i < 46; i++) {
    const angle = random() * Math.PI * 2;
    const from = size * (0.42 + random() * 0.35);
    const to = size * (0.18 + random() * 0.14);
    const width = size * (0.03 + random() * 0.05);
    const bx = cx + Math.cos(angle) * from;
    const by = cy + Math.sin(angle) * from;
    const tx = cx + Math.cos(angle) * to;
    const ty = cy + Math.sin(angle) * to;
    const nx = -Math.sin(angle) * width;
    const ny = Math.cos(angle) * width;
    const shade = random();
    context.fillStyle = `rgba(${Math.round(120 + shade * 110)}, ${Math.round(70 + shade * 90)}, ${Math.round(180 + shade * 60)}, 0.55)`;
    context.beginPath();
    context.moveTo(bx + nx, by + ny);
    context.lineTo(tx, ty);
    context.lineTo(bx, by);
    context.closePath();
    context.fill();
    context.fillStyle = "rgba(40, 10, 70, 0.45)";
    context.beginPath();
    context.moveTo(bx - nx, by - ny);
    context.lineTo(tx, ty);
    context.lineTo(bx, by);
    context.closePath();
    context.fill();
  }
  // A few glints on the points.
  for (let i = 0; i < 10; i++) {
    context.fillStyle = `rgba(255, 245, 255, ${0.4 + random() * 0.4})`;
    const r = size * (0.003 + random() * 0.005);
    context.fillRect(random() * size, random() * size, r, r);
  }
  numeralPatch(context, size, "36, 12, 60", 0.75);
}

/**
 * A step-cut sapphire: nested bevelled rectangles towards a flat table, each band lit from
 * the upper left, and a few glints.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintSapphire(context, size, random) {
  const steps = 5;
  for (let i = 0; i < steps; i++) {
    const outer = (i / steps) * size * 0.34;
    const inner = ((i + 1) / steps) * size * 0.34;
    const deep = 0.55 + (i / steps) * 0.35;
    // Four trapezoids per band: top, right, bottom, left, each in its own light.
    const sides = [
      [[outer, outer], [size - outer, outer], [size - inner, inner], [inner, inner], 1.2],
      [[size - outer, outer], [size - outer, size - outer], [size - inner, size - inner], [size - inner, inner], 0.8],
      [[size - outer, size - outer], [outer, size - outer], [inner, size - inner], [size - inner, size - inner], 0.55],
      [[outer, size - outer], [outer, outer], [inner, inner], [inner, size - inner], 1],
    ];
    for (const [a, b, c, d, light] of sides) {
      const shade = deep * /** @type {number} */ (light) + (random() - 0.5) * 0.08;
      context.fillStyle = `rgb(${Math.min(255, 30 * shade)}, ${Math.min(255, 70 * shade)}, ${Math.min(255, 190 * shade)})`;
      context.beginPath();
      context.moveTo(...(/** @type {[number, number]} */ (a)));
      context.lineTo(...(/** @type {[number, number]} */ (b)));
      context.lineTo(...(/** @type {[number, number]} */ (c)));
      context.lineTo(...(/** @type {[number, number]} */ (d)));
      context.closePath();
      context.fill();
    }
  }
  // The table: a clear window, lighter at the top.
  const t = size * 0.34;
  const pane = context.createLinearGradient(0, t, 0, size - t);
  pane.addColorStop(0, "#3459c4");
  pane.addColorStop(1, "#14307e");
  context.fillStyle = pane;
  context.fillRect(t, t, size - 2 * t, size - 2 * t);
  // Facet edges.
  context.strokeStyle = "rgba(190, 210, 255, 0.4)";
  context.lineWidth = Math.max(1, size * 0.004);
  for (let i = 0; i <= steps; i++) {
    const inset = (i / steps) * t;
    context.strokeRect(inset, inset, size - 2 * inset, size - 2 * inset);
  }
  context.beginPath();
  for (const [x, y] of [[0, 0], [size, 0], [size, size], [0, size]]) {
    context.moveTo(x, y);
    context.lineTo(x ? size - t : t, y ? size - t : t);
  }
  context.stroke();
  for (let i = 0; i < 3; i++) {
    const x = size * (0.08 + random() * 0.84);
    const y = size * (0.06 + random() * 0.25);
    const r = size * (0.025 + random() * 0.035);
    const glow = context.createRadialGradient(x, y, 0, x, y, r);
    glow.addColorStop(0, "rgba(255, 255, 255, 0.9)");
    glow.addColorStop(1, "rgba(190, 210, 255, 0)");
    context.fillStyle = glow;
    context.fillRect(x - r, y - r, r * 2, r * 2);
  }
}

/**
 * Hammered gold: a warm polished base covered in small dents, each lit on one side.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintGold(context, size, random) {
  const base = context.createLinearGradient(0, 0, size, size);
  base.addColorStop(0, "#fbe39a");
  base.addColorStop(0.45, "#d8ae48");
  base.addColorStop(1, "#9c7120");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Dents: a highlight towards the upper left and a shadow towards the lower right.
  for (let i = 0; i < 70; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (0.04 + random() * 0.05);
    for (const [dx, rgb, alpha] of [[-0.3, "255, 246, 205", 0.32], [0.3, "110, 72, 12", 0.22]]) {
      const offset = /** @type {number} */ (dx) * r;
      const dent = context.createRadialGradient(x + offset, y + offset, 0, x + offset, y + offset, r * 0.8);
      dent.addColorStop(0, `rgba(${rgb}, ${alpha})`);
      dent.addColorStop(1, `rgba(${rgb}, 0)`);
      context.fillStyle = dent;
      context.fillRect(x - r * 1.2, y - r * 1.2, r * 2.4, r * 2.4);
    }
  }
  numeralPatch(context, size, "232, 190, 92", 0.6);
}

/**
 * Embossed: the numeral raised from the metal, lit at the upper left, shadowed at the lower right.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function embossedNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  const d = size * 0.012;
  context.fillStyle = "rgba(70, 40, 4, 0.7)";
  context.fillText(text, x + d, y + d);
  context.fillStyle = "rgba(255, 250, 220, 0.9)";
  context.fillText(text, x - d, y - d);
  const metal = context.createLinearGradient(0, y - size * 0.25, 0, y + size * 0.25);
  metal.addColorStop(0, color);
  metal.addColorStop(1, shade(color, 0.7));
  context.fillStyle = metal;
  context.fillText(text, x, y);
}

/**
 * A hex colour darkened (factor < 1) or lightened.
 * @param {string} hex  #rrggbb
 * @param {number} factor
 */
function shade(hex, factor) {
  const value = parseInt(hex.slice(1), 16);
  const channel = (/** @type {number} */ shift) => Math.min(255, Math.round(((value >> shift) & 255) * factor));
  return `rgb(${channel(16)}, ${channel(8)}, ${channel(0)})`;
}

/**
 * Granite: a grey base flecked with black, white and pinkish feldspar grains.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintStone(context, size, random) {
  const base = context.createRadialGradient(size * 0.4, size * 0.4, 0, size / 2, size / 2, size * 0.8);
  base.addColorStop(0, "#a3a09b");
  base.addColorStop(1, "#77746f");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 10, rgb: "60, 58, 55", alpha: [0.1, 0.25], radius: [0.1, 0.3] });
  const grains = ["30, 28, 27", "235, 232, 226", "190, 150, 140", "70, 68, 66"];
  for (let i = 0; i < size * 3; i++) {
    context.fillStyle = `rgba(${grains[Math.floor(random() * grains.length)]}, ${0.35 + random() * 0.5})`;
    const w = size * (0.004 + random() * 0.014);
    const h = size * (0.004 + random() * 0.01);
    context.fillRect(random() * size, random() * size, w, h);
  }
  // Chisel marks round the edge.
  context.strokeStyle = "rgba(40, 38, 36, 0.25)";
  context.lineWidth = Math.max(1, size * 0.004);
  for (let i = 0; i < 18; i++) {
    const along = random() * size;
    const depth = size * (0.02 + random() * 0.08);
    const side = Math.floor(random() * 4);
    const [x, y] = [[along, depth], [along, size - depth], [depth, along], [size - depth, along]][side];
    context.beginPath();
    context.moveTo(x, y);
    context.lineTo(x + (random() - 0.5) * size * 0.08, y + (random() - 0.5) * size * 0.08);
    context.stroke();
  }
  numeralPatch(context, size, "150, 147, 142", 0.55);
}

/**
 * Aurora: a deep blue-green night, stars, and two or three curtains of green and violet light
 * hanging from wavy lines.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintAurora(context, size, random) {
  const sky = context.createLinearGradient(0, 0, 0, size);
  sky.addColorStop(0, "#030a14");
  sky.addColorStop(1, "#0b2430");
  context.fillStyle = sky;
  context.fillRect(0, 0, size, size);
  for (let i = 0; i < size * 0.3; i++) {
    context.fillStyle = `rgba(230, 240, 255, ${0.2 + random() * 0.6})`;
    const r = Math.max(1, size * (0.002 + random() * 0.003));
    context.fillRect(random() * size, random() * size, r, r);
  }
  // Curtains: vertical rays below a wavy line, fading downwards, blurred.
  const colours = [["61, 255, 168", "40, 200, 220"], ["196, 107, 255", "61, 255, 168"], ["80, 255, 200", "140, 120, 255"]];
  context.filter = `blur(${Math.max(1, Math.round(size * 0.012))}px)`;
  for (let c = 0; c < 3; c++) {
    const top = size * (0.05 + random() * 0.35);
    const phase = random() * Math.PI * 2;
    const [high, low] = colours[c];
    for (let x = 0; x < size; x += size * 0.012) {
      const y = top + Math.sin(x / size * 5 + phase) * size * 0.08;
      const length = size * (0.2 + random() * 0.3);
      const ray = context.createLinearGradient(0, y, 0, y + length);
      ray.addColorStop(0, `rgba(${high}, ${0.15 + random() * 0.25})`);
      ray.addColorStop(1, `rgba(${low}, 0)`);
      context.fillStyle = ray;
      context.fillRect(x, y, size * 0.014, length);
    }
  }
  context.filter = "none";
  numeralPatch(context, size, "3, 12, 20", 0.7);
}

/**
 * Carbon fibre: a twill weave of small tows, each with a glossy lengthwise highlight, under a
 * clear coat, and a red racing stripe across one corner.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintCarbon(context, size, random) {
  context.fillStyle = "#16181b";
  context.fillRect(0, 0, size, size);
  const cell = size / 16;
  for (let row = 0; row < 16; row++) {
    for (let column = 0; column < 16; column++) {
      // Twill: the direction shifts by one cell each row.
      const across = (column + row) % 4 < 2;
      const x = column * cell;
      const y = row * cell;
      const tow = across ? context.createLinearGradient(x, y, x, y + cell) : context.createLinearGradient(x, y, x + cell, y);
      const light = 0.85 + random() * 0.3;
      tow.addColorStop(0, "rgb(18, 20, 23)");
      tow.addColorStop(0.5, `rgb(${Math.round(62 * light)}, ${Math.round(66 * light)}, ${Math.round(72 * light)})`);
      tow.addColorStop(1, "rgb(18, 20, 23)");
      context.fillStyle = tow;
      context.fillRect(x + 0.5, y + 0.5, cell - 1, cell - 1);
    }
  }
  // Racing stripe.
  context.save();
  context.translate(size, 0);
  context.rotate(Math.PI / 4);
  context.fillStyle = "rgba(220, 32, 28, 0.85)";
  context.fillRect(-size, size * 0.12, size * 2, size * 0.05);
  context.fillStyle = "rgba(240, 240, 240, 0.7)";
  context.fillRect(-size, size * 0.18, size * 2, size * 0.012);
  context.restore();
  // Clear coat.
  const gloss = context.createLinearGradient(0, 0, size, size);
  gloss.addColorStop(0.1, "rgba(255, 255, 255, 0)");
  gloss.addColorStop(0.3, "rgba(255, 255, 255, 0.12)");
  gloss.addColorStop(0.45, "rgba(255, 255, 255, 0)");
  context.fillStyle = gloss;
  context.fillRect(0, 0, size, size);
  numeralPatch(context, size, "16, 18, 21", 0.6);
}

/**
 * Acid: a murky green brew with rising bubbles, a glow from the depths and bright drips
 * running down from the top edge.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintToxic(context, size, random) {
  const base = context.createRadialGradient(size / 2, size * 0.7, 0, size / 2, size * 0.6, size * 0.8);
  base.addColorStop(0, "#2f6a12");
  base.addColorStop(1, "#0b1807");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 8, rgb: "120, 255, 40", alpha: [0.08, 0.2], radius: [0.1, 0.3] });
  // Bubbles: rings with a small highlight.
  for (let i = 0; i < 22; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (0.01 + random() * 0.035);
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fillStyle = "rgba(160, 255, 80, 0.12)";
    context.fill();
    context.strokeStyle = "rgba(190, 255, 120, 0.5)";
    context.lineWidth = Math.max(1, size * 0.003);
    context.stroke();
    context.fillStyle = "rgba(240, 255, 220, 0.7)";
    context.beginPath();
    context.arc(x - r * 0.35, y - r * 0.35, r * 0.22, 0, Math.PI * 2);
    context.fill();
  }
  // Drips from the top: a bar with a round drop at its end, glowing.
  context.save();
  context.shadowColor = "#8cff1a";
  context.shadowBlur = size * 0.03;
  context.fillStyle = "rgba(150, 255, 40, 0.85)";
  context.fillRect(0, 0, size, size * 0.035);
  for (let i = 0; i < 7; i++) {
    const x = size * (0.05 + random() * 0.9);
    const length = size * (0.05 + random() * 0.2);
    const width = size * (0.015 + random() * 0.02);
    context.fillRect(x - width / 2, 0, width, length);
    context.beginPath();
    context.arc(x, length, width * 0.9, 0, Math.PI * 2);
    context.fill();
  }
  context.restore();
  numeralPatch(context, size, "10, 22, 6", 0.8);
}

/**
 * Parchment: a warm paper with fibres, brown foxing spots, faint ruled lines and a singed rim.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintParchment(context, size, random) {
  const base = context.createRadialGradient(size / 2, size / 2, size * 0.1, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#f3e6c2");
  base.addColorStop(0.7, "#e2cd9a");
  base.addColorStop(1, "#c6a367");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Fibres.
  context.lineCap = "round";
  for (let i = 0; i < size * 0.5; i++) {
    const x = random() * size;
    const y = random() * size;
    const angle = random() * Math.PI;
    const length = size * (0.02 + random() * 0.05);
    context.beginPath();
    context.moveTo(x, y);
    context.lineTo(x + Math.cos(angle) * length, y + Math.sin(angle) * length);
    context.strokeStyle = random() < 0.5 ? "rgba(140, 105, 55, 0.18)" : "rgba(255, 248, 225, 0.3)";
    context.lineWidth = Math.max(1, size * 0.002);
    context.stroke();
  }
  // Ruled lines, faded.
  context.strokeStyle = "rgba(120, 90, 50, 0.12)";
  context.lineWidth = Math.max(1, size * 0.003);
  for (let y = size * 0.14; y < size; y += size * 0.12) {
    context.beginPath();
    context.moveTo(size * 0.08, y);
    context.lineTo(size * 0.92, y);
    context.stroke();
  }
  // Foxing.
  blots(context, size, random, { count: 14, rgb: "150, 95, 40", alpha: [0.12, 0.3], radius: [0.02, 0.07] });
  // A singed rim.
  const burn = context.createRadialGradient(size / 2, size / 2, size * 0.42, size / 2, size / 2, size * 0.72);
  burn.addColorStop(0, "rgba(90, 50, 15, 0)");
  burn.addColorStop(0.7, "rgba(90, 50, 15, 0.35)");
  burn.addColorStop(1, "rgba(40, 20, 6, 0.8)");
  context.fillStyle = burn;
  context.fillRect(0, 0, size, size);
}

/**
 * A blood moon: a large red disc behind the numeral with darker maria, in a dark sky, and thin
 * clouds drifting across.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintBloodMoon(context, size, random) {
  context.fillStyle = "#1a0508";
  context.fillRect(0, 0, size, size);
  for (let i = 0; i < size * 0.15; i++) {
    context.fillStyle = `rgba(255, 220, 210, ${0.2 + random() * 0.5})`;
    const r = Math.max(1, size * 0.003);
    context.fillRect(random() * size, random() * size, r, r);
  }
  const cx = size / 2;
  const cy = size * 0.53;
  const r = size * 0.36;
  // Halo, then the disc.
  const halo = context.createRadialGradient(cx, cy, r * 0.9, cx, cy, r * 1.5);
  halo.addColorStop(0, "rgba(220, 40, 30, 0.45)");
  halo.addColorStop(1, "rgba(220, 40, 30, 0)");
  context.fillStyle = halo;
  context.fillRect(0, 0, size, size);
  const disc = context.createRadialGradient(cx - r * 0.3, cy - r * 0.3, 0, cx, cy, r);
  disc.addColorStop(0, "#f06a3c");
  disc.addColorStop(0.6, "#c7281c");
  disc.addColorStop(1, "#7c0f0e");
  context.save();
  context.beginPath();
  context.arc(cx, cy, r, 0, Math.PI * 2);
  context.fillStyle = disc;
  context.fill();
  context.clip();
  // Maria: darker blotches on the disc.
  blots(context, size, random, { count: 7, rgb: "90, 10, 10", alpha: [0.15, 0.35], radius: [0.05, 0.14] });
  context.restore();
  // Clouds: long thin dark bands.
  context.filter = `blur(${Math.max(1, Math.round(size * 0.01))}px)`;
  context.lineCap = "round";
  for (let i = 0; i < 3; i++) {
    const y = size * (0.15 + random() * 0.75);
    context.beginPath();
    context.moveTo(-size * 0.1, y);
    context.bezierCurveTo(size * 0.3, y - size * 0.05, size * 0.6, y + size * 0.05, size * 1.1, y);
    context.strokeStyle = "rgba(20, 4, 8, 0.55)";
    context.lineWidth = size * (0.02 + random() * 0.03);
    context.stroke();
  }
  context.filter = "none";
}

/**
 * A silhouette: the numeral dark against a bright background, with a thin glowing rim.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function silhouetteNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.shadowColor = "rgba(255, 120, 80, 0.9)";
  context.shadowBlur = size * 0.04;
  context.fillStyle = color;
  context.fillText(text, x, y);
  context.shadowColor = "transparent";
  context.lineJoin = "round";
  context.strokeStyle = "rgba(255, 170, 130, 0.45)";
  context.lineWidth = Math.max(1, size * 0.006);
  context.strokeText(text, x, y);
}

/**
 * Sakura: a pale pink ground, a dark branch along one side with five-petalled blossoms, and
 * loose petals drifting across.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintSakura(context, size, random) {
  const base = context.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#fbeef1");
  base.addColorStop(1, "#ecc7d0");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // A branch from a corner along the edge.
  const corner = Math.floor(random() * 4);
  const flip = [[1, 1], [-1, 1], [1, -1], [-1, -1]][corner];
  context.save();
  context.translate(flip[0] < 0 ? size : 0, flip[1] < 0 ? size : 0);
  context.scale(flip[0], flip[1]);
  context.lineCap = "round";
  context.strokeStyle = "#4a2a2a";
  context.lineWidth = size * 0.022;
  context.beginPath();
  context.moveTo(-size * 0.05, size * 0.3);
  context.quadraticCurveTo(size * 0.25, size * 0.22, size * 0.55, -size * 0.02);
  context.stroke();
  context.lineWidth = size * 0.01;
  context.beginPath();
  context.moveTo(size * 0.2, size * 0.25);
  context.quadraticCurveTo(size * 0.12, size * 0.4, size * 0.04, size * 0.5);
  context.stroke();
  /** @type {[number, number][]} */
  const spots = [[0.12, 0.27], [0.32, 0.15], [0.47, 0.06], [0.07, 0.45], [0.22, 0.08]];
  for (const [bx, by] of spots) blossom(context, bx * size, by * size, size * (0.045 + random() * 0.02), random() * Math.PI);
  context.restore();
  // Loose petals.
  for (let i = 0; i < 9; i++) {
    context.save();
    context.translate(random() * size, random() * size);
    context.rotate(random() * Math.PI * 2);
    context.fillStyle = `rgba(240, 150, 175, ${0.45 + random() * 0.3})`;
    context.beginPath();
    context.ellipse(0, 0, size * 0.022, size * 0.012, 0, 0, Math.PI * 2);
    context.fill();
    context.restore();
  }
  numeralPatch(context, size, "251, 238, 241", 0.75);
}

/**
 * A cherry blossom: five notched petals around a darker heart.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} r
 * @param {number} turn
 */
function blossom(context, x, y, r, turn) {
  context.save();
  context.translate(x, y);
  context.rotate(turn);
  for (let i = 0; i < 5; i++) {
    context.rotate((Math.PI * 2) / 5);
    context.fillStyle = "#f6a9bf";
    context.beginPath();
    context.ellipse(0, -r * 0.55, r * 0.38, r * 0.55, 0, 0, Math.PI * 2);
    context.fill();
    context.fillStyle = "#fde3ea";
    context.beginPath();
    context.ellipse(0, -r * 0.6, r * 0.2, r * 0.35, 0, 0, Math.PI * 2);
    context.fill();
  }
  context.fillStyle = "#c2335c";
  context.beginPath();
  context.arc(0, 0, r * 0.18, 0, Math.PI * 2);
  context.fill();
  context.restore();
}

/**
 * Tiger's eye: wavy parallel bands of gold and dark brown with a silky bright band across
 * them (chatoyancy).
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintTigersEye(context, size, random) {
  context.fillStyle = "#7a4a14";
  context.fillRect(0, 0, size, size);
  const phase = random() * Math.PI * 2;
  const tilt = (random() - 0.5) * 0.4;
  const golds = ["196, 140, 50", "230, 178, 80", "120, 72, 20", "60, 32, 10", "170, 110, 35"];
  for (let y = -size * 0.2; y < size * 1.2; y += size * (0.02 + random() * 0.04)) {
    context.beginPath();
    for (let x = -4; x <= size + 4; x += 4) {
      const yy = y + Math.sin(x / size * 4 + phase + y * 0.01) * size * 0.05 + (x - size / 2) * tilt;
      if (x === -4) context.moveTo(x, yy);
      else context.lineTo(x, yy);
    }
    context.strokeStyle = `rgba(${golds[Math.floor(random() * golds.length)]}, ${0.5 + random() * 0.4})`;
    context.lineWidth = size * (0.015 + random() * 0.035);
    context.stroke();
  }
  // Fibres along the bands.
  for (let i = 0; i < size * 0.6; i++) {
    context.fillStyle = random() < 0.5 ? "rgba(255, 220, 150, 0.12)" : "rgba(40, 20, 5, 0.12)";
    context.fillRect(random() * size, random() * size, size * (0.03 + random() * 0.08), Math.max(1, size * 0.003));
  }
  // The silky shimmer, across the bands.
  const silk = context.createLinearGradient(0, 0, size, 0);
  silk.addColorStop(0.25, "rgba(255, 230, 160, 0)");
  silk.addColorStop(0.45, "rgba(255, 230, 160, 0.35)");
  silk.addColorStop(0.6, "rgba(255, 230, 160, 0)");
  context.fillStyle = silk;
  context.fillRect(0, 0, size, size);
  numeralPatch(context, size, "70, 40, 10", 0.55);
}

/**
 * Laser-etched: a dark, crisp numeral with a thin bright rim where the etch catches the light.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function etchedNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.lineJoin = "round";
  context.strokeStyle = "rgba(255, 255, 255, 0.55)";
  context.lineWidth = size * 0.028;
  context.strokeText(text, x, y + size * 0.004);
  context.fillStyle = color;
  context.fillText(text, x, y);
}

/**
 * Painted on and worn: a pale numeral with a little overspray, chipped where the paint came off.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function paintedNumeral(context, size, text, color) {
  const layer = document.createElement("canvas");
  layer.width = layer.height = size;
  const paint = /** @type {CanvasRenderingContext2D} */ (layer.getContext("2d"));
  setNumeralFont(paint, size);
  paint.shadowColor = color;
  paint.shadowBlur = size * 0.012;
  paint.fillStyle = color;
  paint.fillText(text, size / 2, size * 0.53);
  // Chips: small bites out of the paint, where the rust shows through.
  const random = seededRandom(`painted:${text}`);
  paint.globalCompositeOperation = "destination-out";
  for (let i = 0; i < 14; i++) {
    paint.beginPath();
    paint.arc(size * (0.28 + random() * 0.44), size * (0.3 + random() * 0.46), size * (0.004 + random() * 0.012), 0, Math.PI * 2);
    paint.fill();
  }
  context.shadowColor = "rgba(0, 0, 0, 0.6)";
  context.shadowBlur = size * 0.01;
  context.shadowOffsetY = size * 0.006;
  context.drawImage(layer, 0, 0);
}

/**
 * Cloisonné: white enamel filling a cell of gold wire.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function wireNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.lineJoin = "round";
  context.strokeStyle = "rgba(40, 24, 4, 0.6)";
  context.lineWidth = size * 0.05;
  context.strokeText(text, x, y + size * 0.006);
  const wire = context.createLinearGradient(0, y - size * 0.25, 0, y + size * 0.25);
  wire.addColorStop(0, "#fff0b8");
  wire.addColorStop(0.5, "#d9a63e");
  wire.addColorStop(1, "#9c6b17");
  context.strokeStyle = wire;
  context.lineWidth = size * 0.036;
  context.strokeText(text, x, y);
  context.fillStyle = color;
  context.fillText(text, x, y);
}

/**
 * Black opal: a dark blue-black body with angular flakes of spectral fire (play of colour),
 * bright sparks and smoky veils of dark potch.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintOpal(context, size, random) {
  const base = context.createRadialGradient(size * 0.45, size * 0.4, 0, size / 2, size / 2, size * 0.8);
  base.addColorStop(0, "#1b2244");
  base.addColorStop(1, "#070916");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Fire: mostly greens and blues, now and then violet, red or gold.
  const hues = [130, 145, 160, 175, 190, 205, 220, 235, 270, 10, 40];
  context.globalCompositeOperation = "lighter";
  for (const [count, low, high, blur] of [[34, 0.06, 0.14, 0.014], [40, 0.02, 0.05, 0.003]]) {
    context.filter = `blur(${Math.max(1, Math.round(size * blur))}px)`;
    opalFire(context, size, random, hues, count, low, high);
  }
  context.filter = "none";
  for (let i = 0; i < size * 0.25; i++) {
    const r = size * (0.002 + random() * 0.004);
    context.fillStyle = `hsla(${hues[Math.floor(random() * hues.length)]}, 100%, 78%, ${0.4 + random() * 0.4})`;
    context.fillRect(random() * size, random() * size, r, r);
  }
  context.globalCompositeOperation = "source-over";
  blots(context, size, random, { count: 7, rgb: "5, 6, 14", alpha: [0.3, 0.55], radius: [0.08, 0.22] });
  numeralPatch(context, size, "8, 10, 24", 0.7);
}

/**
 * Draw a smaller picture scaled up to fill the face, smoothly.
 * @param {CanvasRenderingContext2D} context
 * @param {ImageData} image
 * @param {number} size
 */
function drawScaled(context, image, size) {
  const layer = document.createElement("canvas");
  layer.width = image.width;
  layer.height = image.height;
  /** @type {CanvasRenderingContext2D} */ (layer.getContext("2d")).putImageData(image, 0, 0);
  context.imageSmoothingEnabled = true;
  context.imageSmoothingQuality = "high";
  context.drawImage(layer, 0, 0, size, size);
}

/**
 * Angular flakes of opal fire in spectral hues, drawn additively.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 * @param {number[]} hues
 * @param {number} count
 * @param {number} low  smallest flake radius, share of the face
 * @param {number} high  largest
 */
function opalFire(context, size, random, hues, count, low, high) {
  for (let i = 0; i < count; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (low + random() * (high - low));
    const hue = hues[Math.floor(random() * hues.length)] + (random() - 0.5) * 14;
    const turn = random() * Math.PI * 2;
    const corners = 4 + Math.floor(random() * 3);
    context.beginPath();
    for (let c = 0; c < corners; c++) {
      const angle = turn + (c / corners) * Math.PI * 2;
      const reach = r * (0.5 + random() * 0.6);
      context.lineTo(x + Math.cos(angle) * reach, y + Math.sin(angle) * reach);
    }
    context.closePath();
    context.fillStyle = `hsla(${hue}, 95%, ${42 + random() * 18}%, ${0.22 + random() * 0.3})`;
    context.fill();
  }
}

/**
 * Malachite: bands of dark and light green rippling around a few eyes, where their ring
 * systems meet, with a soft polish.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintMalachite(context, size, random) {
  const eyes = Array.from({ length: 2 + Math.floor(random() * 2) }, () => ({
    x: (random() * 1.4 - 0.2) * size,
    y: (random() * 1.4 - 0.2) * size,
  }));
  const phase = [random(), random(), random()].map((value) => value * Math.PI * 2);
  const dark = [5, 52, 30];
  const mid = [22, 124, 74];
  const light = [104, 216, 152];
  // The bands are smooth: half the resolution, scaled up, is four times quicker.
  const half = Math.ceil(size / 2);
  const image = context.createImageData(half, half);
  for (let y = 0; y < half; y++) {
    for (let x = 0; x < half; x++) {
      const u = x / half;
      const v = y / half;
      let d = Infinity;
      for (const eye of eyes) d = Math.min(d, Math.hypot(u * size - eye.x, v * size - eye.y) / size);
      // Wobbly rings of uneven width, with fine bands inside the broad ones.
      d += 0.022 * Math.sin(u * 9 + phase[0]) + 0.018 * Math.sin(v * 11 + phase[1]) + 0.008 * Math.sin((u + v) * 27 + phase[2]);
      const t = d * 72 + 3 * Math.sin(d * 9);
      let s = 0.5 + 0.5 * Math.sin(t);
      s = s * s * (3 - 2 * s);
      const fine = 0.5 + 0.5 * Math.sin(t * 3.3);
      const glow = Math.pow(s, 4) * 0.8;
      const i = (y * half + x) * 4;
      for (let c = 0; c < 3; c++) {
        const value = dark[c] + (mid[c] - dark[c]) * s + (light[c] - mid[c]) * glow;
        image.data[i + c] = value * (0.88 + 0.12 * fine);
      }
      image.data[i + 3] = 255;
    }
  }
  drawScaled(context, image, size);
  const sheen = context.createLinearGradient(0, 0, size, size);
  sheen.addColorStop(0.15, "rgba(255, 255, 255, 0)");
  sheen.addColorStop(0.35, "rgba(220, 255, 235, 0.14)");
  sheen.addColorStop(0.5, "rgba(255, 255, 255, 0)");
  context.fillStyle = sheen;
  context.fillRect(0, 0, size, size);
  numeralPatch(context, size, "4, 40, 22", 0.62);
}

/**
 * Amber: glowing honey resin with frozen flow lines, bubbles and an insect caught near a corner.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintAmber(context, size, random) {
  const base = context.createRadialGradient(size * 0.45, size * 0.42, 0, size / 2, size / 2, size * 0.78);
  base.addColorStop(0, "#ffd062");
  base.addColorStop(0.5, "#f29c1f");
  base.addColorStop(1, "#a9470a");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Flow lines, frozen in the resin.
  context.lineCap = "round";
  context.filter = `blur(${Math.max(1, Math.round(size * 0.018))}px)`;
  for (let i = 0; i < 7; i++) {
    wander(context, size, random);
    context.strokeStyle = i % 2 ? "rgba(255, 226, 140, 0.3)" : "rgba(130, 46, 0, 0.22)";
    context.lineWidth = size * (0.03 + random() * 0.06);
    context.stroke();
  }
  context.filter = "none";
  // Bubbles: a faint ring with a glint.
  for (let i = 0; i < 16; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (0.004 + random() * 0.016);
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fillStyle = "rgba(255, 238, 190, 0.22)";
    context.fill();
    context.strokeStyle = "rgba(120, 50, 0, 0.35)";
    context.lineWidth = Math.max(1, size * 0.002);
    context.stroke();
    context.fillStyle = "rgba(255, 255, 240, 0.7)";
    context.fillRect(x - r * 0.45, y - r * 0.5, r * 0.35, r * 0.35);
  }
  // The insect, slightly blurred by the resin around it.
  const corner = Math.floor(random() * 4);
  const [cx, cy] = [[0.2, 0.2], [0.8, 0.2], [0.2, 0.8], [0.8, 0.8]][corner];
  context.filter = `blur(${Math.max(0.5, size * 0.002)}px)`;
  insect(context, cx * size, cy * size, size * 0.075, random() * Math.PI * 2);
  context.filter = "none";
  numeralPatch(context, size, "255, 214, 120", 0.5);
}

/**
 * A small winged insect seen from above.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} length  body length
 * @param {number} turn
 */
function insect(context, x, y, length, turn) {
  context.save();
  context.translate(x, y);
  context.rotate(turn);
  context.lineCap = "round";
  // Legs and feelers.
  context.strokeStyle = "rgba(55, 22, 4, 0.7)";
  context.lineWidth = Math.max(1, length * 0.04);
  for (const side of [-1, 1]) {
    for (const [ax, bx, by] of [[-0.1, -0.35, 0.4], [0.05, 0.05, 0.45], [0.15, 0.4, 0.38]]) {
      context.beginPath();
      context.moveTo(ax * length, 0);
      context.quadraticCurveTo(bx * length, side * by * length * 0.6, (bx + 0.1) * length, side * by * length);
      context.stroke();
    }
    context.beginPath();
    context.moveTo(-0.45 * length, side * 0.05 * length);
    context.quadraticCurveTo(-0.7 * length, side * 0.1 * length, -0.8 * length, side * 0.3 * length);
    context.stroke();
  }
  // Wings, folded back over the body.
  context.fillStyle = "rgba(255, 244, 214, 0.28)";
  context.strokeStyle = "rgba(90, 40, 8, 0.45)";
  for (const side of [-1, 1]) {
    context.beginPath();
    context.ellipse(0.25 * length, side * 0.18 * length, 0.42 * length, 0.14 * length, side * 0.35, 0, Math.PI * 2);
    context.fill();
    context.stroke();
  }
  // Abdomen, thorax and head.
  context.fillStyle = "rgba(60, 24, 4, 0.75)";
  for (const [cx, rx, ry] of [[0.25, 0.32, 0.1], [-0.18, 0.13, 0.11], [-0.38, 0.08, 0.08]]) {
    context.beginPath();
    context.ellipse(cx * length, 0, rx * length, ry * length, 0, 0, Math.PI * 2);
    context.fill();
  }
  context.restore();
}

/**
 * An etched iron meteorite: three families of broken lamellae at sixty degrees to each other,
 * each edged by thin bright bands, over a fine-grained grey.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintMeteorite(context, size, random) {
  const base = context.createLinearGradient(0, 0, size, size);
  base.addColorStop(0, "#a7abb0");
  base.addColorStop(1, "#7b8085");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  const turn = random() * Math.PI;
  const line = Math.max(1, size * 0.003);
  for (let family = 0; family < 3; family++) {
    context.save();
    context.translate(size / 2, size / 2);
    context.rotate(turn + (family * Math.PI) / 3);
    for (let y = -size; y < size; y += size * (0.04 + random() * 0.06)) {
      const width = size * (0.025 + random() * 0.045);
      // A lamella runs only part of the way before another one cuts it off.
      const start = -size + random() * size * 0.9;
      const length = size * (0.3 + random() * 1.1);
      context.fillStyle = random() < 0.5 ? `rgba(228, 232, 238, ${0.2 + random() * 0.2})` : `rgba(55, 60, 66, ${0.18 + random() * 0.2})`;
      context.fillRect(start, y, length, width);
      context.fillStyle = "rgba(245, 248, 252, 0.6)";
      context.fillRect(start, y, length, line);
      context.fillRect(start, y + width, length, line);
    }
    context.restore();
  }
  // Fine etched grain.
  for (let i = 0; i < size * 1.2; i++) {
    context.fillStyle = random() < 0.5 ? "rgba(30, 32, 36, 0.18)" : "rgba(255, 255, 255, 0.14)";
    const r = Math.max(1, size * 0.003);
    context.fillRect(random() * size, random() * size, r, r);
  }
  // A dark troilite nodule near the rim.
  blots(context, size, random, { count: 1, rgb: "35, 30, 28", alpha: [0.55, 0.7], radius: [0.05, 0.08], edgeBias: 1 });
  numeralPatch(context, size, "184, 188, 194", 0.92);
  numeralPatch(context, size, "200, 204, 210", 0.5);
}

/** Heat tints of titanium, from the cool rim towards the weld. */
const TEMPER = [
  [0, [190, 188, 182]],
  [0.14, [214, 184, 104]],
  [0.27, [184, 120, 54]],
  [0.4, [140, 62, 132]],
  [0.53, [64, 66, 186]],
  [0.66, [70, 140, 216]],
  [0.8, [150, 200, 210]],
  [0.92, [214, 196, 120]],
  [1, [200, 140, 170]],
];

/**
 * Heat-tinted titanium: bands of temper colours rippling away from a hot spot off the face,
 * then brushed.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintTitanium(context, size, random) {
  const hot = { x: (random() < 0.5 ? -0.25 : 1.25) * size, y: (random() * 1.2 - 0.1) * size };
  const phase = random() * Math.PI * 2;
  const half = Math.ceil(size / 2);
  const image = context.createImageData(half, half);
  for (let y = 0; y < half; y++) {
    for (let x = 0; x < half; x++) {
      const u = x / half;
      const v = y / half;
      const d = Math.hypot(u * size - hot.x, v * size - hot.y) / size;
      let t = 1 - (d - 0.3) / 1.3 + 0.04 * Math.sin(v * 13 + phase) + 0.025 * Math.sin(u * 19 + phase);
      t = Math.max(0, Math.min(1, t));
      let k = 1;
      while (k < TEMPER.length - 1 && /** @type {number} */ (TEMPER[k][0]) < t) k++;
      const [t0, c0] = /** @type {[number, number[]]} */ (TEMPER[k - 1]);
      const [t1, c1] = /** @type {[number, number[]]} */ (TEMPER[k]);
      const f = Math.max(0, Math.min(1, (t - t0) / (t1 - t0)));
      const i = (y * half + x) * 4;
      for (let c = 0; c < 3; c++) image.data[i + c] = c0[c] + (c1[c] - c0[c]) * f;
      image.data[i + 3] = 255;
    }
  }
  drawScaled(context, image, size);
  // Brushing: fine straight scratches.
  for (let i = 0; i < size * 1.2; i++) {
    context.fillStyle = random() < 0.5 ? "rgba(255, 255, 255, 0.07)" : "rgba(0, 0, 20, 0.06)";
    context.fillRect(random() * size * 0.8, random() * size, size * (0.05 + random() * 0.25), Math.max(1, size * 0.003));
  }
  numeralPatch(context, size, "214, 214, 222", 0.75);
}

/**
 * Rusted iron: orange and dark brown corrosion, pitting and a few chips of old teal paint
 * still clinging near the rim.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintRust(context, size, random) {
  context.fillStyle = "#6e3417";
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 18, rgb: "196, 98, 32", alpha: [0.25, 0.5], radius: [0.05, 0.2] });
  blots(context, size, random, { count: 12, rgb: "38, 16, 6", alpha: [0.25, 0.5], radius: [0.04, 0.15] });
  blots(context, size, random, { count: 8, rgb: "218, 150, 62", alpha: [0.15, 0.3], radius: [0.02, 0.07] });
  // Pitting: small dark holes with a lighter lip.
  for (let i = 0; i < size * 0.4; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (0.002 + random() * 0.006);
    context.fillStyle = "rgba(230, 140, 60, 0.35)";
    context.beginPath();
    context.arc(x, y + r * 0.4, r * 1.3, 0, Math.PI * 2);
    context.fill();
    context.fillStyle = "rgba(25, 10, 3, 0.6)";
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fill();
  }
  // Old paint: jagged chips, mostly at the rim.
  for (let i = 0; i < 7; i++) {
    const side = Math.floor(random() * 4);
    const along = random() * size;
    const depth = random() * size * 0.14;
    const [x, y] = [[along, depth], [along, size - depth], [depth, along], [size - depth, along]][side];
    const r = size * (0.04 + random() * 0.07);
    context.beginPath();
    for (let c = 0; c < 14; c++) {
      const angle = (c / 14) * Math.PI * 2;
      const reach = r * (0.45 + random() * 0.55);
      context.lineTo(x + Math.cos(angle) * reach, y + Math.sin(angle) * reach);
    }
    context.closePath();
    context.fillStyle = `rgba(${58 + random() * 16}, ${108 + random() * 16}, ${114 + random() * 14}, 0.92)`;
    context.fill();
    context.strokeStyle = "rgba(30, 14, 4, 0.55)";
    context.lineWidth = Math.max(1, size * 0.004);
    context.stroke();
  }
  // Scale: short streaks.
  for (let i = 0; i < size * 0.5; i++) {
    context.fillStyle = random() < 0.5 ? "rgba(240, 150, 70, 0.12)" : "rgba(20, 8, 2, 0.14)";
    context.fillRect(random() * size, random() * size, size * (0.01 + random() * 0.04), Math.max(1, size * 0.004));
  }
  numeralPatch(context, size, "50, 22, 8", 0.5);
}

/**
 * An ammonite: a ribbed logarithmic spiral curling out of speckled limestone, with a hint of
 * nacre on the shell.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintAmmonite(context, size, random) {
  const base = context.createRadialGradient(size * 0.4, size * 0.4, 0, size / 2, size / 2, size * 0.8);
  base.addColorStop(0, "#e0d4ba");
  base.addColorStop(1, "#c2b190");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  for (let i = 0; i < size * 1.5; i++) {
    context.fillStyle = random() < 0.6 ? "rgba(120, 100, 70, 0.22)" : "rgba(255, 250, 235, 0.35)";
    const r = Math.max(1, size * (0.002 + random() * 0.004));
    context.fillRect(random() * size, random() * size, r, r);
  }
  // The shell: r = a·e^(bθ), doubling every turn, its centre near a corner of the face.
  const growth = Math.log(2) / (Math.PI * 2);
  const end = Math.PI * 2 * 4;
  const outer = size * 0.6;
  const scale = outer / Math.exp(growth * end);
  const radius = (/** @type {number} */ angle) => scale * Math.exp(growth * angle);
  context.save();
  context.translate(size * (random() < 0.5 ? 0.24 : 0.76), size * (random() < 0.5 ? 0.24 : 0.76));
  context.rotate(random() * Math.PI * 2);
  /** @param {number} from @param {number} to */
  const spiral = (from, to) => {
    for (let angle = from; angle <= to; angle += 0.05) {
      context.lineTo(Math.cos(angle) * radius(angle), Math.sin(angle) * radius(angle));
    }
  };
  context.beginPath();
  spiral(end - Math.PI * 2, end);
  context.closePath();
  const body = context.createRadialGradient(0, 0, 0, 0, 0, outer);
  body.addColorStop(0, "#9b6b3a");
  body.addColorStop(0.6, "#b88a56");
  body.addColorStop(1, "#8e5f30");
  context.fillStyle = body;
  context.fill();
  // A breath of nacre on the shell.
  context.save();
  context.clip();
  context.globalCompositeOperation = "soft-light";
  context.translate(-size / 2, -size / 2);
  blots(context, size, random, { count: 6, rgb: "90, 200, 190", alpha: [0.25, 0.45], radius: [0.1, 0.25] });
  blots(context, size, random, { count: 4, rgb: "220, 90, 60", alpha: [0.2, 0.35], radius: [0.08, 0.2] });
  context.restore();
  // Ribs across each whorl, a little curved, dark with a lit side.
  for (let angle = Math.PI * 2; angle < end; angle += 0.09 + random() * 0.04) {
    const inner = radius(angle - Math.PI * 2) * 1.03;
    const outerEdge = radius(angle) * 0.98;
    const bend = angle + 0.12;
    const middle = (inner + outerEdge) / 2;
    for (const [offset, style] of [[0, "rgba(70, 40, 14, 0.45)"], [0.025, "rgba(255, 236, 200, 0.28)"]]) {
      context.beginPath();
      context.moveTo(Math.cos(angle + /** @type {number} */ (offset)) * inner, Math.sin(angle + /** @type {number} */ (offset)) * inner);
      context.quadraticCurveTo(Math.cos(bend + /** @type {number} */ (offset)) * middle, Math.sin(bend + /** @type {number} */ (offset)) * middle, Math.cos(angle + /** @type {number} */ (offset)) * outerEdge, Math.sin(angle + /** @type {number} */ (offset)) * outerEdge);
      context.strokeStyle = /** @type {string} */ (style);
      context.lineWidth = Math.max(1, middle * 0.035);
      context.stroke();
    }
  }
  // The seams between the whorls and the outer keel.
  context.beginPath();
  spiral(0, end);
  context.strokeStyle = "rgba(60, 34, 12, 0.7)";
  context.lineWidth = Math.max(1, size * 0.008);
  context.stroke();
  context.restore();
  numeralPatch(context, size, "226, 214, 188", 0.78);
}

/** The six corners of a pointy-top hexagon. @param {CanvasRenderingContext2D} context @param {number} x @param {number} y @param {number} r */
function hexagon(context, x, y, r) {
  context.beginPath();
  for (let c = 0; c < 6; c++) {
    const angle = Math.PI / 6 + (c * Math.PI) / 3;
    context.lineTo(x + Math.cos(angle) * r, y + Math.sin(angle) * r);
  }
  context.closePath();
}

/**
 * Honeycomb: wax walls around hexagonal cells, some capped with pale wax, some full of glossy
 * honey and a few empty.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintHoneycomb(context, size, random) {
  context.fillStyle = "#b8780f";
  context.fillRect(0, 0, size, size);
  const r = size * 0.075;
  const across = Math.sqrt(3) * r;
  const wall = size * 0.011;
  for (let row = -1; row * r * 1.5 < size + r; row++) {
    for (let column = -1; column * across < size + across; column++) {
      const x = column * across + (row % 2 ? across / 2 : 0);
      const y = row * r * 1.5;
      const kind = random();
      hexagon(context, x, y, r - wall);
      if (kind < 0.4) {
        const cap = context.createRadialGradient(x - r * 0.2, y - r * 0.25, 0, x, y, r);
        cap.addColorStop(0, "#fbe6a2");
        cap.addColorStop(1, "#dcac4c");
        context.fillStyle = cap;
      } else if (kind < 0.88) {
        const honey = context.createRadialGradient(x, y + r * 0.2, 0, x, y, r);
        honey.addColorStop(0, "#ffc53e");
        honey.addColorStop(1, "#c46d08");
        context.fillStyle = honey;
      } else {
        const empty = context.createRadialGradient(x, y, 0, x, y, r);
        empty.addColorStop(0, "#a8690f");
        empty.addColorStop(1, "#c98a22");
        context.fillStyle = empty;
      }
      context.fill();
      context.strokeStyle = "rgba(255, 222, 140, 0.55)";
      context.lineWidth = Math.max(1, size * 0.004);
      context.stroke();
      if (kind >= 0.4 && kind < 0.88) {
        // The meniscus of the honey catches the light.
        context.fillStyle = "rgba(255, 248, 220, 0.55)";
        context.beginPath();
        context.ellipse(x - r * 0.25, y - r * 0.3, r * 0.22, r * 0.09, -0.5, 0, Math.PI * 2);
        context.fill();
      }
    }
  }
  numeralPatch(context, size, "240, 196, 96", 0.55);
}

/**
 * A pip as a dark hexagonal cell with a waxy rim.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 */
function hexPip(context, x, y, radius, color) {
  const r = radius * 1.18;
  hexagon(context, x, y + r * 0.08, r * 1.08);
  context.fillStyle = "rgba(60, 28, 0, 0.45)";
  context.fill();
  hexagon(context, x, y, r);
  const cell = context.createRadialGradient(x, y - r * 0.3, 0, x, y, r);
  cell.addColorStop(0, shade(color, 1.8));
  cell.addColorStop(1, color);
  context.fillStyle = cell;
  context.fill();
  context.strokeStyle = "rgba(255, 228, 150, 0.9)";
  context.lineWidth = r * 0.16;
  context.stroke();
}

/**
 * Dragon scales: rows of overlapping scales, dark at the root and bright at the rim, shifting
 * from emerald over teal to violet across the face.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintDragonScale(context, size, random) {
  context.fillStyle = "#04140f";
  context.fillRect(0, 0, size, size);
  const r = size * 0.1;
  const across = r * 1.5;
  const down = r * 0.72;
  const tilt = random() < 0.5 ? 1 : -1;
  // From the bottom row up, so each row overlaps the roots of the one below.
  for (let row = Math.ceil(size / down) + 1; row >= -1; row--) {
    for (let column = -1; column * across < size + across; column++) {
      const x = column * across + (row % 2 ? across / 2 : 0);
      const y = row * down;
      const along = (tilt > 0 ? x : size - x) / size * 0.5 + (y / size) * 0.5;
      const hue = 150 + along * 120 + (random() - 0.5) * 12;
      const scale = context.createRadialGradient(x, y - r * 0.5, r * 0.1, x, y - r * 0.2, r * 1.2);
      scale.addColorStop(0, `hsl(${hue}, 55%, 9%)`);
      scale.addColorStop(0.65, `hsl(${hue}, 62%, 26%)`);
      scale.addColorStop(1, `hsl(${hue + 10}, 70%, 48%)`);
      context.beginPath();
      context.arc(x, y, r, 0, Math.PI * 2);
      context.fillStyle = scale;
      context.fill();
      context.beginPath();
      context.arc(x, y, r * 0.96, Math.PI * 0.1, Math.PI * 0.9);
      context.strokeStyle = `hsla(${hue + 20}, 90%, 80%, 0.35)`;
      context.lineWidth = Math.max(1, size * 0.004);
      context.stroke();
    }
  }
  const sheen = context.createLinearGradient(0, 0, size, size);
  sheen.addColorStop(0.2, "rgba(180, 255, 230, 0)");
  sheen.addColorStop(0.4, "rgba(180, 255, 230, 0.12)");
  sheen.addColorStop(0.55, "rgba(180, 255, 230, 0)");
  context.fillStyle = sheen;
  context.fillRect(0, 0, size, size);
  numeralPatch(context, size, "2, 16, 12", 0.68);
}

/**
 * An arcane sigil: dark slate with a glowing azure circle, runes between its rings and a
 * seven-pointed star around the middle.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintSigil(context, size, random) {
  const base = context.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size * 0.8);
  base.addColorStop(0, "#272d36");
  base.addColorStop(1, "#14181e");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 10, rgb: "70, 78, 90", alpha: [0.1, 0.22], radius: [0.1, 0.3] });
  for (let i = 0; i < 4; i++) {
    wander(context, size, random);
    context.strokeStyle = "rgba(0, 0, 0, 0.25)";
    context.lineWidth = Math.max(1, size * 0.003);
    context.stroke();
  }
  const cx = size / 2;
  const cy = size * 0.53;
  const outer = size * 0.43;
  const inner = size * 0.35;
  context.lineCap = "round";
  context.lineJoin = "round";
  const lines = new Path2D();
  lines.arc(cx, cy, outer, 0, Math.PI * 2);
  lines.moveTo(cx + inner, cy);
  lines.arc(cx, cy, inner, 0, Math.PI * 2);
  // The star {7/2}.
  const turn = -Math.PI / 2 + (random() - 0.5) * 0.3;
  for (let i = 0; i <= 7; i++) {
    const angle = turn + ((i * 2) % 7) * (Math.PI * 2) / 7;
    const x = cx + Math.cos(angle) * inner;
    const y = cy + Math.sin(angle) * inner;
    if (i === 0) lines.moveTo(x, y);
    else lines.lineTo(x, y);
  }
  // Runes between the rings: a few strokes between the corners of a small cell each.
  const count = 18;
  const cell = (outer - inner) * 0.32;
  for (let i = 0; i < count; i++) {
    const angle = (i / count) * Math.PI * 2;
    const rx = cx + Math.cos(angle) * (outer + inner) / 2;
    const ry = cy + Math.sin(angle) * (outer + inner) / 2;
    /** @type {[number, number][]} */
    const points = [[-1, -1], [0, -1], [1, -1], [-1, 0], [1, 0], [-1, 1], [0, 1], [1, 1]];
    const strokes = 2 + Math.floor(random() * 2);
    let [px, py] = points[Math.floor(random() * points.length)];
    const cos = Math.cos(angle + Math.PI / 2);
    const sin = Math.sin(angle + Math.PI / 2);
    /** @type {(u: number, v: number) => [number, number]} */
    const at = (u, v) => [rx + (u * cos - v * sin) * cell, ry + (u * sin + v * cos) * cell];
    lines.moveTo(...at(px, py));
    for (let s = 0; s < strokes; s++) {
      [px, py] = points[Math.floor(random() * points.length)];
      lines.lineTo(...at(px, py));
    }
  }
  context.strokeStyle = "#3fb6ff";
  context.shadowColor = "#3fb6ff";
  context.shadowBlur = size * 0.04;
  context.lineWidth = size * 0.012;
  context.stroke(lines);
  context.shadowBlur = 0;
  context.strokeStyle = "#d8f3ff";
  context.lineWidth = Math.max(1, size * 0.004);
  context.stroke(lines);
  numeralPatch(context, size, "16, 20, 26", 0.75);
}

/**
 * Cloisonné: turquoise enamel inside a gold-wire border, with gold-wire cloud scrolls and coral
 * flowers in cells of their own.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintCloisonne(context, size, random) {
  const base = context.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#22b2ae");
  base.addColorStop(1, "#11807f");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Enamel is never quite even: faint speckles and pits.
  for (let i = 0; i < size * 0.6; i++) {
    context.fillStyle = random() < 0.5 ? "rgba(255, 255, 255, 0.12)" : "rgba(0, 50, 60, 0.15)";
    const r = Math.max(1, size * 0.003);
    context.fillRect(random() * size, random() * size, r, r);
  }
  const wire = Math.max(1, size * 0.011);
  /** @param {Path2D} path */
  const gild = (path) => {
    context.strokeStyle = "rgba(60, 36, 4, 0.5)";
    context.lineWidth = wire * 1.7;
    context.stroke(path);
    context.strokeStyle = "#dcae4c";
    context.lineWidth = wire;
    context.stroke(path);
    context.strokeStyle = "rgba(255, 244, 196, 0.8)";
    context.lineWidth = wire * 0.35;
    context.stroke(path);
  };
  context.lineCap = "round";
  context.lineJoin = "round";
  // The border: a cobalt band between two wires.
  const band = new Path2D();
  band.rect(size * 0.05, size * 0.05, size * 0.9, size * 0.9);
  band.rect(size * 0.11, size * 0.11, size * 0.78, size * 0.78);
  context.fillStyle = "#1d3c94";
  context.fill(band, "evenodd");
  for (let i = 0; i < 28; i++) {
    const t = i / 28;
    const side = Math.floor(t * 4);
    const along = 0.08 + ((t * 4) % 1) * 0.84;
    const [x, y] = [[along, 0.08], [0.92, along], [1 - along, 0.92], [0.08, 1 - along]][side];
    context.fillStyle = "#f4efe0";
    context.beginPath();
    context.arc(x * size, y * size, size * 0.008, 0, Math.PI * 2);
    context.fill();
  }
  gild(band);
  // Cloud scrolls along the sides: a double spiral each.
  const scrolls = new Path2D();
  for (const [x, y, flip] of [[0.5, 0.2, 1], [0.8, 0.5, -1], [0.5, 0.82, -1], [0.2, 0.5, 1]]) {
    const r = size * 0.05;
    for (const side of [-1, 1]) {
      const sx = x * size + side * r;
      for (let a = 0; a <= Math.PI * 3; a += 0.15) {
        const reach = r * (1 - a / (Math.PI * 3.4));
        const px = sx + Math.cos(a * side * flip) * reach;
        const py = y * size + Math.sin(a * side * flip) * reach;
        if (a === 0) scrolls.moveTo(px, py);
        else scrolls.lineTo(px, py);
      }
    }
  }
  gild(scrolls);
  // Flowers in the corners of the field: six coral petals around a yellow heart.
  for (const [x, y] of [[0.22, 0.22], [0.78, 0.22], [0.22, 0.78], [0.78, 0.78]]) {
    const turn = random() * Math.PI;
    for (let p = 0; p < 6; p++) {
      const angle = turn + (p * Math.PI) / 3;
      const petal = new Path2D();
      petal.ellipse(x * size + Math.cos(angle) * size * 0.035, y * size + Math.sin(angle) * size * 0.035, size * 0.03, size * 0.018, angle, 0, Math.PI * 2);
      const fill = context.createRadialGradient(x * size, y * size, 0, x * size, y * size, size * 0.065);
      fill.addColorStop(0, "#f7e7d8");
      fill.addColorStop(1, "#d8463a");
      context.fillStyle = fill;
      context.fill(petal);
      gild(petal);
    }
    const heart = new Path2D();
    heart.arc(x * size, y * size, size * 0.016, 0, Math.PI * 2);
    context.fillStyle = "#f2c230";
    context.fill(heart);
    gild(heart);
  }
}

/**
 * Blue-and-white porcelain: a white glaze with a cobalt border of scallops between fine lines,
 * and peony sprays in two corners, painted in washes.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintPorcelain(context, size, random) {
  const base = context.createRadialGradient(size * 0.45, size * 0.42, 0, size / 2, size / 2, size * 0.78);
  base.addColorStop(0, "#fdfeff");
  base.addColorStop(1, "#e6ecf6");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  const cobalt = "27, 58, 143";
  context.lineCap = "round";
  context.lineJoin = "round";
  // The border: a wash band with a row of scallops, between two fine lines.
  context.fillStyle = `rgba(${cobalt}, 0.18)`;
  context.fillRect(size * 0.06, size * 0.06, size * 0.88, size * 0.07);
  context.fillRect(size * 0.06, size * 0.87, size * 0.88, size * 0.07);
  context.fillRect(size * 0.06, size * 0.13, size * 0.07, size * 0.74);
  context.fillRect(size * 0.87, size * 0.13, size * 0.07, size * 0.74);
  context.strokeStyle = `rgba(${cobalt}, 0.9)`;
  context.lineWidth = Math.max(1, size * 0.006);
  context.strokeRect(size * 0.06, size * 0.06, size * 0.88, size * 0.88);
  context.lineWidth = Math.max(1, size * 0.004);
  context.strokeRect(size * 0.13, size * 0.13, size * 0.74, size * 0.74);
  context.lineWidth = Math.max(1, size * 0.005);
  const step = size * 0.074;
  for (let along = size * 0.06 + step / 2; along < size * 0.94; along += step) {
    for (const [x, y, angle] of [[along, size * 0.095, 0], [along, size * 0.905, Math.PI], [size * 0.095, along, -Math.PI / 2], [size * 0.905, along, Math.PI / 2]]) {
      context.beginPath();
      context.arc(x, y, step * 0.36, angle, angle + Math.PI);
      context.stroke();
      context.fillStyle = `rgba(${cobalt}, 0.85)`;
      context.beginPath();
      context.arc(x, y, size * 0.007, 0, Math.PI * 2);
      context.fill();
    }
  }
  // Peony sprays in two opposite corners of the field.
  const pair = random() < 0.5 ? [[0.13, 0.13, 1, 1], [0.87, 0.87, -1, -1]] : [[0.87, 0.13, -1, 1], [0.13, 0.87, 1, -1]];
  for (const [x, y, sx, sy] of pair) {
    context.save();
    context.translate(x * size, y * size);
    context.scale(sx, sy);
    // The stem, curling in from the corner.
    context.strokeStyle = `rgba(${cobalt}, 0.85)`;
    context.lineWidth = Math.max(1, size * 0.006);
    context.beginPath();
    context.moveTo(size * 0.01, size * 0.01);
    context.bezierCurveTo(size * 0.12, size * 0.02, size * 0.04, size * 0.12, size * 0.16, size * 0.1);
    context.stroke();
    // Leaves: a soft wash with a darker vein.
    for (const [lx, ly, angle] of [[0.07, 0.04, 0.2], [0.04, 0.09, 1.3], [0.13, 0.1, -0.3]]) {
      context.save();
      context.translate(lx * size, ly * size);
      context.rotate(angle);
      context.fillStyle = `rgba(${cobalt}, 0.45)`;
      context.beginPath();
      context.ellipse(0, 0, size * 0.035, size * 0.014, 0, 0, Math.PI * 2);
      context.fill();
      context.strokeStyle = `rgba(${cobalt}, 0.9)`;
      context.lineWidth = Math.max(1, size * 0.003);
      context.beginPath();
      context.moveTo(-size * 0.03, 0);
      context.lineTo(size * 0.03, 0);
      context.stroke();
      context.restore();
    }
    // The flower: scalloped rings of petals, darker towards the heart.
    for (const [r, alpha] of [[0.06, 0.25], [0.042, 0.5], [0.024, 0.85]]) {
      context.beginPath();
      for (let a = 0; a <= Math.PI * 2 + 0.01; a += 0.05) {
        const reach = size * r * (0.82 + 0.18 * Math.abs(Math.sin(a * 4)));
        context.lineTo(size * 0.06 + Math.cos(a) * reach, size * 0.06 + Math.sin(a) * reach);
      }
      context.fillStyle = `rgba(${cobalt}, ${alpha})`;
      context.fill();
    }
    context.restore();
  }
  numeralPatch(context, size, "252, 253, 255", 0.85);
}

/**
 * Kintsugi: a celadon glaze with fine crazing and pooled colour, broken and mended along
 * branching seams of gold.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintKintsugi(context, size, random) {
  const base = context.createRadialGradient(size * 0.45, size * 0.42, 0, size / 2, size / 2, size * 0.78);
  base.addColorStop(0, "#c9d8c1");
  base.addColorStop(1, "#98ae93");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 8, rgb: "110, 140, 112", alpha: [0.12, 0.25], radius: [0.1, 0.3] });
  blots(context, size, random, { count: 6, rgb: "232, 240, 226", alpha: [0.12, 0.25], radius: [0.1, 0.25] });
  // Crazing: a net of short hairline cracks in the glaze.
  context.strokeStyle = "rgba(60, 82, 62, 0.28)";
  context.lineWidth = Math.max(1, size * 0.0025);
  for (let i = 0; i < 46; i++) {
    let x = random() * size;
    let y = random() * size;
    let angle = random() * Math.PI * 2;
    context.beginPath();
    context.moveTo(x, y);
    for (let s = 0; s < 4; s++) {
      angle += (random() - 0.5) * 1.4;
      x += Math.cos(angle) * size * 0.04;
      y += Math.sin(angle) * size * 0.04;
      context.lineTo(x, y);
    }
    context.stroke();
  }
  // The golden seams: from one side across the face, branching now and then.
  /** @type {[number, number][][]} */
  const seams = [];
  /**
   * @param {number} x
   * @param {number} y
   * @param {number} angle
   * @param {number} steps
   * @param {number} depth
   */
  const crack = (x, y, angle, steps, depth) => {
    /** @type {[number, number][]} */
    const points = [[x, y]];
    for (let s = 0; s < steps; s++) {
      angle += (random() - 0.5) * 0.9;
      x += Math.cos(angle) * size * 0.05;
      y += Math.sin(angle) * size * 0.05;
      points.push([x, y]);
      if (depth < 2 && random() < 0.1) crack(x, y, angle + (random() < 0.5 ? 0.9 : -0.9), Math.floor(steps / 2), depth + 1);
    }
    seams.push(points);
  };
  const sides = [[0, 0.3 + random() * 0.4, 0], [1, 0.3 + random() * 0.4, Math.PI], [0.3 + random() * 0.4, 0, Math.PI / 2], [0.3 + random() * 0.4, 1, -Math.PI / 2]];
  const first = Math.floor(random() * 4);
  for (const side of [first, (first + 1) % 4, (first + 2 + Math.floor(random() * 2)) % 4]) {
    const [x, y, angle] = sides[side];
    crack(x * size, y * size, angle + (random() - 0.5) * 0.6, 14, 0);
  }
  context.lineCap = "round";
  context.lineJoin = "round";
  for (const [style, width, dy] of [["rgba(50, 32, 4, 0.55)", 0.036, 0.005], ["#d4a02c", 0.024, 0], ["rgba(255, 244, 190, 0.9)", 0.007, -0.004]]) {
    context.strokeStyle = /** @type {string} */ (style);
    context.lineWidth = Math.max(1, size * /** @type {number} */ (width));
    for (const points of seams) {
      context.beginPath();
      for (const [x, y] of points) context.lineTo(x, y + size * /** @type {number} */ (dy));
      context.stroke();
    }
  }
  numeralPatch(context, size, "205, 218, 198", 0.62);
}

/**
 * A circuit board: green solder mask, traces routed at right angles and forty-five degrees
 * with vias at their ends, a few parts and silkscreen marks.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintCircuit(context, size, random) {
  const base = context.createLinearGradient(0, 0, size, size);
  base.addColorStop(0, "#12552f");
  base.addColorStop(1, "#0a3a21");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  for (let i = 0; i < size * 0.6; i++) {
    context.fillStyle = random() < 0.5 ? "rgba(255, 255, 255, 0.04)" : "rgba(0, 0, 0, 0.08)";
    context.fillRect(random() * size, random() * size, Math.max(1, size * 0.004), Math.max(1, size * 0.004));
  }
  const grid = size / 16;
  /** @type {[number, number][]} */
  const directions = [[1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0], [-1, -1], [0, -1], [1, -1]];
  context.lineCap = "round";
  context.lineJoin = "round";
  /** @type {[number, number][]} */
  const vias = [];
  for (let i = 0; i < 22; i++) {
    let gx = Math.floor(random() * 17);
    let gy = Math.floor(random() * 17);
    let heading = Math.floor(random() * 4) * 2;
    context.beginPath();
    context.moveTo(gx * grid, gy * grid);
    vias.push([gx * grid, gy * grid]);
    const legs = 2 + Math.floor(random() * 3);
    for (let leg = 0; leg < legs; leg++) {
      const run = 1 + Math.floor(random() * 4);
      gx += directions[heading][0] * run;
      gy += directions[heading][1] * run;
      context.lineTo(gx * grid, gy * grid);
      heading = (heading + (random() < 0.5 ? 1 : 7)) % 8;
    }
    vias.push([gx * grid, gy * grid]);
    context.strokeStyle = "rgba(78, 170, 104, 0.75)";
    context.lineWidth = Math.max(1, size * (random() < 0.3 ? 0.014 : 0.007));
    context.stroke();
  }
  for (const [x, y] of vias) {
    context.beginPath();
    context.arc(x, y, size * 0.014, 0, Math.PI * 2);
    context.fillStyle = "#c9a54a";
    context.fill();
    context.beginPath();
    context.arc(x, y, size * 0.006, 0, Math.PI * 2);
    context.fillStyle = "#06180d";
    context.fill();
  }
  // A small part on the rim: a resistor or a capacitor with its label.
  for (let i = 0; i < 2; i++) {
    const vertical = random() < 0.5;
    const along = size * (0.2 + random() * 0.6);
    const across = size * (random() < 0.5 ? 0.06 : 0.9);
    const [x, y] = vertical ? [across, along] : [along, across];
    const [w, h] = vertical ? [size * 0.035, size * 0.07] : [size * 0.07, size * 0.035];
    context.fillStyle = i ? "#202326" : "#c2a25e";
    context.fillRect(x - w / 2, y - h / 2, w, h);
    context.fillStyle = "#d7dadf";
    if (vertical) {
      context.fillRect(x - w / 2, y - h / 2, w, h * 0.2);
      context.fillRect(x - w / 2, y + h * 0.3, w, h * 0.2);
    } else {
      context.fillRect(x - w / 2, y - h / 2, w * 0.2, h);
      context.fillRect(x + w * 0.3, y - h / 2, w * 0.2, h);
    }
  }
  context.fillStyle = "rgba(240, 244, 240, 0.75)";
  context.font = `bold ${Math.round(size * 0.045)}px ui-monospace, "DejaVu Sans Mono", monospace`;
  context.textAlign = "left";
  context.textBaseline = "alphabetic";
  context.fillText(`R${1 + Math.floor(random() * 40)}`, size * 0.07, size * 0.12);
  context.fillText(`C${1 + Math.floor(random() * 20)}`, size * 0.78, size * 0.95);
  numeralPatch(context, size, "8, 40, 22", 0.35);
}

/**
 * A pip as a gold pad with a drilled hole; the 1 is a red LED that glows.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 * @param {number} value
 */
function circuitPip(context, x, y, radius, color, value) {
  if (value === 1) {
    context.shadowColor = color;
    context.shadowBlur = radius * 1.2;
    const lens = context.createRadialGradient(x - radius * 0.3, y - radius * 0.35, radius * 0.05, x, y, radius);
    lens.addColorStop(0, "#fff1ec");
    lens.addColorStop(0.35, color);
    lens.addColorStop(1, shade(color, 0.45));
    context.fillStyle = lens;
    context.beginPath();
    context.arc(x, y, radius, 0, Math.PI * 2);
    context.fill();
    context.shadowBlur = 0;
    context.strokeStyle = "rgba(230, 236, 240, 0.85)";
    context.lineWidth = radius * 0.14;
    context.stroke();
    return;
  }
  context.fillStyle = "rgba(0, 0, 0, 0.35)";
  context.beginPath();
  context.arc(x, y + radius * 0.1, radius * 1.12, 0, Math.PI * 2);
  context.fill();
  const pad = context.createRadialGradient(x - radius * 0.3, y - radius * 0.3, 0, x, y, radius);
  pad.addColorStop(0, "#fff3c4");
  pad.addColorStop(0.5, color);
  pad.addColorStop(1, shade(color, 0.7));
  context.fillStyle = pad;
  context.beginPath();
  context.arc(x, y, radius, 0, Math.PI * 2);
  context.fill();
  context.fillStyle = "#06180d";
  context.beginPath();
  context.arc(x, y, radius * 0.32, 0, Math.PI * 2);
  context.fill();
}

/** A 4×4 ordered (Bayer) dither threshold matrix. */
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];

/**
 * Pixel art: a 16×16 tile of a dusk sky in ordered dithering, a few twinkling stars and a
 * bevelled border lit from the top left.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintPixel(context, size, random) {
  const n = 16;
  const cell = size / n;
  const sky = ["#1b1f5e", "#2d3a9e", "#4a49b8", "#7a4fb5", "#b8577f"];
  const flip = random() < 0.5;
  for (let row = 0; row < n; row++) {
    for (let column = 0; column < n; column++) {
      const t = ((flip ? n - 1 - row : row) / (n - 1)) * (sky.length - 1);
      const band = Math.min(sky.length - 2, Math.floor(t));
      const threshold = (BAYER[(row % 4) * 4 + (column % 4)] + 0.5) / 16;
      context.fillStyle = sky[t - band > threshold ? band + 1 : band];
      context.fillRect(column * cell, row * cell, cell + 0.5, cell + 0.5);
    }
  }
  // Stars: dim half pixels, much smaller than a pip.
  for (let i = 0; i < 9; i++) {
    const column = 2 + Math.floor(random() * (n - 4));
    const row = 2 + Math.floor(random() * (n - 4));
    context.fillStyle = `rgba(255, 236, 170, ${0.45 + random() * 0.3})`;
    context.fillRect((column + 0.25) * cell, (row + 0.25) * cell, cell / 2, cell / 2);
  }
  // The bevel: light top and left, dark bottom and right, a black outline.
  context.fillStyle = "rgba(255, 255, 255, 0.3)";
  context.fillRect(cell, cell, size - cell * 2, cell);
  context.fillRect(cell, cell, cell, size - cell * 2);
  context.fillStyle = "rgba(0, 0, 0, 0.35)";
  context.fillRect(cell, size - cell * 2, size - cell * 2, cell);
  context.fillRect(size - cell * 2, cell, cell, size - cell * 2);
  context.fillStyle = "#0b0d24";
  context.fillRect(0, 0, size, cell);
  context.fillRect(0, size - cell, size, cell);
  context.fillRect(0, 0, cell, size);
  context.fillRect(size - cell, 0, cell, size);
}

/** A pixel of the pixel numerals, of the face. */
const PIXEL_BLOCK = 0.085;
/** Digits of 3 × 5 pixels, a row per string. */
const PIXEL_DIGITS = {
  0: ["###", "#.#", "#.#", "#.#", "###"],
  1: [".#.", "##.", ".#.", ".#.", "###"],
  2: ["###", "..#", "###", "#..", "###"],
  3: ["###", "..#", ".##", "..#", "###"],
  4: ["#.#", "#.#", "###", "..#", "..#"],
  5: ["###", "#..", "###", "..#", "###"],
  6: ["###", "#..", "###", "#.#", "###"],
  7: ["###", "..#", ".#.", ".#.", ".#."],
  8: ["###", "#.#", "###", "#.#", "###"],
  9: ["###", "#.#", "###", "..#", "###"],
};

/**
 * Pixel art numerals: each pixel a little block with a hard drop shadow like the skin's pips,
 * about as tall as the book numerals of the other skins.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function pixelNumeral(context, size, text, color) {
  const block = size * PIXEL_BLOCK;
  const width = (text.length * 4 - 1) * block;
  const left = size / 2 - width / 2;
  const top = size * 0.53 - block * 2.5;
  [...text].forEach((digit, index) => {
    PIXEL_DIGITS[/** @type {keyof PIXEL_DIGITS} */ (Number(digit))].forEach((row, y) => {
      [...row].forEach((cell, x) => {
        if (cell !== "#") return;
        const px = left + (index * 4 + x) * block;
        const py = top + y * block;
        context.fillStyle = "#0b0d24";
        context.fillRect(px + block * 0.25, py + block * 0.25, block, block);
        context.fillStyle = color;
        context.fillRect(px, py, block, block);
      });
    });
  });
}

/**
 * A pip as a square sprite of 4×4 pixels: a lit corner, a shaded edge and a hard drop shadow.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 */
function pixelPip(context, x, y, radius, color) {
  const side = Math.round(radius * 1.8);
  const unit = side / 4;
  const left = Math.round(x - side / 2);
  const top = Math.round(y - side / 2);
  context.fillStyle = "#0b0d24";
  context.fillRect(left + unit, top + unit, side, side);
  context.fillStyle = color;
  context.fillRect(left, top, side, side);
  context.fillStyle = shade(color, 0.72);
  context.fillRect(left + unit * 3, top + unit, unit, unit * 3);
  context.fillRect(left + unit, top + unit * 3, unit * 2, unit);
  context.fillStyle = "rgba(255, 255, 255, 0.85)";
  context.fillRect(left + unit * 0.5, top + unit * 0.5, unit, unit);
}

// Seafaring skins.

/**
 * Tumbled sea glass: frosted aqua-green with light glowing through its thicker parts, pitted by
 * sand and marked with the small crescent chips the surf leaves.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintSeaGlass(context, size, random) {
  const base = context.createRadialGradient(size * 0.42, size * 0.38, 0, size / 2, size / 2, size * 0.78);
  base.addColorStop(0, "#d2f1e6");
  base.addColorStop(0.55, "#9fd8c6");
  base.addColorStop(1, "#6bb3a0");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Thicker and thinner glass: soft clouds, light where the sun comes through.
  blots(context, size, random, { count: 7, rgb: "58, 140, 122", alpha: [0.12, 0.28], radius: [0.15, 0.32] });
  blots(context, size, random, { count: 5, rgb: "236, 255, 248", alpha: [0.18, 0.35], radius: [0.1, 0.24] });
  // The frosting: a fine pale grain all over.
  for (let i = 0; i < size * 3; i++) {
    context.fillStyle = `rgba(255, 255, 255, ${0.06 + random() * 0.16})`;
    context.fillRect(random() * size, random() * size, 1 + random() * 1.5, 1 + random() * 1.5);
  }
  // Crescent chips from the surf: short bright arcs with a shadow on their inner side.
  context.lineCap = "round";
  for (let i = 0; i < 16; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (0.008 + random() * 0.016);
    const turn = random() * Math.PI * 2;
    context.beginPath();
    context.arc(x, y, r, turn, turn + Math.PI * 0.9);
    context.strokeStyle = "rgba(255, 255, 255, 0.55)";
    context.lineWidth = Math.max(1, size * 0.004);
    context.stroke();
    context.beginPath();
    context.arc(x, y, r * 0.7, turn, turn + Math.PI * 0.9);
    context.strokeStyle = "rgba(40, 105, 92, 0.3)";
    context.stroke();
  }
  numeralPatch(context, size, "225, 248, 240", 0.45);
}

/**
 * Sandblasted: the numeral frosted into the glass, darker than the surface and with a pale lip
 * where the sand bit in.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function frostedNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.fillStyle = "rgba(255, 255, 255, 0.75)";
  context.fillText(text, x + size * 0.008, y + size * 0.008);
  context.shadowColor = color;
  context.shadowBlur = size * 0.015;
  context.fillStyle = color;
  context.globalAlpha = 0.88;
  context.fillText(text, x, y);
}

/**
 * Driftwood: wood bleached silver by sun and salt, its soft grain washed out into grooves,
 * a knot, a few shipworm holes and a white crust of salt towards the ends.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintDriftwood(context, size, random) {
  const base = context.createLinearGradient(0, 0, size, size);
  base.addColorStop(0, "#c9c2b2");
  base.addColorStop(0.5, "#b2aa98");
  base.addColorStop(1, "#9d9481");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 8, rgb: "122, 108, 86", alpha: [0.1, 0.22], radius: [0.12, 0.3] });
  // The knot, somewhere off the middle: its rings, which the grain bends round.
  const knotX = size * (random() < 0.5 ? 0.15 + random() * 0.15 : 0.7 + random() * 0.15);
  const knotY = size * (0.15 + random() * 0.7);
  const tilt = (random() - 0.5) * 0.2;
  context.lineCap = "round";
  for (let y = -size * 0.1; y < size * 1.1; y += size * (0.022 + random() * 0.03)) {
    const deep = random() < 0.35;
    context.beginPath();
    for (let x = -4; x <= size + 4; x += 4) {
      // The grain swerves round the knot, the more the closer it runs.
      const dy = y - knotY;
      const near = Math.exp(-((x - knotX) ** 2) / (size * size * 0.012));
      const bend = Math.sign(dy || 1) * near * size * 0.07 * Math.exp(-(dy * dy) / (size * size * 0.02));
      const wave = Math.sin(x / size * 5 + y * 0.03) * size * 0.006;
      const point = y + x * tilt + wave + bend;
      if (x < 0) context.moveTo(x, point);
      else context.lineTo(x, point);
    }
    // A groove: a dark line with a bleached edge just below it.
    context.strokeStyle = deep ? "rgba(70, 60, 48, 0.42)" : "rgba(95, 84, 68, 0.22)";
    context.lineWidth = Math.max(1, size * (deep ? 0.008 : 0.004));
    context.stroke();
    context.save();
    context.translate(0, size * 0.006);
    context.strokeStyle = "rgba(238, 234, 222, 0.32)";
    context.lineWidth = Math.max(1, size * 0.004);
    context.stroke();
    context.restore();
  }
  for (let ring = 4; ring >= 1; ring--) {
    context.beginPath();
    context.ellipse(knotX, knotY, size * 0.018 * ring, size * 0.011 * ring, tilt, 0, Math.PI * 2);
    context.strokeStyle = `rgba(70, 58, 44, ${0.15 + ring * 0.06})`;
    context.lineWidth = Math.max(1, size * 0.005);
    context.stroke();
  }
  context.beginPath();
  context.ellipse(knotX, knotY, size * 0.014, size * 0.009, tilt, 0, Math.PI * 2);
  context.fillStyle = "rgba(60, 48, 36, 0.7)";
  context.fill();
  // Shipworm holes.
  for (let i = 0; i < 3; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (0.006 + random() * 0.006);
    context.beginPath();
    context.arc(x, y, r * 1.6, 0, Math.PI * 2);
    context.fillStyle = "rgba(235, 230, 216, 0.35)";
    context.fill();
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fillStyle = "rgba(40, 32, 24, 0.75)";
    context.fill();
  }
  // Salt crust towards the rim.
  blots(context, size, random, { count: 10, rgb: "248, 246, 238", alpha: [0.15, 0.35], radius: [0.03, 0.09], edgeBias: 0.9 });
}

/**
 * A pip bored into the wood: a dark hole, shaded on its upper lip and catching the light on its
 * lower one, with the colour of the pip showing deep inside.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 */
function boredPip(context, x, y, radius, color) {
  context.beginPath();
  context.arc(x + radius * 0.08, y + radius * 0.1, radius * 1.1, 0, Math.PI * 2);
  context.fillStyle = "rgba(245, 240, 228, 0.45)";
  context.fill();
  const hole = context.createRadialGradient(x + radius * 0.15, y + radius * 0.2, 0, x, y, radius);
  hole.addColorStop(0, color);
  hole.addColorStop(0.55, shade(color, 0.6));
  hole.addColorStop(1, "#1a140e");
  context.beginPath();
  context.arc(x, y, radius, 0, Math.PI * 2);
  context.fillStyle = hole;
  context.fill();
  // The upper lip's shadow inside the hole.
  context.beginPath();
  context.arc(x, y, radius * 0.92, Math.PI * 1.05, Math.PI * 1.95);
  context.strokeStyle = "rgba(10, 6, 2, 0.55)";
  context.lineWidth = radius * 0.22;
  context.stroke();
}

/**
 * A doubloon: a struck gold coin filling the face, slightly off-centre as hand-struck coins
 * are, with a milled rim, a ring of beads and a worn cross in the field.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintDoubloon(context, size, random) {
  const base = context.createLinearGradient(0, 0, size, size);
  base.addColorStop(0, "#d6ad4c");
  base.addColorStop(1, "#8a6119");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // Outside the coin: punched, matte gold.
  context.fillStyle = "rgba(70, 44, 6, 0.28)";
  for (let i = 0; i < size * 1.5; i++) context.fillRect(random() * size, random() * size, 1.5, 1.5);
  const cx = size * (0.5 + (random() - 0.5) * 0.03);
  const cy = size * (0.5 + (random() - 0.5) * 0.03);
  const outer = size * 0.45;
  // The coin's shadow on the die, then the coin.
  context.beginPath();
  context.arc(cx + size * 0.01, cy + size * 0.012, outer, 0, Math.PI * 2);
  context.fillStyle = "rgba(60, 36, 4, 0.55)";
  context.fill();
  const field = context.createRadialGradient(cx - outer * 0.35, cy - outer * 0.4, 0, cx, cy, outer);
  field.addColorStop(0, "#f6d988");
  field.addColorStop(0.6, "#d9ac45");
  field.addColorStop(1, "#b0822a");
  context.beginPath();
  context.arc(cx, cy, outer, 0, Math.PI * 2);
  context.fillStyle = field;
  context.fill();
  // The milled rim: short ridges all round, lit above and shaded below.
  for (let i = 0; i < 90; i++) {
    const a = (i / 90) * Math.PI * 2;
    const lit = Math.sin(a + Math.PI * 0.75) * 0.5 + 0.5;
    context.beginPath();
    context.moveTo(cx + Math.cos(a) * outer * 0.9, cy + Math.sin(a) * outer * 0.9);
    context.lineTo(cx + Math.cos(a) * outer * 0.995, cy + Math.sin(a) * outer * 0.995);
    context.strokeStyle = i % 2 ? `rgba(255, 244, 200, ${0.25 + lit * 0.5})` : `rgba(90, 58, 8, ${0.6 - lit * 0.35})`;
    context.lineWidth = Math.max(1, size * 0.008);
    context.stroke();
  }
  context.beginPath();
  context.arc(cx, cy, outer * 0.89, 0, Math.PI * 2);
  context.strokeStyle = "rgba(90, 58, 8, 0.55)";
  context.lineWidth = Math.max(1, size * 0.006);
  context.stroke();
  // Beads: raised dots, each lit at the upper left.
  for (let i = 0; i < 44; i++) {
    const a = (i / 44) * Math.PI * 2;
    const x = cx + Math.cos(a) * outer * 0.8;
    const y = cy + Math.sin(a) * outer * 0.8;
    const r = size * 0.011;
    context.beginPath();
    context.arc(x + r * 0.3, y + r * 0.35, r, 0, Math.PI * 2);
    context.fillStyle = "rgba(90, 58, 8, 0.55)";
    context.fill();
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fillStyle = "#f2d07a";
    context.fill();
    context.beginPath();
    context.arc(x - r * 0.35, y - r * 0.35, r * 0.4, 0, Math.PI * 2);
    context.fillStyle = "rgba(255, 250, 225, 0.85)";
    context.fill();
  }
  // A cross potent in low relief, worn almost flat; the numeral stands over it.
  const arm = outer * 0.62;
  const bar = outer * 0.15;
  const crossPath = () => {
    context.beginPath();
    context.rect(cx - bar / 2, cy - arm, bar, arm * 2);
    context.rect(cx - arm, cy - bar / 2, arm * 2, bar);
    for (const [dx, dy] of [[0, -1], [0, 1], [-1, 0], [1, 0]]) {
      const ex = cx + dx * arm;
      const ey = cy + dy * arm;
      if (dx) context.rect(ex - bar / 2, ey - bar * 1.3, bar, bar * 2.6);
      else context.rect(ex - bar * 1.3, ey - bar / 2, bar * 2.6, bar);
    }
  };
  context.save();
  context.translate(size * 0.006, size * 0.006);
  crossPath();
  context.fillStyle = "rgba(90, 58, 8, 0.22)";
  context.fill();
  context.restore();
  crossPath();
  context.fillStyle = "rgba(255, 236, 170, 0.28)";
  context.fill();
  // Wear: fine scratches and a polished high spot.
  context.lineCap = "round";
  for (let i = 0; i < 14; i++) {
    const a = random() * Math.PI * 2;
    const r = random() * outer * 0.85;
    const x = cx + Math.cos(a) * r;
    const y = cy + Math.sin(a) * r;
    const turn = random() * Math.PI;
    const length = size * (0.03 + random() * 0.07);
    context.beginPath();
    context.moveTo(x, y);
    context.lineTo(x + Math.cos(turn) * length, y + Math.sin(turn) * length);
    context.strokeStyle = random() < 0.5 ? "rgba(255, 248, 215, 0.4)" : "rgba(100, 66, 12, 0.3)";
    context.lineWidth = Math.max(1, size * 0.003);
    context.stroke();
  }
  numeralPatch(context, size, "176, 126, 38", 0.55);
}

/**
 * Struck: the numeral raised from the coin and polished bright against the matte field, with a
 * hard shadow under it.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function struckNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  const d = size * 0.012;
  context.lineJoin = "round";
  context.fillStyle = "rgba(60, 34, 2, 0.8)";
  context.fillText(text, x + d, y + d * 1.2);
  context.strokeStyle = "rgba(90, 56, 6, 0.9)";
  context.lineWidth = size * 0.018;
  context.strokeText(text, x, y);
  const polish = context.createLinearGradient(x - size * 0.2, y - size * 0.25, x + size * 0.2, y + size * 0.25);
  polish.addColorStop(0, "#ffffff");
  polish.addColorStop(0.35, color);
  polish.addColorStop(1, shade(color, 0.72));
  context.fillStyle = polish;
  context.fillText(text, x, y);
}

/**
 * Scrimshaw on polished whale ivory: a twisted rope engraved round the face, ink rubbed into its
 * cuts, faint ivory cross-grain and the scratches of use.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintWhalebone(context, size, random) {
  const base = context.createRadialGradient(size * 0.42, size * 0.38, 0, size / 2, size / 2, size * 0.8);
  base.addColorStop(0, "#fbf6e8");
  base.addColorStop(0.6, "#efe4c8");
  base.addColorStop(1, "#d6c39a");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 6, rgb: "196, 160, 100", alpha: [0.06, 0.16], radius: [0.1, 0.3], edgeBias: 0.7 });
  // Ivory's cross-grain: two faint families of arcs crossing each other.
  context.lineWidth = Math.max(1, size * 0.003);
  for (const [ox, oy] of [[-0.6, 0.5], [1.6, 0.5]]) {
    for (let r = size * 0.7; r < size * 2.3; r += size * 0.05) {
      context.beginPath();
      context.arc(size * ox, size * oy, r, 0, Math.PI * 2);
      context.strokeStyle = "rgba(170, 140, 90, 0.07)";
      context.stroke();
    }
  }
  // The rope: two thin rails and the slanted strands of its twist between them.
  const inset = size * 0.075;
  const band = size * 0.032;
  const corner = size * 0.08;
  context.strokeStyle = "rgba(34, 28, 22, 0.8)";
  context.lineWidth = Math.max(1, size * 0.004);
  for (const offset of [-band / 2, band / 2]) {
    context.beginPath();
    context.roundRect(inset + offset, inset + offset, size - 2 * (inset + offset), size - 2 * (inset + offset), corner);
    context.stroke();
  }
  const side = size - 2 * inset;
  const step = size * 0.022;
  context.lineCap = "round";
  for (let along = 0; along < side * 4; along += step) {
    // A point on the rope's middle line and the direction it runs (clockwise round the square).
    const edge = Math.floor(along / side);
    const t = along - edge * side;
    const [x, y, dx, dy] = [
      [inset + t, inset, 1, 0],
      [size - inset, inset + t, 0, 1],
      [size - inset - t, size - inset, -1, 0],
      [inset, size - inset - t, 0, -1],
    ][edge];
    // Skip the rounded corners; the rails already turn there.
    if (t < corner * 0.6 || t > side - corner * 0.6) continue;
    const nx = -dy;
    const ny = dx;
    context.beginPath();
    context.moveTo(x - nx * band * 0.45 - dx * step * 0.45, y - ny * band * 0.45 - dy * step * 0.45);
    context.lineTo(x + nx * band * 0.45 + dx * step * 0.45, y + ny * band * 0.45 + dy * step * 0.45);
    context.strokeStyle = "rgba(34, 28, 22, 0.75)";
    context.lineWidth = Math.max(1, size * 0.005);
    context.stroke();
  }
  // Scratches, darkened by the ink.
  for (let i = 0; i < 5; i++) {
    const x = random() * size;
    const y = random() * size;
    const turn = random() * Math.PI;
    const length = size * (0.04 + random() * 0.1);
    context.beginPath();
    context.moveTo(x, y);
    context.lineTo(x + Math.cos(turn) * length, y + Math.sin(turn) * length);
    context.strokeStyle = "rgba(60, 48, 34, 0.22)";
    context.lineWidth = Math.max(1, size * 0.002);
    context.stroke();
  }
}

/**
 * A pip as an engraved compass star: eight points, each half inked solid and half only cut, so
 * the star seems to turn its facets to the light.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 */
function compassPip(context, x, y, radius, color) {
  const long = radius * 1.3;
  const short = radius * 0.72;
  const waist = radius * 0.2;
  context.lineJoin = "round";
  context.lineWidth = Math.max(1, radius * 0.07);
  context.strokeStyle = color;
  // The short points first, so that the long ones lie over them.
  for (const [reach, offset] of [[short, Math.PI / 4], [long, 0]]) {
    for (let i = 0; i < 4; i++) {
      const a = offset + (i * Math.PI) / 2 - Math.PI / 2;
      const tip = [x + Math.cos(a) * reach, y + Math.sin(a) * reach];
      for (const sideTurn of [-1, 1]) {
        const s = a + (sideTurn * Math.PI) / 4;
        context.beginPath();
        context.moveTo(x, y);
        context.lineTo(tip[0], tip[1]);
        context.lineTo(x + Math.cos(s) * waist, y + Math.sin(s) * waist);
        context.closePath();
        context.fillStyle = sideTurn < 0 ? color : "#fbf6e8";
        context.fill();
        context.stroke();
      }
    }
  }
  context.beginPath();
  context.arc(x, y, radius * 0.12, 0, Math.PI * 2);
  context.fillStyle = color;
  context.fill();
}

/**
 * Kraken ink: inky black water with clouds and filaments of violet ink, and a tentacle curling
 * in from a corner, its suckers catching a faint sheen.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintKrakenInk(context, size, random) {
  const base = context.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#1b1030");
  base.addColorStop(1, "#08050f");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 9, rgb: "74, 38, 120", alpha: [0.18, 0.4], radius: [0.12, 0.32] });
  blots(context, size, random, { count: 5, rgb: "28, 52, 104", alpha: [0.2, 0.35], radius: [0.12, 0.28] });
  // Filaments: the ink unfurling in the water.
  context.lineCap = "round";
  for (let i = 0; i < 9; i++) {
    let x = random() * size;
    let y = random() * size;
    let angle = random() * Math.PI * 2;
    const curl = (random() - 0.5) * 0.5;
    context.beginPath();
    context.moveTo(x, y);
    for (let step = 0; step < 24; step++) {
      angle += curl + (random() - 0.5) * 0.3;
      x += Math.cos(angle) * size * 0.018;
      y += Math.sin(angle) * size * 0.018;
      context.lineTo(x, y);
    }
    context.strokeStyle = `rgba(150, 112, 210, ${0.08 + random() * 0.12})`;
    context.lineWidth = Math.max(1, size * (0.004 + random() * 0.01));
    context.stroke();
  }
  // The tentacle, drawn for the lower left corner and turned to one of the four.
  context.save();
  context.translate(size / 2, size / 2);
  context.rotate(Math.floor(random() * 4) * (Math.PI / 2));
  context.translate(-size / 2, -size / 2);
  const centreX = size * 0.2;
  const centreY = size * 0.8;
  const turns = Math.PI * (1.9 + random() * 0.4);
  /** @type {{x: number, y: number, nx: number, ny: number, w: number}[]} */
  const spine = [];
  const steps = 60;
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const a = Math.PI * 0.75 + t * turns;
    const r = size * (0.24 * Math.pow(1 - t, 1.1) + 0.012);
    const x = centreX + Math.cos(a) * r;
    const y = centreY + Math.sin(a) * r;
    // Towards the spiral's centre: the side the suckers are on.
    const inward = Math.hypot(centreX - x, centreY - y) || 1;
    spine.push({ x, y, nx: (centreX - x) / inward, ny: (centreY - y) / inward, w: size * (0.12 * Math.pow(1 - t, 0.9) + 0.008) });
  }
  context.beginPath();
  for (const p of spine) context.lineTo(p.x - p.nx * p.w * 0.5, p.y - p.ny * p.w * 0.5);
  for (const p of [...spine].reverse()) context.lineTo(p.x + p.nx * p.w * 0.5, p.y + p.ny * p.w * 0.5);
  context.closePath();
  const skin = context.createLinearGradient(0, size, size * 0.5, size * 0.5);
  skin.addColorStop(0, "#4b2670");
  skin.addColorStop(1, "#2a1645");
  context.fillStyle = skin;
  context.shadowColor = "rgba(0, 0, 0, 0.7)";
  context.shadowBlur = size * 0.03;
  context.fill();
  context.shadowColor = "transparent";
  // The sheen along its back.
  context.beginPath();
  for (const p of spine) context.lineTo(p.x - p.nx * p.w * 0.3, p.y - p.ny * p.w * 0.3);
  context.strokeStyle = "rgba(196, 160, 246, 0.5)";
  context.lineWidth = Math.max(1, size * 0.008);
  context.stroke();
  // Suckers along the inner side, shrinking towards the tip.
  for (let i = 3; i < steps - 4; i += 3) {
    const p = spine[i];
    const r = p.w * 0.24;
    const x = p.x + p.nx * p.w * 0.28;
    const y = p.y + p.ny * p.w * 0.28;
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fillStyle = "#7a55a6";
    context.fill();
    context.beginPath();
    context.arc(x, y, r * 0.5, 0, Math.PI * 2);
    context.fillStyle = "#170c26";
    context.fill();
    context.beginPath();
    context.arc(x - r * 0.25, y - r * 0.25, r * 0.85, Math.PI, Math.PI * 1.6);
    context.strokeStyle = "rgba(200, 170, 240, 0.45)";
    context.lineWidth = Math.max(1, r * 0.25);
    context.stroke();
  }
  context.restore();
}

/**
 * Brain coral: a maze of rounded ridges and grooves in warm coral, scattered polyps, and now
 * and then a small starfish clinging to a corner.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintCoralReef(context, size, random) {
  const base = context.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#f59a7c");
  base.addColorStop(0.7, "#e7735a");
  base.addColorStop(1, "#c0503c");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // The meanders: bands of a warped wave field, each a rounded crest between two grooves, packed
  // tight like the folds of brain coral.
  const image = context.getImageData(0, 0, size, size);
  const pixels = image.data;
  const phase = Array.from({ length: 6 }, () => random() * Math.PI * 2);
  const scale = 256 / size;
  for (let py = 0; py < size; py++) {
    for (let px = 0; px < size; px++) {
      const x = px * scale;
      const y = py * scale;
      // Parallel valleys running one way, bent into meanders by the waves on top.
      const along = x * Math.cos(phase[0]) + y * Math.sin(phase[0]);
      const field =
        along * 0.028 +
        1.6 * Math.sin(x * 0.03 + phase[1]) +
        1.6 * Math.sin(y * 0.034 + phase[2]) +
        0.9 * Math.sin((x + y) * 0.045 + phase[3]) +
        0.5 * Math.sin((x - y) * 0.06 + phase[4]);
      // 1 on a crest, 0 in a groove; the crest is broad and the groove narrow.
      const crest = Math.pow(0.5 + 0.5 * Math.cos(field * Math.PI * 2 + phase[5]), 0.45);
      const index = (py * size + px) * 4;
      const keep = pixels[index];
      // Shade the painted base: dark grooves, pale crests.
      const light = 0.62 + crest * 0.55;
      pixels[index] = Math.min(255, keep * light + crest * 18);
      pixels[index + 1] = Math.min(255, pixels[index + 1] * light + crest * 22);
      pixels[index + 2] = Math.min(255, pixels[index + 2] * light + crest * 20);
    }
  }
  context.putImageData(image, 0, 0);
  // Polyps.
  for (let i = 0; i < size * 0.35; i++) {
    context.beginPath();
    context.arc(random() * size, random() * size, size * (0.003 + random() * 0.004), 0, Math.PI * 2);
    context.fillStyle = random() < 0.5 ? "rgba(255, 236, 222, 0.7)" : "rgba(130, 40, 30, 0.4)";
    context.fill();
  }
  if (random() < 0.5) starfish(context, size, random);
  numeralPatch(context, size, "255, 205, 185", 0.6);
}

/**
 * A small purple starfish in a corner.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function starfish(context, size, random) {
  const corner = Math.floor(random() * 4);
  const x = size * (corner % 2 ? 0.88 : 0.12);
  const y = size * (corner < 2 ? 0.12 : 0.88);
  const outer = size * 0.085;
  const inner = outer * 0.42;
  const turn = random() * Math.PI * 2;
  context.beginPath();
  for (let i = 0; i <= 10; i++) {
    const a = turn + (i * Math.PI) / 5;
    const r = i % 2 ? inner : outer;
    const px = x + Math.cos(a) * r;
    const py = y + Math.sin(a) * r;
    if (i) context.lineTo(px, py);
    else context.moveTo(px, py);
  }
  context.closePath();
  const body = context.createRadialGradient(x, y, 0, x, y, outer);
  body.addColorStop(0, "#b062b8");
  body.addColorStop(1, "#5c2468");
  context.fillStyle = body;
  context.shadowColor = "rgba(90, 20, 20, 0.5)";
  context.shadowBlur = size * 0.012;
  context.shadowOffsetY = size * 0.006;
  context.fill();
  context.shadowColor = "transparent";
  context.fillStyle = "rgba(255, 225, 245, 0.7)";
  for (let i = 0; i < 5; i++) {
    const a = turn + (i * 2 * Math.PI) / 5;
    for (const along of [0.3, 0.55, 0.78]) {
      context.beginPath();
      context.arc(x + Math.cos(a) * outer * along, y + Math.sin(a) * outer * along, size * 0.004, 0, Math.PI * 2);
      context.fill();
    }
  }
}

/**
 * Deep-sea ink with a pale outline, so the numeral reads on the busy coral.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function outlinedNumeral(context, size, text, color) {
  setNumeralFont(context, size);
  const x = size / 2;
  const y = size * 0.53;
  context.lineJoin = "round";
  context.strokeStyle = "rgba(255, 238, 228, 0.85)";
  context.lineWidth = size * 0.03;
  context.strokeText(text, x, y);
  context.strokeStyle = "rgba(12, 28, 50, 0.9)";
  context.lineWidth = size * 0.012;
  context.strokeText(text, x, y);
  context.fillStyle = color;
  context.fillText(text, x, y);
}

/**
 * A barnacled hull below the waterline: wet slate green, streaks of weed and small barnacles
 * crowding in from the edges.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintBarnacle(context, size, random) {
  const base = context.createRadialGradient(size * 0.45, size * 0.4, 0, size / 2, size / 2, size * 0.78);
  base.addColorStop(0, "#58706a");
  base.addColorStop(0.7, "#3c524e");
  base.addColorStop(1, "#1f2e2c");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 8, rgb: "96, 140, 70", alpha: [0.15, 0.3], radius: [0.08, 0.22] });
  blots(context, size, random, { count: 5, rgb: "20, 30, 30", alpha: [0.2, 0.35], radius: [0.1, 0.25] });
  // Weed: fine strands swaying one way.
  context.lineCap = "round";
  const sway = random() * Math.PI * 2;
  for (let i = 0; i < 30; i++) {
    const x = random() * size;
    const y = random() * size;
    const length = size * (0.04 + random() * 0.08);
    context.beginPath();
    context.moveTo(x, y);
    context.quadraticCurveTo(
      x + Math.cos(sway + 0.6) * length * 0.6,
      y + Math.sin(sway + 0.6) * length * 0.6,
      x + Math.cos(sway) * length,
      y + Math.sin(sway) * length,
    );
    context.strokeStyle = `rgba(140, 190, 96, ${0.2 + random() * 0.3})`;
    context.lineWidth = Math.max(1, size * 0.004);
    context.stroke();
  }
  // Small barnacles towards the edges, away from the pips.
  for (let i = 0; i < 26; i++) {
    const side = Math.floor(random() * 4);
    const along = size * (0.04 + random() * 0.92);
    const depth = size * (0.03 + random() * 0.08);
    const [x, y] = [[along, depth], [along, size - depth], [depth, along], [size - depth, along]][side];
    barnacle(context, x, y, size * (0.014 + random() * 0.022), "#d9d3c2", random() * Math.PI);
  }
}

/**
 * One acorn barnacle seen from above: a cone of six chalky plates round a dark, diamond-shaped
 * opening with its two little doors.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 * @param {number} turn
 */
function barnacle(context, x, y, radius, color, turn) {
  context.beginPath();
  context.arc(x + radius * 0.12, y + radius * 0.16, radius * 1.05, 0, Math.PI * 2);
  context.fillStyle = "rgba(8, 14, 14, 0.5)";
  context.fill();
  const cone = context.createRadialGradient(x - radius * 0.3, y - radius * 0.35, 0, x, y, radius);
  cone.addColorStop(0, "#ffffff");
  cone.addColorStop(0.45, color);
  cone.addColorStop(1, shade(color, 0.55));
  context.beginPath();
  context.arc(x, y, radius, 0, Math.PI * 2);
  context.fillStyle = cone;
  context.fill();
  // The plates' seams.
  context.strokeStyle = "rgba(60, 56, 48, 0.45)";
  context.lineWidth = Math.max(1, radius * 0.07);
  for (let i = 0; i < 6; i++) {
    const a = turn + (i * Math.PI) / 3;
    context.beginPath();
    context.moveTo(x + Math.cos(a) * radius * 0.42, y + Math.sin(a) * radius * 0.42);
    context.lineTo(x + Math.cos(a) * radius * 0.98, y + Math.sin(a) * radius * 0.98);
    context.stroke();
  }
  // The opening and its doors.
  const ox = Math.cos(turn) * radius * 0.42;
  const oy = Math.sin(turn) * radius * 0.42;
  const px = -Math.sin(turn) * radius * 0.2;
  const py = Math.cos(turn) * radius * 0.2;
  context.beginPath();
  context.moveTo(x - ox, y - oy);
  context.lineTo(x + px, y + py);
  context.lineTo(x + ox, y + oy);
  context.lineTo(x - px, y - py);
  context.closePath();
  context.fillStyle = "#1a2020";
  context.fill();
  context.beginPath();
  context.moveTo(x - ox * 0.7, y - oy * 0.7);
  context.lineTo(x + ox * 0.7, y + oy * 0.7);
  context.strokeStyle = "rgba(200, 196, 180, 0.6)";
  context.lineWidth = Math.max(1, radius * 0.06);
  context.stroke();
}

/**
 * A pip as a barnacle.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 * @param {number} value
 */
function barnaclePip(context, x, y, radius, color, value) {
  barnacle(context, x, y, radius * 1.15, color, (x * 7 + y * 3 + value) % Math.PI);
}

/**
 * An old sea chart: a coast with waterlined shores, rhumb lines fanning out from a compass rose,
 * depth soundings, a fold and the foxing of age.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintSeaChart(context, size, random) {
  const base = context.createRadialGradient(size / 2, size / 2, size * 0.1, size / 2, size / 2, size * 0.75);
  base.addColorStop(0, "#f2ead2");
  base.addColorStop(0.7, "#e5d7b0");
  base.addColorStop(1, "#c4a874");
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
  // The coast, drawn round the lower right corner and turned to one of the four.
  const turnCorner = Math.floor(random() * 4) * (Math.PI / 2);
  context.save();
  context.translate(size / 2, size / 2);
  context.rotate(turnCorner);
  context.translate(-size / 2, -size / 2);
  /** @type {[number, number][]} */
  const coast = [];
  // Bays and headlands: a few waves of falling size, and a little jitter.
  const bays = [random(), random(), random()].map((value) => value * Math.PI * 2);
  for (let i = 0; i <= 72; i++) {
    const a = Math.PI + (i / 72) * (Math.PI / 2);
    const r = 0.42 + 0.05 * Math.sin(a * 6 + bays[0]) + 0.025 * Math.sin(a * 15 + bays[1]) + 0.012 * Math.sin(a * 33 + bays[2]);
    const jitter = (random() - 0.5) * 0.01;
    coast.push([size + Math.cos(a) * size * (r + jitter), size + Math.sin(a) * size * (r + jitter)]);
  }
  // Waterlines: the shore repeated outwards, fainter each time.
  for (let line = 5; line >= 1; line--) {
    const grow = 1 + line * 0.07;
    context.beginPath();
    for (const [x, y] of coast) context.lineTo(size + (x - size) * grow, size + (y - size) * grow);
    context.strokeStyle = `rgba(70, 100, 110, ${0.32 - line * 0.05})`;
    context.lineWidth = Math.max(1, size * 0.003);
    context.stroke();
  }
  context.beginPath();
  context.moveTo(size, size);
  for (const [x, y] of coast) context.lineTo(x, y);
  context.closePath();
  context.fillStyle = "rgba(214, 186, 128, 0.55)";
  context.fill();
  context.strokeStyle = "rgba(70, 48, 26, 0.75)";
  context.lineWidth = Math.max(1, size * 0.006);
  context.stroke();
  // Hachures inland.
  context.strokeStyle = "rgba(110, 80, 40, 0.3)";
  context.lineWidth = Math.max(1, size * 0.003);
  for (let i = 0; i < 18; i++) {
    const [x, y] = coast[3 + Math.floor(random() * 66)];
    const inward = Math.atan2(size - y, size - x);
    context.beginPath();
    context.moveTo(x + Math.cos(inward) * size * 0.02, y + Math.sin(inward) * size * 0.02);
    context.lineTo(x + Math.cos(inward) * size * 0.05, y + Math.sin(inward) * size * 0.05);
    context.stroke();
  }
  context.restore();
  // The rose in the opposite corner, and its rhumb lines across the sea.
  const rose = [
    [size * 0.16, size * 0.16],
    [size * 0.84, size * 0.16],
    [size * 0.84, size * 0.84],
    [size * 0.16, size * 0.84],
  ][Math.round(turnCorner / (Math.PI / 2)) % 4];
  // Black for the eight winds, green for the half winds, red for the quarter winds.
  const winds = ["rgba(40, 32, 24, 0.35)", "rgba(150, 40, 30, 0.35)", "rgba(50, 110, 60, 0.35)", "rgba(150, 40, 30, 0.35)"];
  for (let i = 0; i < 32; i++) {
    const a = (i * Math.PI) / 16;
    context.beginPath();
    context.moveTo(rose[0], rose[1]);
    context.lineTo(rose[0] + Math.cos(a) * size * 1.5, rose[1] + Math.sin(a) * size * 1.5);
    context.strokeStyle = winds[i % 4];
    context.lineWidth = Math.max(1, size * (i % 4 ? 0.0025 : 0.004));
    context.stroke();
  }
  compassRose(context, rose[0], rose[1], size * 0.11);
  // Soundings, in fathoms.
  context.font = `italic ${Math.round(size * 0.04)}px ${NUMERAL_FONT}`;
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.fillStyle = "rgba(60, 50, 40, 0.55)";
  for (let i = 0; i < 9; i++) context.fillText(String(3 + Math.floor(random() * 40)), random() * size, random() * size);
  // A fold across the chart.
  const fold = size * (0.3 + random() * 0.4);
  const across = random() < 0.5;
  for (const [offset, style] of [[0, "rgba(120, 90, 50, 0.25)"], [size * 0.006, "rgba(255, 250, 235, 0.45)"]]) {
    context.beginPath();
    if (across) {
      context.moveTo(0, fold + /** @type {number} */ (offset));
      context.lineTo(size, fold + /** @type {number} */ (offset));
    } else {
      context.moveTo(fold + /** @type {number} */ (offset), 0);
      context.lineTo(fold + /** @type {number} */ (offset), size);
    }
    context.strokeStyle = /** @type {string} */ (style);
    context.lineWidth = Math.max(1, size * 0.005);
    context.stroke();
  }
  blots(context, size, random, { count: 10, rgb: "150, 95, 40", alpha: [0.1, 0.25], radius: [0.02, 0.06] });
  numeralPatch(context, size, "244, 236, 214", 0.75);
}

/**
 * A small compass rose: a ring, eight points shaded half dark, half light, and a red north.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 */
function compassRose(context, x, y, radius) {
  context.beginPath();
  context.arc(x, y, radius * 0.78, 0, Math.PI * 2);
  context.fillStyle = "rgba(244, 236, 214, 0.9)";
  context.fill();
  context.strokeStyle = "rgba(60, 44, 28, 0.8)";
  context.lineWidth = Math.max(1, radius * 0.04);
  context.stroke();
  for (const [reach, offset] of [[0.62, Math.PI / 4], [1, 0]]) {
    for (let i = 0; i < 4; i++) {
      const a = offset + (i * Math.PI) / 2 - Math.PI / 2;
      for (const sideTurn of [-1, 1]) {
        const s = a + (sideTurn * Math.PI) / 4;
        context.beginPath();
        context.moveTo(x, y);
        context.lineTo(x + Math.cos(a) * radius * reach, y + Math.sin(a) * radius * reach);
        context.lineTo(x + Math.cos(s) * radius * 0.16, y + Math.sin(s) * radius * 0.16);
        context.closePath();
        const north = reach === 1 && i === 0;
        context.fillStyle = sideTurn < 0 ? (north ? "#9c2a1e" : "#3b2a1a") : "#f4ecd6";
        context.fill();
        context.strokeStyle = "rgba(60, 44, 28, 0.8)";
        context.lineWidth = Math.max(1, radius * 0.03);
        context.stroke();
      }
    }
  }
}

/**
 * The jolly roger's black flag: worn, sun-faded cloth with its weave, a stitched hem and,
 * on some faces, a shot hole.
 * @param {CanvasRenderingContext2D} context
 * @param {number} size
 * @param {() => number} random
 */
function paintJollyRoger(context, size, random) {
  context.fillStyle = "#1b1a1d";
  context.fillRect(0, 0, size, size);
  blots(context, size, random, { count: 8, rgb: "120, 112, 104", alpha: [0.06, 0.14], radius: [0.12, 0.3] });
  // The weave: fine threads both ways, each a little lighter or darker.
  const thread = Math.max(2, Math.round(size / 96));
  for (let i = 0; i < size; i += thread) {
    context.fillStyle = `rgba(255, 255, 255, ${0.02 + random() * 0.04})`;
    context.fillRect(0, i, size, 1);
    context.fillStyle = `rgba(0, 0, 0, ${0.12 + random() * 0.12})`;
    context.fillRect(i, 0, 1, size);
  }
  // The hem.
  context.setLineDash([size * 0.025, size * 0.018]);
  context.strokeStyle = "rgba(180, 172, 160, 0.35)";
  context.lineWidth = Math.max(1, size * 0.006);
  context.strokeRect(size * 0.065, size * 0.065, size * 0.87, size * 0.87);
  context.setLineDash([]);
  // A shot hole between the pips, frayed round its edge.
  if (random() < 0.5) {
    const [x, y] = [[0.5, 0.1], [0.1, 0.5], [0.9, 0.5], [0.5, 0.9]][Math.floor(random() * 4)].map((v) => v * size);
    const r = size * 0.028;
    context.strokeStyle = "rgba(150, 142, 130, 0.5)";
    context.lineWidth = Math.max(1, size * 0.003);
    for (let i = 0; i < 14; i++) {
      const a = random() * Math.PI * 2;
      context.beginPath();
      context.moveTo(x + Math.cos(a) * r * 0.8, y + Math.sin(a) * r * 0.8);
      context.lineTo(x + Math.cos(a) * r * (1.3 + random() * 0.5), y + Math.sin(a) * r * (1.3 + random() * 0.5));
      context.stroke();
    }
    context.beginPath();
    for (let i = 0; i <= 10; i++) {
      const a = (i / 10) * Math.PI * 2;
      context.lineTo(x + Math.cos(a) * r * (0.8 + random() * 0.35), y + Math.sin(a) * r * (0.8 + random() * 0.35));
    }
    context.fillStyle = "#050505";
    context.fill();
  }
}

/**
 * A pip as a skull; the 1 is the full jolly roger, a skull over crossed bones.
 * @param {CanvasRenderingContext2D} context
 * @param {number} x
 * @param {number} y
 * @param {number} size  the pip radius; the skulls are drawn a little larger
 * @param {string} color
 * @param {number} value
 */
function skullPip(context, x, y, size, color, value) {
  const radius = size * (value === 1 ? 1 : 1.2);
  context.shadowColor = "rgba(0, 0, 0, 0.6)";
  context.shadowBlur = radius * 0.2;
  context.shadowOffsetY = radius * 0.08;
  context.fillStyle = color;
  if (value === 1) {
    // Crossed bones behind the skull, each with a knuckle at both ends.
    const reach = radius * 1.25;
    context.strokeStyle = color;
    context.lineCap = "round";
    context.lineWidth = radius * 0.22;
    for (const turn of [Math.PI / 4, -Math.PI / 4]) {
      const dx = Math.cos(turn) * reach;
      const dy = Math.sin(turn) * reach;
      context.beginPath();
      context.moveTo(x - dx, y + radius * 0.2 - dy);
      context.lineTo(x + dx, y + radius * 0.2 + dy);
      context.stroke();
      for (const end of [-1, 1]) {
        const ex = x + end * dx;
        const ey = y + radius * 0.2 + end * dy;
        const px = -Math.sin(turn) * radius * 0.13;
        const py = Math.cos(turn) * radius * 0.13;
        for (const knuckle of [-1, 1]) {
          context.beginPath();
          context.arc(ex + px * knuckle, ey + py * knuckle, radius * 0.16, 0, Math.PI * 2);
          context.fill();
        }
      }
    }
  }
  // Cranium and jaw.
  context.beginPath();
  context.arc(x, y - radius * 0.12, radius * 0.82, 0, Math.PI * 2);
  context.fill();
  context.beginPath();
  context.roundRect(x - radius * 0.48, y + radius * 0.3, radius * 0.96, radius * 0.55, radius * 0.18);
  context.fill();
  context.shadowColor = "transparent";
  // Eyes, nose and teeth cut out in the flag's black.
  context.fillStyle = "#151417";
  for (const side of [-1, 1]) {
    context.beginPath();
    context.ellipse(x + side * radius * 0.32, y - radius * 0.06, radius * 0.22, radius * 0.26, side * 0.25, 0, Math.PI * 2);
    context.fill();
  }
  context.beginPath();
  context.moveTo(x, y + radius * 0.2);
  context.lineTo(x - radius * 0.1, y + radius * 0.38);
  context.lineTo(x + radius * 0.1, y + radius * 0.38);
  context.closePath();
  context.fill();
  context.strokeStyle = "#151417";
  context.lineWidth = Math.max(1, radius * 0.07);
  for (const dx of [-0.24, 0, 0.24]) {
    context.beginPath();
    context.moveTo(x + dx * radius, y + radius * 0.52);
    context.lineTo(x + dx * radius, y + radius * 0.8);
    context.stroke();
  }
}
