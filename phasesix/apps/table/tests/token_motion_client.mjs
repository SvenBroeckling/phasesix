// Token motion core: the users' trails, the device's switches, the glide, the trail marks and
// their renderer. Prints the trail styles for test_js_clients (the server's registry must match).
import assert from "node:assert/strict";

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

const storage = new Map();
const listeners = new Map();
const timers = new Map();
let nextTimer = 0;
let osReduced = false;
globalThis.setTimeout = (callback, delay) => {
  timers.set(++nextTimer, { callback, delay });
  return nextTimer;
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
  matchMedia: () => ({ get matches() { return osReduced; } }),
  addEventListener: (type, callback) => listeners.set(type, callback),
  dispatchEvent: (event) => listeners.get(event.type)?.(event),
};

const settings = await import("../static/table/js/effectSettings.js");
const userTrails = await import("../static/table/js/userTrails.js");
const { TokenMotion, TokenTrails } = await import("../static/table/js/tokenMotion.js");
const { TokenTrailRenderer } = await import("../static/table/js/TokenTrailRenderer.js");
const { automaticColor } = await import("../static/table/js/userColors.js");
const { isTrailPlayerColor } = await import("../static/table/js/trailColors.js");

// The trail is each user's choice, known from the server's looks, with a quiet default.
assert.deepEqual(userTrails.TOKEN_TRAIL_STYLES, ["none", "steps", "stars", "sparks", "rainbow", "wake",
  "paws", "hooves", "hearts", "petals", "blood", "ghosts"]);
assert.equal(userTrails.DEFAULT_TOKEN_TRAIL_STYLE, "steps");
assert.equal(userTrails.userTrail(7), "steps", "nobody chose yet");
userTrails.setUserTrails({ 7: "sparks", 8: "none", 9: "obsolete", 10: 5 });
assert.equal(userTrails.userTrail(7), "sparks");
assert.equal(userTrails.userTrail(8), "none");
assert.equal(userTrails.userTrail(9), "steps", "a retired name is the default");
assert.equal(userTrails.userTrail(10), "steps");
assert.equal(userTrails.userTrail(null), "steps", "an unknown mover has the default");
// The user's own choice shows before the server confirms it; the next looks replace everything.
userTrails.setUserTrail(9, "wake");
assert.equal(userTrails.userTrail(9), "wake");
userTrails.setUserTrail(9, "invalid");
assert.equal(userTrails.userTrail(9), "steps");
userTrails.setUserTrail(null, "wake");
assert.equal(userTrails.userTrail(null), "steps");
userTrails.setUserTrails({ 7: "stars" });
assert.equal(userTrails.userTrail(7), "stars");
assert.equal(userTrails.userTrail(8), "steps", "who is missing from the looks has the default again");
for (const nothing of [null, undefined, "sparks", 3]) {
  userTrails.setUserTrails(nothing);
  assert.equal(userTrails.userTrail(7), "steps");
}
assert.equal(userTrails.readTrailStyle("rainbow"), "rainbow");
for (const invalid of ["obsolete", "", null, undefined, 3, ["steps"]]) assert.equal(userTrails.readTrailStyle(invalid), "steps");

// The device no longer keeps a trail: its old key is only read and dropped (LooksPanel hands it over).
for (const name of ["tokenTrailStyle", "setTokenTrailStyle", "activeTokenTrailStyle"]) assert.equal(name in settings, false);
assert.equal(settings.legacyTokenTrailStyle(), null);
storage.set(settings.LEGACY_TOKEN_TRAIL_STYLE_KEY, "stars");
assert.equal(settings.legacyTokenTrailStyle(), "stars");
settings.dropLegacyTokenTrailStyle();
assert.equal(storage.has(settings.LEGACY_TOKEN_TRAIL_STYLE_KEY), false);
assert.equal(settings.legacyTokenTrailStyle(), null);

// Whether trails show at all stays the device's matter: "token-motion" and reduce effects.
for (const [off, on] of [
  [() => settings.setEffectSwitch("token-motion", false), () => settings.setEffectSwitch("token-motion", true)],
  [() => settings.setReduceEffects(true), () => settings.setReduceEffects(false)],
  [() => { osReduced = true; }, () => { osReduced = false; }],
]) {
  off();
  assert.equal(settings.effectEnabled("token-motion"), false);
  on();
  assert.equal(settings.effectEnabled("token-motion"), true);
}
assert.equal(storage.size, 0, "no setting is left behind");

