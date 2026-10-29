// @ts-check
import { stampOffsets } from "./pathGeometry.js";
import { PhaseGroups, stampMotion } from "./pathMotions.js";
import { STAMP_BOX, STAMP_ROTATION, stampBounds, stampPath } from "./pathStamps.js";

/**
 * Helpers for the decorated path styles in `pathStyles.js`: stamping artwork from
 * `pathStamps.js` along the curve by arc length, colour jitter and the gentle animations.
 *
 * A path's motion (`pathMotions.js`) animates stamps one by one where it plays per stamp.
 */

/** @typedef {import("./pathStyles.js").PathRenderContext} PathRenderContext */
/** @typedef {{x: number, y: number}} Point */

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
 * One stamp along the curve.
 * @typedef {Object} Stamp
 * @property {string} name  a `STAMPS` key
 * @property {number} x
 * @property {number} y
 * @property {number} angle  degrees; 0 points the artwork up
 * @property {number} size  px across
 * @property {boolean} [mirror]  flip left/right (a right foot)
 * @property {string} [color]  instead of the path colour
 * @property {number} [opacity]
 * @property {string} [animation]  a `table-path-anim--<name>` animation for this stamp
 * @property {number} [delay]  of the animation, s
 * @property {number} [duration]  of the animation, s
 */

/**
 * Place stamps; each artwork is defined once per render in `<defs>` and drawn with `<use>`.
 * Stamps take the path's per-stamp motion unless `still` (markers) or they bring their own
 * animation (a style's own motion). Stamps whose motion has a `phase` join a shared group
 * that plays it (`PhaseGroups`) instead of animating one by one.
 * @param {PathRenderContext} ctx
 * @param {Stamp[]} stamps
 * @param {Element} [parent]  defaults to the render group
 * @param {{still?: boolean}} [options]
 */
export function placeStamps(ctx, stamps, parent = ctx.group, { still = false } = {}) {
  if (!stamps.length) return;
  const defs = element(parent, "defs");
  /** @type {Set<string>} */
  const defined = new Set();
  const phased = new PhaseGroups(parent);
  stamps.forEach((stamp, index) => {
    const id = `${ctx.id}-${stamp.name}`;
    if (!defined.has(stamp.name)) {
      defined.add(stamp.name);
      defs.append(stampPath(stamp.name, id));
    }
    const scale = stamp.size / STAMP_BOX;
    const placement =
      `translate(${round(stamp.x)} ${round(stamp.y)}) rotate(${round(stamp.angle)}) ` +
      `scale(${round(stamp.mirror ? -scale : scale, 4)} ${round(scale, 4)}) translate(-12 -12)`;
    /** @type {Record<string, string | number>} */
    const attributes = { href: `#${id}` };
    // The artwork fills with currentColor: the stamp's colour, else the path's.
    attributes.color = stamp.color || ctx.data.color;
    if (stamp.opacity !== undefined && stamp.opacity < 1) attributes.opacity = round(stamp.opacity, 3);
    const motion = stamp.animation || still ? null : stampMotion(ctx, index, stamps.length);
    const phase = motion?.phase;
    if (motion && phase !== undefined) {
      const group = phased.group(stampBox(stamp), { ...motion, phase });
      // The animation sets the opacity, as it did on the stamp itself, where it overrode this one.
      delete attributes.opacity;
      element(group, "use", { ...attributes, transform: placement });
      return;
    }
    // Whatever comes next stays after the stamps placed so far.
    phased.close();
    if (motion) stamp = { ...stamp, ...motion };
    if (stamp.animation) {
      // A CSS transform animation would replace the transform attribute: place a wrapper and
      // animate the stamp inside it.
      const wrapper = element(parent, "g", { transform: placement });
      element(wrapper, "use", {
        ...attributes,
        class: `table-path-anim table-path-anim--${stamp.animation}`,
        style: `animation-delay: ${round(stamp.delay || 0, 2)}s; animation-duration: ${round(stamp.duration || 2, 2)}s`,
      });
    } else {
      element(parent, "use", { ...attributes, transform: placement });
    }
  });
}

/**
 * The turned rectangle a placed stamp's artwork covers.
 * @param {Stamp} stamp
 * @returns {import("./pathMotions.js").PhaseBox}
 */
function stampBox(stamp) {
  const art = stampBounds(stamp.name);
  const scale = stamp.size / STAMP_BOX;
  // The artwork's centre relative to the stamp's, mirrored and turned like the stamp.
  const dx = (art.x + art.width / 2 - STAMP_BOX / 2) * scale * (stamp.mirror ? -1 : 1);
  const dy = (art.y + art.height / 2 - STAMP_BOX / 2) * scale;
  const turn = (stamp.angle * Math.PI) / 180;
  return {
    x: stamp.x + dx * Math.cos(turn) - dy * Math.sin(turn),
    y: stamp.y + dx * Math.sin(turn) + dy * Math.cos(turn),
    angle: stamp.angle,
    hx: (art.width / 2) * scale,
    hy: (art.height / 2) * scale,
  };
}

/**
 * Walk the curve every `step` px (capped like every stamp style) and collect what `make`
 * returns for each spot.
 * @param {PathRenderContext} ctx
 * @param {number} step
 * @param {(spot: {at: Point, tangent: Point, angle: number, index: number, distance: number}) =>
 *   Stamp | Stamp[] | null} make
 * @returns {Stamp[]}
 */
