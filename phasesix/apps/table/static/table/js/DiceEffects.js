// @ts-check
import { effectEnabled } from "./effectSettings.js";

/**
 * Effects for dice events: the `effects` map of a `dice.rolled` payload names one effect per
 * event (`one`, `six`, `explode`, `crit`, `megacrit`), chosen by the roller. Effects are DOM
 * animations in the dice layer plus a glow on the 3D die; register more with
 * `registerDiceEffect`.
 *
 * With `prefers-reduced-motion`, the local "reduce effects" setting or the dice switch of the
 * Performance tab (effectSettings.js), moving effects (all but glow) fall back to a still glow;
 * the seafaring ones show a still picture of themselves instead (foam, smoke, coins).
 * Every effect is over within about 1.5 s and adds at most a few dozen small elements that
 * only animate transform and opacity.
 *
 * @typedef {"one" | "six" | "explode" | "crit" | "megacrit"} DiceEvent
 *
 * @typedef {Object} EffectContext
 * @property {DiceEvent} event
 * @property {HTMLElement} layer  the dice layer (positioned like the table root)
 * @property {HTMLElement} shakeTarget  element a shake moves
 * @property {number} x  die centre in layer coordinates
 * @property {number} y
 * @property {number} size  die size in px
 * @property {string} color  colour of the event: its own, or the roller's colour shaded for it
 * @property {boolean} tinted  the colour is the roller's (effects with colours of their own follow it)
 * @property {boolean} reduced  effects are reduced
 * @property {(intensity: number, ms: number) => void} glowDie  light up the 3D die
 *
 * @typedef {(context: EffectContext) => void} DiceEffect
 */

/** Fallback colours; table.css can override them with `--dice-<event>` on the dice layer. */
const EVENT_COLORS = {
  one: "#e5484d",
  six: "#f2c14e",
  explode: "#ff9f43",
  crit: "#46c97a",
  megacrit: "#b07cff",
};

/** @type {Record<string, DiceEffect>} */
const EFFECTS = {
  none: () => {},
  glow: (context) => {
    context.glowDie(1.2, 900);
    ring(context, context.reduced ? 0 : 700);
  },
  burst: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(1, 600);
    ring(context, 500);
    sparks(context);
  },
  shake: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(0.8, 600);
    context.shakeTarget.animate(
      [0, -6, 5, -4, 3, -2, 0].map((dx, index) => ({ transform: `translate(${dx}px, ${index % 2 ? 2 : -2}px)` })),
      { duration: 420, easing: "ease-out" },
    );
  },
  flash: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(1.4, 900);
    const flash = fxElement(context, "dice-fx dice-fx--flash");
    flash.style.background = `radial-gradient(circle at ${context.x}px ${context.y}px, ${context.color} 0, transparent 60%)`;
    flash.animate([{ opacity: 0.55 }, { opacity: 0 }], { duration: 650, easing: "ease-out" }).finished.then(() => flash.remove(), () => flash.remove());
  },
  // Sparks and ash rising off the die as if it were hot.
  embers: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(0.9, 1100);
    embers(context);
  },
  // A circle of runes framing the die, turning as it fades in and out.
  runes: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(1, 1300);
    runeCircle(context);
  },
  // Two fast ripples across the table and dust thrown outwards.
  shockwave: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(1.2, 500);
    shockwave(context);
  },
  // For a 1: the table cracks around the die and a puff of smoke rises.
  crack: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(0.6, 500);
    crack(context);
  },
  // Forked lightning leaps from the die, strikes twice and flickers out.
  lightning: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(1.5, 700);
    lightning(context);
  },
  // Ice crystals grow outwards from the die in six arms, then shatter into glittering shards.
  frostbloom: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(0.9, 1100);
    frostBloom(context);
  },
  // Shooting stars fall onto the die from above and it flares up like a new star.
  starfall: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(1.2, 900);
    starfall(context);
  },
  // A whirlpool of light spirals into the die, which swallows it with a soft pop.
  vortex: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(1.3, 1400);
    vortex(context);
  },
  // A party popper: paper confetti bursts up and tumbles down around the die.
  confetti: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(0.9, 700);
    confetti(context);
  },
  // Rays of light fan out behind the die under a bright halo, with a few twinkles.
  halo: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(1.4, 1300);
    halo(context);
  },
  // Shadowy tendrils creep out from under the die, curl and pull back into it.
  tendrils: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(0.5, 900);
    tendrils(context);
  },
  // A flower opens around the die, then the wind carries its petals away.
  petals: (context) => {
    if (context.reduced) return EFFECTS.glow(context);
    context.glowDie(0.8, 1000);
    petals(context);
  },
  // A breaker rolls in, rears over the die and crashes onto it in foam and spray.
  tidalwave: (context) => {
    context.glowDie(1, 1000);
    if (context.reduced) return tidalWaveStill(context);
    tidalWave(context);
  },
  // A cannon's muzzle flash and recoil, burning powder and a billow of smoke.
  cannonfire: (context) => {
    context.glowDie(1.5, 500);
    if (context.reduced) return cannonFireStill(context);
    cannonFire(context);
  },
  // A fountain of gold coins spins up off the die and rains down round it, glinting.
  doubloons: (context) => {
    context.glowDie(1.1, 1000);
    if (context.reduced) return doubloonsStill(context);
    doubloons(context);
  },
};

/**
 * The effect pickers' groups, in their order; "none" stands before them and effects registered
 * later after them.
 * @type {[string, string[]][]}
 */
export const DICE_EFFECT_GROUPS = [
  ["light", ["glow", "flash", "halo", "starfall"]],
  ["impact", ["burst", "shake", "shockwave", "crack", "lightning"]],
  ["magic", ["runes", "vortex", "tendrils", "frostbloom", "embers"]],
  ["festive", ["confetti", "petals"]],
  ["seafaring", ["tidalwave", "cannonfire", "doubloons"]],
];

/** Names of the registered effects. */
export function diceEffectNames() {
  return Object.keys(EFFECTS);
}

/**
 * @param {string} name
 * @param {DiceEffect} effect
 */
export function registerDiceEffect(name, effect) {
  EFFECTS[name] = effect;
}

/**
 * The colour of an event, from the layer's CSS or the fallback.
 * @param {HTMLElement} layer
 * @param {DiceEvent} event
 */
export function eventColor(layer, event) {
  return getComputedStyle(layer).getPropertyValue(`--dice-${event}`).trim() || EVENT_COLORS[event];
}

/** How each event shades the roller's colour: towards black (negative) or white. */
const EVENT_SHADES = { one: -0.35, six: 0, explode: 0.12, crit: 0.28, megacrit: 0.42 };

/** @type {CanvasRenderingContext2D | null | undefined} */
let colorParser;

/**
 * A CSS colour (hex, `hsl()`, …) as `[r, g, b]`, or null when it is no colour.
 * @param {string} color
 * @returns {[number, number, number] | null}
 */
