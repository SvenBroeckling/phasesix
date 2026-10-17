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

import { alongCurve, beside, between, jitterColor, layer, pick, placeStamps, shade, stroke } from "./pathDecor.js";

import { motionSpeed, ownMotion } from "./pathMotions.js";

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
 * @property {{id: string, stamps: boolean} | null} [motion]  the motion this render plays
 *   (`pathMotions.activeMotion`); none when missing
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
 * @property {boolean} [stamped]  drawn as stamps, so per-stamp motions (step by step, wave, …)
 *   fit it
 * @property {boolean} [spaced]  false when `data.spacing` changes nothing (the bar hides it)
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
    spaced: false,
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
    spaced: false,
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
  // Tracks: prints alternating left and right of the curve, the right one mirrored.
  footprints: {
    label: "path.style.footprints",
    group: "tracks",
    defaults: { color: "#8b6b4a", width: 6, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      track(ctx, "shoe", { size: 4, step: 0.95, side: 0.3 });
    },
  },
  boots: {
    label: "path.style.boots",
    group: "tracks",
    defaults: { color: "#6e5a46", width: 6, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      track(ctx, "boot", { size: 4.2, step: 1, side: 0.32 });
    },
  },
  barefoot: {
    label: "path.style.barefoot",
    group: "tracks",
    defaults: { color: "#9a7b5c", width: 6, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      track(ctx, "bareFoot", { size: 4, step: 0.9, side: 0.3 });
    },
  },
  paws: {
    label: "path.style.paws",
    group: "tracks",
    defaults: { color: "#7d6650", width: 5, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      track(ctx, "paw", { size: 3.2, step: 0.9, side: 0.32, wobble: 10, mirror: false });
    },
  },
  hooves: {
    label: "path.style.hooves",
    group: "tracks",
    defaults: { color: "#7a6a58", width: 6, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      track(ctx, "hoof", { size: 3.6, step: 1.1, side: 0.36, wobble: 6, mirror: false });
    },
  },
  claws: {
    label: "path.style.claws",
    group: "tracks",
    defaults: { color: "#5f5145", width: 7, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      // Big toes splay outwards, the stride is long.
      track(ctx, "claw", { size: 4.4, step: 1.25, side: 0.42, splay: 14, wobble: 6, mirror: false });
    },
  },
  // Nature.
  leaves: {
    label: "path.style.leaves",
    group: "nature",
    defaults: { color: "#7a9a3a", width: 6, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      const { color, width, spacing } = ctx.data;
      const size = width * 3.4;
      const random = ctx.random;
      const stamps = alongCurve(ctx, size * 0.55 * spacing, ({ at, tangent, angle }) => {
        const scale = between(random, 0.7, 1.15);
        const spot = beside(at, tangent, between(random, -0.75, 0.75) * size);
        return {
          name: "leaf",
          x: spot.x,
          y: spot.y,
          angle: angle + between(random, -80, 80),
          size: size * scale,
          // Autumn-ish variety around the chosen colour.
          color: jitterColor(color, random, 0.12, 18),
          opacity: between(random, 0.8, 1),
        };
      });
      placeStamps(ctx, stamps);
    },
  },
  petals: {
    label: "path.style.petals",
    group: "nature",
    defaults: { color: "#eaa3bd", width: 5, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      const { color, width, spacing } = ctx.data;
      const size = width * 2.6;
      const random = ctx.random;
      const stamps = alongCurve(ctx, size * 0.6 * spacing, ({ at, tangent }) => {
        const spot = beside(at, tangent, between(random, -0.9, 0.9) * size);
        return {
          name: "petal",
          x: spot.x,
          y: spot.y,
          angle: between(random, 0, 360),
          size: size * between(random, 0.65, 1.1),
          color: jitterColor(color, random, 0.08, 8),
          opacity: between(random, 0.75, 1),
        };
      });
      placeStamps(ctx, stamps);
    },
  },
  pebbles: {
    label: "path.style.pebbles",
    group: "nature",
    defaults: { color: "#a39d92", width: 6, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      // Stepping stones: irregular pebbles with a soft shadow.
      const { color, width, spacing } = ctx.data;
      const size = width * 3.6;
      const random = ctx.random;
      const stones = alongCurve(ctx, size * 0.85 * spacing, ({ at, tangent }) => {
        const spot = beside(at, tangent, between(random, -0.3, 0.3) * size);
        return {
          name: pick(random, ["pebbleA", "pebbleB", "pebbleC"]),
          x: spot.x,
          y: spot.y,
          angle: between(random, 0, 360),
          size: size * between(random, 0.7, 1.15),
          color: jitterColor(color, random, 0.1),
        };
      });
      const shadow = size * 0.06;
      placeStamps(
        ctx,
        stones.map((stone) => ({ ...stone, x: stone.x + shadow, y: stone.y + shadow * 1.4, color: "#000000", opacity: 0.35 })),
      );
      placeStamps(ctx, stones);
    },
  },
  river: {
    label: "path.style.river",
    group: "nature",
    defaults: { color: "#3f86c4", width: 10, spacing: 1 },
    animatable: true,
    render(ctx) {
      // Soft banks, a deeper middle and a highlight that flows downstream when animated.
      const { color, width, spacing } = ctx.data;
      stroke(ctx, ctx.d, { "stroke-width": width * 2.4, opacity: 0.25 });
      stroke(ctx, ctx.d, { "stroke-width": width * 1.6, opacity: 0.5 });
      stroke(ctx, ctx.d, { "stroke-width": width, stroke: shade(color, -0.06) });
      const dash = width * 2.4 * spacing;
      const period = dash * 3;
      stroke(ctx, ctx.d, {
        "stroke-width": Math.max(1, width * 0.18),
        stroke: shade(color, 0.3),
        opacity: 0.8,
        "stroke-dasharray": `${dash} ${dash * 2}`,
        ...(ownMotion(ctx) ? { class: "table-path-anim table-path-anim--flow", style: `--dash-period: ${-period}px; animation-duration: ${(period / (width * 4) / motionSpeed(ctx)).toFixed(2)}s` } : {}),
      });
    },
  },
  vines: {
    label: "path.style.vines",
    group: "nature",
    defaults: { color: "#557f35", width: 5, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      const { color, width, spacing } = ctx.data;
      stroke(ctx, ctx.d, { "stroke-width": Math.max(1.5, width * 0.5), stroke: shade(color, -0.08) });
      const size = width * 2.8;
      const random = ctx.random;
      const stamps = alongCurve(ctx, size * 0.7 * spacing, ({ at, tangent, angle, index }) => {
        const side = index % 2 ? 1 : -1;
        if (index % 3 === 2) {
          // A thorn standing out of the stem.
          const spot = beside(at, tangent, side * size * 0.2);
          return { name: "thorn", x: spot.x, y: spot.y, angle: angle + side * 90, size: size * 0.45, color: shade(color, -0.12) };
        }
        const spot = beside(at, tangent, side * size * 0.38);
        return {
          name: "vineLeaf",
          x: spot.x,
          y: spot.y,
          angle: angle + side * between(random, 40, 70),
          size: size * between(random, 0.8, 1.05),
          color: jitterColor(color, random, 0.08, 10),
        };
      });
      placeStamps(ctx, stamps);
    },
  },
  // Blood and magic.
  blood: {
    label: "path.style.blood",
    group: "magic",
    defaults: { color: "#8f1d1d", width: 6, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      const { color, width, spacing } = ctx.data;
      const size = width * 3;
      const random = ctx.random;
      const stamps = alongCurve(ctx, size * 0.85 * spacing, ({ at, tangent, angle }) => {
        const roll = random();
        const spot = beside(at, tangent, between(random, -0.35, 0.35) * size);
        const shadeColor = jitterColor(color, random, 0.06);
        if (roll < 0.5) {
          return { name: "drop", x: spot.x, y: spot.y, angle: angle + between(random, -20, 20), size: size * between(random, 0.45, 0.8), color: shadeColor };
        }
        if (roll < 0.85) {
          return { name: "splat", x: spot.x, y: spot.y, angle: between(random, 0, 360), size: size * between(random, 0.8, 1.4), color: shadeColor };
        }
        return { name: "smear", x: spot.x, y: spot.y, angle: angle + between(random, -12, 12), size: size * between(random, 1.2, 1.8), color: shadeColor, opacity: 0.85 };
      });
      placeStamps(ctx, stamps);
    },
  },
  embers: {
    label: "path.style.embers",
    group: "magic",
    defaults: { color: "#ff8a3d", width: 5, spacing: 1 },
    animatable: true,
    stamped: true,
    render(ctx) {
      const { color, width, spacing } = ctx.data;
      const size = width * 2.2;
      const random = ctx.random;
      const animate = ownMotion(ctx);
      // A faint smouldering line under the sparks.
      stroke(ctx, ctx.d, { "stroke-width": width * 0.5, opacity: 0.3 });
      const stamps = alongCurve(ctx, size * 0.5 * spacing, ({ at, tangent, angle }) => {
        const spot = beside(at, tangent, between(random, -0.7, 0.7) * size);
        return {
          name: random() < 0.6 ? "ember" : "mote",
          x: spot.x,
          y: spot.y,
          angle: angle - 90 + between(random, -25, 25),
          size: size * between(random, 0.45, 1.05),
          color: jitterColor(color, random, 0.12, 14),
          opacity: between(random, 0.7, 1),
          ...(animate ? { animation: "flicker", delay: between(random, -3, 0), duration: between(random, 1.4, 2.6) / motionSpeed(ctx) } : {}),
        };
      });
      placeStamps(ctx, stamps);
    },
  },
  sparkles: {
    label: "path.style.sparkles",
    group: "magic",
    defaults: { color: "#b9a7ff", width: 5, spacing: 1 },
    animatable: true,
    stamped: true,
    render(ctx) {
      const { color, width, spacing } = ctx.data;
      const size = width * 2.4;
      const random = ctx.random;
      const animate = ownMotion(ctx);
      const stamps = alongCurve(ctx, size * 0.55 * spacing, ({ at, tangent }) => {
        const spot = beside(at, tangent, between(random, -0.9, 0.9) * size);
        const big = random() < 0.35;
        return {
          name: big ? "sparkle" : "mote",
          x: spot.x,
          y: spot.y,
          angle: random() < 0.5 ? 0 : 45,
          size: size * (big ? between(random, 0.8, 1.2) : between(random, 0.4, 0.8)),
          color: jitterColor(color, random, 0.12, 20),
          opacity: between(random, 0.65, 1),
          ...(animate ? { animation: "twinkle", delay: between(random, -4, 0), duration: between(random, 1.8, 3.6) / motionSpeed(ctx) } : {}),
        };
      });
      placeStamps(ctx, stamps);
    },
  },
  runes: {
    label: "path.style.runes",
    group: "magic",
    defaults: { color: "#7fd3ff", width: 5, spacing: 1 },
    animatable: true,
    stamped: true,
    render(ctx) {
      const { width, spacing } = ctx.data;
      const size = width * 3.2;
      const random = ctx.random;
      const animate = ownMotion(ctx);
      const glyphs = ["runeFehu", "runeAlgiz", "runeTiwaz", "runeIngwaz", "runeSowilo", "runeKenaz"];
      const group = layer(ctx, { class: "table-path-runes", color: ctx.data.color });
      const stamps = alongCurve(ctx, size * 1.35 * spacing, ({ at, angle, index }) => ({
        name: pick(random, glyphs),
        x: at.x,
        y: at.y,
        // Glyphs stand on the path like letters, and never upside down.
        angle: upright(angle - 90),
        size,
        // A glow that travels along the inscription.
        ...(animate ? { animation: "pulse", delay: (index * 0.25) / motionSpeed(ctx), duration: 3 / motionSpeed(ctx) } : {}),
      }));
      placeStamps(ctx, stamps, group);
    },
  },
  // Directional.
  chevrons: {
    label: "path.style.chevrons",
    group: "directional",
    defaults: { color: "#f2c14e", width: 5, spacing: 1 },
    animatable: true,
    stamped: true,
    render(ctx) {
      const { width, spacing } = ctx.data;
      const size = width * 3;
      const animate = ownMotion(ctx);
      const stamps = alongCurve(ctx, size * 0.8 * spacing, ({ at, angle, index }) => ({
        name: "chevron",
        x: at.x,
        y: at.y,
        angle,
        size,
        // A wave of light running in the direction of travel.
        ...(animate ? { animation: "wave", delay: (index * 0.12) / motionSpeed(ctx), duration: 1.6 / motionSpeed(ctx) } : {}),
      }));
      placeStamps(ctx, stamps);
    },
  },
  // Lines with character.
  string: {
    label: "path.style.string",
    group: "lines",
    defaults: { color: "#c0262d", width: 3, spacing: 1 },
    animatable: false,
    spaced: false,
    render(ctx) {
      // A detective's red string: a soft shadow, the thread and a pin at every node.
      const { color, width } = ctx.data;
      const shadow = layer(ctx, { transform: `translate(${width * 0.8} ${width * 1.4})`, opacity: 0.35 });
      stroke(ctx, ctx.d, { stroke: "#000000" }, shadow);
      stroke(ctx, ctx.d);
      const size = Math.max(14, width * 5.5);
      placeStamps(
        ctx,
        ctx.data.nodes.map((node) => ({ name: "pin", x: node.x, y: node.y, angle: 0, size, color: shade(color, -0.08) })),
      );
    },
  },
  rope: {
    label: "path.style.rope",
    group: "lines",
    defaults: { color: "#a57d4c", width: 8, spacing: 1 },
    animatable: false,
    spaced: false,
    render(ctx) {
      const { color, width } = ctx.data;
      stroke(ctx, ctx.d, { stroke: shade(color, -0.18), "stroke-width": width * 1.15 });
      stroke(ctx, ctx.d);
      // Slanted strands give the twist.
      const stamps = alongCurve(ctx, width * 0.62, ({ at, angle }) => ({
        name: "ropeTwist",
        x: at.x,
        y: at.y,
        angle: angle - 90,
        size: width * 1.25,
        color: shade(color, -0.2),
        opacity: 0.85,
      }));
      placeStamps(ctx, stamps);
    },
  },
  chain: {
    label: "path.style.chain",
    group: "lines",
    defaults: { color: "#9aa0a6", width: 5, spacing: 1 },
    animatable: false,
    stamped: true,
    spaced: false,
    render(ctx) {
      // Links alternate between face-on rings and edge-on bars.
      const { color, width } = ctx.data;
      const size = width * 2.8;
      const stamps = alongCurve(ctx, size * 0.6, ({ at, angle, index }) => ({
        name: index % 2 ? "linkBar" : "linkRing",
        x: at.x,
        y: at.y,
        angle,
        size,
        color: index % 2 ? shade(color, -0.12) : color,
      }));
      placeStamps(ctx, stamps);
    },
  },
  // Map.
  route: {
    label: "path.style.route",
    group: "map",
    defaults: { color: "#b5533a", width: 4, spacing: 1 },
    animatable: false,
    render(ctx) {
      // An old map's route: inked dashes and dots, pairs well with the cross marker.
      const { width, spacing } = ctx.data;
      const gap = width * 1.3 * spacing;
      strokeCurve(ctx, { "stroke-dasharray": `${width * 2.6 * spacing} ${gap} 0 ${gap}`, opacity: 0.9 });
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

/**
 * Prints alternating left and right of the curve.
 * @param {PathRenderContext} ctx
 * @param {string} name  a `STAMPS` key
 * @param {{size: number, step: number, side: number, wobble?: number, splay?: number,
 *   mirror?: boolean}} shape  size and step as multiples of the width, side of the size;
 *   `wobble` and `splay` in degrees; `mirror` flips the right prints (default true)
 */
function track(ctx, name, { size, step, side, wobble = 4, splay = 0, mirror = true }) {
  const { width, spacing } = ctx.data;
  const print = width * size;
  const random = ctx.random;
  const stamps = alongCurve(ctx, print * step * spacing, ({ at, tangent, angle, index }) => {
    const right = index % 2 === 1;
    const spot = beside(at, tangent, (right ? 1 : -1) * print * side);
    return {
      name,
      x: spot.x,
      y: spot.y,
      angle: angle + (right ? splay : -splay) + between(random, -wobble, wobble),
      size: print * between(random, 0.94, 1.04),
      mirror: mirror && right,
    };
  });
  placeStamps(ctx, stamps);
}

/**
 * An angle (degrees) turned half around when it would put a stamp's top below its bottom.
 * @param {number} angle
 */
function upright(angle) {
  const normalised = ((angle % 360) + 360) % 360;
  return normalised > 90 && normalised < 270 ? normalised - 180 : normalised;
}
