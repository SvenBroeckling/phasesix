// @ts-check
import { effectEnabled } from "../effectSettings.js";
import { serverClock } from "../ServerClock.js";

/**
 * Motions: gentle animations a path can play whatever its style (`data.motion`, sped up or
 * slowed down by `data.motion_speed`). Ids are mirrored by `PATH_MOTIONS` in
 * `apps/table/path_styles.py`; labels are `path.motion.<id>`.
 *
 * - **Path motions** move the whole drawing: it draws itself, a glint runs along it, it floats.
 * - **Stamp motions** move each footprint, leaf or rune on its own: they appear step by step,
 *   wave, sway, spin or tremble. They need a style made of stamps (`stamped`).
 * - **Breathe** and **flicker** work on both; stamp styles get them per stamp, out of phase.
 * - **March** and **heartbeat** work on both too: stamps, or dashes along a line, chase like
 *   marquee lights; stamps thump together, a line beats as a whole. **Sparkle**, **ripple** and
 *   **rise** add small sparkles, rings or motes along any path.
 * - **Bob** rocks like a buoy: each stamp on its own, or a line as a whole. **Tide** washes a
 *   lighter band up the path and back. **Gust** bends the stamps in gusts that sweep along.
 * - **The style's own** is the animation a style was made with (a river's flow, embers).
 *
 * Everything is CSS: opacity, transforms of a stamp's own wrapper, `stroke-dashoffset` of a
 * mask. No script runs per frame. Motions are off under `prefers-reduced-motion` (table.css)
 * and the table's "reduce effects" setting (not rendered), and paused while the page is hidden.
 * Phases come from the stamp's index, so every client shows the same picture; the newer
 * motions also lock their cycle to the server clock (`synced`), so a re-render or another
 * client picks up the same beat.
 */

/** @typedef {import("./pathStyles.js").PathRenderContext} PathRenderContext */
/** @typedef {import("./pathStyles.js").PathStyle} PathStyle */
/** @typedef {import("./pathData.js").PathData} PathData */

/**
 * @typedef {Object} PathMotion
 * @property {string} label  i18n key
 * @property {"any" | "stamps" | "own"} scope  which styles can play it
 * @property {string} [group]  the motion menu's group (`MOTION_GROUPS`); none and own have none
 */

/** @type {Record<string, PathMotion>} */
export const PATH_MOTIONS = {
  none: { label: "path.motion.none", scope: "any" },
  own: { label: "path.motion.own", scope: "own" },
  trail: { label: "path.motion.trail", scope: "stamps", group: "move" },
  draw: { label: "path.motion.draw", scope: "any", group: "move" },
  glint: { label: "path.motion.glint", scope: "any", group: "light" },
  float: { label: "path.motion.float", scope: "any", group: "move" },
  wave: { label: "path.motion.wave", scope: "stamps", group: "move" },
  sway: { label: "path.motion.sway", scope: "stamps", group: "move" },
  pulse: { label: "path.motion.pulse", scope: "any", group: "light" },
  flicker: { label: "path.motion.flicker", scope: "any", group: "light" },
  spin: { label: "path.motion.spin", scope: "stamps", group: "move" },
  turbulence: { label: "path.motion.turbulence", scope: "stamps", group: "move" },
  march: { label: "path.motion.march", scope: "any", group: "move" },
  heartbeat: { label: "path.motion.heartbeat", scope: "any", group: "light" },
  sparkle: { label: "path.motion.sparkle", scope: "any", group: "along" },
  ripple: { label: "path.motion.ripple", scope: "any", group: "along" },
  rise: { label: "path.motion.rise", scope: "any", group: "along" },
  bob: { label: "path.motion.bob", scope: "any", group: "move" },
  tide: { label: "path.motion.tide", scope: "any", group: "along" },
  gust: { label: "path.motion.gust", scope: "stamps", group: "move" },
};

/** The motion menu's groups, in order (i18n `path.motionGroup.<id>`). */
export const MOTION_GROUPS = ["move", "light", "along"];

/** Motions a style made of stamps plays per stamp. */
const PER_STAMP = new Set(["trail", "wave", "sway", "pulse", "flicker", "spin", "turbulence", "march", "heartbeat", "bob", "gust"]);

/**
 * "Draw" in DRAW_PIECES steps: a cycle has DRAW_SLOTS slots, pieces switch on in slots 0–15, the
 * drawing holds, then fades in slots 20–23 (`table-path-draw-in-*`, `table-path-draw-fade` in
 * table.css). A slot lasts DRAW_SLOT seconds, or a whole multiple of it for longer paths.
 */
