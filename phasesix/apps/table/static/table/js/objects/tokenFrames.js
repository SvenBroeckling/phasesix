// @ts-check
import { Emitter } from "../Emitter.js";
import { parkMiller, round2 } from "../math.js";
import { SVG_NS } from "../svg.js";

/**
 * Token frames: the decoration around a token, chosen per user in the settings
 * (`apps.table.preferences`). A player's frame shows on the tokens of their characters and pets,
 * the GM's on every other token, unless the GM gave the token a frame of its own (`data.frame`,
 * set in the inspector). `tokenLooks` holds who chose which (the state's and the `looks`
 * message's `looks`) and resolves a token's frame.
 *
 * A frame is inline SVG in two layers next to `.table-token__frame`: `.tf-base` stands still,
 * `.tf-anim` carries the frame's slow animation (CSS on the whole layer, transform and opacity
 * only, so the compositor runs it). The markup is drawn along the token's outline, a circle or the
 * rounded square of `data-shape="square"`, in a 0…100 box around the token. Colours come from
 * classes (`tf-f*` fill, `tf-s*` stroke) whose custom properties each frame sets in table.css,
 * mixed with the token's `--token-color`.
 */

/** @typedef {"round" | "square"} TokenShape */
/** @typedef {{x: number, y: number, a: number}} Spot  a point on an outline, `a` turns local up outward */

export const TOKEN_FRAMES = /** @type {const} */ ([
  "classic",
  "vine",
  "wood",
  "circuit",
  "runestone",
  "filigree",
  "rivets",
  "crystal",
  "ember",
  "arcane",
  "bone",
  "coral",
  "celestial",
  "thorns",
  "gears",
  "neon",
  "stainedglass",
  "rope",
  "feathers",
  "scales",
  "hexshield",
  "tentacles",
  "chains",
  "lightning",
  "radiant",
  "web",
  "helm",
  "porthole",
  "lifebuoy",
  "compassrose",
  "waves",
]);
/** @typedef {typeof TOKEN_FRAMES[number]} TokenFrame */
const DEFAULT_FRAME = "classic";

/** The square token's corner radius in % of its size (`border-radius: 12%` in table.css). */
const SQUARE_RADIUS = 12;
/** How far the decoration may reach beyond the token, in % of its size. */
const FRAME_OVERHANG = 14;

/**
 * @param {unknown} name
 * @returns {TokenFrame}
 */
export function readFrame(name) {
  return TOKEN_FRAMES.includes(/** @type {any} */ (name)) ? /** @type {TokenFrame} */ (name) : DEFAULT_FRAME;
}

/**
 * The frame the GM chose for this token, or null when it follows its player's (or the GM's).
 * @param {Record<string, any> | null | undefined} data  the token's `data`
 * @returns {TokenFrame | null}
 */
export function readTokenFrame(data) {
  const frame = data && data.frame;
  return TOKEN_FRAMES.includes(frame) ? frame : null;
}

/**
 * Who chose which frame, from the server's `looks` {gm, gm_id, characters: {id: frame}}.
 * @extends {Emitter<{change: void}>}
 */
class TokenLooks extends Emitter {
  constructor() {
    super();
    /** @type {TokenFrame} */
    this.gm = DEFAULT_FRAME;
    /** @type {number | null} */
    this.gmId = null;
    /** @type {Map<number, TokenFrame>} character id -> its player's frame */
    this.characters = new Map();
  }

  /** @param {any} looks */
  set(looks) {
    this.gm = readFrame(looks?.gm);
    /** Whose frame `gm` is (`looks.gm_id`); null when the looks don't say (the sandbox: the user's own). */
    this.gmId = typeof looks?.gm_id === "number" ? looks.gm_id : null;
    this.characters = new Map(
      Object.entries(looks && typeof looks.characters === "object" && looks.characters ? looks.characters : {}).map(
        ([id, frame]) => [Number(id), readFrame(frame)],
      ),
    );
    this.emit("change", undefined);
  }

  /**
   * The frame of a token: its own (`data.frame`), else its default (`defaultFor`).
   * @param {{character_id?: number | null, owner_character_id?: number | null, data?: Record<string, any>}} object
   * @returns {TokenFrame}
   */
  frameFor(object) {
    return readTokenFrame(object.data) || this.defaultFor(object);
  }

  /**
   * The frame a token has without one of its own: its character's (or a pet's owner's) player's,
   * else the GM's.
   * @param {{character_id?: number | null, owner_character_id?: number | null}} object
   * @returns {TokenFrame}
   */
  defaultFor(object) {
    const character = object.character_id ?? object.owner_character_id;
    return (character != null && this.characters.get(character)) || this.gm;
  }
}

export const tokenLooks = new TokenLooks();

/**
 * Put the frame's layers next to a token's `.table-token__frame` (and drop them for "classic").
 * The token element carries `data-frame` and `data-shape` for the CSS.
 * @param {HTMLElement} token  the `.table-token` element
 * @param {HTMLElement} frameElement  its `.table-token__frame`
 * @param {TokenFrame} frame
 * @param {TokenShape} shape
 */
export function applyFrame(token, frameElement, frame, shape) {
  const key = `${frame}/${shape}`;
  watchCamera(token);
  token.dataset.frame = frame;
  if (token.dataset.frameBuilt === key) return;
  token.dataset.frameBuilt = key;
  token.querySelectorAll(":scope > .tf-layer").forEach((layer) => layer.remove());
  const markup = frameMarkup(frame, shape);
  if (!markup) return;
  const base = layer("tf-base", markup.base);
  const anim = layer(`tf-anim tf-anim--${markup.motion}`, markup.anim);
  frameElement.after(base, anim);
}

/**
 * While the camera moves (`.table-world.is-moving`, set by Camera), the animated layers stand
 * still. A CSS animation that is only paused keeps its compositor layer, and the health bar, the
 * badges and the layer's own paint above it need layers of their own then: about four per token,
 * which Chrome layerizes again on every camera frame (~8 ms per frame for 25 tokens). So the
 * rendered layers are frozen instead: each keeps its current pose as inline style, without an
 * animation. When the camera settles the animation comes back with a negative delay of the time
 * it had played, so it goes on from the same point, as after the pause. Layers of skipped objects
 * (OffscreenObjects) and layers built during a move are held by the CSS pause.
 * @type {Map<SVGElement, number>} frozen layer → active time of its animation in ms
 */
const frozen = new Map();
/** @type {Element | null} the world whose `is-moving` class is watched */
let watchedWorld = null;

/**
 * Start watching the camera, once the table's world exists (pickers have none).
 * @param {HTMLElement} token
 */
function watchCamera(token) {
  if (watchedWorld || typeof MutationObserver === "undefined") return;
  const world = token.closest(".table-world") || document.querySelector(".table-world");
  if (!world) return;
  watchedWorld = world;
  let moving = world.classList.contains("is-moving");
  new MutationObserver(() => {
    const now = world.classList.contains("is-moving");
    if (now === moving) return;
    moving = now;
    if (now) {
      freezeFrames(world);
      return;
    }
    // Wait for the next frame: on a slow machine Camera may settle between two frames of one
    // gesture, and thawing and freezing all layers again then cost more than the pause saves.
    requestAnimationFrame(() => {
      if (!world.classList.contains("is-moving")) thawFrames();
    });
  }).observe(world, { attributes: true, attributeFilter: ["class"] });
}

