// @ts-check
import { effectsReduced } from "../DiceEffects.js";

/**
 * Motions: gentle animations a path can play whatever its style (`data.motion`, sped up or
 * slowed down by `data.motion_speed`). Ids are mirrored by `PATH_MOTIONS` in
 * `apps/table/path_styles.py`; labels are `path.motion.<id>`.
 *
 * - **Path motions** move the whole drawing: it draws itself, a glint runs along it, it floats.
 * - **Stamp motions** move each footprint, leaf or rune on its own: they appear step by step,
 *   wave, sway, spin or tremble. They need a style made of stamps (`stamped`).
 * - **Breathe** and **flicker** work on both; stamp styles get them per stamp, out of phase.
 * - **The style's own** is the animation a style was made with (a river's flow, embers).
 *
 * Everything is CSS: opacity, transforms of a stamp's own wrapper, `stroke-dashoffset` of a
 * mask. No script runs per frame. Motions are off under `prefers-reduced-motion` (table.css)
 * and the table's "reduce effects" setting (not rendered), and paused while the page is hidden.
 * Phases come from the stamp's index, so every client shows the same picture.
 */

/** @typedef {import("./pathStyles.js").PathRenderContext} PathRenderContext */
/** @typedef {import("./pathStyles.js").PathStyle} PathStyle */
/** @typedef {import("./pathData.js").PathData} PathData */

/**
 * @typedef {Object} PathMotion
 * @property {string} label  i18n key
 * @property {"any" | "stamps" | "own"} scope  which styles can play it
 */

/** @type {Record<string, PathMotion>} */
export const PATH_MOTIONS = {
  none: { label: "path.motion.none", scope: "any" },
  own: { label: "path.motion.own", scope: "own" },
  trail: { label: "path.motion.trail", scope: "stamps" },
  draw: { label: "path.motion.draw", scope: "any" },
  glint: { label: "path.motion.glint", scope: "any" },
  float: { label: "path.motion.float", scope: "any" },
  wave: { label: "path.motion.wave", scope: "stamps" },
  sway: { label: "path.motion.sway", scope: "stamps" },
  pulse: { label: "path.motion.pulse", scope: "any" },
  flicker: { label: "path.motion.flicker", scope: "any" },
  spin: { label: "path.motion.spin", scope: "stamps" },
  turbulence: { label: "path.motion.turbulence", scope: "stamps" },
};

/** Motions a style made of stamps plays per stamp. */
const PER_STAMP = new Set(["trail", "wave", "sway", "pulse", "flicker", "spin", "turbulence"]);

/** The speeds offered in the path bar. */
export const MOTION_SPEEDS = [0.5, 1, 2];

/**
 * Whether `style` can play the motion `id`.
 * @param {PathStyle} style
 * @param {string} id
 */
export function motionFits(style, id) {
  const motion = PATH_MOTIONS[id];
  if (!motion) return false;
  if (motion.scope === "own") return style.animatable;
  if (motion.scope === "stamps") return style.stamped === true;
  return true;
}

/**
 * The motion a render plays, or null: none chosen, it doesn't fit the style, or the user
 * reduced effects.
 * @param {PathStyle} style
 * @param {PathData} data
 * @returns {{id: string, stamps: boolean} | null}
 */
export function activeMotion(style, data) {
  watchPageVisibility();
  const id = data.motion;
  if (!id || id === "none" || !motionFits(style, id) || effectsReduced()) return null;
  return { id, stamps: style.stamped === true && PER_STAMP.has(id) };
}

/**
 * Whether the style should play its own animation in this render.
 * @param {PathRenderContext} ctx
 */
export function ownMotion(ctx) {
  return ctx.motion?.id === "own";
}

/**
 * Animation durations divide by this.
 * @param {PathRenderContext} ctx
 */
export function motionSpeed(ctx) {
  const speed = ctx.data.motion_speed;
  return typeof speed === "number" && speed > 0 ? speed : 1;
}

