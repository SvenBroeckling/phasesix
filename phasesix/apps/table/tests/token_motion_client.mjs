import assert from "node:assert/strict";

const storage = new Map();
const listeners = new Map();
let osReduced = false;
let events = 0;
globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
globalThis.window = {
  localStorage: {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: (key) => storage.delete(key),
  },
  matchMedia: () => ({ matches: osReduced }),
  addEventListener: (type, callback) => listeners.set(type, callback),
  dispatchEvent: (event) => { events++; listeners.get(event.type)?.(event); },
};

const settings = await import("../static/table/js/effectSettings.js");
const { TokenMotion, TokenTrails } = await import("../static/table/js/tokenMotion.js");
assert.deepEqual(settings.TOKEN_TRAIL_STYLES, ["none", "steps", "stars", "sparks", "rainbow"]);
assert.equal(settings.tokenTrailStyle(), "none");
for (const style of settings.TOKEN_TRAIL_STYLES.slice(1)) {
  settings.setTokenTrailStyle(style);
  assert.equal(settings.tokenTrailStyle(), style);
  assert.equal(storage.get(settings.TOKEN_TRAIL_STYLE_KEY), style);
}
assert.throws(() => settings.setTokenTrailStyle("invalid"), RangeError);
settings.setTokenTrailStyle("steps");
assert.equal(settings.activeTokenTrailStyle(), "steps");
settings.setEffectSwitch("image-effects", false);
assert.equal(settings.activeTokenTrailStyle(), "none");
settings.setEffectSwitch("image-effects", true);
settings.setReduceEffects(true);
assert.equal(settings.activeTokenTrailStyle(), "none");
settings.setReduceEffects(false);
osReduced = true;
assert.equal(settings.activeTokenTrailStyle(), "none");
osReduced = false;
assert.equal(settings.activeTokenTrailStyle(), "steps");
storage.set(settings.TOKEN_TRAIL_STYLE_KEY, "stars");
listeners.get("storage")();
assert.equal(settings.tokenTrailStyle(), "stars");
storage.set(settings.TOKEN_TRAIL_STYLE_KEY, "obsolete");
listeners.get("storage")();
assert.equal(settings.tokenTrailStyle(), "none");
settings.setTokenTrailStyle("none");
assert.equal(storage.has(settings.TOKEN_TRAIL_STYLE_KEY), false);
assert.ok(events >= 9);

const motion = new TokenMotion();
assert.equal(motion.sample("a", 0), null);
assert.deepEqual(motion.setRemote("a", { x: 0, y: 0 }, 0), { x: 0, y: 0 });
assert.deepEqual(motion.setRemote("a", { x: 100, y: 0 }, 100), { x: 0, y: 0 });
const mid = motion.sample("a", 150);
assert.ok(mid.x > 0 && mid.x < 100);
assert.deepEqual(motion.setRemote("a", { x: 150, y: 0 }, 150), mid, "rapid updates start from the displayed point");
assert.deepEqual(motion.sample("a", 330), { x: 150, y: 0 }, "latest target is reached within the cap");
motion.setRemote("a", { x: 200, y: 0 }, 2000);
assert.deepEqual(motion.sample("a", 2180), { x: 200, y: 0 }, "a slow connection cannot stretch the animation");
assert.deepEqual(motion.setRemote("a", { x: 1000, y: 0 }, 2200), { x: 1000, y: 0 }, "teleports snap");
assert.deepEqual(motion.setLocal("a", { x: 35, y: 60 }, 2210), { x: 35, y: 60 });
assert.deepEqual(motion.sample("a", 2210), { x: 35, y: 60 }, "own drag position is direct");
motion.clear("a");
assert.equal(motion.sample("a", 2300), null);
motion.setRemote("rapid", { x: 0, y: 0 }, 0);
for (let i = 1; i <= 100; i++) {
  motion.setRemote("rapid", { x: i * 8, y: 0 }, i * 16);
  assert.ok(i * 8 - motion.sample("rapid", i * 16).x < 80, "rapid updates cannot build unbounded visual lag");
}
assert.deepEqual(motion.sample("rapid", 1780), { x: 800, y: 0 });

const trails = new TokenTrails();
const args = { color: "#a1b2c3", at: 100 };
assert.deepEqual(trails.emit("a", { x: 0, y: 0 }, { x: 100, y: 0 }, { ...args, style: "none" }), []);
const steps = trails.emit("a", { x: 0, y: 0 }, { x: 100, y: 0 }, { ...args, style: "steps" });
assert.equal(steps.length, 4);
assert.ok(steps.every((event) => event.color === "#a1b2c3" && event.playerColor === "#a1b2c3"));
assert.ok(steps.every((event) => event.expiresAt === 750 && event.createdAt === 100));
assert.deepEqual(trails.emit("a", { x: 100, y: 0 }, { x: 120, y: 0 }, { ...args, style: "steps", at: 110 }), []);
for (const style of ["stars", "sparks", "rainbow"]) {
  trails.clear("a");
  const emitted = trails.emit("a", { x: 0, y: 0 }, { x: 60, y: 0 }, { style, color: "#a1b2c3", at: 200 });
  assert.equal(emitted.length, 3);
  assert.equal(emitted[0].style, style);
  assert.equal(emitted[0].playerColor, "#a1b2c3");
  assert.equal(emitted[0].color.startsWith("hsl("), style === "rainbow");
}
trails.clear("a");
assert.deepEqual(trails.emit("a", { x: 0, y: 0 }, { x: 1000, y: 0 }, { style: "stars", color: null, at: 300 }), []);
const fallback = trails.emit("a", { x: 1000, y: 0 }, { x: 1050, y: 0 }, { style: "stars", color: "bad", at: 400 });
assert.equal(fallback[0].color, "var(--table-accent)");
