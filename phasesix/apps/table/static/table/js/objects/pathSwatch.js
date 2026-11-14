// @ts-check
import { seededRandom } from "../math.js";
import { SVG_NS } from "../svg.js";
import { completePathData } from "./pathData.js";
import { createSampler, pathD } from "./pathGeometry.js";
import { activeMotion, applyPathMotion } from "./pathMotions.js";
import { pathStyle } from "./pathStyles.js";

/**
 * Small previews of path styles for the style picker: a gentle S-curve drawn with the same
 * renderer the table uses, in the style's default width and the given colour.
 */

/** The preview curve, in a 180×70 box. */
const SWATCH_NODES = [
  { x: 16, y: 50, in: null, out: /** @type {[number, number]} */ ([46, -40]), type: /** @type {const} */ ("smooth") },
  { x: 164, y: 20, in: /** @type {[number, number]} */ ([-46, 40]), out: null, type: /** @type {const} */ ("smooth") },
];

let swatchCount = 0;

/**
 * Render a style into a fresh `<svg>`.
 * @param {string} styleId
 * @param {{color?: string, data?: Record<string, any>, nodes?: import("./pathData.js").PathNode[],
 *   viewBox?: string, seed?: string, render?: (ctx: import("./pathStyles.js").PathRenderContext) => void}} [options]
 *   `color` overrides the style's; `data` adds path data (markers, label, animate); `nodes` and
 *   `viewBox` draw another curve; `render` draws more on top (markers and label)
 * @returns {SVGSVGElement}
 */
export function pathStyleSwatch(styleId, options = {}) {
  const style = pathStyle(styleId);
  const nodes = options.nodes || SWATCH_NODES;
  const data = completePathData(
    { nodes, style: styleId, ...(options.color ? { color: options.color } : {}), ...(options.data || {}) },
    style.defaults,
  );
  const root = /** @type {SVGSVGElement} */ (document.createElementNS(SVG_NS, "svg"));
  root.setAttribute("viewBox", options.viewBox || "0 0 180 70");
  root.setAttribute("aria-hidden", "true");
  root.classList.add("table-path-swatch");
  const group = /** @type {SVGGElement} */ (document.createElementNS(SVG_NS, "g"));
  group.setAttribute("opacity", String(data.opacity));
  root.append(group);
  const ctx = {
    group,
    d: pathD(data.nodes, data.closed),
    sampler: createSampler(data.nodes, data.closed),
    data,
    random: seededRandom(options.seed || `swatch-${styleId}`),
    scale: 1,
    id: `path-swatch-${++swatchCount}`,
    motion: activeMotion(style, data),
  };
  style.render(ctx);
  applyPathMotion(ctx);
  options.render?.(ctx);
  return root;
}