/**
 * The animation of stamp `index` of `count` for a per-stamp motion, or null.
 * @param {PathRenderContext} ctx
 * @param {number} index
 * @param {number} count
 * @returns {{animation: string, delay: number, duration: number} | null}
 */
export function stampMotion(ctx, index, count) {
  const motion = ctx.motion;
  if (!motion || !motion.stamps) return null;
  const speed = motionSpeed(ctx);
  // A spread of phases that looks random but is the same on every client.
  const phase = (index * 0.618034) % 1;
  /** @param {number} seconds  @param {number} [offset] fraction of the cycle */
  const cycle = (seconds, offset = phase) => {
    const duration = seconds / speed;
    return { duration, delay: -offset * duration };
  };
  switch (motion.id) {
    case "trail": {
      // One stamp after another, like someone walking the path; the last few stay visible
      // and fade behind the walker. The cycle is the whole path, so the walk loops.
      const step = 0.42 / speed;
      const visible = Math.min(1, 6 / Math.max(1, count));
      const window = [0.5, 0.25, 0.12, 0.06, 0.03].reduce((best, value) =>
        Math.abs(value - visible) < Math.abs(best - visible) ? value : best,
      );
      return { animation: `trail-${Math.round(window * 100)}`, duration: Math.max(1, count) * step, delay: index * step };
    }
    case "wave": {
      // A wave running along the path: each stamp swings a little later than the one before.
      const duration = 1.8 / speed;
      return { animation: "wave-side", duration, delay: ((index * 0.14) / speed) % duration - duration };
    }
    case "sway":
      return { animation: "sway", ...cycle(2.4 + phase) };
    case "pulse":
      return { animation: "breathe", ...cycle(2.6 + phase * 0.8) };
    case "flicker":
      return { animation: "blink", ...cycle(1.3 + phase * 1.4) };
    case "spin":
      return { animation: index % 2 ? "spin-back" : "spin", ...cycle(5 + phase * 3) };
    case "turbulence":
      return { animation: "turbulence", ...cycle(1.4 + phase * 0.9) };
    default:
      return null;
  }
}

const SVG_NS = "http://www.w3.org/2000/svg";

/**
 * @param {Element} parent
 * @param {string} tag
 * @param {Record<string, string | number>} [attributes]
 * @returns {SVGElement}
 */
function element(parent, tag, attributes = {}) {
  const node = /** @type {SVGElement} */ (document.createElementNS(SVG_NS, tag));
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, String(value));
  parent.append(node);
  return node;
}

/**
 * Apply a path motion to what the style drew: everything in `ctx.group` so far moves into a
 * wrapper that carries the motion. Called after the style rendered, before markers and label,
 * which stay still. Per-stamp motions were applied while stamping (`placeStamps`).
 * @param {PathRenderContext} ctx
 */
