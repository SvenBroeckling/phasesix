// @ts-check
/**
 * The pack's path styles, motions and end markers. The core's path renderer draws them like the
 * bundled ones, with the helpers of `paths.decor`; the stamps are `pathStamps.js`'s, the motions'
 * CSS is in `dystopia-b.css` (`table-path-anim--dp-*`). A style's own animation is the core's flow.
 */

import { paths } from "@taflor/api";

import { STAMPS } from "./pathStamps.js";

const { alongCurve, appendSvg, beside, between, glintColor, jaggedLine, motionSpeed, offsetLine, ownMotion, play, shade, stroke, synced } =
  paths.decor;

/** @typedef {import("@taflor/api").PathRenderContext} PathRenderContext */
/** @typedef {Omit<import("@taflor/api").Stamp, "shape">} Stamp  a stamp by its name in `STAMPS` */

/** @param {number} value @param {number} min @param {number} max */
function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

/** @param {number} value @param {number} [digits] */
function fixed(value, digits = 1) {
  return Number(value.toFixed(digits));
}

/**
 * Place the pack's stamps with their artwork.
 * @param {PathRenderContext} ctx
 * @param {Stamp[]} stamps
 * @param {Element} [parent]
 * @param {{still?: boolean}} [options]
 */
function placeStamps(ctx, stamps, parent, options) {
  paths.decor.placeStamps(ctx, stamps.map((stamp) => ({ ...stamp, shape: STAMPS[stamp.name] })), parent, options);
}

/** A step for lines beside the curve: fine enough for its bends. @param {PathRenderContext} ctx */
function fine(ctx) {
  return Math.max(ctx.data.width * 0.8, ctx.sampler.length / 600);
}

/**
 * The attributes that let a dashed line run along the path while the style's own motion is on.
 * @param {PathRenderContext} ctx
 * @param {number} period  px, one dash and its gap
 * @param {number} pace  px a second
 * @returns {Record<string, string>}
 */
function flowing(ctx, period, pace) {
  if (!ownMotion(ctx)) return {};
  return {
    class: "table-path-anim table-path-anim--flow",
    style: `--dash-period: ${fixed(-period)}px; animation-duration: ${fixed(period / pace / motionSpeed(ctx), 2)}s`,
  };
}