function rgb(color) {
  if (colorParser === undefined) colorParser = document.createElement("canvas").getContext("2d");
  if (!colorParser) return null;
  // The canvas reads any CSS colour and gives an opaque one back as #rrggbb.
  colorParser.fillStyle = "#010203";
  colorParser.fillStyle = color;
  const value = String(colorParser.fillStyle);
  if (!/^#[0-9a-f]{6}$/i.test(value) || (value === "#010203" && color.toLowerCase() !== "#010203")) return null;
  const number = parseInt(value.slice(1), 16);
  return [(number >> 16) & 255, (number >> 8) & 255, number & 255];
}

/**
 * `base` mixed towards white (`amount` > 0) or black (< 0), as #rrggbb.
 * @param {string} base
 * @param {number} amount  -1…1
 */
export function mixColor(base, amount) {
  const channels = rgb(base);
  if (!channels) return base;
  const target = amount > 0 ? 255 : 0;
  const share = Math.abs(amount);
  return `#${channels.map((channel) => Math.round(channel + (target - channel) * share).toString(16).padStart(2, "0")).join("")}`;
}

/**
 * The colour of an event in the roller's colour: darker for a 1, brighter for criticals, so
 * the events stay apart.
 * @param {string} base
 * @param {DiceEvent} event
 */
export function tintColor(base, event) {
  return mixColor(base, EVENT_SHADES[event] ?? 0);
}

/**
 * Play an effect; unknown names do nothing. `tint`: the roller's colour, which the effect uses
 * (shaded for the event) instead of the event's own colour.
 * @param {string | undefined} name
 * @param {Omit<EffectContext, "color" | "reduced" | "tinted"> & {tint?: string | null}} context
 */
export function playDiceEffect(name, { tint, ...context }) {
  const effect = name && Object.hasOwn(EFFECTS, name) ? EFFECTS[name] : null;
  if (!effect) return;
  const color = tint ? tintColor(tint, context.event) : eventColor(context.layer, context.event);
  effect({ ...context, color, tinted: !!tint, reduced: !effectEnabled("dice") });
}

/**
 * @param {EffectContext} context
 * @param {string} className
 */
function fxElement(context, className) {
  const element = document.createElement("div");
  element.className = className;
  element.dataset.event = context.event;
  context.layer.append(element);
  return element;
}

/**
 * A coloured ring around the die; `ms` 0 shows it still for a moment.
 * @param {EffectContext} context
 * @param {number} ms
 */
function ring(context, ms) {
  const element = fxElement(context, "dice-fx dice-fx--ring");
  const size = context.size * 1.9;
  Object.assign(element.style, {
    left: `${context.x - size / 2}px`,
    top: `${context.y - size / 2}px`,
    width: `${size}px`,
    height: `${size}px`,
    color: context.color,
  });
  const keyframes = ms
    ? [{ opacity: 0.95, transform: "scale(0.6)" }, { opacity: 0, transform: "scale(1.5)" }]
    : [{ opacity: 0.9 }, { opacity: 0.9, offset: 0.7 }, { opacity: 0 }];
  element.animate(keyframes, { duration: ms || 1200, easing: "ease-out" }).finished.then(() => element.remove(), () => element.remove());
}

/** @param {EffectContext} context */
function sparks(context) {
  const count = 14;
  for (let index = 0; index < count; index++) {
    const spark = fxElement(context, "dice-fx dice-fx--spark");
    const angle = (index / count) * Math.PI * 2 + Math.random() * 0.4;
    const distance = context.size * (1.2 + Math.random() * 1.3);
    Object.assign(spark.style, { left: `${context.x}px`, top: `${context.y}px`, background: context.color, color: context.color });
    spark
      .animate(
        [
          { transform: "translate(-50%, -50%) scale(1)", opacity: 1 },
          {
            transform: `translate(calc(-50% + ${Math.cos(angle) * distance}px), calc(-50% + ${Math.sin(angle) * distance}px)) scale(0.3)`,
            opacity: 0,
          },
        ],
        { duration: 550 + Math.random() * 250, easing: "cubic-bezier(0.2, 0.7, 0.3, 1)" },
      )
      .finished.then(() => spark.remove(), () => spark.remove());
  }
}

/**
 * Animate an effect element and remove it when done.
 * @param {Element} element
 * @param {Keyframe[]} keyframes
 * @param {KeyframeAnimationOptions} options
 */
function play(element, keyframes, options) {
  element.animate(keyframes, options).finished.then(() => element.remove(), () => element.remove());
}

/**
 * An element of `size` px centred on the die.
 * @param {EffectContext} context
 * @param {string} className
 * @param {number} size
 */
function centred(context, className, size) {
  const element = fxElement(context, className);
  Object.assign(element.style, {
    left: `${context.x - size / 2}px`,
    top: `${context.y - size / 2}px`,
    width: `${size}px`,
    height: `${size}px`,
    color: context.color,
  });
  return element;
}

/** @param {EffectContext} context */
function embers(context) {
  const count = 16;
  for (let index = 0; index < count; index++) {
    // Most are glowing sparks in the event colour, some grey ash flakes.
    const ash = index % 4 === 3;
    const ember = fxElement(context, ash ? "dice-fx dice-fx--ash" : "dice-fx dice-fx--ember");
    const startX = context.x + (Math.random() - 0.5) * context.size * 0.9;
    const startY = context.y + (Math.random() - 0.3) * context.size * 0.5;
    Object.assign(ember.style, { left: `${startX}px`, top: `${startY}px`, color: context.color });
    const rise = context.size * (1.4 + Math.random() * 1.6);
    const sway = context.size * (Math.random() - 0.5) * 0.8;
    const scale = 0.6 + Math.random() * 0.8;
    play(
      ember,
      [
        { transform: `translate(-50%, -50%) scale(${scale})`, opacity: 0 },
        { transform: `translate(calc(-50% + ${sway * 0.3}px), calc(-50% - ${rise * 0.25}px)) scale(${scale})`, opacity: 1, offset: 0.15 },
        { transform: `translate(calc(-50% - ${sway * 0.4}px), calc(-50% - ${rise * 0.6}px)) scale(${scale * 0.8})`, opacity: 0.8, offset: 0.55 },
        { transform: `translate(calc(-50% + ${sway}px), calc(-50% - ${rise}px)) scale(${scale * 0.4})`, opacity: 0 },
      ],
      { duration: 900 + Math.random() * 500, delay: Math.random() * 200, easing: "cubic-bezier(0.3, 0.6, 0.5, 1)", fill: "backwards" },
    );
  }
}

/** Elder futhark, drawn round the circle. */
const RUNES = "ᚠᚢᚦᚨᚱᚲᚷᚹᚺᚾᛁᛃ";

/** @param {EffectContext} context */
function runeCircle(context) {
  const size = context.size * 2.6;
  const element = centred(context, "dice-fx dice-fx--runes", size);
  const glyphs = [...RUNES]
    .map((rune, index) => {
      const angle = (index / RUNES.length) * 360;
      return `<text transform="rotate(${angle} 50 50)" x="50" y="11.5">${rune}</text>`;
    })
    .join("");
  element.innerHTML =
    '<svg viewBox="0 0 100 100" aria-hidden="true">' +
    '<circle cx="50" cy="50" r="47" class="dice-fx__rune-rim"/>' +
    '<circle cx="50" cy="50" r="38" class="dice-fx__rune-rim"/>' +
    '<circle cx="50" cy="50" r="35" class="dice-fx__rune-ticks" pathLength="96"/>' +
    `<g class="dice-fx__rune-glyphs">${glyphs}</g></svg>`;
  play(
    element,
    [
      { opacity: 0, transform: "rotate(-40deg) scale(0.7)" },
      { opacity: 1, transform: "rotate(-10deg) scale(1)", offset: 0.25 },
      { opacity: 1, transform: "rotate(20deg) scale(1)", offset: 0.7 },
      { opacity: 0, transform: "rotate(45deg) scale(1.08)" },
    ],
    { duration: 1400, easing: "ease-out" },
  );
}

/** @param {EffectContext} context */
function shockwave(context) {
  for (const [delay, scale, width] of [[0, 3.2, 4], [140, 2.4, 2]]) {
    const wave = centred(context, "dice-fx dice-fx--wave", context.size);
    wave.style.borderWidth = `${width}px`;
    play(
      wave,
      [
        { opacity: 0.9, transform: "scale(0.5)" },
        { opacity: 0, transform: `scale(${scale})` },
      ],
      { duration: 650, delay, easing: "cubic-bezier(0.1, 0.8, 0.3, 1)", fill: "backwards" },
    );
  }
  // The pressure flash at the centre.
  const core = centred(context, "dice-fx dice-fx--core", context.size * 1.4);
  play(core, [{ opacity: 0.8, transform: "scale(0.6)" }, { opacity: 0, transform: "scale(1.3)" }], {
    duration: 380,
    easing: "ease-out",
  });
  // Dust thrown flat across the table.
  const count = 18;
  for (let index = 0; index < count; index++) {
    const dust = fxElement(context, "dice-fx dice-fx--dust");
    const angle = (index / count) * Math.PI * 2 + Math.random() * 0.3;
    const from = context.size * 0.6;
    const to = context.size * (1.7 + Math.random() * 0.8);
    Object.assign(dust.style, { left: `${context.x}px`, top: `${context.y}px` });
    play(
      dust,
      [
        { transform: `translate(calc(-50% + ${Math.cos(angle) * from}px), calc(-50% + ${Math.sin(angle) * from}px))`, opacity: 0.9 },
        { transform: `translate(calc(-50% + ${Math.cos(angle) * to}px), calc(-50% + ${Math.sin(angle) * to}px)) scale(0.5)`, opacity: 0 },
      ],
      { duration: 700 + Math.random() * 200, easing: "cubic-bezier(0.1, 0.7, 0.3, 1)" },
    );
  }
}

/**
 * A crack wandering outwards from `start` in a 100×100 box: its points, each step turning a
 * little from the last.
 * @param {[number, number]} start
 * @param {number} angle
 * @param {number} length  in box units
 * @returns {[number, number][]}
 */
function crackPoints(start, angle, length) {
  /** @type {[number, number][]} */
  const points = [start];
  const steps = 7;
  let [x, y] = start;
  for (let step = 0; step < steps; step++) {
    angle += (Math.random() - 0.5) * 0.9;
    const reach = (length / steps) * (0.7 + Math.random() * 0.6);
    x += Math.cos(angle) * reach;
    y += Math.sin(angle) * reach;
    points.push([x, y]);
  }
  return points;
}

/** @param {[number, number][]} points */
function polyline(points) {
  return points.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
}

/** @param {EffectContext} context */
function crack(context) {
  const size = context.size * 3;
  const element = centred(context, "dice-fx dice-fx--crack", size);
  const lines = [];
  const count = 5;
  for (let index = 0; index < count; index++) {
    // From the die's edge (a sixth of the box) outwards.
    const angle = (index / count) * Math.PI * 2 + Math.random() * 0.8;
    const start = /** @type {[number, number]} */ ([50 + Math.cos(angle) * 15, 50 + Math.sin(angle) * 15]);
    const main = crackPoints(start, angle, 22 + Math.random() * 14);
    lines.push(`<polyline points="${polyline(main)}" pathLength="1"/>`);
    // A thinner branch splits off halfway.
    const fork = main[3 + Math.floor(Math.random() * 2)];
    const branch = crackPoints(fork, angle + (Math.random() < 0.5 ? -0.8 : 0.8), 8 + Math.random() * 8);
    lines.push(`<polyline class="dice-fx__branch" points="${polyline(branch)}" pathLength="1"/>`);
  }
  element.innerHTML = `<svg viewBox="0 0 100 100" aria-hidden="true">${lines.join("")}</svg>`;
  for (const line of element.querySelectorAll("polyline")) {
    const branch = line.classList.contains("dice-fx__branch");
    line.animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], {
      duration: branch ? 180 : 260,
      delay: branch ? 160 : 0,
      easing: "cubic-bezier(0.2, 0.9, 0.3, 1)",
      fill: "both",
    });
  }
  play(element, [{ opacity: 1 }, { opacity: 1, offset: 0.6 }, { opacity: 0 }], { duration: 1400, easing: "ease-in" });
  // A puff of smoke rising from the die.
  for (let index = 0; index < 3; index++) {
    const puff = centred(context, "dice-fx dice-fx--smoke", context.size * (0.9 + index * 0.25));
    const drift = (Math.random() - 0.5) * context.size * 0.6;
    play(
      puff,
      [
        { opacity: 0, transform: "translate(0, 0) scale(0.5)" },
        { opacity: 0.55, transform: `translate(${drift * 0.3}px, ${-context.size * 0.3}px) scale(0.9)`, offset: 0.3 },
        { opacity: 0, transform: `translate(${drift}px, ${-context.size * 1.3}px) scale(1.6)` },
      ],
      { duration: 1200, delay: 80 + index * 110, easing: "ease-out", fill: "backwards" },
    );
  }
}

