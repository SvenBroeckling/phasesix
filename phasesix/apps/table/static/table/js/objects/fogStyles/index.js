// @ts-check
import arcane from "./arcane.js";
import clouds from "./clouds.js";
import darkness from "./darkness.js";
import deepwater from "./deepwater.js";
import fog from "./fog.js";
import frost from "./frost.js";
import ink from "./ink.js";
import parchment from "./parchment.js";
import plain from "./plain.js";
import seachart from "./seachart.js";
import stars from "./stars.js";
import staticStyle from "./static.js";

/**
 * The looks of unexplored fog of war (`data.fog.style`, the ids of `FOG_STYLES`), one module per
 * style. A style is a still **base** the overlay paints into its canvas, which it then cuts the
 * explored area out of, plus optional moving **layers** above it, cut out the same way (a CSS
 * mask of that canvas). The base alone hides the map: the overlay paints it over black and puts
 * black behind it, so whatever a style does, unexplored fog stays opaque for players. Layers
 * only add to it, and stand still with reduced motion, "reduce effects" or the `fog-styles`
 * switch of the Performance tab, and while the camera moves.
 */

/**
 * Colours of the table's theme, read from the fog layer's CSS, each as "r, g, b".
 * @typedef {{fog: string, black: string}} FogColors  `fog`: `--table-fog-rgb`, `black`: `--table-black-rgb`
 */

/**
 * What a style paints its base with. The canvas covers the map with `scale` canvas px per world
 * px; `cell` is the map's grid cell in world px, so textures keep their size in cells.
 * @typedef {Object} FogPaint
 * @property {CanvasRenderingContext2D} ctx
 * @property {number} width  canvas px
 * @property {number} height
 * @property {number} scale
 * @property {number} cell
 * @property {FogColors} colors
 */

/**
 * A layer above the base: a generated tile repeated over the map, `cells` grid cells per repeat.
 * `drift` moves it by `direction` repeats (each -2..2) per loop of `seconds`, at `opacity`;
 * `twinkle` fades it between 25 % and 100 % once per loop, starting `phase` (0..1) into it;
 * `still` only adds detail sharper than the base. The moving ones change in steps of about
 * 1/12 s, so most frames change nothing.
 * @typedef {Object} FogLayer
 * @property {string} texture  the tile's cache key
 * @property {number} size  the tile's px per side
 * @property {(ctx: CanvasRenderingContext2D, size: number) => void} draw
 * @property {number} cells
 * @property {"drift" | "twinkle" | "still"} motion
 * @property {number} [seconds]  one loop (not for `still`)
 * @property {[number, number]} [direction]
 * @property {number} [opacity]
 * @property {number} [phase]
 */

/**
 * @typedef {Object} FogStyle
 * @property {string} id
 * @property {(paint: FogPaint) => void} paint  the still base; opaque
 * @property {FogLayer[]} [layers]
 */

/** @type {Record<string, FogStyle>} */
export const FOG_FILLS = { plain, fog, clouds, darkness, stars, parchment, ink, frost, arcane, static: staticStyle, seachart, deepwater };

/**
 * A style by id; an unknown one shows as `plain`.
 * @param {string} id
 * @returns {FogStyle}
 */
export function fogStyle(id) {
  return FOG_FILLS[id] || FOG_FILLS.plain;
}
