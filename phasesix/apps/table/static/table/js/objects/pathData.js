// @ts-check

/**
 * The `data` of a `path` object, mirrored by the server's `protocol.path_data`:
 *
 * ```
 * {
 *   nodes: [{x, y, in: [dx, dy] | null, out: [dx, dy] | null, type: "smooth" | "corner"}, ...],
 *   closed: false,
 *   style: "solid",           // a PATH_STYLES id (pathStyles.js; server: path_styles.py)
 *   color: "#rrggbb",         // optional: the style's default
 *   width: 6,                 // optional, world px 1..80: the style's default
 *   spacing: 1,               // optional, stamp spacing factor 0.25..4: the style's default
 *   opacity: 1,               // 0.1..1
 *   start: "none", end: "none",  // PATH_MARKERS ids (pathExtras.js; server: path_styles.py)
 *   label: "", label_side: "above" | "below",  // text along the path, at most 120 chars
 *   motion: "none",           // a PATH_MOTIONS id (pathMotions.js; server: path_styles.py)
 *   motion_speed: 1           // 0.25..4, divides the motion's durations
 * }
 * ```
 *
 * Nodes (2..200) are in box-local px: origin at the top left of the unrotated box. Handles are
 * offsets from their node; null makes that end of the segment straight. A smooth node keeps
 * its handles opposite each other while they are dragged.
 */

/**
 * @typedef {Object} PathNode
 * @property {number} x
 * @property {number} y
 * @property {[number, number] | null} in
 * @property {[number, number] | null} out
 * @property {"smooth" | "corner"} type
 */

/**
 * @typedef {Object} PathData  complete, with every default filled in
 * @property {PathNode[]} nodes
 * @property {boolean} closed
 * @property {string} style
 * @property {string} color
 * @property {number} width
 * @property {number} spacing
 * @property {number} opacity
 * @property {string} start
 * @property {string} end
 * @property {string} label
 * @property {"above" | "below"} label_side
 * @property {string} motion
 * @property {number} motion_speed
 */

export const PATH_LIMITS = {
  minNodes: 2,
  maxNodes: 200,
  minWidth: 1,
  maxWidth: 80,
  minSpacing: 0.25,
  maxSpacing: 4,
  minOpacity: 0.1,
  maxOpacity: 1,
  maxLabel: 120,
  minMotionSpeed: 0.25,
  maxMotionSpeed: 4,
};

/** Defaults that don't depend on the style. */
export const PATH_DEFAULTS = {
  closed: false,
  style: "solid",
  opacity: 1,
  start: "none",
  end: "none",
  label: "",
  label_side: /** @type {"above" | "below"} */ ("above"),
  motion: "none",
  motion_speed: 1,
};

/**
 * A path's data with defaults filled in and values clamped, safe to render. `styleDefaults`
 * fill colour, width and spacing when the data doesn't set them.
 * @param {Record<string, any>} data
 * @param {{color: string, width: number, spacing: number}} styleDefaults
 * @returns {PathData}
 */
export function completePathData(data, styleDefaults) {
  const value = data || {};
  const number = (/** @type {any} */ v, /** @type {number} */ fallback, /** @type {number} */ min, /** @type {number} */ max) =>
    typeof v === "number" && Number.isFinite(v) ? Math.min(max, Math.max(min, v)) : fallback;
  return {
    nodes: cleanNodes(value.nodes),
    closed: value.closed === true,
    style: typeof value.style === "string" ? value.style : PATH_DEFAULTS.style,
    color: typeof value.color === "string" && /^#[0-9a-f]{6}$/i.test(value.color) ? value.color : styleDefaults.color,
    width: number(value.width, styleDefaults.width, PATH_LIMITS.minWidth, PATH_LIMITS.maxWidth),
    spacing: number(value.spacing, styleDefaults.spacing, PATH_LIMITS.minSpacing, PATH_LIMITS.maxSpacing),
    opacity: number(value.opacity, PATH_DEFAULTS.opacity, PATH_LIMITS.minOpacity, PATH_LIMITS.maxOpacity),
    start: typeof value.start === "string" ? value.start : PATH_DEFAULTS.start,
    end: typeof value.end === "string" ? value.end : PATH_DEFAULTS.end,
    label: typeof value.label === "string" ? value.label.slice(0, PATH_LIMITS.maxLabel) : "",
    label_side: value.label_side === "below" ? "below" : "above",
    // Paths saved before motions: `animate: true` played the style's own animation.
    motion: typeof value.motion === "string" && value.motion !== "none" ? value.motion : value.animate === true ? "own" : "none",
    motion_speed: number(value.motion_speed, PATH_DEFAULTS.motion_speed, PATH_LIMITS.minMotionSpeed, PATH_LIMITS.maxMotionSpeed),
  };
}

/**
 * Valid nodes only; a broken list renders as nothing rather than throwing.
 * @param {any} nodes
 * @returns {PathNode[]}
 */
export function cleanNodes(nodes) {
  if (!Array.isArray(nodes)) return [];
  const finite = (/** @type {any} */ v) => typeof v === "number" && Number.isFinite(v);
  const handle = (/** @type {any} */ h) => (Array.isArray(h) && h.length === 2 && finite(h[0]) && finite(h[1]) ? /** @type {[number, number]} */ ([h[0], h[1]]) : null);
  return nodes
    .filter((node) => node && finite(node.x) && finite(node.y))
    .slice(0, PATH_LIMITS.maxNodes)
    .map((node) => ({ x: node.x, y: node.y, in: handle(node.in), out: handle(node.out), type: node.type === "smooth" ? "smooth" : "corner" }));
}