/** Counts SVG gradients, so that dice playing at once never share an id. */
let gradientCount = 0;

/** @param {string} name  a fresh element id for an effect's SVG gradient */
function gradientId(name) {
  gradientCount += 1;
  return `dice-fx-${name}-${gradientCount}`;
}

/**
 * An SVG of `size` px centred on the die, its viewBox 100×100; styled inline so the effect
 * needs no stylesheet of its own.
 * @param {EffectContext} context
 * @param {number} size
 * @param {string} body  SVG content
 */
function centredSvg(context, size, body) {
  const element = centred(context, "dice-fx", size);
  element.innerHTML = `<svg viewBox="0 0 100 100" width="100%" height="100%" overflow="visible" aria-hidden="true">${body}</svg>`;
  return element;
}

/**
 * A jagged bolt from `from` to `to` by midpoint displacement.
 * @param {[number, number]} from
 * @param {[number, number]} to
 * @param {number} spread  how far the middle may wander, relative to the length
 * @param {number} depth
 * @returns {[number, number][]}
 */
function boltPoints(from, to, spread, depth) {
  if (depth === 0) return [from, to];
  const length = Math.hypot(to[0] - from[0], to[1] - from[1]);
  const shift = (Math.random() - 0.5) * length * spread;
  const nx = -(to[1] - from[1]) / length;
  const ny = (to[0] - from[0]) / length;
  /** @type {[number, number]} */
  const middle = [(from[0] + to[0]) / 2 + nx * shift, (from[1] + to[1]) / 2 + ny * shift];
  return [...boltPoints(from, middle, spread, depth - 1), ...boltPoints(middle, to, spread, depth - 1).slice(1)];
}

/**
 * The bolts of one strike: a few arcs from the die's edge outwards, with forks.
 * @param {string} color
 */
function strike(color) {
  /** @type {string[]} */
  const paths = [];
  const count = 3 + Math.floor(Math.random() * 2);
  for (let index = 0; index < count; index++) {
    const angle = (index / count) * Math.PI * 2 + Math.random() * 1.2;
    const reach = 34 + Math.random() * 14;
    /** @type {[number, number]} */
    const from = [50 + Math.cos(angle) * 12, 50 + Math.sin(angle) * 12];
    /** @type {[number, number]} */
    const to = [50 + Math.cos(angle) * reach, 50 + Math.sin(angle) * reach];
    const main = boltPoints(from, to, 0.45, 4);
    paths.push(polyline(main));
    const fork = main[6 + Math.floor(Math.random() * 6)];
    const turn = angle + (Math.random() < 0.5 ? -0.7 : 0.7);
    const end = /** @type {[number, number]} */ ([fork[0] + Math.cos(turn) * 12, fork[1] + Math.sin(turn) * 12]);
    paths.push(polyline(boltPoints(fork, end, 0.5, 3)));
  }
  /** @type {(stroke: string, width: number, opacity: number) => string} */
  const lines = (stroke, width, opacity) =>
    paths
      .map((points) => `<polyline points="${points}" fill="none" stroke="${stroke}" stroke-width="${width}" stroke-opacity="${opacity}" stroke-linejoin="round" stroke-linecap="round"/>`)
      .join("");
  // A wide coloured glow under a thin white-hot core.
  return lines(color, 2.6, 0.55) + lines("#ffffff", 0.7, 1);
}

/** @param {EffectContext} context */
function lightning(context) {
  const size = context.size * 3.6;
  // Two strikes, the second a little later and elsewhere, each flickering.
  for (const [delay, duration] of [[0, 520], [260, 620]]) {
    const element = centredSvg(context, size, strike(context.color));
    element.style.filter = `drop-shadow(0 0 ${Math.round(context.size * 0.12)}px ${context.color})`;
    play(
      element,
      [
        { opacity: 0 },
        { opacity: 1, offset: 0.04 },
        { opacity: 0.25, offset: 0.16 },
        { opacity: 1, offset: 0.24 },
        { opacity: 0.5, offset: 0.45 },
        { opacity: 0.9, offset: 0.55 },
        { opacity: 0 },
      ],
      { duration, delay, easing: "linear", fill: "backwards" },
    );
  }
  // The air lights up around the die at each strike.
  for (const delay of [0, 260]) {
    const flash = centred(context, "dice-fx", context.size * 2.4);
    Object.assign(flash.style, {
      borderRadius: "50%",
      background: `radial-gradient(circle, #ffffff 0, ${context.color} 30%, transparent 70%)`,
    });
    play(flash, [{ opacity: 0.85, transform: "scale(0.6)" }, { opacity: 0, transform: "scale(1.2)" }], {
      duration: 260,
      delay,
      easing: "ease-out",
      fill: "backwards",
    });
  }
}

/** One arm of an ice crystal along the x axis, from the die's edge: its spine and needles. */
function crystalArm() {
  const lines = ["M15 0 L46 0"];
  for (let step = 0; step < 5; step++) {
    const x = 20 + step * 5.5;
    const length = 9 - step * 1.4;
    lines.push(`M${x} 0 l${(length * 0.5).toFixed(1)} ${(-length * 0.87).toFixed(1)}`);
    lines.push(`M${x} 0 l${(length * 0.5).toFixed(1)} ${(length * 0.87).toFixed(1)}`);
  }
  return lines.join(" ");
}

/** @param {EffectContext} context */
function frostBloom(context) {
  const size = context.size * 3.2;
  const turn = Math.random() * 60;
  const arm = crystalArm();
  const frost = gradientId("frost");
  const arms = [0, 60, 120, 180, 240, 300]
    .map((angle) => `<path d="${arm}" transform="translate(50 50) rotate(${angle + turn})" pathLength="1"/>`)
    .join("");
  const element = centredSvg(
    context,
    size,
    `<circle cx="50" cy="50" r="40" fill="url(#${frost})" stroke="none"/>` +
      `<defs><radialGradient id="${frost}"><stop offset="0" stop-color="${context.color}" stop-opacity="0.35"/>` +
      `<stop offset="1" stop-color="${context.color}" stop-opacity="0"/></radialGradient></defs>` +
      `<g fill="none" stroke="${context.color}" stroke-width="2.4" stroke-opacity="0.6" stroke-linecap="round">${arms}</g>` +
      `<g fill="none" stroke="#ffffff" stroke-width="0.8" stroke-linecap="round">${arms}</g>`,
  );
  element.style.filter = `drop-shadow(0 0 ${Math.round(context.size * 0.08)}px ${context.color})`;
  // The arms grow out from the die.
  for (const path of element.querySelectorAll("path")) {
    path.setAttribute("stroke-dasharray", "1");
    path.animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], {
      duration: 520,
      easing: "cubic-bezier(0.2, 0.8, 0.3, 1)",
      fill: "both",
    });
  }
  play(
    element,
    [
      { opacity: 1, transform: "rotate(0deg) scale(0.9)" },
      { opacity: 1, transform: "rotate(6deg) scale(1)", offset: 0.6 },
      { opacity: 0, transform: "rotate(8deg) scale(1.12)" },
    ],
    { duration: 1300, easing: "ease-out" },
  );
  // Then it shatters: shards of ice glitter outwards.
  const count = 14;
  for (let index = 0; index < count; index++) {
    const shard = fxElement(context, "dice-fx");
    const angle = (index / count) * Math.PI * 2 + Math.random() * 0.4;
    const from = context.size * 0.9;
    const to = context.size * (1.7 + Math.random() * 0.7);
    const length = context.size * (0.08 + Math.random() * 0.1);
    Object.assign(shard.style, {
      left: `${context.x}px`,
      top: `${context.y}px`,
      width: `${length}px`,
      height: `${Math.max(2, length * 0.35)}px`,
      background: `linear-gradient(90deg, #ffffff, ${context.color})`,
      clipPath: "polygon(0 50%, 40% 0, 100% 50%, 40% 100%)",
    });
    const rotate = `${(angle * 180) / Math.PI}deg`;
    play(
      shard,
      [
        { transform: `translate(-50%, -50%) translate(${Math.cos(angle) * from}px, ${Math.sin(angle) * from}px) rotate(${rotate})`, opacity: 1 },
        { transform: `translate(-50%, -50%) translate(${Math.cos(angle) * to}px, ${Math.sin(angle) * to}px) rotate(calc(${rotate} + 160deg)) scale(0.4)`, opacity: 0 },
      ],
      { duration: 520 + Math.random() * 200, delay: 760, easing: "cubic-bezier(0.1, 0.7, 0.3, 1)", fill: "backwards" },
    );
  }
}

/** A four-pointed star in a 100×100 box. */
const STAR_PATH = "M50 4 C54 38 62 46 96 50 C62 54 54 62 50 96 C46 62 38 54 4 50 C38 46 46 38 50 4Z";