export function applyPathMotion(ctx) {
  const motion = ctx.motion;
  if (!motion || motion.stamps || motion.id === "own" || !ctx.group.firstChild) return;
  const speed = motionSpeed(ctx);
  const wrapper = /** @type {SVGGElement} */ (document.createElementNS(SVG_NS, "g"));
  wrapper.append(...ctx.group.childNodes);
  ctx.group.append(wrapper);
  const { data, sampler } = ctx;
  /** @param {string} name  @param {number} seconds */
  const animate = (/** @type {SVGElement} */ target, name, seconds) => {
    target.classList.add("table-path-anim", `table-path-anim--${name}`);
    target.style.animationDuration = `${round(seconds / speed)}s`;
  };
  switch (motion.id) {
    case "float":
      // The whole path drifts up and down, as if carried on water.
      wrapper.style.setProperty("--path-float", `${-round(Math.max(3, data.width * 0.9))}px`);
      animate(wrapper, "float", 3.6);
      break;
    case "pulse":
      animate(wrapper, "breathe-line", 3);
      break;
    case "flicker":
      animate(wrapper, "blink", 1.6);
      break;
    case "draw": {
      // The path draws itself from start to end, holds, fades and starts over: a mask whose
      // stroke grows along the curve uncovers the drawing.
      const mask = curveMask(ctx, wrapper, "draw");
      const reveal = element(mask, "path", {
        d: ctx.d,
        fill: "none",
        stroke: "#fff",
        "stroke-width": coverWidth(ctx),
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
        pathLength: 1,
        "stroke-dasharray": "1 1",
      });
      const seconds = clamp(sampler.length / 260, 2, 9) + 1.5;
      animate(reveal, "draw", seconds);
      animate(wrapper, "draw-fade", seconds);
      break;
    }
    case "glint": {
      // A bead of light runs along the path now and then.
      const bead = clamp((data.width * 4) / Math.max(1, sampler.length), 0.01, 0.3);
      const glint = element(ctx.group, "path", {
        d: ctx.d,
        fill: "none",
        // Brighter than the path, so it shows on light maps and the dark table alike.
        stroke: glintColor(data.color),
        "stroke-width": Math.max(4, data.width * 1.4),
        "stroke-linecap": "round",
        pathLength: 1,
        "stroke-dasharray": `${round(bead, 4)} 2`,
        class: "table-path-glint",
      });
      glint.style.setProperty("--glint-from", String(round(bead, 4)));
      animate(glint, "glint", clamp(sampler.length / 220, 1.6, 7) + 1.2);
      break;
    }
    default:
      break;
  }
}

/**
 * A mask over the curve's surroundings for `target`.
 * @param {PathRenderContext} ctx
 * @param {SVGElement} target
 * @param {string} name
 */
function curveMask(ctx, target, name) {
  const pad = coverWidth(ctx);
  const points = ctx.sampler.points?.length ? ctx.sampler.points : [ctx.sampler.pointAt(0), ctx.sampler.pointAt(ctx.sampler.length)];
  const xs = points.map((point) => point.x);
  const ys = points.map((point) => point.y);
  const x = Math.min(...xs) - pad;
  const y = Math.min(...ys) - pad;
  const defs = element(ctx.group, "defs");
  const id = `${ctx.id}-${name}`;
  const mask = element(defs, "mask", {
    id,
    maskUnits: "userSpaceOnUse",
    x: round(x),
    y: round(y),
    width: round(Math.max(...xs) + pad - x),
    height: round(Math.max(...ys) + pad - y),
  });
  target.setAttribute("mask", `url(#${id})`);
  return mask;
}

/**
 * Wide enough to cover what a style spreads beside its curve (leaves, river banks).
 * @param {PathRenderContext} ctx
 */
function coverWidth(ctx) {
  return Math.max(80, ctx.data.width * 14);
}

let watchingVisibility = false;

/** Pause path animations while the page is hidden (`.is-page-hidden` on the root element). */
function watchPageVisibility() {
  if (watchingVisibility || typeof document === "undefined") return;
  watchingVisibility = true;
  const update = () => document.documentElement.classList.toggle("is-page-hidden", document.hidden);
  document.addEventListener("visibilitychange", update);
  update();
}

/**
 * The path colour mixed two thirds of the way to white.
 * @param {string} hex
 */
function glintColor(hex) {
  const value = /^#[0-9a-f]{6}$/i.test(hex) ? parseInt(hex.slice(1), 16) : 0xffffff;
  const mix = (/** @type {number} */ channel) => Math.round(channel + (255 - channel) * 0.66).toString(16).padStart(2, "0");
  return `#${mix((value >> 16) & 255)}${mix((value >> 8) & 255)}${mix(value & 255)}`;
}

/** @param {number} value @param {number} min @param {number} max */
function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

/** @param {number} value @param {number} [digits] */
function round(value, digits = 2) {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}