/** @param {Element} world */
function freezeFrames(world) {
  /** @type {[SVGElement, number, string, string][]} */
  const poses = [];
  for (const layer of /** @type {NodeListOf<SVGElement>} */ (world.querySelectorAll(".tf-anim"))) {
    if (frozen.has(layer) || layer.closest(".table-object--offscreen")) continue;
    const animation = layer.getAnimations().find((item) => item instanceof CSSAnimation);
    const timing = animation?.effect?.getComputedTiming();
    if (!timing || typeof timing.localTime !== "number") continue;
    const computed = getComputedStyle(layer);
    poses.push([layer, timing.localTime - Number(timing.delay || 0), computed.transform, computed.opacity]);
  }
  // Read all poses before writing any, so the style is computed once.
  for (const [layer, active, transform, opacity] of poses) {
    layer.style.animation = "none";
    layer.style.transform = transform;
    layer.style.opacity = opacity;
    frozen.set(layer, active);
  }
}

function thawFrames() {
  for (const [layer, active] of frozen) {
    const style = layer.style;
    style.removeProperty("animation");
    style.removeProperty("transform");
    style.removeProperty("opacity");
    style.animationDelay = `${-Math.round(active)}ms`;
  }
  frozen.clear();
}

/**
 * A small token with a frame, for pickers (the same classes and layers as on the table).
 * `setPreview` changes it later.
 * @param {TokenFrame} frame
 * @param {TokenShape} shape
 * @param {string} text  the sigil's letters
 */
export function previewToken(frame, shape, text) {
  const token = document.createElement("div");
  token.className = "table-token table-token-preview";
  const frameElement = document.createElement("div");
  frameElement.className = "table-token__frame";
  const sigil = document.createElement("span");
  sigil.className = "table-token__sigil";
  sigil.textContent = text;
  frameElement.append(sigil);
  token.append(frameElement);
  setPreview(token, frame, shape);
  return token;
}

/**
 * @param {HTMLElement} token  from `previewToken`
 * @param {TokenFrame} frame
 * @param {TokenShape} shape
 */
export function setPreview(token, frame, shape) {
  token.dataset.shape = shape;
  applyFrame(token, /** @type {HTMLElement} */ (token.querySelector(".table-token__frame")), frame, shape);
}

/**
 * @param {string} className
 * @param {string} inner
 */
function layer(className, inner) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", `tf-layer ${className}`);
  svg.setAttribute("viewBox", `${-FRAME_OVERHANG} ${-FRAME_OVERHANG} ${100 + 2 * FRAME_OVERHANG} ${100 + 2 * FRAME_OVERHANG}`);
  // A longer token (a vehicle) stretches the frame along, as its CSS outline: the 12 % corners of a
  // square shape stay on the frame.
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = inner;
  return svg;
}

/** @type {Map<string, {base: string, anim: string, motion: string} | null>} */
const cache = new Map();

/**
 * The SVG of a frame for a shape, built once.
 * @param {TokenFrame} frame
 * @param {TokenShape} shape
 */
function frameMarkup(frame, shape) {
  const key = `${frame}/${shape}`;
  if (!cache.has(key)) {
    const build = BUILDERS[frame];
    cache.set(key, build ? build(new Outline(shape)) : null);
  }
  return cache.get(key) || null;
}

// ---- Geometry -------------------------------------------------------------------------------

/** The token's outline, offset outward by `d` (inward when negative). */
class Outline {
  /** @param {TokenShape} shape */
  constructor(shape) {
    this.shape = shape;
  }

  /** @param {number} d */
  radius(d) {
    return this.shape === "round" ? 50 + d : Math.max(0.5, SQUARE_RADIUS + d);
  }

  /** @param {number} d */
  length(d) {
    if (this.shape === "round") return 2 * Math.PI * (50 + d);
    const r = this.radius(d);
    return 4 * (100 + 2 * d - 2 * r) + 2 * Math.PI * r;
  }

  /**
   * SVG path data of the outline, clockwise from the top middle.
   * @param {number} d
   */
  path(d) {
    const r = this.radius(d);
    if (this.shape === "round") return `M50 ${f(-d)}A${f(r)} ${f(r)} 0 1 1 50 ${f(100 + d)}A${f(r)} ${f(r)} 0 1 1 50 ${f(-d)}Z`;
    const lo = -d;
    const hi = 100 + d;
    return (
      `M50 ${f(lo)}H${f(hi - r)}A${f(r)} ${f(r)} 0 0 1 ${f(hi)} ${f(lo + r)}V${f(hi - r)}` +
      `A${f(r)} ${f(r)} 0 0 1 ${f(hi - r)} ${f(hi)}H${f(lo + r)}A${f(r)} ${f(r)} 0 0 1 ${f(lo)} ${f(hi - r)}` +
      `V${f(lo + r)}A${f(r)} ${f(r)} 0 0 1 ${f(lo + r)} ${f(lo)}Z`
    );
  }

  /**
   * The point at `t` (0…1, clockwise from the top middle) of the outline at `d`.
   * @param {number} t
   * @param {number} d
   * @returns {Spot}
   */
  at(t, d) {
    t = ((t % 1) + 1) % 1;
    if (this.shape === "round") {
      const angle = -90 + 360 * t;
      const rad = (angle * Math.PI) / 180;
      return { x: 50 + (50 + d) * Math.cos(rad), y: 50 + (50 + d) * Math.sin(rad), a: angle + 90 };
    }
    const r = this.radius(d);
    const lo = -d;
    const hi = 100 + d;
    const side = hi - lo - 2 * r;
    const arc = (Math.PI * r) / 2;
    let s = t * this.length(d);
    // Half of the top edge first, then corner, edge, corner, … and the other half of the top.
    /** @type {[number, (s: number) => Spot][]} */
    const pieces = [
      [side / 2, (s) => ({ x: 50 + s, y: lo, a: 0 })],
      [arc, (s) => corner(hi - r, lo + r, r, -90 + (s / arc) * 90)],
      [side, (s) => ({ x: hi, y: lo + r + s, a: 90 })],
      [arc, (s) => corner(hi - r, hi - r, r, (s / arc) * 90)],
      [side, (s) => ({ x: hi - r - s, y: hi, a: 180 })],
      [arc, (s) => corner(lo + r, hi - r, r, 90 + (s / arc) * 90)],
      [side, (s) => ({ x: lo, y: hi - r - s, a: 270 })],
      [arc, (s) => corner(lo + r, lo + r, r, 180 + (s / arc) * 90)],
      [side / 2, (s) => ({ x: lo + r + s, y: lo, a: 360 })],
    ];
    for (const [length, point] of pieces) {
      if (s <= length) return point(s);
      s -= length;
    }
    return { x: 50, y: lo, a: 0 };
  }

  /**
   * `count` evenly spaced points on the outline at `d`.
   * @param {number} count
   * @param {number} d
   * @param {number} [phase]  shift by this fraction of a step
   * @returns {Spot[]}
   */
  spots(count, d, phase = 0) {
    return Array.from({ length: count }, (_, index) => this.at((index + phase) / count, d));
  }

  /**
   * A count that spaces items about `gap` apart on the outline at `d`, at least `min`.
   * @param {number} gap
   * @param {number} d
   * @param {number} [min]
   */
  count(gap, d, min = 4) {
    return Math.max(min, Math.round(this.length(d) / gap));
  }
}

/**
 * @param {number} cx
 * @param {number} cy
 * @param {number} r
 * @param {number} angle  degrees, 0 = right, clockwise
 * @returns {Spot}
 */
function corner(cx, cy, r, angle) {
  const rad = (angle * Math.PI) / 180;
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad), a: angle + 90 };
}

/** @param {number} value */
function f(value) {
  return String(round2(value));
}