/** @param {EffectContext} context */
function starfall(context) {
  const count = 7;
  const arrive = 620;
  for (let index = 0; index < count; index++) {
    // From high up on either side, falling steeply onto the die.
    const angle = -Math.PI / 2 + (index / (count - 1) - 0.5) * 1.6 + (Math.random() - 0.5) * 0.25;
    const distance = context.size * (2.6 + Math.random() * 1.2);
    // Where it starts, relative to the die; its bright head points the way it falls.
    const sx = Math.cos(angle) * distance;
    const sy = Math.sin(angle) * distance;
    const length = context.size * 1.3;
    const thickness = Math.max(3, context.size * 0.06);
    const trail = fxElement(context, "dice-fx");
    Object.assign(trail.style, {
      left: `${context.x - length}px`,
      top: `${context.y - thickness / 2}px`,
      width: `${length}px`,
      height: `${thickness}px`,
      borderRadius: `${thickness}px`,
      transformOrigin: "100% 50%",
      background: `linear-gradient(90deg, transparent, ${context.color} 65%, #ffffff 92%)`,
      filter: `drop-shadow(0 0 ${Math.round(thickness * 1.5)}px ${context.color})`,
    });
    const heading = `${Math.atan2(-sy, -sx) * (180 / Math.PI)}deg`;
    const delay = index * 60 + Math.random() * 80;
    play(
      trail,
      [
        { transform: `translate(${sx}px, ${sy}px) rotate(${heading}) scaleX(0.4)`, opacity: 0 },
        { transform: `translate(${sx * 0.8}px, ${sy * 0.8}px) rotate(${heading}) scaleX(1)`, opacity: 1, offset: 0.15 },
        { transform: `rotate(${heading}) scaleX(0.6)`, opacity: 1, offset: 0.92 },
        { transform: `rotate(${heading}) scaleX(0.1)`, opacity: 0 },
      ],
      { duration: arrive - delay * 0.5, delay, easing: "cubic-bezier(0.5, 0, 0.9, 0.6)", fill: "backwards" },
    );
  }
  // The die flares up: a star of light turning as it grows and fades, with a soft halo.
  const halo = centred(context, "dice-fx", context.size * 2.6);
  Object.assign(halo.style, { borderRadius: "50%", background: `radial-gradient(circle, ${context.color} 0, transparent 65%)` });
  play(halo, [{ opacity: 0, transform: "scale(0.5)" }, { opacity: 0.8, transform: "scale(1)", offset: 0.3 }, { opacity: 0, transform: "scale(1.3)" }], {
    duration: 800,
    delay: arrive,
    easing: "ease-out",
    fill: "backwards",
  });
  const star = centredSvg(context, context.size * 2.2, `<path d="${STAR_PATH}" fill="#ffffff"/>`);
  star.style.filter = `drop-shadow(0 0 ${Math.round(context.size * 0.15)}px ${context.color})`;
  play(
    star,
    [
      { opacity: 0, transform: "rotate(-30deg) scale(0.2)" },
      { opacity: 1, transform: "rotate(0deg) scale(1)", offset: 0.35 },
      { opacity: 0, transform: "rotate(25deg) scale(0.6)" },
    ],
    { duration: 820, delay: arrive, easing: "ease-out", fill: "backwards" },
  );
}

/**
 * A point at `angle` and `radius` from the die's centre.
 * @param {number} angle  radians
 * @param {number} radius
 * @returns {[number, number]}
 */
function polar(angle, radius) {
  return [Math.cos(angle) * radius, Math.sin(angle) * radius];
}

/** @param {EffectContext} context */
function vortex(context) {
  const size = context.size * 3.4;
  // Spiral arms: r shrinks as the angle grows, drawn in the event colour over a white core.
  const arms = 4;
  /** @type {string[]} */
  const paths = [];
  for (let arm = 0; arm < arms; arm++) {
    /** @type {[number, number][]} */
    const points = [];
    for (let step = 0; step <= 40; step++) {
      const t = step / 40;
      const angle = (arm / arms) * Math.PI * 2 + t * Math.PI * 1.6;
      const radius = 48 - t * 36;
      points.push([50 + Math.cos(angle) * radius, 50 + Math.sin(angle) * radius]);
    }
    paths.push(polyline(points));
  }
  /** @type {(stroke: string, width: number, opacity: number) => string} */
  const lines = (stroke, width, opacity) =>
    paths.map((points) => `<polyline points="${points}" fill="none" stroke="${stroke}" stroke-width="${width}" stroke-opacity="${opacity}" stroke-linecap="round"/>`).join("");
  const swirl = centredSvg(context, size, lines(context.color, 3.2, 0.45) + lines("#ffffff", 0.8, 0.85));
  swirl.style.filter = `drop-shadow(0 0 ${Math.round(context.size * 0.08)}px ${context.color})`;
  play(
    swirl,
    [
      { opacity: 0, transform: "rotate(0deg) scale(1.25)" },
      { opacity: 1, transform: "rotate(-160deg) scale(1)", offset: 0.25 },
      { opacity: 0.9, transform: "rotate(-420deg) scale(0.55)", offset: 0.75 },
      { opacity: 0, transform: "rotate(-560deg) scale(0.15)" },
    ],
    { duration: 1150, easing: "cubic-bezier(0.4, 0, 0.7, 1)" },
  );
  // Motes caught in the whirl, drawn in along the spiral.
  const count = 18;
  for (let index = 0; index < count; index++) {
    const mote = fxElement(context, "dice-fx");
    const dot = Math.max(3, context.size * (0.04 + Math.random() * 0.03));
    Object.assign(mote.style, {
      left: `${context.x}px`,
      top: `${context.y}px`,
      width: `${dot}px`,
      height: `${dot}px`,
      borderRadius: "50%",
      background: "#ffffff",
      boxShadow: `0 0 ${dot * 1.5}px ${context.color}`,
    });
    const start = Math.random() * Math.PI * 2;
    const reach = context.size * (1.2 + Math.random() * 0.6);
    /** @type {Keyframe[]} */
    const frames = [0, 0.25, 0.5, 0.75, 1].map((t) => {
      const [x, y] = polar(start + t * Math.PI * 1.8, reach * (1 - t * 0.92));
      return { transform: `translate(-50%, -50%) translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) scale(${(1 - t * 0.6).toFixed(2)})`, opacity: t === 0 ? 0 : t === 1 ? 0 : 1 };
    });
    play(mote, frames, { duration: 800 + Math.random() * 300, delay: Math.random() * 250, easing: "cubic-bezier(0.5, 0, 0.8, 1)", fill: "backwards" });
  }
  // The pop when it has all gone in.
  const pop = centred(context, "dice-fx", context.size * 2);
  Object.assign(pop.style, { borderRadius: "50%", background: `radial-gradient(circle, #ffffff 0, ${context.color} 30%, transparent 68%)` });
  play(pop, [{ opacity: 0, transform: "scale(0.3)" }, { opacity: 0.85, transform: "scale(0.9)", offset: 0.3 }, { opacity: 0, transform: "scale(1.25)" }], {
    duration: 420,
    delay: 1000,
    easing: "ease-out",
    fill: "backwards",
  });
}

/** Paper colours that look festive on dark and light tables alike. */
const CONFETTI = ["#ffd23f", "#ee4266", "#3bceac", "#4cc9f0", "#a06cd5", "#ffffff"];

/** @param {EffectContext} context */
function confetti(context) {
  const count = 24;
  const colors = context.tinted
    ? [context.color, mixColor(context.color, 0.45), mixColor(context.color, -0.3), "#ffffff", "#ffd23f"]
    : [context.color, ...CONFETTI];
  for (let index = 0; index < count; index++) {
    const piece = fxElement(context, "dice-fx");
    const strip = index % 3 === 0;
    const width = context.size * (strip ? 0.05 : 0.09);
    const height = context.size * (strip ? 0.2 : 0.13);
    Object.assign(piece.style, {
      left: `${context.x}px`,
      top: `${context.y}px`,
      width: `${Math.max(3, width)}px`,
      height: `${Math.max(4, height)}px`,
      borderRadius: strip ? "2px" : "1px",
      background: colors[index % colors.length],
    });
    // Thrown up and out, slowed by the air, then falling and drifting while it tumbles.
    const angle = -Math.PI / 2 + (Math.random() - 0.5) * 2.2;
    const speed = context.size * (2 + Math.random() * 1.6);
    const sway = (Math.random() - 0.5) * context.size * 0.8;
    const spin = (Math.random() < 0.5 ? -1 : 1) * (360 + Math.random() * 540);
    const flips = 2 + Math.floor(Math.random() * 3);
    /** @type {Keyframe[]} */
    const frames = [];
    for (let step = 0; step <= 6; step++) {
      const t = step / 6;
      // Drag: the throw covers most of its way early; gravity takes over later.
      const thrown = 1 - Math.pow(1 - t, 3);
      const x = Math.cos(angle) * speed * thrown + sway * Math.sin(t * Math.PI * 2);
      const y = Math.sin(angle) * speed * thrown + context.size * 2.2 * t * t;
      // A flat flutter: the piece shows its edge now and then.
      const flip = Math.cos(t * Math.PI * flips).toFixed(2);
      frames.push({
        transform: `translate(-50%, -50%) translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) rotate(${(spin * t).toFixed(0)}deg) scaleY(${flip})`,
        opacity: t < 0.75 ? 1 : (1 - t) * 4,
      });
    }
    play(piece, frames, { duration: 1300 + Math.random() * 300, delay: Math.random() * 90, easing: "linear", fill: "backwards" });
  }
  // The pop of the popper.
  ring(context, 380);
}

