// @ts-check
import { appendSvg } from "../svg.js";
import { placeStamps } from "./pathDecor.js";
import { pathD } from "./pathGeometry.js";
import { STAMP_ROTATION } from "./pathStamps.js";

/**
 * What `PathObject` draws on top of a path's style: the start and end markers and the label
 * along the curve (`renderPathExtras`). Marker ids are mirrored by `PATH_MARKERS` in
 * `apps/table/path_styles.py`; their labels are `path.marker.<id>`. The marker artwork is in
 * `pathStamps.js`, in the path's colour.
 */

/** @typedef {import("./pathStyles.js").PathRenderContext} PathRenderContext */
/** @typedef {import("./pathData.js").PathNode} PathNode */
/** @typedef {{x: number, y: number}} Point */

/**
 * @typedef {Object} PathMarker
 * @property {string} label  i18n key
 * @property {((ctx: PathRenderContext, at: Point, direction: Point) => void) | null} render
 *   draws the marker at `at`, pointing along `direction` (a unit vector away from the curve)
 */

/**
 * The size of a marker: big enough to read on a thin path, in step with a thick one.
 * @param {PathRenderContext} ctx
 * @param {number} factor
 * @param {number} minimum
 */
function markerSize(ctx, factor, minimum) {
  return Math.max(minimum, ctx.data.width * factor);
}

/** @type {Record<string, PathMarker>} */
export const PATH_MARKERS = {
  none: { label: "path.marker.none", render: null },
  arrow: {
    label: "path.marker.arrow",
    render(ctx, at, direction) {
      // The head sits on the end of the curve and points away from it.
      const size = markerSize(ctx, 3.4, 16);
      const angle = (Math.atan2(direction.y, direction.x) * 180) / Math.PI + STAMP_ROTATION;
      const tip = { x: at.x + direction.x * size * 0.35, y: at.y + direction.y * size * 0.35 };
      placeStamps(ctx, [{ name: "arrow", x: tip.x, y: tip.y, angle, size }], ctx.group, { still: true });
    },
  },
  dot: {
    label: "path.marker.dot",
    render(ctx, at) {
      placeStamps(ctx, [{ name: "dot", x: at.x, y: at.y, angle: 0, size: markerSize(ctx, 2.6, 12) }], ctx.group, { still: true });
    },
  },
  cross: {
    label: "path.marker.cross",
    render(ctx, at) {
      // "X marks the spot": upright, like on an old map.
      placeStamps(ctx, [{ name: "cross", x: at.x, y: at.y, angle: 0, size: markerSize(ctx, 4, 18) }], ctx.group, { still: true });
    },
  },
  flag: {
    label: "path.marker.flag",
    render(ctx, at) {
      // Upright, its pole standing on the end of the curve.
      const size = markerSize(ctx, 4.6, 22);
      placeStamps(ctx, [{ name: "flag", x: at.x + size * 0.13, y: at.y - size * 0.42, angle: 0, size }], ctx.group, { still: true });
    },
  },
  anchor: {
    label: "path.marker.anchor",
    render(ctx, at) {
      // Upright, dropped where the voyage ends: its arms rest on the end of the curve.
      const size = markerSize(ctx, 4.4, 20);
      placeStamps(ctx, [{ name: "anchor", x: at.x, y: at.y - size * 0.3, angle: 0, size }], ctx.group, { still: true });
    },
  },
};

/**
 * The marker for an id; unknown ids draw nothing.
 * @param {string} id
 * @returns {PathMarker}
 */
export function pathMarker(id) {
  return Object.prototype.hasOwnProperty.call(PATH_MARKERS, id) ? PATH_MARKERS[id] : PATH_MARKERS.none;
}

/**
 * Draw the markers and the label of a path.
 * @param {PathRenderContext} ctx
 */
export function renderPathExtras(ctx) {
  const { sampler, data } = ctx;
  if (sampler.length > 0) {
    const start = pathMarker(data.start).render;
    if (start) {
      const tangent = sampler.tangentAt(0);
      start(ctx, sampler.pointAt(0), { x: -tangent.x, y: -tangent.y });
    }
    const end = pathMarker(data.end).render;
    if (end) end(ctx, sampler.pointAt(sampler.length), sampler.tangentAt(sampler.length));
  }
  if (data.label && sampler.length > 0) renderLabel(ctx);
}

/**
 * The label along the curve, centred on it and kept upright: when the curve runs from right to
 * left under the label, the text follows the reversed curve instead of standing on its head.
 * @param {PathRenderContext} ctx
 */
function renderLabel(ctx) {
  const { sampler, data } = ctx;
  const middle = sampler.tangentAt(sampler.length / 2);
  const reversed = middle.x < 0;
  const defs = appendSvg(ctx.group, "defs");
  const id = `${ctx.id}-label`;
  appendSvg(defs, "path", { id, d: reversed ? pathD(reversedNodes(data.nodes), data.closed) : ctx.d });
  const size = Math.max(14, data.width * 2);
  // Clear of decorations that spread beside the curve (prints, leaves): about two widths.
  const clearance = data.width * 2 + size * 0.3;
  const text = appendSvg(ctx.group, "text", {
    class: "table-path__label",
    "font-size": size,
    dy: data.label_side === "below" ? clearance + size * 0.7 : -clearance,
  });
  const textPath = appendSvg(text, "textPath", { href: `#${id}`, startOffset: "50%", "text-anchor": "middle" });
  textPath.textContent = data.label;
}

/**
 * The same nodes in the opposite direction, handles swapped.
 * @param {PathNode[]} nodes
 * @returns {PathNode[]}
 */
function reversedNodes(nodes) {
  return nodes
    .slice()
    .reverse()
    .map((node) => ({ ...node, in: node.out, out: node.in }));
}
