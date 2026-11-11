import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

class Element {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.attributes = {};
    this.style = { values: {}, setProperty: (key, value) => { this.style.values[key] = value; } };
    this.parent = null;
  }
  append(child) { child.parent = this; this.children.push(child); }
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this);
    this.parent = null;
  }
  setAttribute(key, value) { this.attributes[key] = value; }
}

const listeners = new Map();
const mediaListeners = new Map();
const storage = new Map();
const timers = new Map();
let nextTimer = 0;
let osReduced = false;
globalThis.setTimeout = (callback, delay) => {
  const id = ++nextTimer;
  timers.set(id, { callback, delay });
  return id;
};
globalThis.clearTimeout = (id) => timers.delete(id);
globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
globalThis.document = { createElement: (tag) => new Element(tag) };
globalThis.window = {
  localStorage: {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: (key) => storage.delete(key),
  },
  matchMedia: () => ({
    get matches() { return osReduced; },
    addEventListener: (type, listener) => mediaListeners.set(type, listener),
    removeEventListener: (type) => mediaListeners.delete(type),
  }),
  addEventListener: (type, listener) => listeners.set(type, listener),
  removeEventListener: (type) => listeners.delete(type),
  dispatchEvent: (event) => listeners.get(event.type)?.(event),
};

const settings = await import("../static/table/js/effectSettings.js");
const { TokenTrails } = await import("../static/table/js/tokenMotion.js");
const { TokenTrailRenderer } = await import("../static/table/js/TokenTrailRenderer.js");
const world = new Element("div");
let now = 100;
const renderer = new TokenTrailRenderer({ world, limit: 5, now: () => now });
assert.equal(world.children[0], renderer.layer);
assert.equal(renderer.layer.attributes["aria-hidden"], "true");
renderer.setScale(2.5);
assert.equal(renderer.layer.style.values["--trail-scale"], "2.5");
renderer.setScale(0);
assert.equal(renderer.layer.style.values["--trail-scale"], "2.5");

const trails = new TokenTrails();
const emit = (style, at, color = "#a1b2c3") => {
  trails.clear("a");
  return trails.emit("a", { x: 0, y: 0 }, { x: 80, y: 0 }, { style, color, at });
};
assert.equal(renderer.add(emit("steps", now)), 4);
assert.equal(renderer.active.length, 4);
assert.equal(renderer.layer.children[0].className, "table-token-trail table-token-trail--steps");
assert.equal(renderer.layer.children[0].style.left, "20px");
assert.equal(renderer.layer.children[0].style.values["--trail-player-color"], "#a1b2c3");
assert.equal(renderer.layer.children[0].style.animationDuration, "650ms");
assert.equal(renderer.layer.children[0].style.animationDelay, "0ms");

now = 150;
assert.equal(renderer.add(emit("rainbow", now)), 4);
assert.equal(renderer.active.length, 5, "oldest marks are evicted at the cap");
assert.equal(renderer.layer.children.length, 5);
assert.equal(renderer.layer.children.at(-1).style.values["--trail-color"].startsWith("hsl("), true);
assert.equal(renderer.layer.children.at(-1).style.values["--trail-player-color"], "#a1b2c3");

const invalid = { ...emit("stars", now)[0], x: Infinity };
assert.equal(renderer.add([invalid]), 0);
const unsafe = { ...emit("sparks", now)[0], color: "url(javascript:bad)",
  playerColor: "hsl(137 85% 62%);background:url(javascript:bad)" };
assert.equal(renderer.add([unsafe]), 1);
assert.equal(renderer.layer.children.at(-1).style.values["--trail-color"], "var(--table-accent)");
assert.equal(renderer.layer.children.at(-1).style.values["--trail-player-color"], "var(--table-accent)");

now = 801;
assert.ok(renderer.timer !== null, "one expiry timer remains for the live marks");
const expiryTimer = renderer.timer;
const expiry = timers.get(expiryTimer);
timers.delete(expiryTimer);
expiry.callback();
assert.equal(renderer.layer.children.length, 0);
assert.equal(renderer.timer, null);

now = 900;
renderer.add(emit("stars", now));
settings.setReduceEffects(true);
assert.equal(renderer.active.length, 0, "device reduce-effects change clears existing marks");
assert.equal(renderer.add(emit("stars", now)), 0);
settings.setReduceEffects(false);
renderer.add(emit("sparks", now));
settings.setEffectSwitch("image-effects", false);
assert.equal(renderer.active.length, 0, "individual effect switch clears existing marks");
settings.setEffectSwitch("image-effects", true);
renderer.add(emit("rainbow", now));
osReduced = true;
mediaListeners.get("change")();
assert.equal(renderer.active.length, 0, "system reduced-motion change clears existing marks");
assert.equal(renderer.add(emit("steps", now)), 0);
osReduced = false;
now = 1000;
renderer.add(emit("steps", now, "hsl(137 85% 62%)"));
assert.equal(renderer.layer.children[0].style.values["--trail-player-color"], "hsl(137 85% 62%)");
renderer.clear();
renderer.add(emit("steps", now), "hsl(137 85% 62%)");
assert.equal(renderer.layer.children[0].style.values["--trail-player-color"], "hsl(137 85% 62%)");
renderer.clear();
renderer.add(emit("steps", now), "url(javascript:bad)");
assert.equal(renderer.layer.children[0].style.values["--trail-player-color"], "#a1b2c3");
renderer.destroy();
assert.equal(world.children.length, 0);
assert.equal(timers.size, 0);
assert.equal(listeners.has(settings.EFFECTS_EVENT), false);
assert.equal(mediaListeners.has("change"), false);

const css = readFileSync(fileURLToPath(new URL("../static/table/css/token-trails.css", import.meta.url)), "utf8");
const template = readFileSync(fileURLToPath(new URL("../templates/table/table_detail.html", import.meta.url)), "utf8");
for (const style of ["steps", "stars", "sparks", "rainbow"]) {
  assert.ok(css.includes(`.table-token-trail--${style}`));
}
assert.ok(css.includes(".table-root.is-effects-reduced .table-token-trail-layer"));
assert.ok(css.includes("body.table-effect-off--image-effects .table-token-trail-layer"));
assert.ok(css.includes("prefers-reduced-motion: reduce"));
assert.ok(template.includes("table/css/token-trails.css"));