// ---- Markup helpers -------------------------------------------------------------------------

/**
 * A stroked outline.
 * @param {Outline} o
 * @param {number} d
 * @param {string} cls  colour classes
 * @param {number} width
 * @param {string} [extra]  more attributes
 */
function ring(o, d, cls, width, extra = "") {
  return `<path class="${cls}" fill="none" stroke-width="${f(width)}" d="${o.path(d)}" ${extra}/>`;
}

/**
 * Copies of `markup` at the spots, turned outward (local up points away from the token).
 * @param {Spot[]} spots
 * @param {string | ((index: number) => string)} markup
 * @param {(index: number) => number} [turn]  extra rotation per item
 */
function place(spots, markup, turn) {
  return spots
    .map((spot, index) => {
      const inner = typeof markup === "function" ? markup(index) : markup;
      const angle = spot.a + (turn ? turn(index) : 0);
      return `<g transform="translate(${f(spot.x)} ${f(spot.y)}) rotate(${f(angle)})">${inner}</g>`;
    })
    .join("");
}

/**
 * A star with `points` tips.
 * @param {number} points
 * @param {number} outer
 * @param {number} inner
 */
function star(points, outer, inner) {
  const corners = [];
  for (let index = 0; index < points * 2; index += 1) {
    const r = index % 2 ? inner : outer;
    const angle = (Math.PI * index) / points - Math.PI / 2;
    corners.push(`${f(r * Math.cos(angle))} ${f(r * Math.sin(angle))}`);
  }
  return `M${corners.join("L")}Z`;
}

/**
 * A gear with `teeth` teeth.
 * @param {number} teeth
 * @param {number} outer
 * @param {number} inner
 */
function gear(teeth, outer, inner) {
  const corners = [];
  for (let index = 0; index < teeth; index += 1) {
    const step = (2 * Math.PI) / teeth;
    const base = index * step;
    for (const [offset, r] of /** @type {const} */ ([
      [0, inner],
      [0.18, outer],
      [0.5, outer],
      [0.68, inner],
    ])) {
      const angle = base + offset * step;
      corners.push(`${f(r * Math.cos(angle))} ${f(r * Math.sin(angle))}`);
    }
  }
  return `M${corners.join("L")}Z`;
}

/**
 * Path data of `local` placed at each spot like `place`, as one path: many small shapes then cost
 * one element. `local` uses absolute M, L, H, V, C, Q, A (circular arcs) and Z commands; H and V
 * become lines.
 * @param {Spot[]} spots
 * @param {string | ((index: number) => string)} local
 * @param {(index: number) => number} [turn]  extra rotation per item
 */
function stamps(spots, local, turn) {
  return spots
    .map((spot, index) => moved(typeof local === "function" ? local(index) : local, spot, spot.a + (turn ? turn(index) : 0)))
    .join("");
}

/**
 * Turn path data by `angle` degrees and move it to the spot.
 * @param {string} d
 * @param {{x: number, y: number}} spot
 * @param {number} angle
 */
function moved(d, spot, angle) {
  const rad = (angle * Math.PI) / 180;
  const cos = Math.cos(rad);
  const sin = Math.sin(rad);
  const point = (/** @type {number} */ x, /** @type {number} */ y) => `${f(spot.x + x * cos - y * sin)} ${f(spot.y + x * sin + y * cos)}`;
  const tokens = d.match(/[MLHVCQAZ]|-?(?:\d+\.?\d*|\.\d+)/g) || [];
  let out = "";
  let x = 0;
  let y = 0;
  let index = 0;
  const next = () => Number(tokens[index++]);
  const more = () => index < tokens.length && !/[A-Z]/.test(tokens[index]);
  while (index < tokens.length) {
    const command = tokens[index++];
    if (command === "Z") {
      out += "Z";
      continue;
    }
    do {
      if (command === "M" || command === "L") {
        x = next();
        y = next();
        out += `${command}${point(x, y)}`;
      } else if (command === "H" || command === "V") {
        if (command === "H") x = next();
        else y = next();
        out += `L${point(x, y)}`;
      } else if (command === "C" || command === "Q") {
        const pairs = command === "C" ? 3 : 2;
        const points = [];
        for (let pair = 0; pair < pairs; pair++) {
          x = next();
          y = next();
          points.push(point(x, y));
        }
        out += `${command}${points.join(" ")}`;
      } else if (command === "A") {
        const rx = next();
        const ry = next();
        next();
        const large = next();
        const sweep = next();
        x = next();
        y = next();
        out += `A${f(rx)} ${f(ry)} 0 ${large} ${sweep} ${point(x, y)}`;
      } else {
        throw new Error(`unsupported path command ${command}`);
      }
    } while (more());
  }
  return out;
}

/**
 * Path data of a polyline through outline points, `[t, d]` each.
 * @param {Outline} o
 * @param {[number, number][]} points
 */
function trace(o, points) {
  return points.map(([t, d], index) => `${index ? "L" : "M"}${f(o.at(t, d).x)} ${f(o.at(t, d).y)}`).join("");
}

/** Rune-like glyphs, local coordinates about ±2.5, stroked. */
const RUNES = [
  "M0 -2.6V2.6M0 -2.6L2 -1M0 -0.4L2 1.2",
  "M-1.6 2.6V-2.6L1.6 0L-1.6 2.6",
  "M-1.8 -2.6L1.8 2.6M1.8 -2.6L-1.8 2.6",
  "M0 -2.6V2.6M-1.8 -1.2L0 0.4L1.8 -1.2",
  "M-1.4 -2.6V2.6M-1.4 -0.6L1.6 -2.2M-1.4 0.6L1.6 2.4",
  "M-1.8 2.6L0 -2.6L1.8 2.6M-1 0.4H1",
];

// ---- The frames -----------------------------------------------------------------------------

/**
 * Each builder returns the static layer, the animated layer and its motion (a `tf-anim--*`
 * class in table.css: spin turns round tokens and pulses square ones, sway rocks a little,
 * pulse/twinkle/flicker change the opacity, rise lifts and fades, breathe scales a little).
 * @type {Partial<Record<TokenFrame, (o: Outline) => {base: string, anim: string, motion: string}>>}
 */
