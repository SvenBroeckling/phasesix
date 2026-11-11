import assert from "node:assert/strict";

class Element {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.listeners = new Map();
    this.attributes = {};
    this.style = { setProperty: (name, value) => { this.style[name] = value; } };
    this.classList = { toggle() {}, add() {}, remove() {} };
  }
  append(...nodes) { this.children.push(...nodes); }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, listener) { this.listeners.set(name, listener); }
  dispatch(name) { this.listeners.get(name)?.(); }
}

const storage = new Map();
const listeners = new Map();
let osReduced = false;
globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
globalThis.document = { createElement: (tag) => new Element(tag), documentElement: { lang: "en" } };
globalThis.window = {
  localStorage: {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: (key) => storage.delete(key),
  },
  matchMedia: () => ({ matches: osReduced, addEventListener() {} }),
  addEventListener: (name, listener) => {
    if (!listeners.has(name)) listeners.set(name, new Set());
    listeners.get(name).add(listener);
  },
  removeEventListener: (name, listener) => listeners.get(name)?.delete(listener),
  dispatchEvent: (event) => { for (const listener of listeners.get(event.type) || []) listener(event); },
};
let now = 0;
globalThis.performance = { now: () => now };
const frames = new Map();
let nextFrame = 0;
globalThis.requestAnimationFrame = (callback) => {
  const id = ++nextFrame;
  frames.set(id, callback);
  return id;
};
globalThis.cancelAnimationFrame = (id) => frames.delete(id);
const frame = (at) => {
  now = at;
  const callbacks = [...frames.values()];
  frames.clear();
  for (const callback of callbacks) callback(at);
};

const settings = await import("../static/table/js/effectSettings.js");
const { Table } = await import("../static/table/js/Table.js");
const { TokenObject } = await import("../static/table/js/objects/TokenObject.js");
const { TokenMotion, TokenTrails } = await import("../static/table/js/tokenMotion.js");
const { PerformancePanel } = await import("../static/table/js/PerformancePanel.js");
const { userColor } = await import("../static/table/js/userColors.js");

const panel = new PerformancePanel();
assert.deepEqual(panel.trailSelect.children.map((option) => option.value), ["none", "steps", "stars", "sparks", "rainbow"]);
panel.trailSelect.value = "steps";
panel.trailSelect.dispatch("change");
assert.equal(settings.tokenTrailStyle(), "steps");
assert.equal(storage.get(settings.TOKEN_TRAIL_STYLE_KEY), "steps");
panel.trailSelect.value = "rainbow";
panel.trailSelect.dispatch("change");
panel.show();
assert.equal(panel.trailSelect.value, "rainbow");
settings.setTokenTrailStyle("steps");

const token = Object.create(TokenObject.prototype);
token.data = { id: "t", kind: "token", x: 0, y: 0, width: 100, height: 100, rotation: 15,
  z: 1, controlled_by: [] };
token.element = new Element("div");
token.applyTransform();
token.setVisualPosition({ x: 12, y: 3 });
token.data.x = 50;
token.applyTransform();
assert.match(token.element.style.transform, /translate\(12px, 3px\)/);
assert.equal(token.serializeTransform().x, 50, "visual offset never changes the authoritative box");
token.setVisualPosition(null);
assert.match(token.element.style.transform, /translate\(50px, 0px\)/);
token.data.x = 0;
token.applyTransform();

const rendered = [];
const scales = [];
const renderer = { add: (events) => rendered.push(...events), clear() { this.clears++; },
  destroy() { this.destroyed = true; }, setScale: (scale) => scales.push(scale), clears: 0 };
const table = Object.create(Table.prototype);
table.store = { me: { user_id: 2 }, get: () => token, apply(message) {
  if (message.type === "object.preview") {
    Object.assign(token.data, message.patch);
    token.applyTransform();
    table._moveToken(token);
  } else if (message.type === "object.upserted") {
    Object.assign(token.data, message.object);
    token.applyTransform();
    table._moveToken(token);
  }
} };
table.tokenMotion = new TokenMotion();
table.tokenTrails = new TokenTrails();
table.trailRenderer = renderer;
table._movingTokens = new Set();
table._motionColors = new Map();
table._lastTokenMover = new Map();
table._trailOrigins = new Map();
table._motionFrame = 0;
table._serverMotionId = null;
table._serverMoverId = null;
table._applyingServerMessage = false;
table._trailRendererDestroyed = false;
table._trailStyle = "steps";
table._tickTokenMotion = table._tickTokenMotion.bind(table);
table._trailScale = 1;
table._syncTrailScale(1);
table._syncTrailScale(2.5);
assert.deepEqual(scales, [2.5], "zoom updates the trail size without work on pan frames");
table.tokenMotion.setLocal(token.id, token.data, now);

