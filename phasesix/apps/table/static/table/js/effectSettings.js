// @ts-check

/**
 * The effects this device shows (the settings dialog's "Performance" tab). Everything is per
 * device in `localStorage`, because what a device can afford depends on the device:
 *
 * - "Reduce effects" (`table.reduceEffects`, or the system's `prefers-reduced-motion`) is the
 *   master switch. It keeps its old meaning: still pictures instead of motion, which covers the
 *   effects marked `reduced` below (the table root has `is-effects-reduced` for CSS).
 * - Each effect of `PERFORMANCE_EFFECTS` can be switched off on its own (`table.effectsOff`,
 *   a list of keys).
 *
 * Effects ask `effectEnabled(key)` and listen to `EFFECTS_EVENT` on `window` (plus `storage`
 * for other tabs). `applyEffectClasses` keeps a `table-effect-off--<key>` class on an element
 * (the page's body, so it reaches the back link too) for every switch that is off, so CSS can
 * stop animations without per-object code. Nothing here reaches the server or other clients.
 */

import { TRAIL_STYLE_NAMES } from "./tokenMotion.js";

const REDUCE_EFFECTS_KEY = "table.reduceEffects";
const EFFECTS_OFF_KEY = "table.effectsOff";
export const TOKEN_TRAIL_STYLE_KEY = "table.tokenTrailStyle";
export const TOKEN_TRAIL_STYLES = Object.freeze(["none", ...TRAIL_STYLE_NAMES]);
/** Footsteps in the mover's colour: quiet, and the "token-motion" switch or "reduce effects" still hide them. */
const DEFAULT_TOKEN_TRAIL_STYLE = "steps";
/** Dispatched on `window` when "reduce effects" or any effect switch changes on this page. */
export const EFFECTS_EVENT = "table-reduce-effects";

/**
 * @typedef {"high" | "medium" | "low"} EffectCost
 * @typedef {"blink" | "gecko"} BrowserEngine  Chrome, Edge and Safari behave alike here; Firefox differs
 * @typedef {Object} PerformanceEffect
 * @property {string} key  i18n `perf.<key>` and `perf.<key>.hint`, CSS `table-effect-off--<key>`
 * @property {Record<BrowserEngine, EffectCost>} cost
 * @property {boolean} reduced  "reduce effects" turns it off too
 */

/**
 * The effects that cost something measurable, most expensive first per engine (the order of
 * `RANK`). Measured on a busy table (91 objects, fog) in headless Chrome with the GPU and in
 * headless Firefox (software WebRender); see the table README, "Performance tab". In Firefox every
 * frame in which anything changes redraws the whole table: what changes on its own (table effect,
 * image effects, flickering lights, others' pointers, pings) costs the most there, and the blur
 * (most), paths and token frames make each redraw dearer. The cloth pattern has a switch too (the
 * user asked for one), though drawn as a background image it measured as almost free. Left out
 * because they measured as free: the dot grid, presence, notes, shadows and masks.
 * @type {PerformanceEffect[]}
 */
export const PERFORMANCE_EFFECTS = [
  { key: "path-motions", cost: { blink: "high", gecko: "medium" }, reduced: true },
  { key: "token-frames", cost: { blink: "medium", gecko: "medium" }, reduced: true },
  { key: "table-effect", cost: { blink: "low", gecko: "high" }, reduced: true },
  { key: "image-effects", cost: { blink: "medium", gecko: "high" }, reduced: true },
  { key: "panel-blur", cost: { blink: "low", gecko: "high" }, reduced: false },
  { key: "image-frames", cost: { blink: "low", gecko: "medium" }, reduced: true },
  // The moving layers of fog of war styles; stopped, the fog still hides as before. In Firefox a
  // drifting look costs about what an image effect does, a twinkling one nearly nothing.
  { key: "fog-styles", cost: { blink: "low", gecko: "high" }, reduced: true },
  { key: "prop-lights", cost: { blink: "medium", gecko: "high" }, reduced: true },
  // "Reduce effects" stills the pointers; their switch hides them.
  { key: "cursors", cost: { blink: "low", gecko: "high" }, reduced: false },
  { key: "pings", cost: { blink: "low", gecko: "medium" }, reduced: true },
  { key: "dice", cost: { blink: "low", gecko: "low" }, reduced: true },
  // Token ghosts while dragging (the own and others'), drops and others' moves gliding to their
  // new place, and the trail chosen under "Appearance".
  { key: "token-motion", cost: { blink: "low", gecko: "medium" }, reduced: true },
  // A still picture, so "reduce effects" leaves it; its switch hides it.
  { key: "cloth-pattern", cost: { blink: "low", gecko: "low" }, reduced: false },
];
const REDUCED = new Set(PERFORMANCE_EFFECTS.filter((effect) => effect.reduced).map((effect) => effect.key));

/** Keys of `PERFORMANCE_EFFECTS`, most expensive first, per engine. */
const RANK = {
  blink: ["path-motions", "token-frames", "image-effects", "prop-lights", "table-effect", "cursors", "pings", "image-frames", "fog-styles", "panel-blur", "cloth-pattern", "token-motion", "dice"],
  gecko: ["table-effect", "panel-blur", "cursors", "image-effects", "fog-styles", "prop-lights", "path-motions", "token-frames", "pings", "token-motion", "image-frames", "cloth-pattern", "dice"],
};

/** @returns {BrowserEngine} */
export function browserEngine() {
  // Only Gecko writes "Gecko/<date>"; the others say "like Gecko".
  return typeof navigator !== "undefined" && /\bGecko\/\d/.test(navigator.userAgent) ? "gecko" : "blink";
}

