// @ts-check
import { svg } from "./pathStyles.js";

/**
 * What `PathObject` draws on top of a path's style: the start and end markers and the label
 * along the curve (`renderPathExtras`). Marker ids are mirrored by `PATH_MARKERS` in
 * `apps/table/path_styles.py`; their labels are `path.marker.<id>`.
 */

/** @typedef {import("./pathStyles.js").PathRenderContext} PathRenderContext */
/** @typedef {{x: number, y: number}} Point */

/**
 * @typedef {Object} PathMarker
 * @property {string} label  i18n key
 * @property {((ctx: PathRenderContext, at: Point, direction: Point) => void) | null} render
 *   draws the marker at `at`, pointing along `direction` (a unit vector away from the curve)
 */

/** @type {Record<string, PathMarker>} */
export const PATH_MARKERS = {
  none: { label: "path.marker.none", render: null },
  arrow: {
    label: "path.marker.arrow",
    render(ctx, at, direction) {
      const size = Math.max(10, ctx.data.width * 3);
      svg(ctx.group, "path", {
        d: "M0 0 L-1 -0.6 L-0.75 0 L-1 0.6 Z",
        fill: ctx.data.color,
        transform: placed(at, direction, size),
      });
    },
  },
  dot: {
    label: "path.marker.dot",
    render(ctx, at) {
      svg(ctx.group, "circle", { cx: at.x, cy: at.y, r: Math.max(5, ctx.data.width * 1.4), fill: ctx.data.color });
    },
  },
  cross: {
    label: "path.marker.cross",
    render(ctx, at) {
      const size = Math.max(8, ctx.data.width * 2);
      svg(ctx.group, "path", {
        d: `M${at.x - size} ${at.y - size}L${at.x + size} ${at.y + size}M${at.x + size} ${at.y - size}L${at.x - size} ${at.y + size}`,
        stroke: ctx.data.color,
        "stroke-width": Math.max(3, ctx.data.width * 0.8),
        "stroke-linecap": "round",
      });
    },
  },
  flag: {
    label: "path.marker.flag",
    render(ctx, at) {
      const size = Math.max(14, ctx.data.width * 3);
      const stroke = Math.max(2, ctx.data.width * 0.4);
      svg(ctx.group, "path", {
        d: `M${at.x} ${at.y}V${at.y - size * 1.6}`,
        stroke: ctx.data.color,
        "stroke-width": stroke,
        "stroke-linecap": "round",
      });
      svg(ctx.group, "path", {
        d: `M${at.x} ${at.y - size * 1.6}L${at.x + size} ${at.y - size * 1.3}L${at.x} ${at.y - size}Z`,
        fill: ctx.data.color,
      });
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
  if (data.label) {
    const defs = svg(ctx.group, "defs");
    const id = `${ctx.id}-label`;
    svg(defs, "path", { id, d: ctx.d });
    const size = Math.max(14, data.width * 2);
    const text = svg(ctx.group, "text", {
      class: "table-path__label",
      "font-size": size,
      dy: data.label_side === "below" ? data.width / 2 + size : -(data.width / 2 + size * 0.35),
    });
    const textPath = svg(text, "textPath", { href: `#${id}`, startOffset: "50%", "text-anchor": "middle" });
    textPath.textContent = data.label;
  }
}

/**
 * A transform that places a unit shape (tip at the origin, pointing along +x) at `at`.
 * @param {Point} at
 * @param {Point} direction
 * @param {number} size
 */
function placed(at, direction, size) {
  const angle = (Math.atan2(direction.y, direction.x) * 180) / Math.PI;
  return `translate(${at.x} ${at.y}) rotate(${angle}) scale(${size})`;
}