// A remote move glides with an ease-out; the duration grows with the distance, within bounds.
const motion = new TokenMotion();
assert.equal(motion.sample("a", 0), null);
assert.deepEqual(motion.setRemote("a", { x: 0, y: 0 }, 0), { x: 0, y: 0 }, "an unknown token is placed at once");
const durations = [];
for (const distance of [10, 400, 3000]) {
  motion.setLocal("a", { x: 0, y: 0 }, 0);
  assert.deepEqual(motion.setRemote("a", { x: distance, y: 0 }, 0), { x: 0, y: 0 });
  let at = 0;
  while (!motion.settled("a", at)) at += 10;
  durations.push(at);
  assert.deepEqual(motion.sample("a", at), { x: distance, y: 0 });
}
assert.ok(durations[0] >= 300 && durations[0] < durations[1] && durations[1] < durations[2] && durations[2] <= 900, String(durations));
motion.setLocal("a", { x: 0, y: 0 }, 0);
motion.setRemote("a", { x: 100, y: 0 }, 0);
assert.ok(motion.sample("a", 100).x > 50, "ease-out: more than half the way after a quarter of the time");
const shown = motion.sample("a", 100);
assert.deepEqual(motion.setRemote("a", { x: 150, y: 0 }, 100), shown, "a new target starts from the shown point");
assert.deepEqual(motion.setRemote("a", { x: 9000, y: 0 }, 120), { x: 9000, y: 0 }, "a far jump is shown at once");
assert.deepEqual(motion.setLocal("a", { x: 35, y: 60 }, 130), { x: 35, y: 60 });
assert.equal(motion.settled("a", 130), true, "own moves are direct");
// A drag's previews (every 50 ms) are followed smoothly with a bounded lag.
motion.setLocal("drag", { x: 0, y: 0 }, 0);
let lastX = 0;
for (let i = 1; i <= 40; i++) {
  motion.setRemote("drag", { x: i * 25, y: 0 }, i * 50);
  for (let at = i * 50; at < (i + 1) * 50; at += 16) {
    const x = motion.sample("drag", at).x;
    assert.ok(x >= lastX, "the shown position never runs backwards");
    lastX = x;
  }
  assert.ok(i * 25 - motion.sample("drag", i * 50).x < 200, "the lag stays bounded");
}
motion.clear("drag");
assert.equal(motion.sample("drag", 5000), null);

// Trail marks: spaced in screen px, pointing along the path, steps alternate sides.
const trails = new TokenTrails();
const at = 100;
assert.deepEqual(trails.emit("a", { x: 0, y: 0 }, { x: 100, y: 0 }, { style: "none", color: "#a1b2c3", at }), []);
const steps = trails.emit("a", { x: 0, y: 0 }, { x: 100, y: 0 }, { style: "steps", color: "#a1b2c3", at });
assert.equal(steps.length, 4);
assert.deepEqual(steps.map((event) => event.side), [1, -1, 1, -1]);
assert.ok(steps.every((event) => event.angle === 0 && event.color === "#a1b2c3" && event.playerColor === "#a1b2c3"));
assert.ok(steps.every((event) => event.createdAt === at && event.expiresAt > at + 600));
assert.deepEqual(trails.emit("a", { x: 100, y: 0 }, { x: 100, y: 10 }, { style: "steps", color: null, at: at + 16 }), [],
  "below the spacing nothing is added; the distance carries over");
const down = trails.emit("a", { x: 100, y: 10 }, { x: 96, y: 40 }, { style: "steps", color: null, at: at + 32 });
assert.equal(down.length, 1);
assert.equal(down[0].angle, 90, "the mark points along the turn");
assert.equal(down[0].color, "var(--table-accent)");
trails.clear("a");
assert.equal(trails.emit("a", { x: 0, y: 0 }, { x: 100, y: 0 }, { style: "steps", color: null, at, scale: 2 }).length, 8,
  "zoomed in, the marks keep their screen spacing");
for (const style of ["stars", "sparks", "rainbow", "wake", "paws", "hooves", "hearts", "petals", "blood", "ghosts"]) {
  trails.clear("a");
  const emitted = trails.emit("a", { x: 0, y: 0 }, { x: 60, y: 0 }, { style, color: "#a1b2c3", at: 200 });
  assert.ok(emitted.length >= 2);
  assert.equal(emitted[0].style, style);
  assert.equal(emitted[0].playerColor, "#a1b2c3");
  assert.equal(emitted[0].color.startsWith("hsl("), style === "rainbow");
}
trails.clear("a");
assert.ok(trails.emit("a", { x: 0, y: 0 }, { x: 4000, y: 0 }, { style: "rainbow", color: null, at }).length <= 24, "a burst is capped");
trails.clear("a");
assert.deepEqual(trails.emit("a", { x: 0, y: 0 }, { x: 5000, y: 0 }, { style: "stars", color: null, at }), [], "a jump leaves no trail");
const automatic = automaticColor(1);
assert.equal(isTrailPlayerColor(automatic), true);
assert.equal(isTrailPlayerColor("hsl(360 85% 62%)"), true, "rounded automatic hue may reach 360");
for (const invalid of ["hsl(361 85% 62%)", "hsl(137 85% 63%)", "hsl(calc(1) 85% 62%)",
  "hsl(137 85% 62%);color:red", "url(javascript:bad)", "#fff"]) {
  assert.equal(isTrailPlayerColor(invalid), false);
  trails.clear("a");
  const events = trails.emit("a", { x: 0, y: 0 }, { x: 60, y: 0 }, { style: "steps", color: invalid, at: 600 });
  assert.ok(events.every((event) => event.color === "var(--table-accent)"));
}