/** @param {EffectContext} context */
function halo(context) {
  // Rays: a conic fan behind the die, fading out with the distance.
  const raysSize = context.size * 3.4;
  const rays = centred(context, "dice-fx", raysSize);
  const fade = "radial-gradient(circle, transparent 18%, #000 30%, transparent 70%)";
  Object.assign(rays.style, {
    borderRadius: "50%",
    background: `repeating-conic-gradient(from ${Math.round(Math.random() * 30)}deg, ${context.color} 0deg 5deg, transparent 5deg 15deg)`,
    maskImage: fade,
    webkitMaskImage: fade,
  });
  play(
    rays,
    [
      { opacity: 0, transform: "rotate(-12deg) scale(0.5)" },
      { opacity: 0.75, transform: "rotate(0deg) scale(1)", offset: 0.3 },
      { opacity: 0.6, transform: "rotate(14deg) scale(1.05)", offset: 0.7 },
      { opacity: 0, transform: "rotate(22deg) scale(1.1)" },
    ],
    { duration: 1450, easing: "ease-out" },
  );
  // The halo: a bright double ring that settles round the die.
  const ringSize = context.size * 1.75;
  const halo = centredSvg(
    context,
    ringSize,
    `<circle cx="50" cy="50" r="46" fill="none" stroke="${context.color}" stroke-width="5" stroke-opacity="0.55"/>` +
      `<circle cx="50" cy="50" r="46" fill="none" stroke="#ffffff" stroke-width="1.6"/>` +
      `<circle cx="50" cy="50" r="40" fill="none" stroke="#ffffff" stroke-width="0.6" stroke-opacity="0.7" stroke-dasharray="2 4"/>`,
  );
  halo.style.filter = `drop-shadow(0 0 ${Math.round(context.size * 0.12)}px ${context.color})`;
  play(
    halo,
    [
      { opacity: 0, transform: "scale(1.5) rotate(0deg)" },
      { opacity: 1, transform: "scale(1) rotate(20deg)", offset: 0.3 },
      { opacity: 1, transform: "scale(1.02) rotate(45deg)", offset: 0.75 },
      { opacity: 0, transform: "scale(1.08) rotate(60deg)" },
    ],
    { duration: 1400, easing: "ease-out" },
  );
  // Twinkles round the halo.
  for (let index = 0; index < 5; index++) {
    const twinkleSize = context.size * (0.3 + Math.random() * 0.25);
    const [dx, dy] = polar(Math.random() * Math.PI * 2, context.size * (1 + Math.random() * 0.5));
    const twinkle = fxElement(context, "dice-fx");
    Object.assign(twinkle.style, {
      left: `${context.x + dx - twinkleSize / 2}px`,
      top: `${context.y + dy - twinkleSize / 2}px`,
      width: `${twinkleSize}px`,
      height: `${twinkleSize}px`,
      filter: `drop-shadow(0 0 3px ${context.color})`,
    });
    twinkle.innerHTML = `<svg viewBox="0 0 100 100" width="100%" height="100%" aria-hidden="true"><path d="${STAR_PATH}" fill="#ffffff"/></svg>`;
    play(
      twinkle,
      [
        { opacity: 0, transform: "scale(0) rotate(0deg)" },
        { opacity: 1, transform: "scale(1) rotate(45deg)", offset: 0.4 },
        { opacity: 0, transform: "scale(0.2) rotate(90deg)" },
      ],
      { duration: 600, delay: 250 + index * 150 + Math.random() * 100, easing: "ease-out", fill: "backwards" },
    );
  }
}

/**
 * A curling tendril from the die's edge outwards in a 100×100 box, as an SVG path.
 * @param {number} angle  radians
 */
function tendrilPath(angle) {
  const curl = (Math.random() < 0.5 ? -1 : 1) * (0.9 + Math.random() * 0.8);
  const reach = 30 + Math.random() * 14;
  /** @param {number} along  0…1 of the reach @param {number} bend */
  const point = (along, bend) => {
    const a = angle + bend;
    const r = 13 + along * reach;
    return `${(50 + Math.cos(a) * r).toFixed(1)} ${(50 + Math.sin(a) * r).toFixed(1)}`;
  };
  // Out along a gentle bend, then a tight curl at the tip.
  return `M${point(0, 0)} C${point(0.35, curl * 0.15)} ${point(0.6, -curl * 0.1)} ${point(0.8, curl * 0.15)} S${point(0.95, curl * 0.55)} ${point(0.82, curl * 0.6)}`;
}

/** @param {EffectContext} context */
function tendrils(context) {
  const size = context.size * 3.4;
  const count = 7;
  /** @type {string[]} */
  const shapes = [];
  const pool = gradientId("pool");
  for (let index = 0; index < count; index++) shapes.push(tendrilPath((index / count) * Math.PI * 2 + Math.random() * 0.6));
  // Three strokes per tendril, the wider ones shorter: a taper towards the tip.
  /** @type {(width: number, length: number, color: string, opacity: number) => string} */
  const layer = (width, length, color, opacity) =>
    shapes
      .map(
        (d) =>
          `<path d="${d}" pathLength="1" fill="none" stroke="${color}" stroke-opacity="${opacity}" stroke-width="${width}" stroke-linecap="round" stroke-dasharray="${length} 2" stroke-dashoffset="${length}" data-length="${length}"/>`,
      )
      .join("");
  const shadow = centredSvg(
    context,
    size,
    // A pool of shadow round the die, clear in the middle so the die stays readable.
    `<defs><radialGradient id="${pool}"><stop offset="0.3" stop-color="#0b0610" stop-opacity="0"/><stop offset="0.48" stop-color="#0b0610" stop-opacity="0.7"/><stop offset="1" stop-color="#0b0610" stop-opacity="0"/></radialGradient></defs>` +
      `<circle cx="50" cy="50" r="30" fill="url(#${pool})"/>` +
      layer(5.5, 0.45, "#0b0610", 0.85) +
      layer(3.4, 0.75, "#140a1c", 0.9) +
      layer(1.4, 1, "#1d1026", 1),
  );
  // A faint rim in the event colour, so the shadow reads on a dark table too.
  shadow.style.filter = `drop-shadow(0 0 ${Math.max(2, Math.round(context.size * 0.05))}px ${context.color})`;
  const total = 1500;
  for (const path of shadow.querySelectorAll("path")) {
    const length = Number(path.getAttribute("data-length"));
    const delay = Math.random() * 120;
    // Creep out, hold, then pull back in towards the die.
    path.animate(
      [
        { strokeDashoffset: length },
        { strokeDashoffset: 0, offset: 0.4 },
        { strokeDashoffset: 0, offset: 0.62 },
        { strokeDashoffset: length },
      ],
      { duration: total - delay, delay, easing: "cubic-bezier(0.4, 0, 0.3, 1)", fill: "both" },
    );
  }
  // It fades while the tendrils pull back, so no stubs are left at the end.
  play(shadow, [{ opacity: 0 }, { opacity: 1, offset: 0.12 }, { opacity: 1, offset: 0.68 }, { opacity: 0 }], { duration: total, easing: "linear" });
  // Dark motes drifting up off the shadow.
  for (let index = 0; index < 8; index++) {
    const mote = fxElement(context, "dice-fx");
    const dot = Math.max(3, context.size * 0.06);
    const [sx, sy] = polar(Math.random() * Math.PI * 2, context.size * (0.4 + Math.random() * 0.6));
    Object.assign(mote.style, {
      left: `${context.x + sx}px`,
      top: `${context.y + sy}px`,
      width: `${dot}px`,
      height: `${dot}px`,
      borderRadius: "50%",
      background: "#120a18",
      boxShadow: `0 0 ${dot}px ${context.color}`,
    });
    play(
      mote,
      [
        { opacity: 0, transform: "translate(-50%, -50%) scale(0.5)" },
        { opacity: 0.9, transform: `translate(-50%, calc(-50% - ${context.size * 0.3}px)) scale(1)`, offset: 0.3 },
        { opacity: 0, transform: `translate(calc(-50% + ${(Math.random() - 0.5) * context.size * 0.6}px), calc(-50% - ${context.size * 1.1}px)) scale(0.4)` },
      ],
      { duration: 1000 + Math.random() * 300, delay: 200 + Math.random() * 300, easing: "ease-out", fill: "backwards" },
    );
  }
}