// Own pointer patches remain direct, while small moves accumulate into visible trail spacing.
for (const [at, x] of [[10, 5], [26, 10], [42, 15], [58, 25]]) {
  now = at;
  token.data.x = x;
  token.applyTransform();
  table._moveToken(token);
  assert.equal(token.visualPoint, null);
  assert.equal(table._movingTokens.size, 0);
}
assert.ok(rendered.length > 0);
assert.equal(rendered[0].playerColor, userColor(2));
assert.equal(frames.size, 0, "local drags never schedule interpolation");

// A remote preview eases only its rendered position and uses the actual mover's HSL color.
table._clearTokenMotion();
rendered.length = 0;
now = 100;
token.data.x = 0;
token.applyTransform();
table.tokenMotion.setLocal(token.id, token.data, 0);
table._applyStoreMessage({ type: "object.preview", id: token.id, patch: { x: 100 }, by: 9 });
assert.equal(token.data.x, 100);
assert.equal(token.visualPoint.x, 0);
assert.equal(frames.size, 1);
frame(150);
assert.ok(token.visualPoint.x > 0 && token.visualPoint.x < 100);
assert.ok(rendered.length > 0);
assert.equal(rendered[0].playerColor, userColor(9));
const shown = token.visualPoint.x;
now = 150;
table._applyStoreMessage({ type: "object.preview", id: token.id, patch: { x: 150 }, by: 9 });
assert.equal(token.visualPoint.x, shown, "rapid updates continue from the displayed point");
frame(180);
const beforeFinal = token.visualPoint.x;
now = 180;
table._applyStoreMessage({ type: "object.upserted", object: { ...token.data, x: 150 } });
assert.equal(token.visualPoint.x, beforeFinal, "final server confirmation keeps the ongoing glide");
assert.equal(table._motionColors.get(token.id), userColor(9));
assert.equal(table._lastTokenMover.has(token.id), false);
frame(240);
assert.equal(token.visualPoint, null);
assert.equal(token.data.x, 150);
assert.equal(frames.size, 0);

// A long network pause still has a capped glide; a teleport does not animate.
now = 2000;
table._applyStoreMessage({ type: "object.preview", id: token.id, patch: { x: 250 }, by: 9 });
frame(2181);
assert.equal(token.visualPoint, null);
now = 2300;
table._applyStoreMessage({ type: "object.preview", id: token.id, patch: { x: 1000 }, by: 9 });
assert.equal(token.visualPoint, null);
assert.equal(frames.size, 0);

// Taking a local drag while a remote glide is active snaps to the pointer position.
now = 2400;
table._applyStoreMessage({ type: "object.preview", id: token.id, patch: { x: 1100 }, by: 9 });
assert.ok(token.visualPoint);
now = 2410;
token.data.x = 1110;
token.applyTransform();
table._moveToken(token);
assert.equal(token.visualPoint, null);
assert.equal(table._movingTokens.size, 0);

// A new state or disconnect clears the current glide and its renderer marks.
now = 2450;
table._applyStoreMessage({ type: "object.preview", id: token.id, patch: { x: 1200 }, by: 9 });
assert.ok(token.visualPoint);
table._clearTokenMotion();
assert.equal(token.visualPoint, null);
assert.equal(frames.size, 0);
assert.equal(table._movingTokens.size, 0);

// Both reduced motion and the image-effects switch force direct remote updates and clear marks.
settings.setReduceEffects(true);
table._refreshTokenMotion();
now = 2500;
table._applyStoreMessage({ type: "object.preview", id: token.id, patch: { x: 1300 }, by: 9 });
assert.equal(token.visualPoint, null);
assert.equal(table.tokenMotion.sample(token.id, now).x, 1300);
assert.equal(frames.size, 0);
settings.setReduceEffects(false);
settings.setEffectSwitch("image-effects", false);
table._refreshTokenMotion();
now = 2600;
table._applyStoreMessage({ type: "object.preview", id: token.id, patch: { x: 1400 }, by: 9 });
assert.equal(token.visualPoint, null);
settings.setEffectSwitch("image-effects", true);
settings.setTokenTrailStyle("none");
table._refreshTokenMotion();
assert.equal(table._trailOrigins.size, 0);
assert.ok(renderer.clears > 0);
const beforeNoTrail = rendered.length;
now = 2700;
table._applyStoreMessage({ type: "object.preview", id: token.id, patch: { x: 1450 }, by: 9 });
assert.ok(token.visualPoint, "None disables trails without disabling remote interpolation");
frame(2750);
assert.equal(rendered.length, beforeNoTrail);
frame(2900);
assert.equal(token.visualPoint, null);

table._destroyTokenMotion();
assert.equal(renderer.destroyed, true);
assert.equal(frames.size, 0);
