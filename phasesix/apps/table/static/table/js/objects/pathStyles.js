// @ts-check

/**
 * The styles a `path` object can be drawn in. `PathObject` looks the style up by `data.style`
 * and calls its `render(ctx)` whenever the path's data or size changes, never per camera frame.
 *
 * Adding a style: add an entry to `PATH_STYLES` below as a top-level key at two spaces of
 * indentation (`  id: {` — `tests/test_paths.py` reads the ids from this file), add the same id
 * to `PATH_STYLES` in `apps/table/path_styles.py` (the server's whitelist) and its label
 * `path.style.<id>` to `labels.py` and `ENGLISH` in `i18n.js`.
 */

/** @typedef {import("./pathData.js").PathData} PathData */
/** @typedef {import("./pathGeometry.js").PathSampler} PathSampler */

/**
 * @typedef {Object} PathRenderContext
 * @property {SVGGElement} group  draw into this group (box-local px, 1 px = 1 world px)
 * @property {string} d  the curve as SVG path data
 * @property {PathSampler} sampler  `length`, `pointAt(len)`, `tangentAt(len)` by arc length
 * @property {PathData} data  complete, with the style's defaults filled in
 * @property {() => number} random  deterministic in [0, 1), seeded with the object id
 * @property {number} scale  settled camera scale at render time
 * @property {string} id  unique per render, a prefix for ids in `<defs>`
 */

/**
 * @typedef {"lines" | "tracks" | "nature" | "magic" | "directional" | "map"} PathStyleGroup
 */

/**
 * @typedef {Object} PathStyle
 * @property {string} label  i18n key
 * @property {PathStyleGroup} group
 * @property {{color: string, width: number, spacing: number}} defaults
 * @property {boolean} animatable  honours `data.animate`
 * @property {(ctx: PathRenderContext) => void} render
 */

const SVG_NS = "http://www.w3.org/2000/svg";

/**
 * Create an SVG element with attributes and append it to `parent`.
 * @param {Element} parent
 * @param {string} tag
 * @param {Record<string, string | number>} [attributes]
 * @returns {SVGElement}
 */
export function svg(parent, tag, attributes = {}) {
  const element = /** @type {SVGElement} */ (document.createElementNS(SVG_NS, tag));
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, String(value));
  parent.append(element);
  return element;
}

/**
 * A stroke along the whole curve.
 * @param {PathRenderContext} ctx
 * @param {Record<string, string | number>} [attributes]
 */
export function strokeCurve(ctx, attributes = {}) {
  return svg(ctx.group, "path", {
    d: ctx.d,
    fill: "none",
    stroke: ctx.data.color,
    "stroke-width": ctx.data.width,
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    ...attributes,
  });
}

/** @type {Record<string, PathStyle>} */
export const PATH_STYLES = {
  solid: {
    label: "path.style.solid",
    group: "lines",
    defaults: { color: "#e8b04a", width: 6, spacing: 1 },
    animatable: false,
    render(ctx) {
      strokeCurve(ctx);
    },
  },
  dashed: {
    label: "path.style.dashed",
    group: "lines",
    defaults: { color: "#e8b04a", width: 6, spacing: 1 },
    animatable: false,
    render(ctx) {
      const { width, spacing } = ctx.data;
      strokeCurve(ctx, { "stroke-linecap": "butt", "stroke-dasharray": `${width * 3 * spacing} ${width * 2 * spacing}` });
    },
  },
  dotted: {
    label: "path.style.dotted",
    group: "lines",
    defaults: { color: "#e8b04a", width: 6, spacing: 1 },
    animatable: false,
    render(ctx) {
      // Zero-length dashes with round caps are dots one stroke width wide.
      strokeCurve(ctx, { "stroke-dasharray": `0 ${ctx.data.width * 2 * ctx.data.spacing}` });
    },
  },
  double: {
    label: "path.style.double",
    group: "lines",
    defaults: { color: "#c9b27c", width: 12, spacing: 1 },
    animatable: false,
    render(ctx) {
      // Two lines with a see-through gap: a wide stroke with a narrower one masked out.
      const width = ctx.data.width;
      const points = ctx.sampler.points;
      const pad = width * 2;
      const xs = points.map((p) => p.x);
      const ys = points.map((p) => p.y);
      const x = Math.min(...xs, 0) - pad;
      const y = Math.min(...ys, 0) - pad;
      const defs = svg(ctx.group, "defs");
      const mask = svg(defs, "mask", {
        id: `${ctx.id}-gap`,
        maskUnits: "userSpaceOnUse",
        x,
        y,
        width: Math.max(...xs, 0) + pad - x,
        height: Math.max(...ys, 0) + pad - y,
      });
      svg(mask, "path", { d: ctx.d, fill: "none", stroke: "#fff", "stroke-width": width, "stroke-linecap": "round", "stroke-linejoin": "round" });
      svg(mask, "path", { d: ctx.d, fill: "none", stroke: "#000", "stroke-width": width / 2, "stroke-linecap": "round", "stroke-linejoin": "round" });
      strokeCurve(ctx, { mask: `url(#${ctx.id}-gap)` });
    },
  },
};

/** The groups in picker order. */
export const PATH_STYLE_GROUPS = /** @type {PathStyleGroup[]} */ (["lines", "tracks", "nature", "magic", "directional", "map"]);

/**
 * The style for an id; unknown ids (a style from a newer client) draw as solid.
 * @param {string} id
 * @returns {PathStyle}
 */
export function pathStyle(id) {
  return Object.prototype.hasOwnProperty.call(PATH_STYLES, id) ? PATH_STYLES[id] : PATH_STYLES.solid;
}