export function alongCurve(ctx, step, make) {
  /** @type {Stamp[]} */
  const stamps = [];
  stampOffsets(ctx.sampler.length, step).forEach((distance, index) => {
    const at = ctx.sampler.pointAt(distance);
    const tangent = ctx.sampler.tangentAt(distance);
    const angle = (Math.atan2(tangent.y, tangent.x) * 180) / Math.PI + STAMP_ROTATION;
    const made = make({ at, tangent, angle, index, distance });
    if (Array.isArray(made)) stamps.push(...made);
    else if (made) stamps.push(made);
  });
  return stamps;
}

/**
 * A point beside the curve: `offset` px to the right of the direction of travel (negative: left).
 * @param {Point} at
 * @param {Point} tangent
 * @param {number} offset
 * @returns {Point}
 */
export function beside(at, tangent, offset) {
  return { x: at.x - tangent.y * offset, y: at.y + tangent.x * offset };
}

/**
 * Path data for a line beside the curve, `offset(distance, index)` px to the right of it
 * (negative: left), sampled every `step` px (at most 600 points, like the stamps).
 * @param {PathRenderContext} ctx
 * @param {number} step
 * @param {(distance: number, index: number) => number} offset
 */
export function offsetLine(ctx, step, offset) {
  const length = ctx.sampler.length;
  const distances = stampOffsets(length, step, { start: 0 });
  if (!distances.length) return "";
  if (length - distances[distances.length - 1] > 0.5) distances.push(length);
  return distances
    .map((distance, index) => {
      const point = beside(ctx.sampler.pointAt(distance), ctx.sampler.tangentAt(distance), offset(distance, index));
      return `${index ? "L" : "M"}${round(point.x, 1)} ${round(point.y, 1)}`;
    })
    .join("");
}

/**
 * Path data for a jagged line along the curve: every `step` px a kink up to `reach` px to
 * one side, mostly alternating, with the ends on the curve.
 * @param {PathRenderContext} ctx
 * @param {() => number} random
 * @param {number} step
 * @param {number} reach
 */
export function jaggedLine(ctx, random, step, reach) {
  const length = ctx.sampler.length;
  let side = 1;
  return offsetLine(ctx, step, (distance) => {
    if (distance <= 0 || distance >= length - 0.5) return 0;
    if (random() < 0.8) side = -side;
    return side * reach * between(random, 0.25, 1);
  });
}

/**
 * A stroke along a path d string.
 * @param {PathRenderContext} ctx
 * @param {string} d
 * @param {Record<string, string | number>} [attributes]
 * @param {Element} [parent]
 */
export function stroke(ctx, d, attributes = {}, parent = ctx.group) {
  return element(parent, "path", {
    d,
    fill: "none",
    stroke: ctx.data.color,
    "stroke-width": ctx.data.width,
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    ...attributes,
  });
}

/**
 * A group inside the render group, for layered styles.
 * @param {PathRenderContext} ctx
 * @param {Record<string, string | number>} [attributes]
 */
export function layer(ctx, attributes = {}) {
  return element(ctx.group, "g", attributes);
}

/**
 * A colour near `hex`: lightness (and a little hue) moved by up to `amount` (0..1).
 * @param {string} hex  `#rrggbb`
 * @param {() => number} random
 * @param {number} amount
 * @param {number} [hueDegrees]
 */
export function jitterColor(hex, random, amount, hueDegrees = 0) {
  const [h, s, l] = hexToHsl(hex);
  const lightness = clamp(l + (random() * 2 - 1) * amount, 0.04, 0.96);
  const hue = (h + (random() * 2 - 1) * hueDegrees + 360) % 360;
  return hslToHex(hue, s, lightness);
}

/**
 * `hex` made lighter (positive) or darker (negative) by `amount` (0..1 of lightness).
 * @param {string} hex
 * @param {number} amount
 */
export function shade(hex, amount) {
  const [h, s, l] = hexToHsl(hex);
  return hslToHex(h, s, clamp(l + amount, 0, 1));
}

/**
 * A number between `min` and `max`.
 * @param {() => number} random
 * @param {number} min
 * @param {number} max
 */
export function between(random, min, max) {
  return min + random() * (max - min);
}

/**
 * @template T
 * @param {() => number} random
 * @param {T[]} items
 * @returns {T}
 */
export function pick(random, items) {
  return items[Math.min(items.length - 1, Math.floor(random() * items.length))];
}

/** @param {string} hex @returns {[number, number, number]} */
function hexToHsl(hex) {
  const value = /^#([0-9a-f]{6})$/i.exec(hex) ? parseInt(hex.slice(1), 16) : 0x888888;
  const r = ((value >> 16) & 255) / 255;
  const g = ((value >> 8) & 255) / 255;
  const b = (value & 255) / 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  let h;
  if (max === r) h = (g - b) / d + (g < b ? 6 : 0);
  else if (max === g) h = (b - r) / d + 2;
  else h = (r - g) / d + 4;
  return [h * 60, s, l];
}

/** @param {number} h @param {number} s @param {number} l */
function hslToHex(h, s, l) {
  const c = (1 - Math.abs(2 * l - 1)) * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = l - c / 2;
  const [r, g, b] =
    h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x] : h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x];
  const channel = (/** @type {number} */ v) => Math.round((v + m) * 255).toString(16).padStart(2, "0");
  return `#${channel(r)}${channel(g)}${channel(b)}`;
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
