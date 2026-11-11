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

import { alongCurve, beside, between, jaggedLine, jitterColor, layer, offsetLine, pick, placeStamps, shade, stroke } from "./pathDecor.js";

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
 * @property {HTMLElement} [html]  an HTML layer over `group` in the same px, for parts whose
 *   motion must run on the compositor (`pathMotions.extras`); without it they go into `group`
 */

/**
 * @typedef {"lines" | "tracks" | "nature" | "magic" | "directional" | "map" | "sea"} PathStyleGroup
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
  // More lines.
  stitches: {
    label: "path.style.stitches",
    group: "lines",
    defaults: { color: "#d8c9a8", width: 4, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      // A sewn-up cut: the seam as a dark line, cross stitches of thread over it.
      const { color, width, spacing } = ctx.data;
      stroke(ctx, ctx.d, { stroke: shade(color, -0.5), "stroke-width": Math.max(1, width * 0.45), opacity: 0.85 });
      const size = width * 3;
      const random = ctx.random;
      const stitches = alongCurve(ctx, size * 0.85 * spacing, ({ at, angle }) => ({
        name: "crossStitch",
        x: at.x,
        y: at.y,
        angle: angle + between(random, -6, 6),
        size: size * between(random, 0.92, 1.05),
        color: jitterColor(color, random, 0.05),
      }));
      const shadow = width * 0.18;
      placeStamps(
        ctx,
        stitches.map((stitch) => ({ ...stitch, x: stitch.x + shadow, y: stitch.y + shadow, color: "#000000", opacity: 0.4 })),
      );
      placeStamps(ctx, stitches);
    },
  },
  barbed: {
    label: "path.style.barbed",
    group: "lines",
    defaults: { color: "#8d949b", width: 4, spacing: 1 },
    animatable: false,
    render(ctx) {
      // Two wires twisted round each other (offsets in opposite phase), barbs at intervals.
      const { color, width, spacing } = ctx.data;
      const step = Math.max(width * 0.8, ctx.sampler.length / 2000);
      const twist = step * 3;
      const amplitude = width * 0.32;
      for (const [phase, tone] of [[0, -0.2], [Math.PI, 0.05]]) {
        const d = offsetLine(ctx, step, (distance) => Math.sin((distance / twist) * Math.PI + phase) * amplitude);
        stroke(ctx, d, { stroke: shade(color, tone), "stroke-width": Math.max(1, width * 0.34) });
      }
      const random = ctx.random;
      const barbs = alongCurve(ctx, width * 7 * spacing, ({ at, angle }) => ({
        name: "barb",
        x: at.x,
        y: at.y,
        angle: angle + between(random, -25, 25),
        size: width * 3.8,
        color: shade(color, 0.08),
      }));
      placeStamps(ctx, barbs);
    },
  },
  // More tracks.
  wagon: {
    label: "path.style.wagon",
    group: "tracks",
    defaults: { color: "#6f5640", width: 6, spacing: 1 },
    animatable: false,
    render(ctx) {
      // Two wheel ruts, each with a ridge of thrown-up earth, and the horse's hooves between.
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      const gauge = width * 2.2;
      const step = Math.max(width, ctx.sampler.length / 1500);
      for (const side of [-1, 1]) {
        const wobble = between(random, 0, 100);
        const rut = (/** @type {number} */ distance) => side * gauge + Math.sin(distance / (width * 9) + wobble) * width * 0.15;
        const ridge = offsetLine(ctx, step, (distance) => rut(distance) + side * width * 0.5);
        stroke(ctx, ridge, { stroke: shade(color, 0.2), "stroke-width": Math.max(1, width * 0.3), opacity: 0.55 });
        stroke(ctx, offsetLine(ctx, step, rut), { "stroke-width": Math.max(1.5, width * 0.62), opacity: 0.9 });
      }
      const print = width * 1.6;
      const prints = alongCurve(ctx, print * 2.2 * spacing, ({ at, tangent, angle, index }) => {
        const spot = beside(at, tangent, (index % 2 ? 1 : -1) * width * 0.45);
        return {
          name: "hoof",
          x: spot.x,
          y: spot.y,
          angle: angle + between(random, -8, 8),
          size: print * between(random, 0.9, 1.05),
          color: shade(color, -0.05),
          opacity: 0.7,
        };
      });
      placeStamps(ctx, prints);
    },
  },
  // More nature.
  lava: {
    label: "path.style.lava",
    group: "nature",
    defaults: { color: "#ff6a1a", width: 10, spacing: 1 },
    animatable: true,
    render(ctx) {
      // Heat haze, a black crust at the banks, the glowing flow and its white-hot heart, with
      // bright streaks that flow downstream (own motion) and plates of crust drifting on it.
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      stroke(ctx, ctx.d, { stroke: shade(color, 0.1), "stroke-width": width * 3, opacity: 0.22 });
      stroke(ctx, ctx.d, { stroke: "#1e1410", "stroke-width": width * 1.9 });
      stroke(ctx, ctx.d, { stroke: shade(color, -0.12), "stroke-width": width * 1.3 });
      stroke(ctx, ctx.d, { stroke: shade(color, 0.2), "stroke-width": width * 0.6, opacity: 0.9 });
      const dash = width * 1.8 * spacing;
      const period = dash * 3.5;
      stroke(ctx, ctx.d, {
        stroke: "#fff1b0",
        "stroke-width": Math.max(1, width * 0.22),
        opacity: 0.75,
        "stroke-dasharray": `${dash} ${period - dash}`,
        ...(ownMotion(ctx)
          ? { class: "table-path-anim table-path-anim--flow", style: `--dash-period: ${-period}px; animation-duration: ${(period / (width * 1.5) / motionSpeed(ctx)).toFixed(2)}s` }
          : {}),
      });
      // Few enough that the animated flow stays cheap: each frame redraws the whole path.
      const plates = alongCurve(ctx, width * 2.6 * spacing, ({ at, tangent }) => {
        if (random() < 0.3) return null;
        // Most plates have cooled at the banks, a few drift in the middle.
        const bank = random() < 0.7;
        const spot = beside(at, tangent, (random() < 0.5 ? -1 : 1) * (bank ? between(random, 0.5, 0.7) : between(random, 0, 0.3)) * width);
        return {
          name: pick(random, ["pebbleA", "pebbleB", "pebbleC"]),
          x: spot.x,
          y: spot.y,
          angle: between(random, 0, 360),
          size: width * (bank ? 2.2 : 1.4) * between(random, 0.6, 1.1),
          color: "#2a1c15",
          opacity: between(random, 0.75, 0.95),
        };
      });
      placeStamps(ctx, plates);
    },
  },
  ice: {
    label: "path.style.ice",
    group: "nature",
    defaults: { color: "#9fd8f5", width: 6, spacing: 1 },
    animatable: true,
    render(ctx) {
      // A band of frozen ground, a jagged crack down its middle with short spurs, and rime
      // crystals beside it that glint (own motion).
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      const animate = ownMotion(ctx);
      stroke(ctx, ctx.d, { "stroke-width": width * 2.2, opacity: 0.22 });
      stroke(ctx, ctx.d, { stroke: shade(color, 0.15), "stroke-width": width * 1.1, opacity: 0.55 });
      const crack = shade(color, -0.45);
      stroke(ctx, jaggedLine(ctx, random, width * 1.1, width * 0.35), {
        stroke: crack,
        "stroke-width": Math.max(1, width * 0.22),
        "stroke-linejoin": "miter",
      });
      /** @type {string[]} */
      const spurs = [];
      alongCurve(ctx, width * 2.6 * spacing, ({ at, tangent }) => {
        spurs.push(spur(at, Math.atan2(tangent.y, tangent.x) + (random() < 0.5 ? -1 : 1) * between(random, 0.9, 1.6), width * between(random, 0.7, 1.5), random));
        return null;
      });
      stroke(ctx, spurs.join(""), { stroke: crack, "stroke-width": Math.max(0.8, width * 0.14), "stroke-linejoin": "miter", opacity: 0.85 });
      const crystals = alongCurve(ctx, width * 3.2 * spacing, ({ at, tangent }) => {
        const spot = beside(at, tangent, (random() < 0.5 ? -1 : 1) * between(random, 0.7, 1.3) * width);
        return {
          name: "iceCrystal",
          x: spot.x,
          y: spot.y,
          angle: between(random, 0, 60),
          size: width * between(random, 0.9, 1.5),
          color: shade(color, 0.3),
          opacity: between(random, 0.7, 0.95),
          ...(animate ? { animation: "twinkle", delay: between(random, -4, 0), duration: between(random, 2.6, 4.4) / motionSpeed(ctx) } : {}),
        };
      });
      placeStamps(ctx, crystals);
    },
  },
  // More magic.
  lightning: {
    label: "path.style.lightning",
    group: "magic",
    defaults: { color: "#8fd3ff", width: 4, spacing: 1 },
    animatable: true,
    render(ctx) {
      // A jagged bolt with forks: a wide glow, the bolt and a white-hot core. Its own motion
      // crackles: a second bolt takes over now and then (never more than about two changes
      // a second, whatever the speed).
      const { width, spacing } = ctx.data;
      const random = ctx.random;
      const animate = ownMotion(ctx);
      const duration = Math.max(1.6, 2.4 / motionSpeed(ctx)).toFixed(2);
      /** @param {Record<string, string | number>} attributes */
      const bolt = (attributes) => {
        const group = layer(ctx, attributes);
        /** @type {string[]} */
        const forks = [];
        alongCurve(ctx, width * 8 * spacing, ({ at, tangent }) => {
          if (random() < 0.4) return null;
          forks.push(spur(at, Math.atan2(tangent.y, tangent.x) + (random() < 0.5 ? -1 : 1) * between(random, 0.5, 0.9), width * between(random, 1.6, 3), random));
          return null;
        });
        const d = jaggedLine(ctx, random, width * 2.4 * spacing, width * 1.3) + forks.join("");
        const sharp = { "stroke-linejoin": "miter" };
        stroke(ctx, d, { "stroke-width": width * 3.6, opacity: 0.08 }, group);
        stroke(ctx, d, { "stroke-width": width * 2, opacity: 0.16 }, group);
        // A thin dark edge, lost on the dark table but keeping the bolt clear on light maps.
        stroke(ctx, d, { ...sharp, stroke: "#000000", "stroke-width": width * 1.3, opacity: 0.3 }, group);
        stroke(ctx, d, { ...sharp, "stroke-width": width * 0.9 }, group);
        stroke(ctx, d, { ...sharp, stroke: "#ffffff", "stroke-width": Math.max(1, width * 0.32) }, group);
      };
      bolt(animate ? { class: "table-path-anim table-path-anim--crackle", style: `animation-duration: ${duration}s` } : {});
      if (animate) bolt({ class: "table-path-anim table-path-anim--crackle-alt", style: `animation-duration: ${duration}s` });
    },
  },
  constellation: {
    label: "path.style.constellation",
    group: "magic",
    defaults: { color: "#cfe0ff", width: 4, spacing: 1 },
    animatable: true,
    stamped: true,
    render(ctx) {
      // Stars either side of the curve, joined in order by fine dashed lines like a star
      // chart, and a dust of faint ones; the stars twinkle (own motion).
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      const animate = ownMotion(ctx);
      const size = width * 3;
      const stars = alongCurve(ctx, size * 1.6 * spacing, ({ at, tangent }) => {
        const spot = beside(at, tangent, between(random, -0.6, 0.6) * size);
        const bright = random() < 0.4;
        return {
          name: "star",
          x: spot.x,
          y: spot.y,
          angle: between(random, -15, 15),
          size: size * (bright ? between(random, 0.9, 1.25) : between(random, 0.45, 0.7)),
          color: jitterColor(color, random, 0.06, 12),
          ...(animate ? { animation: "twinkle", delay: between(random, -4, 0), duration: between(random, 2.4, 4.2) / motionSpeed(ctx) } : {}),
        };
      });
      const chart = stars.map((star, index) => `${index ? "L" : "M"}${star.x.toFixed(1)} ${star.y.toFixed(1)}`).join("");
      const dashes = { "stroke-dasharray": `${width * 1.2} ${width * 0.8}` };
      // A thin dark line under the chart's dashes: lost on the dark table, it keeps them on light maps.
      stroke(ctx, chart, { ...dashes, stroke: "#000000", "stroke-width": Math.max(1.4, width * 0.34), opacity: 0.3 });
      stroke(ctx, chart, { ...dashes, "stroke-width": Math.max(0.8, width * 0.18), opacity: 0.65 });
      const dust = alongCurve(ctx, size * 0.5 * spacing, ({ at, tangent }) => {
        if (random() < 0.5) return null;
        const spot = beside(at, tangent, between(random, -1.1, 1.1) * size);
        return { name: "dot", x: spot.x, y: spot.y, angle: 0, size: width * between(random, 0.25, 0.5), opacity: between(random, 0.3, 0.6) };
      });
      placeStamps(ctx, dust, ctx.group, { still: true });
      // Under each star a soft dark disc and a dark star a little larger than it, an outline
      // that keeps pale stars clear on light maps without showing on the dark table.
      placeStamps(
        ctx,
        stars.flatMap((star) => [
          { name: "dot", x: star.x, y: star.y, angle: 0, size: star.size * 1.9, color: "#000000", opacity: 0.12 },
          { name: "star", x: star.x, y: star.y, angle: star.angle, size: star.size * 1.3, color: "#1d2433", opacity: 0.55 },
        ]),
        ctx.group,
        { still: true },
      );
      placeStamps(ctx, stars, layer(ctx, { class: "table-path-runes", color }));
    },
  },
  tentacles: {
    label: "path.style.tentacles",
    group: "magic",
    defaults: { color: "#6b3f7a", width: 6, spacing: 1 },
    animatable: true,
    stamped: true,
    render(ctx) {
      // A dark slick along the path with tentacles reaching out of it to either side; they
      // sway (own motion).
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      const animate = ownMotion(ctx);
      const size = width * 4.6;
      stroke(ctx, ctx.d, { stroke: shade(color, -0.32), "stroke-width": width * 1.6, opacity: 0.75 });
      const stamps = alongCurve(ctx, size * 0.5 * spacing, ({ at, tangent, angle, index }) => {
        const side = index % 2 ? 1 : -1;
        const scale = between(random, 0.75, 1.15);
        // The stamp's base is at the bottom of its box: put the box beside the path, so the
        // tentacle grows out of it.
        const spot = beside(at, tangent, side * size * scale * 0.32);
        return {
          name: "tentacle",
          x: spot.x,
          y: spot.y,
          angle: angle + side * between(random, 60, 100),
          size: size * scale,
          mirror: side < 0,
          color: jitterColor(color, random, 0.08, 10),
          ...(animate ? { animation: "sway", delay: between(random, -3, 0), duration: between(random, 2.2, 3.4) / motionSpeed(ctx) } : {}),
        };
      });
      placeStamps(ctx, stamps);
    },
  },
  // More directions.
  railway: {
    label: "path.style.railway",
    group: "directional",
    defaults: { color: "#9aa3ab", width: 5, spacing: 1 },
    animatable: false,
    render(ctx) {
      // A ballast bed, wooden sleepers, then the two rails with a bright running surface.
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      stroke(ctx, ctx.d, { stroke: "#000000", "stroke-width": width * 3.2, opacity: 0.16 });
      const sleepers = alongCurve(ctx, width * 1.25 * spacing, ({ at, angle }) => ({
        name: "tie",
        x: at.x,
        y: at.y,
        angle: angle + between(random, -3, 3),
        size: width * 3,
        color: jitterColor("#6b4a33", random, 0.06, 6),
      }));
      placeStamps(ctx, sleepers);
      const step = Math.max(width * 0.8, ctx.sampler.length / 2000);
      for (const side of [-1, 1]) {
        const rail = offsetLine(ctx, step, () => side * width * 0.85);
        stroke(ctx, rail, { stroke: shade(color, -0.28), "stroke-width": Math.max(1.2, width * 0.42) });
        stroke(ctx, rail, { "stroke-width": Math.max(0.8, width * 0.18) });
      }
    },
  },
  torches: {
    label: "path.style.torches",
    group: "directional",
    defaults: { color: "#ffb347", width: 5, spacing: 1 },
    animatable: true,
    render(ctx) {
      // A dark, worn way with torches on alternate sides, each in a pool of its light; flames
      // and light flicker (own motion).
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      const animate = ownMotion(ctx);
      const speed = motionSpeed(ctx);
      stroke(ctx, ctx.d, { stroke: "#000000", "stroke-width": width * 1.6, opacity: 0.25 });
      stroke(ctx, ctx.d, { stroke: shade(color, -0.3), "stroke-width": width * 0.5, opacity: 0.6, "stroke-dasharray": `${width * 1.4} ${width}` });
      /** @type {{x: number, y: number}[]} */
      const spots = [];
      alongCurve(ctx, width * 11 * spacing, ({ at, tangent, index }) => {
        spots.push(beside(at, tangent, (index % 2 ? 1 : -1) * width * 1.6));
        return null;
      });
      const glow = `${ctx.id}-torchlight`;
      const gradient = svg(svg(ctx.group, "defs"), "radialGradient", { id: glow });
      svg(gradient, "stop", { offset: 0, "stop-color": color, "stop-opacity": 0.55 });
      svg(gradient, "stop", { offset: 0.45, "stop-color": color, "stop-opacity": 0.18 });
      svg(gradient, "stop", { offset: 1, "stop-color": color, "stop-opacity": 0 });
      const light = layer(ctx);
      spots.forEach((spot, index) =>
        svg(light, "circle", {
          cx: spot.x.toFixed(1),
          cy: spot.y.toFixed(1),
          r: width * 5,
          fill: `url(#${glow})`,
          ...(animate
            ? { class: "table-path-anim table-path-anim--pulse", style: `animation-delay: ${(-((index * 0.618) % 1) * 2).toFixed(2)}s; animation-duration: ${(2.2 / speed).toFixed(2)}s` }
            : {}),
        }),
      );
      const size = width * 2.2;
      placeStamps(ctx, spots.map((spot) => ({ name: "torch", x: spot.x, y: spot.y + size * 0.25, angle: 0, size, color: "#4a3626" })));
      placeStamps(
        ctx,
        spots.map((spot, index) => ({
          name: "ember",
          x: spot.x,
          y: spot.y - size * 0.22,
          angle: 0,
          size: size * 0.8,
          color: shade(color, 0.12),
          ...(animate ? { animation: "flicker", delay: -((index * 0.618) % 1) * 1.2, duration: between(random, 0.9, 1.4) / speed } : {}),
        })),
      );
    },
  },
  // At sea.
  wake: {
    label: "path.style.wake",
    group: "sea",
    defaults: { color: "#e6f3f5", width: 6, spacing: 1 },
    animatable: true,
    render(ctx) {
      // A ship's wake: churned water behind it, foam lines spreading in a V towards the start
      // (where the ship has been) and flecks of foam in between; the churn flows when animated.
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      const length = Math.max(1, ctx.sampler.length);
      const spread = (/** @type {number} */ distance) => width * (0.5 + 2.8 * Math.max(0, 1 - distance / length) ** 0.8);
      const step = Math.max(width * 0.8, length / 600);
      stroke(ctx, ctx.d, { stroke: "#2f7f8c", "stroke-width": width * 2.6, opacity: 0.22 });
      for (const side of [-1, 1]) {
        const line = offsetLine(ctx, step, (distance) => side * spread(distance));
        stroke(ctx, line, { "stroke-width": width * 0.9, opacity: 0.18 });
        stroke(ctx, line, { "stroke-width": Math.max(1, width * 0.32), opacity: 0.8 });
      }
      const flecks = layer(ctx, { fill: color });
      alongCurve(ctx, width * 1.1 * spacing, ({ at, tangent, distance }) => {
        const reach = spread(distance) * 0.85;
        for (let fleck = 0; fleck < 2; fleck++) {
          const spot = beside(at, tangent, between(random, -reach, reach));
          svg(flecks, "circle", { cx: spot.x.toFixed(1), cy: spot.y.toFixed(1), r: (width * between(random, 0.1, 0.24)).toFixed(2), opacity: between(random, 0.35, 0.8).toFixed(2) });
        }
        return null;
      });
      const dash = width * 1.6 * spacing;
      const period = dash * 2.6;
      stroke(ctx, ctx.d, {
        "stroke-width": Math.max(1.5, width * 0.55),
        opacity: 0.7,
        "stroke-dasharray": `${dash.toFixed(1)} ${(period - dash).toFixed(1)}`,
        ...(ownMotion(ctx) ? { class: "table-path-anim table-path-anim--flow", style: `--dash-period: ${(period).toFixed(1)}px; animation-duration: ${(period / (width * 3) / motionSpeed(ctx)).toFixed(2)}s` } : {}),
      });
    },
  },
  pegleg: {
    label: "path.style.pegleg",
    group: "sea",
    defaults: { color: "#8b6b4a", width: 6, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      // A boot's sole and heel, then the round print of a wooden leg, in turns.
      const { width, spacing } = ctx.data;
      const print = width * 4;
      const random = ctx.random;
      const stamps = alongCurve(ctx, print * 0.95 * spacing, ({ at, tangent, angle, index }) => {
        const peg = index % 2 === 1;
        const spot = beside(at, tangent, (peg ? 1 : -1) * print * 0.3);
        return peg
          ? { name: "peg", x: spot.x, y: spot.y, angle, size: print * 1.05 }
          : { name: "shoe", x: spot.x, y: spot.y, angle: angle + between(random, -4, 4), size: print * between(random, 1.06, 1.14) };
      });
      placeStamps(ctx, stamps);
    },
  },
  rhumbline: {
    label: "path.style.rhumbline",
    group: "sea",
    defaults: { color: "#8c3b2c", width: 2, spacing: 1 },
    animatable: false,
    render(ctx) {
      // A chart's bearing line: a fine ink line with a tick across it every few lengths and a
      // small star at every fifth.
      const { color, width, spacing } = ctx.data;
      strokeCurve(ctx, { "stroke-width": Math.max(1, width * 0.7), opacity: 0.9 });
      let ticks = "";
      /** @type {import("./pathDecor.js").Stamp[]} */
      const stars = [];
      alongCurve(ctx, width * 12 * spacing, ({ at, tangent, angle, index }) => {
        const reach = width * (index % 5 === 0 ? 2.6 : 1.6);
        const a = beside(at, tangent, -reach);
        const b = beside(at, tangent, reach);
        ticks += `M${a.x.toFixed(1)} ${a.y.toFixed(1)}L${b.x.toFixed(1)} ${b.y.toFixed(1)}`;
        if (index % 5 === 0) stars.push({ name: "star", x: at.x, y: at.y, angle: angle - 90, size: width * 5.5, color: shade(color, -0.05) });
        return null;
      });
      if (ticks) stroke(ctx, ticks, { "stroke-width": Math.max(0.8, width * 0.5), "stroke-linecap": "butt" });
      placeStamps(ctx, stars);
    },
  },
  current: {
    label: "path.style.current",
    group: "sea",
    defaults: { color: "#3fa7b5", width: 6, spacing: 1 },
    animatable: true,
    stamped: true,
    render(ctx) {
      // A sea current: a pale band of moving water with wavy arrows drifting along it; its
      // streaks flow when animated.
      const { color, width, spacing } = ctx.data;
      stroke(ctx, ctx.d, { "stroke-width": width * 3, opacity: 0.16 });
      const dash = width * 2 * spacing;
      const period = dash * 3;
      for (const side of [-1, 1]) {
        stroke(ctx, offsetLine(ctx, Math.max(width, ctx.sampler.length / 600), () => side * width * 1.1), {
          "stroke-width": Math.max(1, width * 0.18),
          stroke: shade(color, 0.25),
          opacity: 0.55,
          "stroke-dasharray": `${dash.toFixed(1)} ${(period - dash).toFixed(1)}`,
          ...(ownMotion(ctx) ? { class: "table-path-anim table-path-anim--flow", style: `--dash-period: ${(-period).toFixed(1)}px; animation-duration: ${(period / (width * 4) / motionSpeed(ctx)).toFixed(2)}s` } : {}),
        });
      }
      const stamps = alongCurve(ctx, width * 4.5 * spacing, ({ at, angle }) => ({ name: "currentArrow", x: at.x, y: at.y, angle, size: width * 3, color: shade(color, -0.08) }));
      placeStamps(ctx, stamps);
    },
  },
  kelp: {
    label: "path.style.kelp",
    group: "sea",
    defaults: { color: "#6f8a3c", width: 5, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      // A kelp bed along the sea floor: fronds rising to either side in olive and brown greens.
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      stroke(ctx, ctx.d, { stroke: shade(color, -0.25), "stroke-width": Math.max(1, width * 0.3), opacity: 0.5 });
      const stamps = alongCurve(ctx, width * 1.7 * spacing, ({ at, tangent, angle, index }) => {
        const side = index % 2 ? 1 : -1;
        const size = width * between(random, 3.4, 5);
        // Rooted on the curve and leaning out to its side, bent forward by the current: the
        // stamp's top turns from along the curve towards its side.
        const turned = angle + side * between(random, 30, 62);
        const up = ((turned - 90) * Math.PI) / 180;
        const base = beside(at, tangent, side * width * 0.2);
        return {
          name: "kelp",
          x: base.x + Math.cos(up) * size * 0.45,
          y: base.y + Math.sin(up) * size * 0.45,
          angle: turned,
          size,
          color: jitterColor(color, random, 0.08, 14),
          mirror: side > 0,
        };
      });
      placeStamps(ctx, stamps);
    },
  },
  net: {
    label: "path.style.net",
    group: "sea",
    defaults: { color: "#d2c29a", width: 10, spacing: 1 },
    animatable: false,
    render(ctx) {
      // A fishing net laid out along the way: two head ropes, the mesh between them knotted where
      // it crosses, and cork floats on one rope.
      const { color, width, spacing } = ctx.data;
      const half = width / 2;
      const mesh = Math.max(3, width * 0.55 * spacing);
      const zig = (/** @type {number} */ flip) => offsetLine(ctx, mesh, (_distance, index) => (index % 2 ? flip : -flip) * half);
      stroke(ctx, `${zig(1)}${zig(-1)}`, { "stroke-width": Math.max(0.6, width * 0.07), opacity: 0.85 });
      const ropes = offsetLine(ctx, Math.max(mesh, ctx.sampler.length / 600), () => -half) + offsetLine(ctx, Math.max(mesh, ctx.sampler.length / 600), () => half);
      stroke(ctx, ropes, { stroke: shade(color, -0.22), "stroke-width": Math.max(1.2, width * 0.18) });
      const knots = layer(ctx, { fill: shade(color, -0.12) });
      alongCurve(ctx, mesh / 2, ({ at, tangent, index }) => {
        // The crossings lie halfway between the zigzags' corners, on the middle line.
        const spot = index % 2 ? at : beside(at, tangent, (index / 2) % 2 ? half : -half);
        svg(knots, "circle", { cx: spot.x.toFixed(1), cy: spot.y.toFixed(1), r: Math.max(0.6, width * 0.07).toFixed(2) });
        return null;
      });
      const floats = alongCurve(ctx, width * 4 * spacing, ({ at, tangent, angle }) => {
        const spot = beside(at, tangent, -half);
        return { name: "linkRing", x: spot.x, y: spot.y, angle, size: width * 0.9, color: "#b5562c" };
      });
      placeStamps(ctx, floats);
    },
  },
  shipsroute: {
    label: "path.style.shipsroute",
    group: "sea",
    defaults: { color: "#5b4a36", width: 3, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      // A sea route on a chart: a dashed line and a little ship sailing along it every so often.
      const { color, width, spacing } = ctx.data;
      strokeCurve(ctx, { "stroke-width": Math.max(1, width * 0.6), "stroke-linecap": "butt", "stroke-dasharray": `${width * 2.2} ${width * 1.6}`, opacity: 0.85 });
      // The ships stand upright, as on a chart, their bows towards where the route goes on.
      const size = width * 8;
      const stamps = alongCurve(ctx, width * 18 * spacing, ({ at, tangent }) => ({ name: "ship", x: at.x, y: at.y - size * 0.3, angle: 0, size, mirror: tangent.x < 0, color: shade(color, -0.04) }));
      placeStamps(ctx, stamps);
    },
  },
};

/** The groups in picker order. */
export const PATH_STYLE_GROUPS = /** @type {PathStyleGroup[]} */ (["lines", "tracks", "nature", "magic", "directional", "map", "sea"]);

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
 * Path data for a short jagged spur from `at` in the direction `angle` (radians): a crack's
 * side branch or a lightning fork.
 * @param {{x: number, y: number}} at
 * @param {number} angle
 * @param {number} reach  px
 * @param {() => number} random
 */
function spur(at, angle, reach, random) {
  let { x, y } = at;
  let d = `M${x.toFixed(1)} ${y.toFixed(1)}`;
  for (let segment = 0; segment < 3; segment++) {
    const turn = angle + between(random, -0.6, 0.6);
    x += (Math.cos(turn) * reach) / 3;
    y += (Math.sin(turn) * reach) / 3;
    d += `L${x.toFixed(1)} ${y.toFixed(1)}`;
  }
  return d;
}

/**
 * An angle (degrees) turned half around when it would put a stamp's top below its bottom.
 * @param {number} angle
 */
function upright(angle) {
  const normalised = ((angle % 360) + 360) % 360;
  return normalised > 90 && normalised < 270 ? normalised - 180 : normalised;
}
