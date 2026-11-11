import assert from "node:assert/strict";
import { Selection } from "../static/table/js/Selection.js";
import { Transformer } from "../static/table/js/Transformer.js";

class Element {
  constructor() {
    this.children = [];
    this.dataset = {};
    this.style = {};
    this.attributes = {};
    this.classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => this.classes.add(name)),
      contains: (name) => this.classes.has(name),
      toggle: (name, force) => (force ? this.classes.add(name) : this.classes.delete(name)),
    };
    this.listeners = new Map();
  }

  set className(value) { this.classes = new Set(value.split(" ")); }
  append(...children) { for (const child of children) { child.parent = this; this.children.push(child); } }
  remove() { this.parent.children = this.parent.children.filter((child) => child !== this); }
  addEventListener(name, callback) { this.listeners.set(name, callback); }
  removeEventListener(name) { this.listeners.delete(name); }
  setAttribute(name, value) { this.attributes[name] = value; }
  querySelectorAll(selector) { return selector === "[data-handle]" ? this.children.filter((child) => child.dataset.handle) : []; }
  closest(selector) {
    if (selector === "[data-selection-for]" && this.dataset.selectionFor) return this;
    return this.parent?.closest(selector) || null;
  }
}

globalThis.document = { createElement: () => new Element(), createElementNS: () => new Element() };
globalThis.requestAnimationFrame = () => 1;

const overlay = new Element();
overlay.ownerDocument = { body: { classList: { add() {}, remove() {} } } };
const viewport = new Element();
viewport.setPointerCapture = () => {};
const camera = {
  scale: 1,
  rect: { width: 800, height: 600 },
  viewport,
  on() {},
  worldToScreen(x, y) { return { x: x * this.scale, y: y * this.scale }; },
  screenToWorld(x, y) { return { x: x / this.scale, y: y / this.scale }; },
};
const token = (id) => ({
  id, kind: "token", data: { id, kind: "token", layer: "tokens", data: {} }, minSize: 1,
  serializeTransform: () => ({ x: 100, y: 100, width: 64, height: 64, rotation: 0 }),
});
const a = token("a");
const b = token("b");
const image = { ...token("image"), kind: "image", data: { id: "image", kind: "image", layer: "objects", data: {} } };
const objects = new Map([a, b, image].map((object) => [object.id, object]));
const patches = [];
const store = {
  me: { user_id: 1, is_gm: true },
  get: (id) => objects.get(id), all: () => [...objects.values()], on() {},
  patchLocal(id, patch) { patches.push({ id, patch }); }, beginInteraction() {}, endInteraction() {},
};
const selection = new Selection();
let editable = true;
const transformer = new Transformer({
  overlay, camera, store, selection, sync: { preview() {}, update() {} }, canEdit: () => editable,
});
const frame = (id) => transformer._frames.get(id);
const open = () => transformer.tokenToggle.listeners.get("click")();

selection.set(["a"]);
transformer.update();
assert.equal(frame("a").classList.contains("has-handles"), false);
assert.equal(transformer.tokenToggle.hidden, false);
assert.equal(transformer.tokenToggle.attributes["aria-pressed"], "false");
assert.ok(Number.parseFloat(transformer.tokenToggle.style.left) >= 164 + 28);
const resize = frame("a").children[0];
const event = { pointerId: 1, pointerType: "mouse", clientX: 100, clientY: 100, preventDefault() {} };
transformer.startHandle(event, resize);
assert.equal(transformer.isActive, false);

open();
assert.equal(frame("a").classList.contains("has-handles"), true);
assert.equal(transformer.tokenToggle.attributes["aria-pressed"], "true");
transformer.startHandle(event, resize);
assert.equal(transformer.isActive, true);
transformer.finish();

// A touch press has its usual movement threshold and still moves the token through its face.
transformer.startMove({ ...event, pointerId: 2, pointerType: "touch" }, "a");
transformer._onMove({ ...event, pointerId: 2, pointerType: "touch", clientX: 109 });
assert.equal(patches.length, 0);
transformer._onMove({ ...event, pointerId: 2, pointerType: "touch", clientX: 111 });
assert.deepEqual(patches.at(-1), { id: "a", patch: { x: 111, y: 100, width: 64, height: 64 } });
transformer.finish();

editable = false;
transformer.update();
assert.equal(transformer.tokenToggle.hidden, true);
editable = true;
transformer.update();
assert.equal(frame("a").classList.contains("has-handles"), false);
assert.equal(transformer.tokenToggle.attributes["aria-pressed"], "false");
open();

for (const scale of [0.1, 6]) {
  camera.scale = scale;
  transformer.update();
  const centre = 132 * scale;
  const half = 32 * scale;
  const left = Number.parseFloat(transformer.tokenToggle.style.left);
  const top = Number.parseFloat(transformer.tokenToggle.style.top);
  assert.ok(left >= centre + half + 28 || left + 36 <= centre - half - 28 || top + 36 <= centre - half - 28 || top >= centre + half + 28);
}
camera.scale = 1;
const unrotated = a.serializeTransform;
a.serializeTransform = () => ({ ...unrotated(), rotation: 45 });
transformer.update();
const rotatedHalf = 32 * Math.SQRT2;
const left = Number.parseFloat(transformer.tokenToggle.style.left);
const top = Number.parseFloat(transformer.tokenToggle.style.top);
assert.ok(left >= 132 + rotatedHalf + 28 || left + 36 <= 132 - rotatedHalf - 28 || top + 36 <= 132 - rotatedHalf - 28 || top >= 132 + rotatedHalf + 28);
a.serializeTransform = unrotated;

selection.set(["b"]);
transformer.update();
assert.equal(frame("b").classList.contains("has-handles"), false);
assert.equal(transformer.tokenToggle.attributes["aria-pressed"], "false");
selection.clear();
transformer.update();
assert.equal(transformer.tokenToggle.hidden, true);
selection.set(["image"]);
transformer.update();
assert.equal(frame("image").classList.contains("has-handles"), true);
assert.equal(transformer.tokenToggle.hidden, true);
selection.set(["a", "image"]);
transformer.update();
assert.equal(frame("a").classList.contains("has-handles"), false);
assert.equal(frame("image").classList.contains("has-handles"), false);

// A token gliding to another participant's move takes its frame and toggle along.
selection.set(["a"]);
a.visualPoint = { x: 10, y: 20 };
transformer.update();
assert.equal(frame("a").style.transform, "translate(10px, 20px) rotate(0deg)");
const glidingLeft = Number.parseFloat(transformer.tokenToggle.style.left);
a.visualPoint = null;
transformer.update();
assert.equal(frame("a").style.transform, "translate(100px, 100px) rotate(0deg)");
assert.equal(Number.parseFloat(transformer.tokenToggle.style.left) - glidingLeft, 90);