const BUILDERS = {
  vine(o) {
    const stem = ring(o, 1.6, "tf-sb", 1.5) + ring(o, 3.2, "tf-sb tf-faint", 0.6, 'stroke-dasharray="9 5"');
    const leaf = '<path class="tf-fa tf-sb" stroke-width="0.35" d="M0 0C-2.8-2.4-2.6-6.4 0-9.4C2.6-6.4 2.8-2.4 0 0Z"/><path class="tf-sb" stroke-width="0.35" fill="none" d="M0-0.5V-8.2"/>';
    const leaves = place(o.spots(o.count(17, 1.6, 12), 1.6), leaf, (index) => (index % 2 ? 48 : -48));
    const berries = place(o.spots(o.count(60, 2, 4), 2.4, 0.5), '<circle class="tf-fc" r="1.5"/><circle class="tf-fc" cx="2" cy="-1" r="1.1"/>');
    return { base: stem, anim: leaves + berries, motion: "sway" };
  },

  wood(o) {
    const base =
      ring(o, 3, "tf-sa", 7.4) +
      ring(o, 1.4, "tf-sb", 0.7, 'stroke-dasharray="11 3 17 2 6 4"') +
      ring(o, 3.4, "tf-sb", 0.5, 'stroke-dasharray="6 2 13 5 21 3"') +
      ring(o, 5, "tf-sb", 0.6, 'stroke-dasharray="15 4 8 2"') +
      ring(o, -0.6, "tf-sc", 1) +
      ring(o, 6.8, "tf-sc", 0.9) +
      place(o.spots(5, 3.1, 0.3), '<ellipse class="tf-fb" rx="2" ry="1.2"/><ellipse class="tf-fc" rx="0.8" ry="0.45"/>');
    return { base, anim: ring(o, 3, "tf-sd", 5.4), motion: "pulse" };
  },

  circuit(o) {
    const count = o.count(19, 1, 12);
    const traces = place(o.spots(count, 0.6), (index) =>
      index % 3 === 0
        ? '<path class="tf-sa" fill="none" stroke-width="0.7" d="M0 0V-4L2.4-6.4V-9"/><circle class="tf-fa" cx="2.4" cy="-9.6" r="1.1"/>'
        : index % 3 === 1
          ? '<path class="tf-sa" fill="none" stroke-width="0.7" d="M0 0V-6.5"/><circle class="tf-fb tf-sa" stroke-width="0.5" cy="-7.4" r="1"/>'
          : '<path class="tf-sa" fill="none" stroke-width="0.7" d="M0 0V-3.2L-2-5.2"/><rect class="tf-fa" x="-3" y="-6.2" width="1.8" height="1.8"/>',
    );
    const base = ring(o, 0.6, "tf-sa", 1.3) + ring(o, -1.2, "tf-sb", 0.5) + traces;
    const anim = ring(o, 3.2, "tf-sc", 1.1, 'stroke-dasharray="3 9 1 6" stroke-linecap="round"') + ring(o, 0.6, "tf-sc", 0.5);
    return { base, anim, motion: "spin" };
  },

  runestone(o) {
    const blocks = o.count(22, 3.6, 8);
    const block = o.length(3.6) / blocks;
    const base =
      ring(o, 3.6, "tf-sa", 8.4) +
      ring(o, 3.6, "tf-sb", 8.4, `stroke-dasharray="0.9 ${f(block - 0.9)}"`) +
      ring(o, -0.4, "tf-sb", 0.9) +
      ring(o, 7.6, "tf-sb", 0.9) +
      place(o.spots(blocks, 3.6, 0.5), (index) => `<path class="tf-sc tf-dim" fill="none" stroke-width="0.85" stroke-linecap="round" d="${RUNES[index % RUNES.length]}"/>`);
    const anim = place(o.spots(blocks, 3.6, 0.5), (index) => `<path class="tf-sc" fill="none" stroke-width="0.85" stroke-linecap="round" d="${RUNES[index % RUNES.length]}"/>`);
    return { base, anim, motion: "pulse" };
  },

  filigree(o) {
    const curl = '<path class="tf-sa" fill="none" stroke-width="0.6" stroke-linecap="round" d="M-4.6 0C-4.6-2.6-1.2-2.8-1.1-0.4C-1-1.4-2.8-1.6-2.9-0.2M4.6 0C4.6-2.6 1.2-2.8 1.1-0.4C1-1.4 2.8-1.6 2.9-0.2M0-0.8V-3.2"/>';
    const base =
      ring(o, 0.4, "tf-sa", 1.2) +
      ring(o, 5.6, "tf-sa", 0.7) +
      ring(o, 3, "tf-sb", 3.4, 'stroke-opacity="0.35"') +
      place(o.spots(o.count(13, 3, 12), 4.4), curl) +
      place(o.spots(4, 7.6), '<path class="tf-fa" d="M0-3.6L1.6 0L0 1.4L-1.6 0Z"/>');
    const anim = ring(o, 3, "tf-sc", 3.4, 'pathLength="100" stroke-dasharray="2 23" stroke-linecap="round"');
    return { base, anim, motion: "spin" };
  },

  rivets(o) {
    const count = o.count(11, 3, 12);
    const step = o.length(3) / count;
    const base =
      ring(o, 3, "tf-sa", 7.6) +
      ring(o, -0.6, "tf-sb", 0.9) +
      ring(o, 6.6, "tf-sb", 0.9) +
      ring(o, 3, "tf-sc", 2.8, `stroke-dasharray="0 ${f(step)}" stroke-linecap="round"`) +
      ring(o, 2.6, "tf-sd", 0.9, `stroke-dasharray="0 ${f(step)}" stroke-linecap="round"`);
    const anim = ring(o, 3, "tf-sd", 5, 'pathLength="100" stroke-dasharray="1.5 48.5" stroke-linecap="round"');
    return { base, anim, motion: "spin" };
  },

  crystal(o) {
    const count = o.count(12, 0.5, 10);
    const shard = (/** @type {number} */ index) => {
      const height = index % 2 ? 6.5 : 10;
      const half = index % 2 ? 1.9 : 2.6;
      return `<path class="tf-fa tf-sc" stroke-width="0.4" d="M${-half} 0.5L0 ${-height}L${half} 0.5Z"/><path class="tf-sc" stroke-width="0.3" fill="none" d="M0 ${-height}L${f(half * 0.3)} 0.5"/>`;
    };
    const base = ring(o, 0.4, "tf-sb", 1.4) + place(o.spots(count, 0.4), shard, (index) => (index % 3 === 1 ? 14 : index % 3 === 2 ? -10 : 0));
    const sparkle = `<path class="tf-fc" d="${star(4, 2.4, 0.5)}"/>`;
    const anim = place(o.spots(count, 0.4), (index) => (index % 2 ? "" : `<g transform="translate(0 -10)">${sparkle}</g>`));
    return { base, anim, motion: "twinkle" };
  },

  ember(o) {
    const flame = (/** @type {number} */ scale) =>
      `<path class="tf-fb" d="M0 0C${f(-2.7 * scale)} ${f(-2 * scale)} ${f(-2 * scale)} ${f(-5.6 * scale)} 0 ${f(-9 * scale)}C${f(2 * scale)} ${f(-5.6 * scale)} ${f(2.7 * scale)} ${f(-2 * scale)} 0 0Z"/>` +
      `<path class="tf-fc" d="M0 0C${f(-1.3 * scale)} ${f(-1.2 * scale)} ${f(-1 * scale)} ${f(-3.2 * scale)} 0 ${f(-5 * scale)}C${f(1 * scale)} ${f(-3.2 * scale)} ${f(1.3 * scale)} ${f(-1.2 * scale)} 0 0Z"/>`;
    const count = o.count(12, 1.4, 12);
    const base = ring(o, 1.4, "tf-sa", 2.8) + place(o.spots(count, 1.4), (index) => flame(index % 2 ? 0.75 : 1));
    const anim = place(o.spots(count, 1.4, 0.5), (index) => flame(index % 2 ? 0.6 : 0.85)) + ring(o, 1.4, "tf-sc", 0.8);
    return { base, anim, motion: "flicker" };
  },

  arcane(o) {
    const base =
      ring(o, 0.5, "tf-sa", 1) +
      ring(o, 8.2, "tf-sa", 0.6) +
      ring(o, 1.6, "tf-sb", 0.5, 'pathLength="360" stroke-dasharray="0.6 2.4"');
    const glyphs = place(o.spots(8, 4.6, 0.5), (index) =>
      index % 2
        ? '<circle class="tf-sa" fill="none" stroke-width="0.6" r="1.6"/><circle class="tf-fa" r="0.6"/>'
        : '<path class="tf-sa" fill="none" stroke-width="0.6" stroke-linejoin="round" d="M0-2.2L1.9 1.1H-1.9Z"/>',
    );
    const anim =
      ring(o, 4.6, "tf-sc", 0.8, 'pathLength="96" stroke-dasharray="1 2 7 2" stroke-linecap="round"') + glyphs;
    return { base, anim, motion: "spin" };
  },

  bone(o) {
    const count = o.count(19, 2.6, 10);
    const length = o.length(2.6) / count;
    const half = length * 0.38;
    const bone =
      `<rect class="tf-fa tf-sb" stroke-width="0.4" x="${f(-half)}" y="-1.1" width="${f(half * 2)}" height="2.2" rx="0.6"/>` +
      [-1, 1]
        .map((side) => `<circle class="tf-fa tf-sb" stroke-width="0.4" cx="${f(side * (half + 0.4))}" cy="-1.1" r="1.4"/><circle class="tf-fa tf-sb" stroke-width="0.4" cx="${f(side * (half + 0.4))}" cy="1.1" r="1.4"/>`)
        .join("") +
      `<rect class="tf-fa" x="${f(-half)}" y="-1.05" width="${f(half * 2)}" height="2.1"/>`;
    const base = ring(o, 2.6, "tf-sb", 5.6, 'stroke-opacity="0.55"') + place(o.spots(count, 2.6), bone);
    const anim = ring(o, 2.6, "tf-sc", 7.2);
    return { base, anim, motion: "breathe" };
  },

  coral(o) {
    const branch = (/** @type {number} */ index) =>
      index % 2
        ? '<path class="tf-sb" fill="none" stroke-width="1.3" stroke-linecap="round" d="M0 0V-8M0-4L-3-7M0-5.6L2.6-8.6M-3-7L-3.6-9.4"/>'
        : '<path class="tf-sc" fill="none" stroke-width="1.1" stroke-linecap="round" d="M0 0C-1-3-3-4-3.4-7M0 0C1-3 3-3.6 3.2-6.4M-1.8-4.2L-0.6-6.2"/>';
    const base =
      ring(o, 0.8, "tf-sa", 1.6) +
      ring(o, 2.6, "tf-sa", 0.5, 'stroke-dasharray="1 3"') +
      place(o.spots(o.count(18, 0.8, 8), 0.8), branch, (index) => (index % 3) * 9 - 9);
    const anim = place(o.spots(o.count(24, 6, 6), 6, 0.3), (index) =>
      `<circle class="tf-sd" fill="none" stroke-width="0.4" cx="${index % 2 ? 1.2 : -1}" r="${index % 3 ? 0.9 : 1.4}"/>` +
      `<circle class="tf-sd" fill="none" stroke-width="0.35" cx="${index % 2 ? -0.8 : 1.4}" cy="-3" r="0.6"/>`,
    );
    return { base, anim, motion: "rise" };
  },

  celestial(o) {
    const base =
      ring(o, 3.2, "tf-sa", 6.8) +
      ring(o, -0.2, "tf-sb", 0.6) +
      ring(o, 6.6, "tf-sb", 0.6) +
      place(o.spots(o.count(20, 3.2, 8), 3.2, 0.5), (index) =>
        index === 0
          ? '<path class="tf-fb" d="M-1.4-3.4A3.6 3.6 0 1 0 2.4 2.6A2.8 2.8 0 1 1-1.4-3.4Z"/>'
          : `<path class="tf-fb" d="${star(5, index % 2 ? 2.6 : 1.7, index % 2 ? 1.05 : 0.7)}"/>`,
      );
    const anim = place(o.spots(o.count(16, 3.2, 10), 3.2, 0.1), (index) =>
      `<path class="tf-fc" transform="translate(${index % 2 ? 2 : -1.8} ${index % 3 ? -1.8 : 1.6})" d="${star(4, index % 2 ? 1.3 : 0.9, 0.25)}"/>`,
    );
    return { base, anim, motion: "twinkle" };
  },

  thorns(o) {
    const count = o.count(7, 1.6, 16);
    const base =
      ring(o, 1.6, "tf-sa", 2.2) +
      ring(o, 1.2, "tf-sd", 0.9, 'stroke-dasharray="6 4"') +
      ring(o, 2.4, "tf-sd", 0.9, 'stroke-dasharray="6 4" stroke-dashoffset="5"') +
      place(o.spots(count, 2.2), (index) => `<path class="tf-fa" d="M-1.3 0.5L${index % 2 ? 1.6 : -1.6}-6.2L1.3 0.5Z"/>`, (index) => (index % 2 ? 24 : -24));
    const bud =
      '<path class="tf-fd" d="M0 1.5C-2.5 0.5-3.2-1-3.6-2.6C-1.6-2.2-0.6-1 0 1.5Z"/>' +
      '<path class="tf-fb" d="M0 0C-3.4-1.4-3.6-5.6 0-7.2C3.6-5.6 3.4-1.4 0 0Z"/><path class="tf-fc" d="M0-0.6C-1.5-1.6-1.7-4.4 0-5.2C1.7-4.4 1.5-1.6 0-0.6Z"/>';
    const anim = place(o.spots(4, 3, 0.12), bud);
    return { base, anim, motion: "sway" };
  },

  gears(o) {
    const base =
      ring(o, 2.4, "tf-sa", 4.6) +
      ring(o, -0.4, "tf-sb", 0.8) +
      ring(o, 4.8, "tf-sb", 0.8) +
      ring(o, 2.4, "tf-sb", 1.2, 'pathLength="100" stroke-dasharray="0 12.5" stroke-linecap="round"') +
      place([o.at(0.875, 4), o.at(0.375, 5)], (index) =>
        `<path class="tf-fa tf-sb" stroke-width="0.5" d="${gear(index ? 8 : 10, index ? 5.4 : 6.4, index ? 4.2 : 5.1)}"/><circle class="tf-fb" r="${index ? 1.4 : 1.8}"/>`,
      );
    const anim = ring(o, 6.4, "tf-sc", 2.6, 'pathLength="200" stroke-dasharray="1.6 1.6"');
    return { base, anim, motion: "spin" };
  },

  neon(o) {
    const base =
      ring(o, 1.4, "tf-sd", 3) +
      ring(o, 1.4, "tf-sa", 1.4) +
      ring(o, 5.4, "tf-sd", 1.8) +
      ring(o, 5.4, "tf-sb", 0.8, 'stroke-dasharray="14 2 3 2"');
    const anim = ring(o, 1.4, "tf-sc", 0.6) + ring(o, 5.4, "tf-sc", 0.4, 'stroke-dasharray="14 2 3 2"');
    return { base, anim, motion: "flicker" };
  },

  stainedglass(o) {
    // Panes in three glass colours, split by lead into an inner and an outer row.
    const panes = 3 * Math.max(4, Math.round(o.count(10, 3.4, 12) / 3));
    const glass = ["tf-sa", "tf-sb", "tf-sc"]
      .map((cls, index) => ring(o, 3.4, `${cls} tf-glass`, 6.8, `pathLength="${panes}" stroke-dasharray="1 2" stroke-dashoffset="${-index}"`))
      .join("");
    const lead =
      ring(o, 3.4, "tf-sd", 7.4, `pathLength="${panes}" stroke-dasharray="0.07 0.93" stroke-dashoffset="0.035"`) +
      ring(o, 3.4, "tf-sd", 0.6) +
      ring(o, -0.2, "tf-sd", 1.3) +
      ring(o, 7, "tf-sd", 1.3);
    const anim = ring(o, 3.4, "tf-se", 6.8, 'pathLength="100" stroke-dasharray="9 41"');
    return { base: glass + lead, anim, motion: "spin" };
  },

  rope(o) {
    const strands = o.count(3.4, 3, 30);
    const base =
      ring(o, 3, "tf-sb", 6) +
      ring(o, 3, "tf-sa", 4.8) +
      `<path class="tf-sb" fill="none" stroke-width="0.8" stroke-linecap="round" d="${stamps(o.spots(strands, 3), "M-1.5 2.2L1.5-2.2")}"/>` +
      `<path class="tf-sc" fill="none" stroke-width="0.55" stroke-linecap="round" d="${stamps(o.spots(strands, 3, 0.5), "M-0.9 1L0.4-1.2")}"/>` +
      place([o.at(0.36, 3)], '<ellipse class="tf-fa tf-sb" stroke-width="0.6" rx="3.4" ry="2.8"/><path class="tf-sb" fill="none" stroke-width="0.6" d="M-2.4-1.6C-0.8 0 0.8 0 2.4 1.6M-2.6 0.9C-1 1.9 1 1.4 2.2-1"/><path class="tf-sd" fill="none" stroke-width="1" d="M-3.6-3.2V3.2M3.6-3.2V3.2"/>');
    const tassel =
      '<path class="tf-sa" fill="none" stroke-width="1.5" stroke-linecap="round" d="M-1.3-2.2C-2-5-1.1-7.6-1.8-10.4M1.3-2.2C2-5 1.2-7.6 1.8-10.4"/>' +
      '<path class="tf-sb" fill="none" stroke-width="0.35" d="M-1.8-10.4L-2.6-12.2M-1.8-10.4L-1.2-12.4M1.8-10.4L1.2-12.4M1.8-10.4L2.6-12.2M-2.4-6.4L-0.6-7.6M0.6-5.2L2.3-6.4"/>' +
      '<path class="tf-sd" fill="none" stroke-width="1.6" d="M-2.6-8.4H-0.9M0.9-8.4H2.6"/>';
    return { base, anim: place([o.at(0.36, 4.6)], tassel), motion: "sway" };
  },

  feathers(o) {
    const count = o.count(6.4, 1, 18);
    const spots = o.spots(count, 0.4);
    const tilt = () => 30;
    const vane = "M0 0C-2.2-1.6-3-5.6-1.6-9.6C-1-11-0.4-11.8 0-12.4C0.6-11.6 1.4-10.6 2-9C3-5.6 2.2-1.6 0 0Z";
    const tip = "M-1.7-8.8C-1.1-10.6-0.5-11.6 0-12.4C0.6-11.6 1.4-10.6 2-8.8C1-9.6-0.6-9.6-1.7-8.8Z";
    const anim =
      `<path class="tf-fa tf-sd" stroke-width="0.3" d="${stamps(spots, vane, tilt)}"/>` +
      `<path class="tf-fb" d="${stamps(spots, tip, tilt)}"/>` +
      `<path class="tf-sd" fill="none" stroke-width="0.4" d="${stamps(spots, "M-2.4-4.4L-0.8-5.6M2.4-6.2L0.8-7M-2-7.2L-0.7-8", tilt)}"/>` +
      `<path class="tf-sc" fill="none" stroke-width="0.35" d="${stamps(spots, "M0 0.4L0-11.6", tilt)}"/>`;
    const base =
      ring(o, 0.4, "tf-sd", 2.6) +
      ring(o, 0.4, "tf-sb", 1.2, 'stroke-dasharray="3 2"') +
      place(o.spots(6, 1.4, 0.25), (index) => `<circle class="${index % 2 ? "tf-fe" : "tf-fc"} tf-sd" stroke-width="0.3" r="1.3"/>`);
    return { base, anim, motion: "sway" };
  },

  scales(o) {
    // Two rows of scales, their free edges outward; the inner row overlaps the outer one.
    const count = o.count(5.2, 3.5, 16);
    const scale = "M-3 2V-0.4C-3-2.2-1.5-3.4 0-4.6C1.5-3.4 3-2.2 3-0.4V2Z";
    const shine = "M-1.9-0.8C-1.8-2-0.9-2.9 0-3.6";
    const row = (/** @type {number} */ d, /** @type {number} */ phase) => `<path class="tf-fa tf-sb" stroke-width="0.45" d="${stamps(o.spots(count, d, phase), scale)}"/>`;
    const shines = `${stamps(o.spots(count, 4.8), shine)}${stamps(o.spots(count, 1.6, 0.5), shine)}`;
    const base =
      ring(o, -0.2, "tf-sb", 1.2) +
      row(4.8, 0) +
      row(1.6, 0.5) +
      `<path class="tf-sc tf-dim" fill="none" stroke-width="0.5" stroke-linecap="round" d="${shines}"/>`;
    const anim = `<path class="tf-sc" fill="none" stroke-width="0.6" stroke-linecap="round" d="${shines}"/>`;
    return { base, anim, motion: "pulse" };
  },

  hexshield(o) {
    // A band of hexagonal cells, every other one shifted outward, like a tiled force field.
    const count = 2 * Math.max(8, Math.round(o.length(3.7) / 9));
    const spots = Array.from({ length: count }, (_, index) => o.at(index / count, index % 2 ? 5 : 2.4));
    const hex = "M-3 0L-1.5-2.6L1.5-2.6L3 0L1.5 2.6L-1.5 2.6Z";
    const base =
      ring(o, -0.6, "tf-sb", 0.9) +
      `<path class="tf-fa tf-sb" stroke-width="0.5" stroke-linejoin="round" d="${stamps(spots, hex)}"/>` +
      ring(o, 8.6, "tf-sb", 0.5, 'stroke-dasharray="1 2"');
    const lit = spots.filter((_, index) => index % 5 === 0 || index % 7 === 3);
    const anim = `<path class="tf-fc tf-sc" stroke-width="0.6" stroke-linejoin="round" d="${stamps(lit, "M-2.4 0L-1.2-2.1L1.2-2.1L2.4 0L1.2 2.1L-1.2 2.1Z")}"/>`;
    return { base, anim, motion: "twinkle" };
  },

  tentacles(o) {
    const arms = 5;
    let bodies = "";
    let sheen = "";
    let suckers = "";
    let curls = "";
    for (let arm = 0; arm < arms; arm++) {
      const start = arm / arms + 0.03;
      const span = 0.17;
      const steps = 16;
      /** @type {[number, number, number][]} t, centre line, width */
      const line = [];
      for (let step = 0; step <= steps; step++) {
        const u = step / steps;
        // The middle of an arm swells out from the rim, its tip comes back to lie on it.
        line.push([start + span * u, 1.4 + (2.4 + 2.6 * Math.sin(u * Math.PI * 1.6 + arm * 1.3)) * (1 - 0.7 * u), 7 * (1 - u) ** 0.8 + 0.6]);
      }
      bodies += trace(o, [...line.map(([t, d, w]) => /** @type {[number, number]} */ ([t, d + w / 2])), ...line.reverse().map(([t, d, w]) => /** @type {[number, number]} */ ([t, d - w / 2]))]) + "Z";
      line.reverse();
      sheen += trace(o, line.slice(0, 12).map(([t, d, w]) => [t, d + w * 0.22]));
      for (let step = 1; step < 13; step += 2) {
        const [t, d, w] = line[step];
        const spot = o.at(t, d - w * 0.22);
        const r = Math.max(0.35, w * 0.13);
        suckers += `M${f(spot.x - r)} ${f(spot.y)}A${f(r)} ${f(r)} 0 1 0 ${f(spot.x + r)} ${f(spot.y)}A${f(r)} ${f(r)} 0 1 0 ${f(spot.x - r)} ${f(spot.y)}Z`;
      }
      const [t, d] = line[steps];
      const end = o.at(t, d);
      // The tip curls in towards the token.
      curls += moved("M0 0C2.4 0 3.6 1.8 2.6 3.4C1.8 4.4 0.3 3.7 1 2.7", end, end.a);
    }
    const anim =
      `<path class="tf-fa tf-sb" stroke-width="0.5" stroke-linejoin="round" d="${bodies}"/>` +
      `<path class="tf-sa" fill="none" stroke-width="1.1" stroke-linecap="round" d="${curls}"/>` +
      `<path class="tf-sc tf-faint" fill="none" stroke-width="0.5" stroke-linecap="round" d="${sheen}"/>` +
      `<path class="tf-fc tf-sb" stroke-width="0.25" d="${suckers}"/>`;
    return { base: ring(o, 0.6, "tf-sd", 2.2), anim, motion: "sway" };
  },

  chains(o) {
    // Links alternate: one seen from the side, one edge-on.
    const count = 2 * Math.max(6, Math.round(o.length(3) / 12));
    const spots = o.spots(count, 3);
    const face = spots.filter((_, index) => index % 2 === 0);
    const edge = spots.filter((_, index) => index % 2 === 1);
    const link = "M-2.6-1.7H2.6A1.7 1.7 0 0 1 2.6 1.7H-2.6A1.7 1.7 0 0 1-2.6-1.7Z";
    const base =
      `<path class="tf-sb" fill="none" stroke-width="2" d="${stamps(face, link)}"/>` +
      `<path class="tf-sa" fill="none" stroke-width="1.1" d="${stamps(face, link)}"/>` +
      `<path class="tf-fa tf-sb" stroke-width="0.5" d="${stamps(edge, "M-3.4-0.6H3.4V0.6H-3.4Z")}"/>`;
    const anim = `<path class="tf-sc" fill="none" stroke-width="0.45" stroke-linecap="round" d="${stamps(face, "M-2.3-1.7H1.6")}${stamps(edge, "M-2.8-0.6H2.2")}"/>`;
    return { base, anim, motion: "pulse" };
  },

  lightning(o) {
    const random = parkMiller(o.shape === "round" ? 7 : 11);
    /** @param {number} start @param {number} span @param {number} steps */
    const bolt = (start, span, steps) => {
      /** @type {[number, number][]} */
      const points = [];
      for (let step = 0; step <= steps; step++) points.push([start + (span * step) / steps, step === 0 || step === steps ? 3 : 0.8 + random() * 6.4]);
      const fork = points[Math.floor(steps / 2)];
      return trace(o, points) + trace(o, [fork, [fork[0] + span * 0.12, 9 + random() * 3], [fork[0] + span * 0.2, 11.5]]);
    };
    let dim = "";
    let bright = "";
    for (let index = 0; index < 5; index++) {
      dim += bolt(index / 5 + 0.1, 0.13, 7);
      bright += bolt(index / 5 + 0.02, 0.15, 8);
    }
    const base =
      ring(o, 3.6, "tf-sa", 7.6) +
      ring(o, 0.2, "tf-sb", 0.8) +
      `<path class="tf-sb" fill="none" stroke-width="0.6" stroke-linejoin="round" d="${dim}"/>`;
    const anim =
      `<path class="tf-sb" fill="none" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round" d="${bright}"/>` +
      `<path class="tf-sc" fill="none" stroke-width="0.6" stroke-linejoin="round" stroke-linecap="round" d="${bright}"/>`;
    return { base, anim, motion: "strike" };
  },

  radiant(o) {
    const count = 2 * Math.max(8, Math.round(o.count(5, 1, 24) / 2));
    const spots = o.spots(count, 0.6);
    const base =
      `<path class="tf-fa tf-sb" stroke-width="0.3" stroke-linejoin="round" d="${stamps(spots, (index) => (index % 2 ? "M-0.9 0L0-6L0.9 0Z" : "M-1.4 0L0-11L1.4 0Z"))}"/>` +
      ring(o, 0.6, "tf-sb", 1.8) +
      ring(o, 0.6, "tf-sa", 0.8);
    const anim = `<path class="tf-sc" fill="none" stroke-width="0.45" stroke-linecap="round" d="${stamps(o.spots(count, 1.6, 0.25), (index) => (index % 2 ? "M0 0L0-5" : "M0 0L0-9"))}"/>`;
    return { base, anim, motion: "spin" };
  },

  web(o) {
    const random = parkMiller(o.shape === "round" ? 5 : 3);
    const count = o.count(21, 0, 12);
    const threads = Array.from({ length: count }, (_, index) => (index + 0.5) / count + (random() - 0.5) * 0.25 / count);
    let radials = "";
    for (const t of threads) radials += trace(o, [[t, -0.5], [t, 12.6]]);
    let rings = "";
    for (const [ringIndex, d] of [3.2, 6.8, 10.4].entries()) {
      for (let index = 0; index < count; index++) {
        // The outer rings are torn in a few places.
        if (ringIndex && random() < 0.12 * ringIndex) continue;
        const t0 = threads[index];
        const t1 = index + 1 < count ? threads[index + 1] : threads[0] + 1;
        const a = o.at(t0, d);
        const b = o.at(t1, d);
        const sag = o.at((t0 + t1) / 2, d - 1.3);
        rings += `M${f(a.x)} ${f(a.y)}Q${f(sag.x)} ${f(sag.y)} ${f(b.x)} ${f(b.y)}`;
      }
    }
    const dew = place(o.spots(5, 6.2, 0.35), '<circle class="tf-fd" r="0.7"/>');
    const base =
      `<path class="tf-sa" fill="none" stroke-width="0.35" d="${radials}"/>` +
      `<path class="tf-sa" fill="none" stroke-width="0.3" d="${rings}"/>` +
      dew;
    const spider =
      `<path class="tf-sa" fill="none" stroke-width="0.3" d="${trace(o, [[0.14, 12.6], [0.14, 8]])}"/>` +
      place(
        [o.at(0.14, 6.4)],
        '<path class="tf-sa" fill="none" stroke-width="0.5" stroke-linecap="round" d="M-0.6-0.3L-2.6-2L-3.4-0.2M-0.6 0L-2.8 0.4L-3.4 2.2M-0.6 0.3L-2.2 1.8L-2.4 3.6M-0.4 0.5L-1.2 2.6L-0.8 4.2M0.6-0.3L2.6-2L3.4-0.2M0.6 0L2.8 0.4L3.4 2.2M0.6 0.3L2.2 1.8L2.4 3.6M0.4 0.5L1.2 2.6L0.8 4.2"/>' +
          '<ellipse class="tf-fb tf-sa" stroke-width="0.25" cy="-1.4" rx="1.1" ry="1"/><ellipse class="tf-fb tf-sa" stroke-width="0.25" cy="1.6" rx="1.7" ry="2"/><path class="tf-fc" d="M0 0.6L0.7 1.6L0 2.6L-0.7 1.6Z"/>',
        () => 180,
      );
    return { base, anim: spider, motion: "sway" };
  },
  helm(o) {
    // A ship's wheel: a wooden rim bound with brass, and turned handles that rock as if steering.
    const handle =
      '<path class="tf-fa tf-sb" stroke-width="0.4" d="M-0.9 0.5V-3.2C-1.9-3.8-1.9-5.2-1-5.8C-1.8-6.6-1.6-8.4 0-9.4C1.6-8.4 1.8-6.6 1-5.8C1.9-5.2 1.9-3.8 0.9-3.2V0.5Z"/>' +
      '<path class="tf-sc" fill="none" stroke-width="0.35" stroke-linecap="round" d="M-0.4-4.4V-1M-0.5-8.4C-0.7-7.6-0.6-6.8-0.3-6.2"/>';
    const base =
      ring(o, 2.8, "tf-sb", 7.4) +
      ring(o, 2.8, "tf-sa", 6) +
      ring(o, 2.6, "tf-sc", 0.5, 'stroke-dasharray="12 3 7 2 16 3" stroke-opacity="0.6"') +
      ring(o, 0.2, "tf-sd", 1.1) +
      ring(o, 5, "tf-sd", 1.1) +
      place(o.spots(8, 2.6), '<rect class="tf-fd tf-sb" stroke-width="0.35" x="-1.5" y="-3.2" width="3" height="6.4" rx="0.6"/><circle class="tf-fb" r="0.55"/>');
    const anim = place(o.spots(8, 5.4), `<g transform="scale(1.45)">${handle}</g>`);
    return { base, anim, motion: "sway" };
  },

  porthole(o) {
    // A brass porthole: a heavy ring with hex bolts, a hinge and a dog clamp, light catching the
    // glass at its edge.
    const bolt = '<path class="tf-fd tf-sb" stroke-width="0.35" d="M-1.5 0L-0.75-1.3H0.75L1.5 0L0.75 1.3H-0.75Z"/><circle class="tf-fc" cx="-0.3" cy="-0.3" r="0.35"/>';
    const base =
      ring(o, 3.4, "tf-sb", 8.6) +
      ring(o, 3.4, "tf-sa", 7.2) +
      ring(o, 1.2, "tf-sc", 0.6, 'stroke-opacity="0.8"') +
      ring(o, 6.6, "tf-sb", 0.9) +
      ring(o, -0.4, "tf-sb", 1.4) +
      place(o.spots(10, 3.6, 0.5), bolt) +
      place([o.at(0.75, 6.6)], '<rect class="tf-fa tf-sb" stroke-width="0.45" x="-3.6" y="-4" width="7.2" height="4.6" rx="1"/><path class="tf-sb" fill="none" stroke-width="0.6" d="M-2.6-2H2.6"/>') +
      place([o.at(0.25, 7)], '<path class="tf-fa tf-sb" stroke-width="0.45" d="M-1.6 0.6V-3.6H1.6V0.6Z"/><circle class="tf-fd tf-sb" stroke-width="0.4" cy="-5" r="2"/>');
    const anim =
      ring(o, -1.6, "tf-se", 1.2, 'pathLength="100" stroke-dasharray="9 2 3 86" stroke-dashoffset="-80" stroke-linecap="round"') +
      ring(o, 3.4, "tf-se", 1, 'pathLength="100" stroke-dasharray="6 94" stroke-dashoffset="-82" stroke-linecap="round"');
    return { base, anim, motion: "pulse" };
  },

  lifebuoy(o) {
    // A ring buoy: white with four red bands and a grab line looped round it between the bands.
    const quarters = 4;
    const bands = ring(o, 4, "tf-sb", 7.6, `pathLength="${quarters * 4}" stroke-dasharray="1.15 2.85" stroke-dashoffset="0.575"`);
    let line = "";
    for (let index = 0; index < quarters; index++) {
      const from = index / quarters + 0.06;
      const to = (index + 1) / quarters - 0.06;
      // The line hangs loose between two lashings, out past the ring.
      const points = Array.from({ length: 9 }, (_, step) => {
        const u = step / 8;
        return /** @type {[number, number]} */ ([from + (to - from) * u, 7.6 + Math.sin(u * Math.PI) * 3.2]);
      });
      line += trace(o, points);
    }
    const lashings = place(o.spots(quarters, 4, 0.24), '<path class="tf-sd" fill="none" stroke-width="0.9" d="M-0.9-4.4V4.2M0.9-4.4V4.2"/>');
    const base =
      ring(o, 4, "tf-sd", 9) +
      ring(o, 4, "tf-sa", 7.6) +
      bands +
      `<path class="tf-sd" fill="none" stroke-width="2.4" stroke-linecap="round" d="${line}"/>` +
      `<path class="tf-sc" fill="none" stroke-width="1.2" stroke-linecap="round" stroke-dasharray="1.4 0.9" d="${line}"/>` +
      lashings;
    const anim = ring(o, 2.4, "tf-se", 1.6, 'pathLength="100" stroke-dasharray="14 11" stroke-linecap="round"');
    return { base, anim, motion: "breathe" };
  },

  compassrose(o) {
    // A compass card: a band of degree marks that turns, and the points of the winds over it,
    // north in the token's colour.
    const point = (/** @type {number} */ index) => {
      const cardinal = index % 2 === 0;
      const length = cardinal ? 13 : 8;
      const half = cardinal ? 3.2 : 2.2;
      const lit = index === 0 ? "tf-fe" : "tf-fa";
      return `<path class="${lit} tf-sb" stroke-width="0.4" stroke-linejoin="round" d="M0 1L0 ${-length}L${half} 1Z"/><path class="tf-fd tf-sb" stroke-width="0.4" stroke-linejoin="round" d="M0 1L0 ${-length}L${-half} 1Z"/>`;
    };
    const base =
      ring(o, 3.6, "tf-sb", 6.6) +
      ring(o, 3.6, "tf-sa", 5.4) +
      ring(o, 3.6, "tf-sd", 0.4) +
      place(o.spots(8, 0.6), point) +
      place([o.at(0, 15.4)], '<path class="tf-fe tf-sb" stroke-width="0.35" d="M-1.8 1.8V-1.8L1.8 1.8V-1.8" fill="none"/>');
    const anim =
      ring(o, 2.2, "tf-sb", 2, 'pathLength="360" stroke-dasharray="0.7 4.3"') +
      ring(o, 5, "tf-sb", 2, 'pathLength="360" stroke-dasharray="0.7 9.3"') +
      ring(o, 4.6, "tf-sc", 2.8, 'pathLength="360" stroke-dasharray="1.6 43.4"');
    return { base, anim, motion: "spin" };
  },

  waves(o) {
    // Rolling waves: a band of sea round the token with curling foam crests that travel on.
    const count = o.count(13, 3, 10);
    const crest =
      '<path class="tf-fa tf-sb" stroke-width="0.35" d="M-6 1.6C-4.4 1.2-3.2-0.8-1.8-3.6C-0.6-6 1.8-7.4 3.8-6.4C5.6-5.4 5.4-2.8 3.6-2.4C2.4-2.2 1.8-3.4 2.6-4C1.2-4.2 0.4-2.4 0.6-0.4C0.8 0.8 1.8 1.4 2.6 1.6Z"/>' +
      '<path class="tf-sc" fill="none" stroke-width="0.7" stroke-linecap="round" d="M-3.6-0.6C-2.6-2.6-1.4-4.8 0.4-5.8C1.8-6.6 3.6-6.4 4.4-5"/>';
    const base =
      ring(o, 2.6, "tf-sd", 6) +
      ring(o, 1.4, "tf-sb", 1.2) +
      ring(o, 4.4, "tf-sc", 0.5, 'stroke-dasharray="3 2 1 2" stroke-opacity="0.6"');
    const anim =
      place(o.spots(count, 3.4), crest) +
      place(o.spots(count, 7.2, 0.5), '<circle class="tf-fc" r="0.7"/><circle class="tf-fc" cx="1.6" cy="-0.6" r="0.45"/>');
    return { base, anim, motion: "spin" };
  },
};
