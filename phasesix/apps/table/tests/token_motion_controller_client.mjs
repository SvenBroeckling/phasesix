// TokenMotionController: drags show a ghost, drops and others' moves glide, own steps stay direct,
// and every move leaves the trail of whoever made it.
import assert from "node:assert/strict";

class Element {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.classes = new Set();
    this.style = { setProperty: (name, value) => { this.style[name] = value; } };
    this.classList = {
      toggle() {}, add: (...names) => names.forEach((name) => this.classes.add(name)),
      remove: (...names) => names.forEach((name) => this.classes.delete(name)),
    };
    this.parent = null;
  }
  append(...nodes) { for (const node of nodes) { node.parent = this; this.children.push(node); } }
  after(node) { this.parent.append(node); }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this); this.parent = null; }
  setAttribute(name, value) { this.attributes[name] = value; }
  querySelectorAll() { return []; }
  cloneNode() { const copy = new Element(this.tagName); copy.dataset = { ...this.dataset }; return copy; }
}

const storage = new Map();
const listeners = new Map();
const media = new Set();
const timers = new Map();
let nextTimer = 0;
let osReduced = false;
globalThis.setTimeout = (callback, delay) => { timers.set(++nextTimer, { callback, delay }); return nextTimer; };
globalThis.clearTimeout = (id) => timers.delete(id);
globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
globalThis.document = { createElement: (tag) => new Element(tag), documentElement: { lang: "en" } };
globalThis.window = {
  localStorage: {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: (key) => storage.delete(key),
  },
  matchMedia: () => ({
    get matches() { return osReduced; },
    addEventListener: (_name, listener) => media.add(listener),
    removeEventListener: (_name, listener) => media.delete(listener),
  }),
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
globalThis.requestAnimationFrame = (callback) => { frames.set(++nextFrame, callback); return nextFrame; };
globalThis.cancelAnimationFrame = (id) => frames.delete(id);
/** Run animation frames every 16 ms up to `until`. */
const runFrames = (until) => {
  while (frames.size && now < until) {
    now = Math.min(until, now + 16);
    const callbacks = [...frames.values()];
    frames.clear();
    for (const callback of callbacks) callback(now);
  }
  now = until;
};

const settings = await import("../static/table/js/effectSettings.js");
const { TokenMotionController } = await import("../static/table/js/TokenMotionController.js");
const { TokenObject } = await import("../static/table/js/objects/TokenObject.js");
const { userColor } = await import("../static/table/js/userColors.js");
const { setUserTrail, setUserTrails } = await import("../static/table/js/userTrails.js");

// A token in a layer; its shown position is its element's transform.
const token = Object.create(TokenObject.prototype);
token.data = { id: "t", kind: "token", x: 0, y: 0, width: 100, height: 100, rotation: 15, z: 1, controlled_by: [3], data: {} };
token.element = new Element("div");
token.element.dataset.objectId = "t";
new Element("div").append(token.element);
token.visualPoint = null;
token.ghostElement = null;
const xOf = (element) => Number(/translate\(([-\d.]+)px/.exec(element.style.transform)[1]);
const shownX = () => xOf(token.element);
const ghostX = () => (token.ghostElement ? xOf(token.ghostElement) : null);
token.applyTransform();
token.setVisualPosition({ x: 12, y: 3 });
token.data.x = 50;
token.applyTransform();
assert.equal(shownX(), 12, "a shown point survives a re-render");
assert.equal(token.serializeTransform().x, 50, "the shown point never changes the real box");
token.setVisualPosition(null);
assert.equal(shownX(), 50);
token.setGhost({ x: 70, y: 0 });
assert.equal(ghostX(), 70);
assert.equal(token.ghostElement.dataset.objectId, undefined, "the ghost is no object for hit tests");
assert.ok(token.ghostElement.classes.has("table-object--ghost"));
token.setGhost(null);
assert.equal(token.element.parent.children.length, 1);
token.data.x = 0;
token.applyTransform();

// A store that applies messages as ObjectStore does: patch, then "moved"; it keeps the server's copy.
let controller;
const confirmed = new Map([["t", { x: 0, y: 0 }]]);
const store = {
  me: { user_id: 2 },
  confirmed,
  get: (id) => (id === "t" ? token : undefined),
  apply(message) {
    if (message.type === "object.preview") Object.assign(token.data, message.patch);
    else if (message.type === "object.upserted") {
      Object.assign(token.data, message.object);
      confirmed.set("t", { x: message.object.x, y: message.object.y });
    } else return;
    token.applyTransform();
    controller.moved(token);
  },
  revert(id) {
    Object.assign(token.data, confirmed.get(id));
    token.applyTransform();
    controller.moved(token);
  },
};
const marks = [];
const renderer = {
  add: (events) => marks.push(...events), clear() { this.clears++; }, destroy() { this.destroyed = true; },
  setScale(scale) { this.scales.push(scale); }, clears: 0, scales: [],
};
const framed = [];
let scale = 1;
controller = new TokenMotionController({ store, world: new Element("div"), renderer, scale: () => scale,
  onFrame: (ids) => framed.push(...ids) });
controller.added(token);
const preview = (x, by = 9) => controller.applyServerMessage({ type: "object.preview", id: "t", patch: { x }, by });
/** `by`: who moved it, as the server names the sender of an `object.update`; its own moves name nobody. */
const upsert = (x, by) => controller.applyServerMessage({ type: "object.upserted", object: { ...token.data, x }, ...(by == null ? {} : { by }) });
const localMove = (x) => { token.data.x = x; token.applyTransform(); controller.moved(token); };

// The local user's own steps are direct and leave their trail in their colour.
for (const [at, x] of [[10, 10], [26, 20], [42, 35], [58, 60]]) {
  now = at;
  localMove(x);
  assert.equal(token.visualPoint, null);
  assert.equal(shownX(), x);
}
assert.equal(frames.size, 0, "own steps never animate");
assert.ok(marks.length > 0 && marks.every((mark) => mark.playerColor === userColor(2) && mark.style === "steps"));
confirmed.set("t", { x: 60, y: 0 });

// The local user drags: a ghost follows, the token stays; the drop glides there with their trail.
marks.length = 0;
framed.length = 0;
now = 1000;
controller.dragStarted(["t"]);
for (const x of [100, 200, 300]) localMove(x);
assert.equal(ghostX(), 300);
assert.equal(shownX(), 60, "the token waits at its start");
assert.equal(marks.length, 0, "no trail while dragging");
assert.ok(framed.includes("t"), "the selection frame follows the ghost");
controller.dragEnded(false);
assert.equal(token.ghostElement, null);
assert.equal(shownX(), 60);
runFrames(1200);
assert.ok(shownX() > 60 && shownX() < 300, "the token glides visibly (still on its way after 200 ms)");
upsert(300);
assert.ok(shownX() < 300, "the server's confirmation does not restart or end the glide");
runFrames(2400);
assert.equal(shownX(), 300);
assert.equal(token.visualPoint, null);
assert.ok(marks.length > 0 && marks.every((mark) => mark.playerColor === userColor(2)));
assert.equal(frames.size, 0);

// A cancelled local drag drops the ghost; the store puts the token back without a glide.
now = 3000;
controller.dragStarted(["t"]);
localMove(500);
controller.dragEnded(true);
store.revert("t");
assert.equal(token.ghostElement, null);
assert.equal(shownX(), 300);
assert.equal(frames.size, 0);

// Another user's drag: the same ghost; their drop glides in their colour.
marks.length = 0;
now = 4000;
preview(400);
preview(460);
assert.equal(ghostX(), 460);
assert.equal(shownX(), 300);
upsert(460);
assert.equal(token.ghostElement, null);
runFrames(4150);
assert.ok(shownX() > 300 && shownX() < 460);
runFrames(5200);
assert.equal(shownX(), 460);
assert.ok(marks.length > 0 && marks.every((mark) => mark.playerColor === userColor(9)));
// Their cancel: a preview back to the token drops the ghost.
preview(700);
assert.ok(token.ghostElement);
preview(460);
assert.equal(token.ghostElement, null);
assert.equal(shownX(), 460);
// A drag that goes silent is dropped after a while, back to the server's position.
preview(800);
assert.equal(timers.size, 1);
const [[timerId, timer]] = timers;
timers.delete(timerId);
timer.callback();
assert.equal(token.ghostElement, null);
assert.equal(token.data.x, 460);
assert.equal(shownX(), 460);

// A move by the server (gathering tokens) glides; without a preview the colour is the owner's.
marks.length = 0;
now = 6000;
upsert(900);
assert.ok(token.visualPoint);
runFrames(6100);
assert.ok(marks.length > 0 && marks.every((mark) => mark.playerColor === userColor(3)));
// Zoom changes the trail scale only when it changes.
scale = 2;
runFrames(6200);
assert.equal(renderer.scales.at(-1), 2);
const scaleCalls = renderer.scales.length;
runFrames(7500);
assert.equal(renderer.scales.length, scaleCalls);
assert.equal(shownX(), 900);

// clear() (new state, offline) shows the real positions without ghosts or marks.
preview(1000);
const clears = renderer.clears;
controller.clear();
assert.equal(token.ghostElement, null);
assert.equal(token.visualPoint, null);
assert.equal(shownX(), 1000);
assert.ok(renderer.clears > clears);
upsert(1000);

// "Reduce effects", the system setting and the switch: direct drags and moves, no ghost.
for (const [off, on] of [
  [() => settings.setReduceEffects(true), () => settings.setReduceEffects(false)],
  [() => settings.setEffectSwitch("token-motion", false), () => settings.setEffectSwitch("token-motion", true)],
  [() => { osReduced = true; for (const listener of media) listener(); }, () => { osReduced = false; for (const listener of media) listener(); }],
]) {
  now += 1000;
  upsert(token.data.x + 200);
  assert.ok(token.visualPoint);
  off();
  assert.equal(token.visualPoint, null, "a running glide stops at once");
  const marksOff = marks.length;
  preview(token.data.x + 200);
  assert.equal(token.ghostElement, null);
  upsert(token.data.x);
  controller.dragStarted(["t"]);
  localMove(token.data.x + 50);
  assert.equal(token.ghostElement, null);
  assert.equal(shownX(), token.data.x);
  controller.dragEnded(false);
  assert.equal(frames.size, 0);
  // The viewer's switch wins over every mover's choice: no trail at all.
  setUserTrails({ 2: "sparks", 3: "wake", 9: "stars" });
  upsert(token.data.x + 300, 9);
  localMove(token.data.x + 100);
  assert.equal(token.visualPoint, null);
  assert.equal(frames.size, 0);
  assert.equal(marks.length, marksOff, "no trail while token motion is off");
  setUserTrails({});
  on();
  controller.refresh();
  upsert(token.data.x);
}

// A remote move uses the mover's style, not the viewer's: the looks say who chose what. The
// viewer (2) chose the wake, the token's player (3) sparks, another user (9) no trail.
setUserTrails({ 2: "wake", 3: "sparks", 9: "none" });
const stylesOf = () => [...new Set(marks.map((mark) => mark.style))];
/** Let a move by `by` glide to its end and return the styles of the marks it left. */
const glide = (move) => {
  marks.length = 0;
  now += 2000;
  move();
  assert.ok(token.visualPoint, "the move glides");
  runFrames(now + 1500);
  assert.equal(token.visualPoint, null);
  return stylesOf();
};
// Named by the upsert (a step by keyboard or touch arrows sends no preview before it).
assert.deepEqual(glide(() => upsert(token.data.x + 200, 3)), ["sparks"]);
assert.ok(marks.every((mark) => mark.playerColor === userColor(3)));
// Named by the previews of a drag, when the upsert names nobody.
assert.deepEqual(glide(() => { preview(token.data.x + 200, 3); upsert(token.data.x); }), ["sparks"]);
// The mover counts, not who plays the token: the game master (9) moves the player's token.
assert.deepEqual(glide(() => upsert(token.data.x + 200, 9)), [], "the mover chose no trail: none for anyone");
setUserTrail(9, "rainbow");
assert.deepEqual(glide(() => upsert(token.data.x + 200, 9)), ["rainbow"]);
assert.ok(marks.every((mark) => mark.playerColor === userColor(9)));
// Nobody named, a token of one player: theirs, as for the colour.
assert.deepEqual(glide(() => upsert(token.data.x + 200)), ["sparks"]);
// An unknown mover (the server moves a token nobody alone controls), or a mover who never
// chose: the default footsteps.
token.data.controlled_by = [];
assert.deepEqual(glide(() => upsert(token.data.x + 200)), ["steps"]);
assert.ok(marks.every((mark) => mark.playerColor === "var(--table-accent)"));
token.data.controlled_by = [3];
assert.deepEqual(glide(() => upsert(token.data.x + 200, 77)), ["steps"]);
// Moves the server makes for a user name that user too: the game master (9) gathers the tokens,
// or moves a battlemap that carries them. No preview comes before them, and the tokens are the
// players': the trail is still the game master's, and none when they chose none.
assert.deepEqual(glide(() => upsert(token.data.x + 200, 9)), ["rainbow"]);
assert.ok(marks.every((mark) => mark.playerColor === userColor(9)));
setUserTrail(9, "none");
assert.deepEqual(glide(() => upsert(token.data.x + 200, 9)), [], "gathered by a game master without a trail");
setUserTrail(9, "rainbow");
// The upsert's mover wins over whoever last dragged the token: a player (3) drags it, then the
// game master's gather moves it before the player drops it.
assert.deepEqual(glide(() => { preview(token.data.x + 50, 3); upsert(token.data.x + 300, 9); }), ["rainbow"]);
assert.equal(token.ghostElement, null);
// A trail chosen while a token glides does not restyle that glide; the next move has it.
marks.length = 0;
now += 2000;
upsert(token.data.x + 400, 3);
runFrames(now + 150);
assert.deepEqual(stylesOf(), ["sparks"]);
setUserTrails({ 2: "wake", 3: "stars", 9: "rainbow" });
runFrames(now + 1500);
assert.deepEqual(stylesOf(), ["sparks"]);
assert.deepEqual(glide(() => upsert(token.data.x + 200, 3)), ["stars"]);
// The local user's own steps and drops leave their own trail, as everyone else sees it.
marks.length = 0;
now += 2000;
for (const step of [40, 80, 120, 160]) { now += 16; localMove(token.data.x + step); }
assert.deepEqual(stylesOf(), ["wake"]);
upsert(token.data.x, 2);
assert.deepEqual(glide(() => {
  controller.dragStarted(["t"]);
  localMove(token.data.x + 300);
  controller.dragEnded(false);
}), ["wake"]);
upsert(token.data.x, 2);
// Their new choice (the Appearance panel sets it before the server confirms) shows on the next move.
setUserTrail(2, "none");
marks.length = 0;
now += 2000;
for (const step of [40, 80, 120, 160]) { now += 16; localMove(token.data.x + step); }
assert.equal(marks.length, 0);
upsert(token.data.x, 2);
setUserTrails({ 2: "sparks" });

// Late echoes of the local user's own steps show directly: no glide back, no trail.
now += 1000;
const stepStart = token.data.x;
localMove(stepStart + 64);
localMove(stepStart + 128);
const stepMarks = marks.length;
upsert(stepStart + 64);
assert.equal(token.visualPoint, null, "the older echo after the newer step does not glide back");
upsert(stepStart + 128);
assert.equal(token.visualPoint, null);
assert.equal(frames.size, 0);
assert.equal(marks.length, stepMarks);

// Grabbing a token someone else drags: the ghost becomes ours and no longer times out.
now += 1000;
const timersBefore = timers.size;
preview(token.data.x + 300);
assert.equal(timers.size, timersBefore + 1);
controller.dragStarted(["t"]);
assert.equal(timers.size, timersBefore, "the remote drag's timeout is gone");
localMove(token.data.x + 20);
controller.dragEnded(false);
assert.equal(token.ghostElement, null, "the drop removes the taken-over ghost");
runFrames(now + 2000);
upsert(token.data.x);

// Tokens a dragged battlemap carries move directly and leave no trail on every pointer move.
now += 1000;
const carriedMarks = marks.length;
controller.dragStarted(["map"], ["t"]);
localMove(token.data.x + 40);
localMove(token.data.x + 40);
assert.equal(token.ghostElement, null);
assert.equal(token.visualPoint, null);
assert.equal(marks.length, carriedMarks);
controller.dragEnded(false);
upsert(token.data.x);
assert.equal(token.visualPoint, null, "the carried position's echo is shown already");

// A removed token is forgotten; destroy() stops everything and removes the listeners.
preview(token.data.x + 100);
controller.removed(token);
assert.equal(token.ghostElement, null);
assert.equal(controller.motion.sample("t", now), null);
controller.destroy();
assert.equal(renderer.destroyed, true);
assert.equal(media.size, 0);
assert.equal(listeners.get(settings.EFFECTS_EVENT)?.has(controller.refresh) ?? false, false);
upsert(token.data.x + 200);
assert.equal(frames.size, 0, "nothing moves after destroy()");
assert.equal(token.ghostElement, null);
