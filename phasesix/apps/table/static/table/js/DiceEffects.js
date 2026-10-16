// @ts-check

/**
 * Effects for dice events: the `effects` map of a `dice.rolled` payload names one effect per
 * event (`one`, `six`, `explode`, `crit`, `megacrit`), chosen by the roller. Effects are DOM
 * animations in the dice layer plus a glow on the 3D die; register more with
 * `registerDiceEffect`.
 *
 * With `prefers-reduced-motion` or the local "reduce effects" setting, moving effects (all
 * but glow) fall back to a still glow. Every effect is over within about 1.5 s and adds at
 * most a few dozen small elements that only animate transform and opacity.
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
 * @property {string} color  colour of the event
 * @property {boolean} reduced  effects are reduced
 * @property {(intensity: number, ms: number) => void} glowDie  light up the 3D die
 *
 * @typedef {(context: EffectContext) => void} DiceEffect
 */

export const REDUCE_EFFECTS_KEY = "table.reduceEffects";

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
};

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

/** The user asked for less motion, in the system or in the table. */
export function effectsReduced() {
  return motionReduced() || localReduce();
}

/** The system asks for less motion: dice appear where they land instead of tumbling. */
export function motionReduced() {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

/** @param {boolean} reduce  the local "reduce effects" setting (for the dice preferences UI) */
export function setReduceEffects(reduce) {
  try {
    if (reduce) window.localStorage.setItem(REDUCE_EFFECTS_KEY, "1");
    else window.localStorage.removeItem(REDUCE_EFFECTS_KEY);
  } catch {
    // Storage blocked: the setting lasts for this page only.
  }
  localOverride = reduce;
}

/** @type {boolean | null} */
let localOverride = null;

function localReduce() {
  if (localOverride !== null) return localOverride;
  try {
    return window.localStorage.getItem(REDUCE_EFFECTS_KEY) === "1";
  } catch {
    return false;
  }
}

/**
 * The colour of an event, from the layer's CSS or the fallback.
 * @param {HTMLElement} layer
 * @param {DiceEvent} event
 */
export function eventColor(layer, event) {
  return getComputedStyle(layer).getPropertyValue(`--dice-${event}`).trim() || EVENT_COLORS[event];
}

/**
 * Play an effect; unknown names do nothing.
 * @param {string | undefined} name
 * @param {Omit<EffectContext, "color" | "reduced">} context
 */
export function playDiceEffect(name, context) {
  const effect = name && Object.hasOwn(EFFECTS, name) ? EFFECTS[name] : null;
  if (!effect) return;
  effect({ ...context, color: eventColor(context.layer, context.event), reduced: effectsReduced() });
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