const DRAW_PIECES = 16;
const DRAW_SLOTS = 24;
const DRAW_SLOT = 0.15;

/** At most this many sparkles, rings or motes on one path. */
const MAX_EXTRAS = { march: 36, sparkle: 36, ripple: 20, rise: 24 };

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
  if (!id || id === "none" || !motionFits(style, id) || !effectEnabled("path-motions")) return null;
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
 * Duration and delay of a cycle locked to the server clock: every client (and every re-render)
 * is at the same point of it. `offset` shifts this element's phase by a fraction of the cycle.
 * @param {number} seconds  cycle length at normal speed
 * @param {number} speed
 * @param {number} [offset]
 */
export function synced(seconds, speed, offset = 0) {
  const duration = seconds / speed;
  const phase = (serverClock.now() / 1000 / duration + offset) % 1;
  return { duration, delay: -phase * duration };
}

/**
 * The animation of stamp `index` of `count` for a per-stamp motion, or null. Stamps with the
 * same `phase` play the same opacity animation in step: `placeStamps` gives them one shared
 * group (`PhaseGroups`) instead of an animation each.
 * @param {PathRenderContext} ctx
 * @param {number} index
 * @param {number} count
 * @returns {{animation: string, delay: number, duration: number, phase?: number} | null}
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
    case "march":
      // Marching ants: in each run of three stamps one is bright, and the bright one jumps a
      // stamp forward every step. Stepped opacity changes nothing between the steps.
      return { animation: "march", ...synced(0.9, speed, -(index % 3) / 3), phase: index % 3 };
    case "heartbeat":
      return { animation: "heartbeat", ...synced(1.5, speed) };
    case "bob":
      // Each stamp a buoy: up and down with a little roll, out of step with its neighbours.
      return { animation: "bob", ...cycle(2.6 + phase * 1.2) };
    case "gust": {
      // A gust sweeps along the path: each stamp bends a moment after the one before it.
      const duration = 3.2 / speed;
      return { animation: "gust", duration, delay: ((index * 0.09) / speed) % duration - duration };
    }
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
      // The path draws itself from start to end in DRAW_PIECES steps, holds, fades and starts
      // over (`drawPieces`). This used to be a mask whose stroke grew along the curve: every
      // frame re-rendered the mask and everything under it, by far the most expensive motion.
      // Now nothing changes between the steps, and a step repaints a stamp or a clipped line.
      // The cycle is a whole number of DRAW_SLOTS × DRAW_SLOT, locked to the server clock: every
      // drawing path, whatever its length, changes only on the same grid of instants, so the
      // frames in between have nothing to repaint.
      const slots = Math.max(1, Math.round((clamp(sampler.length / 260, 2, 9) + 1.5) / (DRAW_SLOTS * DRAW_SLOT)));
      const timing = synced(slots * DRAW_SLOTS * DRAW_SLOT, speed);
      drawPieces(ctx, wrapper, timing);
      play(wrapper, "draw-fade", timing);
      break;
    }
    case "march":
      extras(ctx, "march", speed);
      break;
    case "heartbeat": {
      // A glow behind the line swells with each beat, the line brightens: lub-dub, rest.
      const aura = /** @type {SVGElement} */ (document.createElementNS(SVG_NS, "path"));
      for (const [name, value] of Object.entries({
        d: ctx.d,
        fill: "none",
        stroke: data.color,
        "stroke-width": Math.max(6, data.width * 3.2),
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
        class: "table-path-aura",
      })) aura.setAttribute(name, String(value));
      ctx.group.insertBefore(aura, wrapper);
      const beat = synced(1.5, speed);
      play(aura, "heartbeat-aura", beat);
      play(wrapper, "heartbeat-line", beat);
      break;
    }
    case "sparkle":
    case "ripple":
    case "rise":
      extras(ctx, motion.id, speed);
      break;
    case "bob":
      // The whole path rides a swell: up and down, rolling a hair.
      wrapper.style.setProperty("--path-float", `${-round(Math.max(3, data.width * 0.8))}px`);
      animate(wrapper, "bob-line", 4.4);
      break;
    case "tide": {
      // A lighter band of water washes up the path and back, like a tide coming in and out.
      const band = clamp((data.width * 22) / Math.max(1, sampler.length), 0.08, 0.6);
      const wash = element(ctx.group, "path", {
        d: ctx.d,
        fill: "none",
        stroke: glintColor(data.color),
        "stroke-width": Math.max(4, data.width * 1.8),
        "stroke-linecap": "round",
        pathLength: 1,
        "stroke-dasharray": `${round(band, 4)} 2`,
        class: "table-path-tide",
      });
      wash.style.setProperty("--tide-from", String(round(band, 4)));
      play(wash, "tide", synced(clamp(sampler.length / 160, 4, 12), speed));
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
 * Give `target` a motion's animation with a server-clock-locked timing.
 * @param {SVGElement} target
 * @param {string} name
 * @param {{duration: number, delay: number}} timing
 */
function play(target, name, timing) {
  target.classList.add("table-path-anim", `table-path-anim--${name}`);
  target.style.animationDuration = `${round(timing.duration, 3)}s`;
  target.style.animationDelay = `${round(timing.delay, 3)}s`;
}

/**
 * A rectangle a group member covers: centre, turn in degrees, half width and half height.
 * @typedef {{x: number, y: number, angle: number, hx: number, hy: number}} PhaseBox
 */

/** Room between two members of a band, so that not even their anti-aliased edges touch. */
const PHASE_MARGIN = 1;
/** Cell size (px) of the grid that finds the members of a band near a new one. */
const PHASE_CELL = 64;

/**
 * Shared groups for elements that play the same opacity animation in step ("march": one in
 * three stamps or dashes is bright). Chrome gives every animated SVG element a compositing
 * layer of its own and restyles it every frame, so a long marching path of hundreds of stamps
 * cost hundreds of layers; one animated group per phase costs one.
 *
 * A group's opacity looks like its members' own only where they don't overlap, and grouping
 * moves members of one phase ahead of the others. So the members form bands: an element that
 * would overlap a member of the current band starts a new band, with new groups after the old
 * ones. Overlapping elements keep their order and their own opacity; the picture is the same.
 */
export class PhaseGroups {
  /** @param {Element} parent  where the groups go, in order */
  constructor(parent) {
    this.parent = parent;
    this.close();
  }

  /**
   * The group that an element covering `box` joins to play `motion`.
   * @param {PhaseBox} box
   * @param {{animation: string, duration: number, delay: number, phase: number}} motion
   */
  group(box, motion) {
    const keys = cellKeys(box);
    if (keys.some((key) => this.cells.get(key)?.some((other) => boxesOverlap(box, other)))) this.close();
    for (const key of keys) {
      const cell = this.cells.get(key);
      if (cell) cell.push(box);
      else this.cells.set(key, [box]);
    }
    let group = this.groups.get(motion.phase);
    if (!group) {
      group = element(this.parent, "g");
      play(group, motion.animation, motion);
      this.groups.set(motion.phase, group);
    }
    return group;
  }

  /** End the band: what follows goes into new groups after everything placed so far. */
  close() {
    /** @type {Map<number, SVGElement>} the current band's group per phase */
    this.groups = new Map();
    /** @type {Map<string, PhaseBox[]>} the current band's members by grid cell */
    this.cells = new Map();
  }
}

/**
 * The grid cells a box (with its margin) touches.
 * @param {PhaseBox} box
 */
function cellKeys(box) {
  const turn = (box.angle * Math.PI) / 180;
  const cos = Math.abs(Math.cos(turn));
  const sin = Math.abs(Math.sin(turn));
  const ex = box.hx * cos + box.hy * sin + PHASE_MARGIN;
  const ey = box.hx * sin + box.hy * cos + PHASE_MARGIN;
  const keys = [];
  for (let cx = Math.floor((box.x - ex) / PHASE_CELL); cx <= Math.floor((box.x + ex) / PHASE_CELL); cx++) {
    for (let cy = Math.floor((box.y - ey) / PHASE_CELL); cy <= Math.floor((box.y + ey) / PHASE_CELL); cy++) keys.push(`${cx},${cy}`);
  }
  return keys;
}

/**
 * Whether two turned rectangles come closer than PHASE_MARGIN (separating axis test).
 * @param {PhaseBox} a
 * @param {PhaseBox} b
 */
function boxesOverlap(a, b) {
  for (const box of [a, b]) {
    const turn = (box.angle * Math.PI) / 180;
    for (const [ax, ay] of [
      [Math.cos(turn), Math.sin(turn)],
      [-Math.sin(turn), Math.cos(turn)],
    ]) {
      const gap = Math.abs((b.x - a.x) * ax + (b.y - a.y) * ay) - reach(a, ax, ay) - reach(b, ax, ay);
      if (gap > PHASE_MARGIN) return false;
    }
  }
  return true;
}

/**
 * Half the length of a box's shadow on the unit axis `ax` `ay`.
 * @param {PhaseBox} box
 * @param {number} ax
 * @param {number} ay
 */
function reach(box, ax, ay) {
  const turn = (box.angle * Math.PI) / 180;
  const cos = Math.cos(turn);
  const sin = Math.sin(turn);
  return box.hx * Math.abs(cos * ax + sin * ay) + box.hy * Math.abs(-sin * ax + cos * ay);
}

/**
 * Marching dashes, sparkles, ripple rings or rising motes along the curve, on top of the drawing.
 * Each sits in a placed wrapper so its animation can transform it about its own centre: small
 * moving elements cost far less than an animated dash offset along a long stroke. With an HTML
 * layer (`ctx.html`) the wrapper of a sparkle, ring or mote is a small `<svg>` of its own, so
 * its transform runs on the compositor rather than repainting the path every frame.
 * @param {PathRenderContext} ctx
 * @param {"march" | "sparkle" | "ripple" | "rise"} id
 * @param {number} speed
 */
function extras(ctx, id, speed) {
  const { data, sampler } = ctx;
  const width = data.width;
  const step = { march: Math.max(30, width * 6), sparkle: Math.max(34, width * 6), ripple: Math.max(70, width * 12), rise: Math.max(40, width * 7) }[id];
  const count = Math.min(MAX_EXTRAS[id], Math.max(1, Math.floor(sampler.length / step)));
  const gap = sampler.length / count;
  const color = glintColor(data.color);
  const className = `table-path-extras table-path-extras--${id}`;
  // Sparkles, rings and motes move by transform: in the HTML layer each is a small SVG of its
  // own, whose animation runs on the compositor. Marching dashes only switch their opacity.
  const html = id !== "march" && ctx.html ? ctx.html.appendChild(Object.assign(document.createElement("div"), { className })) : null;
  const layer = html ? null : element(ctx.group, "g", { class: className });
  const marching = layer && id === "march" ? new PhaseGroups(layer) : null;
  /**
   * The place of one extra: draw it around 0 0 into `parent`; `target`, when given, takes the
   * animation instead of the shape.
   * @param {number} x  @param {number} y  @param {number} extent  how far the shape reaches
   * @returns {{parent: Element, target: SVGElement | null}}
   */
  const place = (x, y, extent) => {
    if (!html) return { parent: element(/** @type {SVGElement} */ (layer), "g", { transform: `translate(${round(x)} ${round(y)})` }), target: null };
    const box = /** @type {SVGSVGElement} */ (document.createElementNS(SVG_NS, "svg"));
    const size = round(extent * 2);
    box.setAttribute("class", "table-path-extra");
    box.setAttribute("viewBox", `${-round(extent)} ${-round(extent)} ${size} ${size}`);
    box.style.left = `${round(x - extent)}px`;
    box.style.top = `${round(y - extent)}px`;
    box.style.width = box.style.height = `${size}px`;
    html.append(box);
    return { parent: box, target: box };
  };
  for (let index = 0; index < count; index++) {
    const distance = gap * (index + 0.5);
    const at = sampler.pointAt(distance);
    const tangent = sampler.tangentAt(distance);
    // A spread that looks random but is the same on every client.
    const scatter = (index * 0.618034) % 1;
    const side = (index % 2 ? 1 : -1) * (width * 0.7 + 3 + scatter * (width * 0.8 + 4));
    const onCurve = id === "ripple" || id === "march";
    const x = onCurve ? at.x : at.x - tangent.y * side;
    const y = onCurve ? at.y : at.y + tangent.x * side;
    if (marching) {
      // A dash along the tangent; like the stamps, one in three is bright, and the bright one
      // jumps forward every step. Dashes of one phase share their group's animation.
      const angle = round((Math.atan2(tangent.y, tangent.x) * 180) / Math.PI);
      const length = round(Math.min(gap * 0.6, Math.max(8, width * 2.6)));
      const strokeWidth = round(Math.max(1.5, width * 0.55));
      const box = { x, y, angle, hx: (length + strokeWidth) / 2, hy: strokeWidth / 2 };
      const group = marching.group(box, { animation: "march", ...synced(0.9, speed, -(index % 3) / 3), phase: index % 3 });
      const place = element(group, "g", { transform: `translate(${round(x)} ${round(y)})` });
      element(place, "path", {
        d: `M${-length / 2} 0H${length / 2}`,
        transform: `rotate(${angle})`,
        stroke: color,
        "stroke-width": strokeWidth,
        "stroke-linecap": "round",
      });
      continue;
    }
    if (id === "sparkle") {
      const r = Math.max(3, width * 0.9) * (0.7 + scatter * 0.6);
      const rim = round(Math.max(0.6, r * 0.12));
      const { parent, target } = place(x, y, r + rim);
      // Pale with a thin rim in the path's colour, so it shows on parchment and the dark table.
      const star = element(parent, "path", { d: sparklePath(r), fill: color, stroke: data.color, "stroke-width": rim, "stroke-linejoin": "round" });
      play(target || star, "sparkle", synced(2.6, speed, scatter));
    } else if (id === "ripple") {
      // The rings run from the start of the path to its end, a wave of drops.
      const r = round(width * 1.6 + 8);
      const line = round(Math.max(1.2, width * 0.3));
      const { parent, target } = place(x, y, r + line);
      const ring = element(parent, "circle", { r, fill: "none", stroke: color, "stroke-width": line });
      play(target || ring, "ripple", synced(2.8, speed, -index * 0.11));
    } else {
      const r = round(Math.max(1.4, width * 0.35) * (0.7 + scatter * 0.6));
      const { parent, target } = place(x, y, r);
      const mote = element(parent, "circle", { r, fill: color });
      (target || mote).style.setProperty("--path-rise", `${-round(width * 3 + 18 + scatter * 14)}px`);
      play(target || mote, "rise", synced(3.4, speed, scatter));
    }
  }
}

/**
 * A four-pointed sparkle of radius `r` around 0 0.
 * @param {number} r
 */
function sparklePath(r) {
  const n = round(r * 0.22);
  return `M0 ${-round(r)}L${n} ${-n}L${round(r)} 0L${n} ${n}L0 ${round(r)}L${-n} ${n}L${-round(r)} 0L${-n} ${-n}Z`;
}

/**
 * Reveal `target` in DRAW_PIECES steps from the start of the curve to its end. Stamps switch
 * on one by one by their order along the curve (`table-path-anim--draw-in-<k>` on each), which
 * repaints only the stamp itself. Everything else (lines, a vine's stem) is clipped to corridors
 * along the curve, `coverWidth` wide, each switched on at its step; the first and last reach a
 * little past the ends, so caps there are covered too.
 * @param {PathRenderContext} ctx
 * @param {SVGElement} target
 * @param {{duration: number, delay: number}} timing
 */
function drawPieces(ctx, target, timing) {
  /** @type {Element[]} */
  const stamps = [];
  /** @type {Element[][]} runs of neighbouring non-stamp children (lines, a stem, runes), in order */
  const runs = [];
  let run = null;
  for (const child of target.children) {
    if (child.tagName === "defs") continue;
    // A stamp is a `use`, or the wrapper of one (stamps with a transform animation).
    const isStamp = child.tagName === "use" || (child.tagName === "g" && child.children.length === 1 && child.firstElementChild?.tagName === "use");
    if (isStamp) {
      stamps.push(child);
      run = null;
    } else {
      if (!run) runs.push((run = []));
      run.push(child);
    }
  }
  // Each stamp shows at its place along the curve, so styles that stamp in several passes
  // (shadows then stones, dust then stars) still draw from start to end, once. Neighbouring
  // stamps of the same step share one animated group (one compositing layer, not one each);
  // only neighbours, so the stacking order stays as drawn.
  const along = curvePlace(ctx.sampler);
  /** @type {{step: number, group: SVGGElement} | null} */
  let current = null;
  stamps.forEach((stamp, index) => {
    const fraction = along(stamp) ?? index / stamps.length;
    const step = Math.min(DRAW_PIECES - 1, Math.floor(fraction * DRAW_PIECES));
    if (!current || current.step !== step || stamp.previousElementSibling !== current.group) {
      const group = /** @type {SVGGElement} */ (document.createElementNS(SVG_NS, "g"));
      target.insertBefore(group, stamp);
      play(group, `draw-in-${step}`, timing);
      current = { step, group };
    }
    current.group.append(stamp);
  });
  if (!runs.length) return;

  const { sampler } = ctx;
  const length = sampler.length;
  const half = coverWidth(ctx) / 2;
  const start = sampler.pointAt(0);
  const startTangent = sampler.tangentAt(0);
  const end = sampler.pointAt(length);
  const endTangent = sampler.tangentAt(length);
  /** The point at arc length `s`, continued straight beyond the ends. @param {number} s */
  const at = (s) => {
    if (s < 0) return { point: { x: start.x + startTangent.x * s, y: start.y + startTangent.y * s }, tangent: startTangent };
    if (s > length) return { point: { x: end.x + endTangent.x * (s - length), y: end.y + endTangent.y * (s - length) }, tangent: endTangent };
    return { point: sampler.pointAt(s), tangent: sampler.tangentAt(s) };
  };
  const defs = element(ctx.group, "defs");
  const id = `${ctx.id}-draw`;
  const clip = element(defs, "clipPath", { id, clipPathUnits: "userSpaceOnUse" });
  for (let piece = 0; piece < DRAW_PIECES; piece++) {
    // Pieces overlap by a pixel, so no seam shows between them.
    const from = piece ? (piece * length) / DRAW_PIECES - 1 : -half;
    const to = piece < DRAW_PIECES - 1 ? ((piece + 1) * length) / DRAW_PIECES + 1 : length + half;
    const samples = Math.max(2, Math.ceil((to - from) / 6));
    const left = [];
    const right = [];
    for (let index = 0; index <= samples; index++) {
      const { point, tangent } = at(from + ((to - from) * index) / samples);
      left.push(`${round(point.x - tangent.y * half)} ${round(point.y + tangent.x * half)}`);
      right.push(`${round(point.x + tangent.y * half)} ${round(point.y - tangent.x * half)}`);
    }
    const corridor = element(clip, "path", { d: `M${left.join("L")}L${right.reverse().join("L")}Z` });
    play(corridor, `draw-in-${piece}`, timing);
  }
  // Each run gets its own clipped group where it was, so the stacking order stays as drawn.
  for (const members of runs) {
    const group = /** @type {SVGGElement} */ (document.createElementNS(SVG_NS, "g"));
    target.insertBefore(group, members[0]);
    group.append(...members);
    group.setAttribute("clip-path", `url(#${id})`);
  }
}

/** Points per path the stamps are matched against (`curvePlace`), and how far behind and
 * ahead of the previous match a stamp is looked for first. */
const ALONG_SAMPLES = 160;
const ALONG_BACK = 4;
const ALONG_AHEAD = 32;

/**
 * Where a stamp sits along the curve, 0 at the start to 1 at the end: its placement point (the
 * `translate` its transform begins with) matched to one of ALONG_SAMPLES points on the curve.
 * Undefined for an element without one. Stamps come in curve order within a pass, so each one is
 * first matched just ahead of the previous match; the nearest point overall wins only when it is
 * clearly closer (a new pass starting over). That keeps closed ends, crossings and tight bends
 * in order.
 * @param {PathRenderContext["sampler"]} sampler
 * @returns {(stamp: Element) => number | undefined}
 */
function curvePlace(sampler) {
  const points = Array.from({ length: ALONG_SAMPLES + 1 }, (_, index) => sampler.pointAt((index / ALONG_SAMPLES) * sampler.length));
  let previous = 0;
  return (stamp) => {
    const match = /^\s*translate\(\s*(-?[\d.]+)[\s,]+(-?[\d.]+)\s*\)/.exec(stamp.getAttribute("transform") || "");
    if (!match) return undefined;
    const x = Number(match[1]);
    const y = Number(match[2]);
    /** The nearest sample in `from`..`to`. @param {number} from @param {number} to */
    const nearest = (from, to) => {
      let best = from;
      let bestDistance = Infinity;
      for (let index = from; index <= to; index++) {
        const distance = (points[index].x - x) ** 2 + (points[index].y - y) ** 2;
        if (distance < bestDistance) {
          bestDistance = distance;
          best = index;
        }
      }
      return { index: best, distance: bestDistance };
    };
    const ahead = nearest(Math.max(0, previous - ALONG_BACK), Math.min(ALONG_SAMPLES, previous + ALONG_AHEAD));
    const anywhere = nearest(0, ALONG_SAMPLES);
    // Squared distances: "clearly closer" is less than half the distance.
    previous = anywhere.distance * 4 < ahead.distance ? anywhere.index : ahead.index;
    return previous / ALONG_SAMPLES;
  };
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