// The renderer: capped marks with validated values, one expiry timer.
const world = new Element("div");
let now = 100;
const renderer = new TokenTrailRenderer({ world, limit: 5, now: () => now });
assert.equal(world.children[0], renderer.layer);
assert.equal(renderer.layer.attributes["aria-hidden"], "true");
renderer.setScale(2.5);
renderer.setScale(0);
assert.equal(renderer.layer.style.values["--trail-scale"], "2.5");
const emit = (style, color = "#a1b2c3") => {
  trails.clear("r");
  return trails.emit("r", { x: 0, y: 0 }, { x: 100, y: 0 }, { style, color, at: now });
};
assert.equal(renderer.add(emit("steps")), 4);
const mark = renderer.layer.children[0];
assert.equal(mark.className, "table-token-trail table-token-trail--steps");
assert.equal(mark.style.left, "24px");
assert.equal(mark.style.values["--trail-player-color"], "#a1b2c3");
assert.equal(mark.style.values["--trail-angle"], "0deg");
assert.equal(mark.style.values["--trail-side"], "1");
assert.equal(mark.style.animationDelay, "0ms");
now = 150;
renderer.add(emit("rainbow"));
assert.equal(renderer.layer.children.length, 5, "the oldest marks go at the cap");
assert.ok(renderer.layer.children.at(-1).style.values["--trail-color"].startsWith("hsl("));
renderer.add(emit("blood"));
const blood = renderer.layer.children.at(-1);
assert.equal(blood.className, "table-token-trail table-token-trail--blood");
assert.equal(blood.style.values["--trail-color"], "#a1b2c3", "only rainbow sends a colour of its own; blood's red is in the stylesheet");
assert.equal(renderer.add([{ ...emit("stars")[0], x: Infinity }]), 0);
const unsafe = { ...emit("sparks")[0], color: "url(javascript:bad)", dx: 1e9, angle: "90deg;color:red",
  playerColor: "hsl(137 85% 62%);background:url(javascript:bad)" };
assert.equal(renderer.add([unsafe]), 1);
const last = renderer.layer.children.at(-1).style.values;
assert.equal(last["--trail-color"], "var(--table-accent)");
assert.equal(last["--trail-player-color"], "var(--table-accent)");
assert.equal(last["--trail-dx"], "24px");
assert.equal(last["--trail-angle"], "0deg");
// A glide stamps its marks with the frame's timestamp, which Firefox reports a little later than
// the clock it reads inside that frame: such marks are drawn as made now, with their full life.
const ahead = emit("steps").map((event) => ({ ...event, createdAt: now + 0.82, expiresAt: now + 0.82 + 1400 }));
assert.equal(ahead.length, 4);
const before = renderer.layer.children.length;
assert.equal(renderer.add(ahead), 4, "a frame time a little ahead of the clock still draws every mark");
const early = renderer.layer.children.at(-1);
assert.equal(early.style.animationDelay, "0ms");
assert.equal(parseFloat(early.style.animationDuration).toFixed(2), "1400.82");
assert.equal(renderer.add(ahead.map((event) => ({ ...event, createdAt: now + 50 }))), 4, "up to the tolerance");
// A timestamp far ahead is a wrong one, and one from the past keeps its negative delay.
assert.equal(renderer.add(ahead.map((event) => ({ ...event, createdAt: now + 51 }))), 0);
assert.equal(renderer.add(ahead.map((event) => ({ ...event, createdAt: now + 60000, expiresAt: now + 61400 }))), 0);
assert.equal(renderer.add([{ ...ahead[0], createdAt: now - 200 }]), 1);
assert.equal(renderer.layer.children.at(-1).style.animationDelay, "-200ms");
assert.ok(renderer.layer.children.length >= Math.min(5, before));
now = 5000;
assert.equal(timers.size, 1, "one expiry timer for the live marks");
const [[expiryId, expiry]] = timers;
timers.delete(expiryId);
expiry.callback();
assert.equal(renderer.layer.children.length, 0);
renderer.add(emit("stars"));
renderer.destroy();
assert.equal(world.children.length, 0);
assert.equal(timers.size, 0);

console.log(JSON.stringify({ trailStyles: userTrails.TOKEN_TRAIL_STYLES, defaultTrailStyle: userTrails.DEFAULT_TOKEN_TRAIL_STYLE }));