/**
 * The effects, most expensive first on this (or the given) engine.
 * @param {BrowserEngine} [engine]
 */
export function effectsByCost(engine = browserEngine()) {
  const order = RANK[engine];
  return [...PERFORMANCE_EFFECTS].sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
}

/** The user asked for less motion, in the system or on this device. */
export function effectsReduced() {
  return motionReduced() || localReduce();
}

/** The system asks for less motion: dice appear where they land instead of tumbling. */
export function motionReduced() {
  return motionQuery()?.matches ?? false;
}

/**
 * Call `listener` whenever the system's motion setting changes.
 * @param {() => void} listener
 * @returns {() => void}  stops listening
 */
export function onMotionReducedChange(listener) {
  const query = motionQuery();
  query?.addEventListener?.("change", listener);
  return () => query?.removeEventListener?.("change", listener);
}

/** One MediaQueryList, read on every call (effects ask every frame); its `matches` is live. */
function motionQuery() {
  reducedMotionQuery ??= window.matchMedia?.("(prefers-reduced-motion: reduce)") ?? null;
  return reducedMotionQuery;
}

/** @type {MediaQueryList | null | undefined} */
let reducedMotionQuery;

/** @param {boolean} reduce  the local "reduce effects" setting */
export function setReduceEffects(reduce) {
  try {
    if (reduce) window.localStorage.setItem(REDUCE_EFFECTS_KEY, "1");
    else window.localStorage.removeItem(REDUCE_EFFECTS_KEY);
  } catch {
    // Storage blocked: the setting lasts for this page only.
  }
  reduceCache = reduce;
  changed();
}

/**
 * Whether the effect plays on this device: switched on, and not covered by "reduce effects".
 * @param {string} key  a key of `PERFORMANCE_EFFECTS`
 */
export function effectEnabled(key) {
  return !switchedOff().has(key) && !(REDUCED.has(key) && effectsReduced());
}

/** The local token trail choice; missing or obsolete values mean the default. */
export function tokenTrailStyle() {
  if (trailStyleCache === null) {
    try {
      const saved = window.localStorage.getItem(TOKEN_TRAIL_STYLE_KEY);
      trailStyleCache = typeof saved === "string" && TOKEN_TRAIL_STYLES.includes(saved) ? saved : DEFAULT_TOKEN_TRAIL_STYLE;
    } catch {
      trailStyleCache = DEFAULT_TOKEN_TRAIL_STYLE;
    }
  }
  return trailStyleCache;
}

/** The trail to draw now: none while token motion is off (its switch, "reduce effects"). */
export function activeTokenTrailStyle() {
  return effectEnabled("token-motion") ? tokenTrailStyle() : "none";
}

/** @param {string} style */
export function setTokenTrailStyle(style) {
  if (!TOKEN_TRAIL_STYLES.includes(style)) throw new RangeError("unknown token trail style");
  trailStyleCache = style;
  try {
    // Stored even when it is the default, so a later change of the default keeps every choice.
    window.localStorage.setItem(TOKEN_TRAIL_STYLE_KEY, style);
  } catch {
    // Storage blocked: the choice lasts for this page only.
  }
  changed();
}

/**
 * The effect's own switch, regardless of "reduce effects".
 * @param {string} key
 */
export function effectSwitchedOn(key) {
  return !switchedOff().has(key);
}

/**
 * @param {string} key
 * @param {boolean} on
 */
export function setEffectSwitch(key, on) {
  const off = new Set(switchedOff());
  if (on) off.delete(key);
  else off.add(key);
  offCache = off;
  try {
    if (off.size) window.localStorage.setItem(EFFECTS_OFF_KEY, JSON.stringify([...off]));
    else window.localStorage.removeItem(EFFECTS_OFF_KEY);
  } catch {
    // Storage blocked: the switch lasts for this page only.
  }
  changed();
}

/**
 * Keep `table-effect-off--<key>` on `element` for every switch that is off, now and after every
 * change (on this page or in another tab). "Reduce effects" has its own class and media query.
 * @param {HTMLElement} element
 */
export function applyEffectClasses(element) {
  const update = () => {
    for (const { key } of PERFORMANCE_EFFECTS) element.classList.toggle(`table-effect-off--${key}`, !effectSwitchedOn(key));
  };
  update();
  window.addEventListener(EFFECTS_EVENT, update);
  window.addEventListener("storage", update);
}

/**
 * The stored settings as last read or set (effects ask every frame; storage is slow). Without
 * storage they last for this page only.
 * @type {boolean | null}
 */
let reduceCache = null;
/** @type {string | null} */
let trailStyleCache = null;
/** @type {Set<string> | null} */
let offCache = null;

function localReduce() {
  if (reduceCache === null) {
    try {
      reduceCache = window.localStorage.getItem(REDUCE_EFFECTS_KEY) === "1";
    } catch {
      reduceCache = false;
    }
  }
  return reduceCache;
}

/** @returns {Set<string>} */
function switchedOff() {
  if (!offCache) {
    offCache = new Set();
    try {
      const keys = JSON.parse(window.localStorage.getItem(EFFECTS_OFF_KEY) || "[]");
      if (Array.isArray(keys)) for (const key of keys) if (typeof key === "string") offCache.add(key);
    } catch {
      // Unreadable or blocked: everything plays.
    }
  }
  return offCache;
}

// Another tab changed the storage: read it again. A capturing listener on `window` runs before
// the effects' own `storage` listeners, so they already see the new values.
if (typeof window !== "undefined") {
  window.addEventListener(
    "storage",
    () => {
      offCache = reduceCache = null;
      trailStyleCache = null;
    },
    true,
  );
}

function changed() {
  window.dispatchEvent(new CustomEvent(EFFECTS_EVENT));
}