/** @param {EffectContext} context */
function petals(context) {
  const count = 10;
  const turn = Math.random() * Math.PI * 2;
  // The wind that carries the petals off, the same for all.
  const wind = Math.random() * Math.PI * 2;
  for (let index = 0; index < count; index++) {
    const petal = fxElement(context, "dice-fx");
    const length = context.size * 0.55;
    const width = context.size * 0.3;
    Object.assign(petal.style, {
      left: `${context.x - width / 2}px`,
      top: `${context.y - length}px`,
      width: `${width}px`,
      height: `${length}px`,
      // A petal: round at the tip, pointed at its base on the die.
      borderRadius: "50% 50% 50% 50% / 62% 62% 38% 38%",
      background: `radial-gradient(ellipse at 50% 22%, #fffafc 0, ${context.tinted ? mixColor(context.color, 0.7) : "#ffd9e4"} 35%, ${context.color} 120%)`,
      boxShadow: `0 0 ${Math.round(context.size * 0.06)}px ${context.color}`,
      transformOrigin: "50% 100%",
    });
    const angle = turn + (index / count) * Math.PI * 2;
    const degrees = (angle * 180) / Math.PI + 90;
    // Opening: the petal unfolds from the die, pointing outwards.
    const open = `rotate(${degrees.toFixed(0)}deg) translateY(${(-context.size * 0.35).toFixed(1)}px)`;
    // Carried off: the wind takes it in a swaying arc while it spins.
    const drift = context.size * (1.6 + Math.random() * 1.2);
    const [wx, wy] = polar(wind + (Math.random() - 0.5) * 0.8, drift);
    const sway = (Math.random() - 0.5) * context.size * 0.7;
    const spin = (Math.random() < 0.5 ? -1 : 1) * (120 + Math.random() * 200);
    play(
      petal,
      [
        { opacity: 0, transform: `${open} scale(0.1)` },
        { opacity: 1, transform: `${open} scale(1)`, offset: 0.28 },
        { opacity: 1, transform: `${open} scale(1)`, offset: 0.4 },
        {
          opacity: 0.9,
          transform: `translate(${(wx * 0.45 + sway).toFixed(1)}px, ${(wy * 0.45).toFixed(1)}px) ${open} rotate(${(spin * 0.4).toFixed(0)}deg) scale(0.8)`,
          offset: 0.7,
        },
        { opacity: 0, transform: `translate(${wx.toFixed(1)}px, ${wy.toFixed(1)}px) ${open} rotate(${spin.toFixed(0)}deg) scale(0.55)` },
      ],
      { duration: 1500, delay: index * 25, easing: "cubic-bezier(0.3, 0.5, 0.5, 1)", fill: "backwards" },
    );
  }
  // The flower's heart, glowing in the middle while it is open.
  const heart = centred(context, "dice-fx", context.size * 1.2);
  Object.assign(heart.style, { borderRadius: "50%", background: `radial-gradient(circle, #fff7d6 0, ${context.color} 35%, transparent 70%)` });
  play(heart, [{ opacity: 0, transform: "scale(0.4)" }, { opacity: 0.8, transform: "scale(1)", offset: 0.4 }, { opacity: 0, transform: "scale(1.2)" }], {
    duration: 900,
    easing: "ease-out",
  });
}

/**
 * Fade a still element in, hold it and fade it out: the reduced form of the seafaring effects,
 * which keeps their picture but drops the motion.
 * @param {Element} element
 * @param {number} [delay]
 */
function still(element, delay = 0) {
  play(element, [{ opacity: 0 }, { opacity: 1, offset: 0.15 }, { opacity: 1, offset: 0.7 }, { opacity: 0 }], {
    duration: 1400,
    delay,
    easing: "ease-out",
    fill: "backwards",
  });
}

/**
 * The water's three tones, top to bottom: the sea's own blues, or the roller's colour.
 * @param {EffectContext} context
 */
function waterTones(context) {
  return context.tinted
    ? [mixColor(context.color, 0.65), context.color, mixColor(context.color, -0.5)]
    : ["#8fe3f2", "#1f93bd", "#0a4566"];
}

/**
 * A ring of foam blobs in a 100×100 box, round the die.
 * @param {string} rim  colour of the blobs' faint rim
 */
function foamRing(rim) {
  let blobs = "";
  for (let index = 0; index < 22; index++) {
    const angle = (index / 22) * Math.PI * 2 + Math.random() * 0.2;
    const radius = 34 + Math.random() * 6;
    const [x, y] = polar(angle, radius);
    blobs += `<circle cx="${(50 + x).toFixed(1)}" cy="${(50 + y).toFixed(1)}" r="${(3 + Math.random() * 4).toFixed(1)}"/>`;
  }
  return (
    `<g fill="#ffffff" fill-opacity="0.85" stroke="${rim}" stroke-opacity="0.5" stroke-width="0.8">${blobs}</g>` +
    `<circle cx="50" cy="50" r="37" fill="none" stroke="#ffffff" stroke-opacity="0.6" stroke-width="2.4" stroke-dasharray="6 3 2 3"/>`
  );
}

/**
 * Spray: drops thrown up and out of the crash, falling back under their weight.
 * @param {EffectContext} context
 * @param {string} color
 * @param {number} delay  ms
 */
function spray(context, color, delay) {
  for (let index = 0; index < 16; index++) {
    const drop = fxElement(context, "dice-fx");
    const dot = Math.max(3, context.size * (0.07 + Math.random() * 0.07));
    Object.assign(drop.style, {
      left: `${context.x}px`,
      top: `${context.y}px`,
      width: `${dot}px`,
      height: `${dot}px`,
      borderRadius: "50%",
      background: `radial-gradient(circle at 35% 30%, #ffffff 0, ${color} 75%)`,
      boxShadow: `0 0 ${Math.round(dot * 0.6)}px rgba(255, 255, 255, 0.6)`,
    });
    const angle = -Math.PI / 2 + (Math.random() - 0.5) * 2.6;
    const speed = context.size * (1.4 + Math.random() * 1.2);
    /** @type {Keyframe[]} */
    const frames = [];
    for (let step = 0; step <= 5; step++) {
      const t = step / 5;
      const x = Math.cos(angle) * speed * t;
      const y = Math.sin(angle) * speed * t + context.size * 1.8 * t * t;
      frames.push({ transform: `translate(-50%, -50%) translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) scale(${(1 - t * 0.5).toFixed(2)})`, opacity: t < 0.6 ? 1 : (1 - t) * 2.5 });
    }
    play(drop, frames, { duration: 700 + Math.random() * 300, delay: delay + Math.random() * 120, easing: "linear", fill: "backwards" });
  }
}

/**
 * Foam along a crest in a 100×100 box: overlapping white blobs of varied size along a cubic
 * Bézier, with a soft white haze under them.
 * @param {[number, number][]} curve  the four points of the crest's Bézier
 * @param {number} count
 * @param {number} big  the largest blob's radius
 */
