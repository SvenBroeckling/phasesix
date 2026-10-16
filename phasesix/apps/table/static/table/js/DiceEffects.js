// @ts-check

/**
 * Effects for dice events: the `effects` map of a `dice.rolled` payload names one effect per
 * event (`one`, `six`, `explode`, `crit`, `megacrit`), chosen by the roller. Effects are DOM
 * animations in the dice layer plus a glow on the 3D die; register more with
 * `registerDiceEffect`.
 *
 * With `prefers-reduced-motion` or the local "reduce effects" setting, moving effects (burst,
 * shake, flash) fall back to a still glow.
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