/** @type {Record<string, Omit<import("@taflor/api").PathStyle, "label" | "group">>} */
export const PATH_STYLES = {
  neonline: {
    defaults: { color: "#ff2fb4", width: 5, spacing: 1 },
    animatable: true,
    render(ctx) {
      // A run of neon tubes: each a glow, coloured glass and white gas, with dark electrodes where
      // one tube ends and the next begins. Animated, brighter gas runs through them.
      const { color, width, spacing } = ctx.data;
      const tube = width * 15 * spacing;
      const gap = width * 1.5;
      const dash = `${fixed(tube - gap)} ${fixed(gap)}`;
      stroke(ctx, ctx.d, { "stroke-width": width * 4.6, opacity: 0.13 });
      stroke(ctx, ctx.d, { "stroke-width": width * 2.6, opacity: 0.24 });
      stroke(ctx, ctx.d, { stroke: "#1b1826", "stroke-width": width * 0.7, "stroke-linecap": "butt" });
      stroke(ctx, ctx.d, { "stroke-linecap": "butt", "stroke-dasharray": dash });
      stroke(ctx, ctx.d, { stroke: "#ffffff", "stroke-width": Math.max(0.8, width * 0.34), "stroke-linecap": "butt", "stroke-dasharray": dash, opacity: 0.92 });
      if (!ownMotion(ctx)) return;
      const period = tube * 2;
      stroke(ctx, ctx.d, {
        stroke: glintColor(color),
        "stroke-width": width * 1.3,
        opacity: 0.8,
        "stroke-dasharray": `${fixed(width * 4)} ${fixed(period - width * 4)}`,
        ...flowing(ctx, period, width * 14),
      });
    },
  },
  cable: {
    defaults: { color: "#19c3d6", width: 7, spacing: 1 },
    animatable: false,
    render(ctx) {
      // A loom of three cables lying over each other, two black and one in the path's colour, held
      // down by clips.
      const { color, width, spacing } = ctx.data;
      const sway = width * 9;
      const strand = width * 0.46;
      const strands = [
        { shift: 0, tone: "#262a31" },
        { shift: 2.1, tone: color },
        { shift: 4.2, tone: "#3a3f48" },
      ].map(({ shift, tone }) => ({
        tone,
        d: offsetLine(ctx, fine(ctx), (distance) => Math.sin(distance / sway + shift) * width * 0.52),
      }));
      stroke(ctx, strands.map(({ d }) => d).join(""), { stroke: "#000000", "stroke-width": strand + width * 0.5, opacity: 0.28 });
      for (const { d, tone } of strands) {
        stroke(ctx, d, { stroke: shade(tone, -0.2), "stroke-width": strand + Math.max(1, width * 0.12) });
        stroke(ctx, d, { stroke: tone, "stroke-width": strand });
        stroke(ctx, d, { stroke: "#ffffff", "stroke-width": Math.max(0.5, strand * 0.2), opacity: 0.3 });
      }
      placeStamps(ctx, alongCurve(ctx, width * 14 * spacing, ({ at, angle }) => ({ name: "clip", x: at.x, y: at.y, angle, size: width * 3.1, color: "#9aa3af" })));
    },
  },
  cordon: {
    defaults: { color: "#f6c500", width: 9, spacing: 1 },
    animatable: false,
    render(ctx) {
      // Barrier tape from post to post: slanted black bars on the path's colour, the tape's edge lit.
      const { color, width, spacing } = ctx.data;
      stroke(ctx, ctx.d, { stroke: "#000000", "stroke-width": width * 1.35, "stroke-linecap": "butt", opacity: 0.25 });
      stroke(ctx, ctx.d, { "stroke-linecap": "butt" });
      const half = width / 2;
      const bar = width * 0.62;
      let bars = "";
      alongCurve(ctx, width * 1.5, ({ at, tangent }) => {
        // A parallelogram leaning forward.
        const near = beside(at, tangent, -half);
        const far = beside(at, tangent, half);
        const corner = (/** @type {{x: number, y: number}} */ point, /** @type {number} */ along) =>
          `${fixed(point.x + tangent.x * along)} ${fixed(point.y + tangent.y * along)}`;
        bars += `M${corner(near, bar * 0.3)}L${corner(near, bar * 1.3)}L${corner(far, bar * 0.3)}L${corner(far, -bar * 0.7)}z`;
        return null;
      });
      if (bars) appendSvg(ctx.group, "path", { d: bars, fill: "#17160f" });
      stroke(ctx, offsetLine(ctx, fine(ctx), () => -half), { stroke: shade(color, 0.3), "stroke-width": Math.max(0.6, width * 0.09), opacity: 0.8 });
      const posts = alongCurve(ctx, width * 16 * spacing, ({ at }) => [
        { name: "post", x: at.x + width * 0.14, y: at.y + width * 0.2, angle: 0, size: width * 2.5, color: "#000000", opacity: 0.35 },
        { name: "post", x: at.x, y: at.y, angle: 0, size: width * 2.4, color: "#d8492b" },
      ]);
      placeStamps(ctx, posts, undefined, { still: true });
    },
  },
  glowprints: {
    defaults: { color: "#43ffae", width: 6, spacing: 1 },
    animatable: false,
    stamped: true,
    render(ctx) {
      // The soles of work boots in something that glows: the light round each print, a dark rim
      // that keeps it readable on light ground, then the print. All three are stamps, in the same
      // order, so a motion moves them as one.
      const { color, width, spacing } = ctx.data;
      const print = width * 4.4;
      const random = ctx.random;
      const prints = alongCurve(ctx, print * 0.82 * spacing, ({ at, tangent, angle, index }) => {
        const right = index % 2 === 1;
        const spot = beside(at, tangent, (right ? 1 : -1) * print * 0.27);
        return { x: spot.x, y: spot.y, angle: angle + (right ? 5 : -5) + between(random, -3, 3), mirror: right };
      });
      for (const [name, size, tone, alpha] of /** @type {[string, number, string, string][]} */ ([
        ["pool", 1.75, color, "1f"],
        ["pool", 1.35, color, "2e"],
        ["boot", 1.14, shade(color, -0.72), "a6"],
        ["boot", 1, shade(color, 0.08), ""],
      ])) {
        placeStamps(ctx, prints.map((spot) => ({ ...spot, name, size: print * size, color: `${tone}${alpha}` })));
      }
    },
  },
  maglev: {
    defaults: { color: "#5fd0ff", width: 8, spacing: 1 },
    animatable: true,
    render(ctx) {
      // A guideway from above: a concrete bed with its coils, two guide rails and the light of the
      // current between them, which runs ahead when animated.
      const { color, width, spacing } = ctx.data;
      const rail = width * 1.15;
      stroke(ctx, ctx.d, { stroke: "#000000", "stroke-width": width * 3.5, "stroke-linecap": "butt", opacity: 0.22 });
      stroke(ctx, ctx.d, { stroke: "#5d6570", "stroke-width": width * 3.1, "stroke-linecap": "butt" });
      stroke(ctx, ctx.d, { stroke: "#7c8591", "stroke-width": width * 2.7, "stroke-linecap": "butt" });
      placeStamps(ctx, alongCurve(ctx, width * 1.9 * spacing, ({ at, angle }) => ({ name: "coil", x: at.x, y: at.y, angle, size: width * 2.05, color: "#3b434e" })), undefined, { still: true });
      for (const side of [-1, 1]) {
        const line = offsetLine(ctx, fine(ctx), () => side * rail);
        stroke(ctx, line, { stroke: "#2b323b", "stroke-width": width * 0.42, "stroke-linecap": "butt" });
        stroke(ctx, line, { stroke: "#e6edf5", "stroke-width": Math.max(0.6, width * 0.16), "stroke-linecap": "butt" });
      }
      stroke(ctx, ctx.d, { "stroke-width": width * 0.9, opacity: 0.3 });
      const period = width * 9 * spacing;
      stroke(ctx, ctx.d, {
        stroke: shade(color, 0.12),
        "stroke-width": Math.max(1, width * 0.3),
        "stroke-linecap": "butt",
        "stroke-dasharray": `${fixed(period * 0.62)} ${fixed(period * 0.38)}`,
        ...flowing(ctx, period, width * 16),
      });
    },
  },
  burntrail: {
    defaults: { color: "#ff7326", width: 7, spacing: 1 },
    animatable: false,
    render(ctx) {
      // Where burning fuel ran: scorched ground with a ragged edge, char in its middle, cracks that
      // still glow and flakes of ash beside it.
      const { color, width, spacing } = ctx.data;
      const random = ctx.random;
      const ragged = (/** @type {number} */ reach) => jaggedLine(ctx, random, width * 0.8, width * reach);
      stroke(ctx, ctx.d, { stroke: "#2a1a10", "stroke-width": width * 3.4, opacity: 0.2 });
      stroke(ctx, ragged(0.7), { stroke: "#1a100a", "stroke-width": width * 2, opacity: 0.42 });
      stroke(ctx, ragged(0.4), { stroke: "#0f0a07", "stroke-width": width * 1.25, opacity: 0.88 });
      const cracks = ragged(0.42);
      const dash = `${fixed(width * 2.6)} ${fixed(width * 1.1)} ${fixed(width * 0.9)} ${fixed(width * 1.5)}`;
      stroke(ctx, cracks, { "stroke-width": width * 0.6, opacity: 0.45, "stroke-dasharray": dash });
      stroke(ctx, cracks, { stroke: shade(color, 0.22), "stroke-width": Math.max(0.8, width * 0.2), "stroke-dasharray": dash });
      const flakes = alongCurve(ctx, width * 1.5 * spacing, ({ at, tangent }) => {
        const spot = beside(at, tangent, (random() < 0.5 ? -1 : 1) * width * between(random, 0.9, 2.1));
        const glowing = random() < 0.22;
        return {
          name: "flake",
          x: spot.x,
          y: spot.y,
          angle: between(random, 0, 360),
          size: width * between(random, 0.3, 0.75),
          color: glowing ? color : shade("#8d857e", between(random, -0.22, 0.12)),
          opacity: glowing ? 1 : 0.8,
        };
      });
      placeStamps(ctx, flakes);
    },
  },
};