function foamCrest(curve, count, big) {
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = curve;
  /** @param {number} t @param {number} a @param {number} b @param {number} c @param {number} d */
  const bezier = (t, a, b, c, d) => (1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d;
  let blobs = "";
  for (let index = 0; index < count; index++) {
    const t = index / (count - 1);
    // Thicker foam towards the lip, where the water tumbles.
    const radius = big * (0.35 + 0.65 * t) * (0.45 + Math.random() * 0.7);
    const x = bezier(t, x0, x1, x2, x3) + (Math.random() - 0.5) * big;
    const y = bezier(t, y0, y1, y2, y3) + (Math.random() - 0.5) * big;
    blobs += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${radius.toFixed(1)}" fill-opacity="${(0.75 + Math.random() * 0.25).toFixed(2)}"/>`;
  }
  const path = `M${x0} ${y0}C${x1} ${y1} ${x2} ${y2} ${x3} ${y3}`;
  return (
    `<path d="${path}" fill="none" stroke="#ffffff" stroke-opacity="0.45" stroke-width="${(big * 3).toFixed(1)}" stroke-linecap="round"/>` +
    `<g fill="#ffffff">${blobs}</g>`
  );
}

/**
 * A puff of churned foam: white at its heart, the water's light tone at its edge.
 * @param {EffectContext} context
 * @param {number} size  px
 * @param {number} x  centre in layer coordinates
 * @param {number} y
 * @param {string} light
 */
function foamPuff(context, size, x, y, light) {
  const puff = fxElement(context, "dice-fx");
  Object.assign(puff.style, {
    left: `${x - size / 2}px`,
    top: `${y - size / 2}px`,
    width: `${size}px`,
    height: `${size}px`,
    borderRadius: "50%",
    background: `radial-gradient(circle at 42% 38%, rgba(255, 255, 255, 0.85) 0, rgba(255, 255, 255, 0.45) 35%, color-mix(in srgb, ${light} 35%, transparent) 55%, transparent 70%)`,
  });
  return puff;
}

/** @param {EffectContext} context */
function tidalWave(context) {
  const [light, middle, deep] = waterTones(context);
  const tube = mixColor(deep, -0.45);
  const water = gradientId("water");
  const swell = gradientId("swell");
  const glass = gradientId("glass");
  const size = context.size * 5;
  const depth = `drop-shadow(0 ${Math.round(context.size * 0.08)}px ${Math.round(context.size * 0.08)}px rgba(0, 25, 45, 0.5))`;
  // Behind: a darker swell with lace on its back, which lags behind the breaker.
  const back = centredSvg(
    context,
    size,
    `<defs><linearGradient id="${swell}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${middle}"/><stop offset="1" stop-color="${tube}"/></linearGradient></defs>` +
      `<path d="M-6 88C10 86 24 78 38 70C52 62 64 60 76 64C86 67 96 74 106 80V92H-6Z" fill="url(#${swell})" fill-opacity="0.8"/>` +
      `<path d="M2 86C14 83 26 77 38 71M30 80C40 74 52 68 62 66M58 70C70 66 82 68 92 74" fill="none" stroke="#ffffff" stroke-opacity="0.45" stroke-width="0.9" stroke-linecap="round" stroke-dasharray="5 2 1 2"/>` +
      foamCrest([[30, 74], [48, 64], [64, 60], [82, 66]], 18, 2),
  );
  back.style.filter = depth;
  // In front: the breaker, its face lit through the thin lip, the tube dark under the curl, and
  // foam tumbling along the crest.
  const front = centredSvg(
    context,
    size,
    `<defs><linearGradient id="${water}" x1="0" y1="0.25" x2="0" y2="1"><stop offset="0" stop-color="${light}"/><stop offset="0.4" stop-color="${middle}"/><stop offset="1" stop-color="${deep}"/></linearGradient>` +
      `<linearGradient id="${glass}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="${light}" stop-opacity="0"/><stop offset="1" stop-color="#ffffff" stop-opacity="0.75"/></linearGradient></defs>` +
      `<path d="M0 86C14 84 28 76 40 64C52 51 62 38 76 32C88 27 97 35 96 45C95 52 89 56 85 52C82 49 84 45 87 46C80 42 72 48 69 58C66 68 68 78 74 86Z" fill="url(#${water})"/>` +
      `<path d="M87 46C80 42 72 48 69 58C67 65 69 72 72 78C74 66 79 55 87 50Z" fill="${tube}" fill-opacity="0.75"/>` +
      `<path d="M76 32C64 38 54 50 46 62C56 54 66 47 76 44C82 42 88 41 92 41C90 35 84 31 76 32Z" fill="url(#${glass})"/>` +
      `<path d="M8 84C18 81 28 75 36 67M16 86C26 82 34 77 42 70M44 74C52 66 58 60 64 56" fill="none" stroke="#ffffff" stroke-opacity="0.4" stroke-width="0.8" stroke-linecap="round" stroke-dasharray="6 2 2 3"/>` +
      foamCrest([[40, 64], [56, 44], [80, 24], [95, 42]], 30, 3.6) +
      foamCrest([[94, 46], [94, 52], [88, 56], [85, 51]], 9, 2.8) +
      foamCrest([[-4, 87], [20, 84], [50, 89], [78, 86]], 26, 2) +
      `<g fill="#ffffff" fill-opacity="0.85"><circle cx="99" cy="38" r="1.2"/><circle cx="102" cy="44" r="0.9"/><circle cx="97" cy="31" r="0.8"/><circle cx="104" cy="36" r="0.6"/><circle cx="90" cy="27" r="0.9"/></g>`,
  );
  front.style.filter = `${depth} drop-shadow(0 0 ${Math.max(2, Math.round(context.size * 0.05))}px ${context.color})`;
  // Both come in from the left or the right, rear up over the die and break onto it; the swell
  // behind moves less, so the water has depth.
  const from = Math.random() < 0.5 ? -1 : 1;
  const flip = from < 0 ? 1 : -1;
  const lift = context.size * 0.6;
  for (const [element, reach, delay] of /** @type {[HTMLElement, number, number][]} */ ([[back, 0.65, 60], [front, 1, 0]])) {
    play(
      element,
      [
        { opacity: 0, transform: `translate(${from * context.size * 1.4 * reach}px, ${lift}px) scale(${flip * 0.7}, 0.35)` },
        { opacity: 1, transform: `translate(${from * context.size * 0.7 * reach}px, ${lift * 0.5}px) scale(${flip * 0.9}, 0.8)`, offset: 0.25 },
        { opacity: 1, transform: `translate(${from * context.size * 0.15 * reach}px, 0px) scale(${flip}, ${reach === 1 ? 1.05 : 0.9})`, offset: 0.45 },
        { opacity: 0.55, transform: `translate(${-from * context.size * 0.3 * reach}px, ${lift * 0.4}px) scale(${flip * 1.1}, 0.5)`, offset: 0.62 },
        { opacity: 0, transform: `translate(${-from * context.size * 0.5 * reach}px, ${lift * 0.6}px) scale(${flip * 1.15}, 0.25)` },
      ],
      { duration: 1100, delay, easing: "cubic-bezier(0.4, 0, 0.6, 1)", fill: "backwards" },
    );
  }
  // The crash: a sheet of water and a ring of foam spreading from the die, churned foam boiling
  // up round it, and the spray.
  const sheet = centred(context, "dice-fx", context.size * 2.6);
  Object.assign(sheet.style, {
    borderRadius: "50%",
    background: `radial-gradient(circle, transparent 38%, ${middle} 55%, ${light} 64%, transparent 72%)`,
    opacity: "0",
  });
  play(sheet, [{ opacity: 0, transform: "scale(0.4)" }, { opacity: 0.85, transform: "scale(0.6)", offset: 0.12 }, { opacity: 0, transform: "scale(1.7)" }], {
    duration: 800,
    delay: 500,
    easing: "cubic-bezier(0.2, 0.7, 0.3, 1)",
    fill: "backwards",
  });
  const foam = centredSvg(context, context.size * 2.4, foamRing(context.color));
  play(
    foam,
    [
      { opacity: 0, transform: "scale(0.45) rotate(0deg)" },
      { opacity: 1, transform: "scale(0.8) rotate(8deg)", offset: 0.25 },
      { opacity: 0, transform: "scale(1.5) rotate(20deg)" },
    ],
    { duration: 950, delay: 540, easing: "cubic-bezier(0.2, 0.7, 0.3, 1)", fill: "backwards" },
  );
  for (let index = 0; index < 8; index++) {
    const puffSize = context.size * (0.55 + Math.random() * 0.35);
    const [dx, dy] = polar((index / 8) * Math.PI * 2 + Math.random() * 0.5, context.size * (0.7 + Math.random() * 0.3));
    // Boiling up round the die rather than over it, so the die stays in view.
    const puff = foamPuff(context, puffSize, context.x + dx * 0.6, context.y + dy * 0.6, light);
    play(
      puff,
      [
        { opacity: 0, transform: "scale(0.4)" },
        { opacity: 0.9, transform: `translate(${(dx * 0.3).toFixed(1)}px, ${(dy * 0.3).toFixed(1)}px) scale(1)`, offset: 0.3 },
        { opacity: 0, transform: `translate(${(dx * 0.9).toFixed(1)}px, ${(dy * 0.9).toFixed(1)}px) scale(1.4)` },
      ],
      { duration: 900 + Math.random() * 250, delay: 480 + Math.random() * 100, easing: "cubic-bezier(0.2, 0.6, 0.4, 1)", fill: "backwards" },
    );
  }
  spray(context, middle, 520);
}

/** @param {EffectContext} context */
function tidalWaveStill(context) {
  const [light, middle] = waterTones(context);
  // A still picture of the crash: the sheet of water, foam heaped round the die, a ring of foam
  // and drops.
  const sheet = centred(context, "dice-fx", context.size * 2.8);
  Object.assign(sheet.style, {
    borderRadius: "50%",
    background: `radial-gradient(circle, transparent 40%, ${middle} 56%, ${light} 63%, transparent 70%)`,
  });
  still(sheet);
  for (let index = 0; index < 7; index++) {
    const puffSize = context.size * (0.6 + (index % 3) * 0.12);
    const [dx, dy] = polar((index / 7) * Math.PI * 2 + 0.2, context.size * 0.85);
    still(foamPuff(context, puffSize, context.x + dx, context.y + dy, light));
  }
  const foam = centredSvg(context, context.size * 2.2, foamRing(context.color));
  foam.style.filter = `drop-shadow(0 0 ${Math.max(2, Math.round(context.size * 0.06))}px ${middle})`;
  still(foam);
  for (let index = 0; index < 7; index++) {
    const drop = fxElement(context, "dice-fx");
    const dot = Math.max(3, context.size * 0.08);
    const [dx, dy] = polar((index / 7) * Math.PI * 2 + 0.4, context.size * 1.35);
    Object.assign(drop.style, {
      left: `${context.x + dx - dot / 2}px`,
      top: `${context.y + dy - dot / 2}px`,
      width: `${dot}px`,
      height: `${dot}px`,
      borderRadius: "50%",
      background: `radial-gradient(circle at 35% 30%, #ffffff 0, ${middle} 75%)`,
    });
    still(drop);
  }
}

/**
 * The flame of a muzzle flash: a ragged star of spikes in a 100×100 box.
 * @param {string} fill
 */
function flashStar(fill) {
  const spikes = 14;
  let points = "";
  for (let index = 0; index < spikes * 2; index++) {
    const angle = (index / (spikes * 2)) * Math.PI * 2;
    const radius = index % 2 ? 14 + Math.random() * 6 : 30 + Math.random() * 18;
    const [x, y] = polar(angle, radius);
    points += `${(50 + x).toFixed(1)},${(50 + y).toFixed(1)} `;
  }
  return `<polygon points="${points.trim()}" fill="${fill}"/>`;
}

/**
 * A puff of powder smoke: light grey with a darker underside, so it reads on any table.
 * @param {EffectContext} context
 * @param {number} size  px
 * @param {number} x  centre in layer coordinates
 * @param {number} y
 */
function smokePuff(context, size, x, y) {
  const puff = fxElement(context, "dice-fx");
  Object.assign(puff.style, {
    left: `${x - size / 2}px`,
    top: `${y - size / 2}px`,
    width: `${size}px`,
    height: `${size}px`,
    borderRadius: "50%",
    background:
      "radial-gradient(circle at 38% 32%, rgba(246, 244, 238, 0.95) 0, rgba(206, 202, 194, 0.85) 38%, rgba(128, 124, 118, 0.6) 62%, rgba(90, 88, 84, 0) 72%)",
  });
  return puff;
}

/** @param {EffectContext} context */
function cannonFire(context) {
  const fire = context.tinted ? mixColor(context.color, 0.2) : "#ff7a1a";
  const blaze = gradientId("blaze");
  // The flash: a white-hot core in a ragged star of flame.
  const flash = centredSvg(
    context,
    context.size * 3,
    `<defs><radialGradient id="${blaze}"><stop offset="0" stop-color="#ffffff"/><stop offset="0.3" stop-color="#ffe27a"/>` +
      `<stop offset="0.65" stop-color="${fire}"/><stop offset="1" stop-color="${fire}" stop-opacity="0"/></radialGradient></defs>` +
      flashStar(`url(#${blaze})`),
  );
  flash.style.filter = `drop-shadow(0 0 ${Math.round(context.size * 0.15)}px ${context.color})`;
  play(
    flash,
    [
      { opacity: 1, transform: "scale(0.25) rotate(0deg)" },
      { opacity: 1, transform: "scale(1.1) rotate(10deg)", offset: 0.35 },
      { opacity: 0, transform: "scale(1.3) rotate(14deg)" },
    ],
    { duration: 320, easing: "ease-out" },
  );
  ring(context, 420);
  // The recoil.
  context.shakeTarget.animate(
    [0, 8, -6, 4, -2, 0].map((dy, index) => ({ transform: `translate(${index % 2 ? -2 : 2}px, ${dy}px)` })),
    { duration: 360, easing: "ease-out" },
  );
  // Burning powder flung out.
  for (let index = 0; index < 10; index++) {
    const spark = fxElement(context, "dice-fx");
    const dot = Math.max(2, context.size * 0.05);
    const angle = Math.random() * Math.PI * 2;
    const distance = context.size * (1.3 + Math.random() * 1.2);
    Object.assign(spark.style, {
      left: `${context.x}px`,
      top: `${context.y}px`,
      width: `${dot}px`,
      height: `${dot}px`,
      borderRadius: "50%",
      background: "#fff1b0",
      boxShadow: `0 0 ${Math.round(dot * 2)}px ${fire}`,
    });
    play(
      spark,
      [
        { transform: "translate(-50%, -50%)", opacity: 1 },
        { transform: `translate(calc(-50% + ${(Math.cos(angle) * distance).toFixed(1)}px), calc(-50% + ${(Math.sin(angle) * distance + context.size * 0.4).toFixed(1)}px)) scale(0.3)`, opacity: 0 },
      ],
      { duration: 450 + Math.random() * 250, easing: "cubic-bezier(0.1, 0.7, 0.3, 1)" },
    );
  }
  // Smoke billowing out and drifting off with the wind, growing as it thins.
  const wind = (Math.random() < 0.5 ? -1 : 1) * context.size * 0.6;
  for (let index = 0; index < 9; index++) {
    const size = context.size * (0.8 + Math.random() * 0.5);
    const puff = smokePuff(context, size, context.x, context.y);
    const [dx, dy] = polar((index / 9) * Math.PI * 2 + Math.random() * 0.5, context.size * (0.7 + Math.random() * 0.5));
    const grow = 1.6 + Math.random() * 0.7;
    play(
      puff,
      [
        { opacity: 0, transform: "scale(0.3)" },
        { opacity: 0.95, transform: `translate(${(dx * 0.6).toFixed(1)}px, ${(dy * 0.6).toFixed(1)}px) scale(1)`, offset: 0.2 },
        { opacity: 0.7, transform: `translate(${(dx + wind * 0.5).toFixed(1)}px, ${(dy - context.size * 0.4).toFixed(1)}px) scale(${(grow * 0.8).toFixed(2)})`, offset: 0.6 },
        { opacity: 0, transform: `translate(${(dx + wind).toFixed(1)}px, ${(dy - context.size * 0.9).toFixed(1)}px) scale(${grow.toFixed(2)})` },
      ],
      { duration: 1300 + Math.random() * 300, delay: 60 + Math.random() * 120, easing: "cubic-bezier(0.2, 0.6, 0.4, 1)", fill: "backwards" },
    );
  }
}

/** @param {EffectContext} context */
function cannonFireStill(context) {
  const glow = centred(context, "dice-fx", context.size * 2);
  Object.assign(glow.style, {
    borderRadius: "50%",
    background: `radial-gradient(circle, #fff1b0 0, ${context.tinted ? context.color : "#ff9b3d"} 30%, transparent 68%)`,
  });
  still(glow);
  // A still wreath of smoke round the die.
  for (let index = 0; index < 7; index++) {
    const size = context.size * (0.8 + (index % 3) * 0.15);
    const [dx, dy] = polar((index / 7) * Math.PI * 2 + 0.3, context.size * 1.05);
    still(smokePuff(context, size, context.x + dx, context.y + dy - context.size * 0.1));
  }
}

/**
 * A gold coin (or one in the roller's colour), seen from above.
 * @param {EffectContext} context
 * @param {number} size  px
 */
function coin(context, size) {
  const element = fxElement(context, "dice-fx");
  const [shine, metal, dark] = context.tinted
    ? [mixColor(context.color, 0.75), mixColor(context.color, 0.25), mixColor(context.color, -0.45)]
    : ["#fff4c4", "#e9bd4f", "#8a5d14"];
  Object.assign(element.style, {
    width: `${size}px`,
    height: `${size}px`,
    borderRadius: "50%",
    background: `radial-gradient(circle at 34% 30%, ${shine} 0, ${metal} 38%, ${dark} 100%)`,
    // The milled rim, the ring of beads inside it and a shadow on the table.
    boxShadow: `inset 0 0 0 ${Math.max(1, size * 0.07).toFixed(1)}px ${dark}, inset 0 0 0 ${Math.max(2, size * 0.14).toFixed(1)}px ${shine}, 0 ${Math.max(1, size * 0.08).toFixed(1)}px ${Math.max(1, size * 0.12).toFixed(1)}px rgba(0, 0, 0, 0.45)`,
  });
  return element;
}

/**
 * A glint: a four-pointed white star.
 * @param {EffectContext} context
 * @param {number} x  centre in layer coordinates
 * @param {number} y
 * @param {number} size  px
 */
function glint(context, x, y, size) {
  const element = fxElement(context, "dice-fx");
  Object.assign(element.style, {
    left: `${x - size / 2}px`,
    top: `${y - size / 2}px`,
    width: `${size}px`,
    height: `${size}px`,
    filter: `drop-shadow(0 0 3px ${context.color})`,
  });
  element.innerHTML = `<svg viewBox="0 0 100 100" width="100%" height="100%" aria-hidden="true"><path d="${STAR_PATH}" fill="#ffffff"/></svg>`;
  return element;
}

/** @param {EffectContext} context */
function doubloons(context) {
  ring(context, 420);
  const count = 16;
  for (let index = 0; index < count; index++) {
    const size = context.size * (0.38 + Math.random() * 0.14);
    const piece = coin(context, size);
    Object.assign(piece.style, { left: `${context.x - size / 2}px`, top: `${context.y - size / 2}px` });
    // A fountain: up and out, landing round the die, one small bounce, then lying there.
    const angle = (index / count) * Math.PI * 2 + Math.random() * 0.4;
    const [landX, landY] = polar(angle, context.size * (1 + Math.random() * 0.9));
    const height = context.size * (1.4 + Math.random() * 1.1);
    const flips = 3 + Math.floor(Math.random() * 3);
    const spin = (Math.random() - 0.5) * 120;
    /** @type {Keyframe[]} */
    const frames = [];
    for (let step = 0; step <= 7; step++) {
      const u = step / 7;
      const x = landX * u;
      const y = landY * u - height * 4 * u * (1 - u);
      // The coin turns over and over, showing its edge now and then.
      const turn = Math.cos(u * Math.PI * flips).toFixed(2);
      frames.push({ transform: `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) rotate(${(spin * u).toFixed(0)}deg) scaleX(${turn})`, opacity: 1, offset: u * 0.6 });
    }
    const flat = `translate(${landX.toFixed(1)}px, ${landY.toFixed(1)}px) rotate(${spin.toFixed(0)}deg)`;
    frames.push(
      { transform: `${flat} translateY(${(-context.size * 0.12).toFixed(1)}px) scaleX(0.6)`, opacity: 1, offset: 0.68 },
      { transform: `${flat} scaleX(1)`, opacity: 1, offset: 0.76 },
      { transform: `${flat} scaleX(1)`, opacity: 1, offset: 0.88 },
      { transform: `${flat} scaleX(1)`, opacity: 0 },
    );
    play(piece, frames, { duration: 1500, delay: Math.random() * 120, easing: "linear", fill: "backwards" });
  }
  // Glints on the gold where it has come to rest.
  for (let index = 0; index < 6; index++) {
    const [dx, dy] = polar(Math.random() * Math.PI * 2, context.size * (0.9 + Math.random() * 0.8));
    const twinkle = glint(context, context.x + dx, context.y + dy, context.size * (0.3 + Math.random() * 0.2));
    play(
      twinkle,
      [
        { opacity: 0, transform: "scale(0) rotate(0deg)" },
        { opacity: 1, transform: "scale(1) rotate(45deg)", offset: 0.4 },
        { opacity: 0, transform: "scale(0.2) rotate(90deg)" },
      ],
      { duration: 500, delay: 950 + index * 90 + Math.random() * 80, easing: "ease-out", fill: "backwards" },
    );
  }
}

/** @param {EffectContext} context */
function doubloonsStill(context) {
  // A still scatter of coins round the die, and a few glints on them.
  for (let index = 0; index < 8; index++) {
    const size = context.size * (0.4 + (index % 3) * 0.05);
    const [dx, dy] = polar((index / 8) * Math.PI * 2 + 0.2, context.size * (1.05 + (index % 2) * 0.35));
    const piece = coin(context, size);
    Object.assign(piece.style, { left: `${context.x + dx - size / 2}px`, top: `${context.y + dy - size / 2}px` });
    still(piece);
  }
  for (let index = 0; index < 3; index++) {
    const [dx, dy] = polar((index / 3) * Math.PI * 2 + 0.9, context.size * 1.15);
    still(glint(context, context.x + dx, context.y + dy, context.size * 0.35));
  }
}