/**
 * A short piece of the path laid over it, to run along it: `pathLength` 1, so `share` is the part
 * of the path it covers.
 * @param {PathRenderContext} ctx
 * @param {string} dashes  its dash pattern, in shares of the path
 * @param {Record<string, string | number>} attributes
 */
function runner(ctx, dashes, attributes) {
  return appendSvg(ctx.group, "path", {
    d: ctx.d,
    fill: "none",
    "stroke-linejoin": "round",
    "stroke-linecap": "butt",
    pathLength: 1,
    "stroke-dasharray": dashes,
    class: "dp-path-runner",
    ...attributes,
  });
}

/**
 * The motions, in the core's motion groups.
 * @type {Record<string, Omit<import("@taflor/api").PathMotion, "label">>}
 */
export const PATH_MOTIONS = {
  datapulse: {
    scope: "any",
    group: "path-motion-along",
    order: 300,
    path(ctx, wrapper, { speed }) {
      // Packets of three blocks race along the path, then the line is quiet for a moment.
      const { data, sampler } = ctx;
      const block = clamp((data.width * 1.6) / Math.max(1, sampler.length), 0.004, 0.06);
      const length = fixed(block * 6.6, 4);
      const dashes = [1.8, 0.7, 1, 0.7, 2.4].map((part) => fixed(part * block, 4)).join(" ");
      for (const [tone, width, opacity] of /** @type {[string, number, number][]} */ ([[data.color, 2.6, 0.35], [glintColor(data.color), 1.25, 1]])) {
        const packet = runner(ctx, `${dashes} 2`, { stroke: tone, "stroke-width": Math.max(3, data.width * width), "stroke-opacity": opacity });
        packet.style.setProperty("--dp-from", String(length));
        play(packet, "dp-datapulse", synced(clamp(sampler.length / 190, 1.6, 7) + 0.8, speed));
      }
    },
  },
  glitch: {
    scope: "any",
    group: "path-motion-move",
    order: 310,
    // Now and then a stamp jumps out of line, back, and out again, out of step with the others.
    stamp: (ctx, index, count, { phase, cycle }) => ({ animation: "dp-glitch", ...cycle(3.4 + phase * 2) }),
    path(ctx, wrapper, { speed }) {
      wrapper.style.setProperty("--dp-jump", `${fixed(clamp(ctx.data.width * 0.7, 3, 14))}px`);
      play(wrapper, "dp-glitch-line", synced(4, speed));
    },
  },
  smoulder: {
    scope: "any",
    group: "path-motion-light",
    order: 320,
    stamp: (ctx, index, count, { phase, cycle }) => ({ animation: "dp-smoulder", ...cycle(3.2 + phase * 2.4) }),
    path(ctx, wrapper, { speed }) {
      // Embers along the line take turns: two dashed glows that swell against each other.
      const { data, sampler } = ctx;
      const spot = Math.max(data.width * 3.2, sampler.length / 60);
      [0, 0.5].forEach((turn) => {
        const glow = stroke(ctx, ctx.d, {
          stroke: "#ff7a26",
          "stroke-width": Math.max(4, data.width * 1.7),
          "stroke-dasharray": `${fixed(spot * 0.5)} ${fixed(spot * 1.5)}`,
          "stroke-dashoffset": fixed(-spot * 2 * turn),
          class: "dp-path-glow",
        });
        play(glow, "dp-smoulder-line", synced(4.6, speed, turn));
      });
    },
  },
  patrol: {
    scope: "any",
    group: "path-motion-along",
    order: 330,
    path(ctx, wrapper, { speed }) {
      // A torch walks to the end of the path, waits there, and walks back.
      const { data, sampler } = ctx;
      const length = Math.max(1, sampler.length);
      const seconds = clamp(length / 34, 5, 24);
      for (const [share, tone, width, opacity] of /** @type {[number, string, number, number][]} */ ([[5, "#fff2c4", 3.6, 0.28], [2.2, "#fffbe8", 1.3, 0.95]])) {
        const bead = clamp((data.width * share) / length, 0.006, 0.4);
        const torch = runner(ctx, `${fixed(bead, 4)} 2`, { stroke: tone, "stroke-width": Math.max(4, data.width * width), "stroke-opacity": opacity, "stroke-linecap": "round" });
        torch.style.setProperty("--dp-from", "0");
        torch.style.setProperty("--dp-to", String(fixed(bead - 1, 4)));
        play(torch, "dp-patrol", synced(seconds, speed));
      }
    },
  },
  scan: {
    scope: "any",
    group: "path-motion-light",
    order: 340,
    path(ctx, wrapper, { speed }) {
      // A bar across the path sweeps over it, its light trailing behind.
      const { data, sampler } = ctx;
      const length = Math.max(1, sampler.length);
      const across = Math.max(16, data.width * 5);
      const timing = synced(clamp(length / 150, 2.4, 8), speed);
      const trail = clamp((across * 1.3) / length, 0.03, 0.35);
      const bar = clamp(Math.max(2, data.width * 0.4) / length, 0.003, 0.05);
      for (const [share, opacity] of [[trail, 0.22], [bar, 0.95]]) {
        const line = runner(ctx, `0 ${fixed(trail - share, 4)} ${fixed(share, 4)} 2`, { stroke: glintColor(data.color), "stroke-width": fixed(across), "stroke-opacity": opacity });
        line.style.setProperty("--dp-from", String(fixed(trail, 4)));
        play(line, "dp-scan", timing);
      }
    },
  },
};

/**
 * An upright end marker on the end of the path.
 * @param {string} name  of its stamp
 * @param {number} factor  its size against the path's width
 * @param {number} minimum  its size at least, px
 * @param {number} lift  how far above the end its middle sits, of its size
 * @returns {Omit<import("@taflor/api").PathMarker, "label">}
 */
function upright(name, factor, minimum, lift) {
  return {
    render(ctx, at) {
      const size = Math.max(minimum, ctx.data.width * factor);
      // A dark copy under it keeps it readable on any map.
      const spot = { name, x: at.x, y: at.y - size * lift, angle: 0, size };
      placeStamps(ctx, [{ ...spot, y: spot.y + size * 0.035, size: size * 1.07, color: "#0c0d12", opacity: 0.5 }, spot], ctx.group, { still: true });
    },
  };
}

/** @type {Record<string, Omit<import("@taflor/api").PathMarker, "label">>} */
export const PATH_MARKERS = {
  camera: upright("camera", 4.6, 26, 0.36),
  target: upright("target", 4.4, 24, 0),
  flame: upright("flame", 4.4, 24, 0.4),
  warning: upright("warning", 4.2, 24, 0.36),
  uplink: upright("uplink", 4.8, 26, 0.4),
};
