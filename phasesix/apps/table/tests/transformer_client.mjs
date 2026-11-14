import assert from "node:assert/strict";
import { Selection } from "../static/table/js/Selection.js";
import { guideSnap, rotatedBounds } from "../static/table/js/selectionGeometry.js";
import { carriedPatch, carriedTokenBox, keptOnGridChange, tokensOn } from "../static/table/js/objects/grid.js";
import { Transformer } from "../static/table/js/Transformer.js";
import { Access } from "../static/table/js/access.js";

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
  x: 0,
  y: 0,
  rect: { width: 800, height: 600 },
  viewport,
  on() {},
  worldToScreen(x, y) { return { x: x * this.scale + this.x, y: y * this.scale + this.y }; },
  screenToWorld(x, y) { return { x: (x - this.x) / this.scale, y: (y - this.y) / this.scale }; },
  viewRect() { return { x: -this.x / this.scale, y: -this.y / this.scale, width: 800 / this.scale, height: 600 / this.scale }; },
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
  access: new Access({ me: { user_id: 1, is_gm: true } }),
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
// 10 px beside the token's right edge, centred on it.
assert.equal(Number.parseFloat(transformer.tokenToggle.style.left), 164 + 10);
assert.equal(Number.parseFloat(transformer.tokenToggle.style.top), 132 - 18);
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
  assert.ok(left >= centre + half + 10 || left + 36 <= centre - half - 10 || top + 36 <= centre - half - 10 || top >= centre + half + 10);
}
camera.scale = 1;
const unrotated = a.serializeTransform;
a.serializeTransform = () => ({ ...unrotated(), rotation: 45 });
transformer.update();
const rotatedHalf = 32 * Math.SQRT2;
const left = Number.parseFloat(transformer.tokenToggle.style.left);
const top = Number.parseFloat(transformer.tokenToggle.style.top);
assert.ok(left >= 132 + rotatedHalf + 10 || left + 36 <= 132 - rotatedHalf - 10 || top + 36 <= 132 - rotatedHalf - 10 || top >= 132 + rotatedHalf + 10);
a.serializeTransform = unrotated;

// On touch the step arrows (44 px, 8 px from each side) surround the token: the toggle goes to a
// corner and covers none of them.
transformer.stepArrows = () => 22;
transformer.update();
const toggle = { left: Number.parseFloat(transformer.tokenToggle.style.left), top: Number.parseFloat(transformer.tokenToggle.style.top) };
const arrows = [[110, 48], [110, 172], [48, 110], [172, 110]];
for (const [x, y] of arrows) {
  const apart = toggle.left >= x + 44 || toggle.left + 36 <= x || toggle.top >= y + 44 || toggle.top + 36 <= y;
  assert.ok(apart, `the toggle at ${JSON.stringify(toggle)} covers the arrow at ${x},${y}`);
}
transformer.stepArrows = () => 0;

// Zoomed in until the token is larger than the view: no side fits, the toggle stays reachable in it.
Object.assign(camera, { scale: 14, x: 400 - 132 * 14, y: 300 - 132 * 14 });
transformer.update();
assert.equal(transformer.tokenToggle.hidden, false);
const zoomedLeft = Number.parseFloat(transformer.tokenToggle.style.left);
const zoomedTop = Number.parseFloat(transformer.tokenToggle.style.top);
assert.ok(zoomedLeft >= 4 && zoomedLeft + 36 <= 796 && zoomedTop >= 4 && zoomedTop + 36 <= 596);
Object.assign(camera, { scale: 1, x: 0, y: 0 });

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

// The portrait button: below the toggle of the selected character token, beside a token the
// user can't edit, or beside a hovered one; never on the token itself.
const portraits = [];
transformer.portrait = { allowed: (object) => object.data.character_id != null, open: (object) => portraits.push(object.id) };
a.data.character_id = 7;
b.data.character_id = 8;
transformer.update();
assert.equal(transformer.portraitAction.hidden, false);
assert.equal(transformer.portraitAction.style.left, transformer.tokenToggle.style.left);
assert.equal(Number.parseFloat(transformer.portraitAction.style.top), Number.parseFloat(transformer.tokenToggle.style.top) + 42);
editable = false;
transformer.update();
assert.equal(transformer.tokenToggle.hidden, true);
assert.equal(Number.parseFloat(transformer.portraitAction.style.left), 164 + 10);
editable = true;
selection.clear();
transformer.update();
assert.equal(transformer.portraitAction.hidden, true);
transformer.hover("b");
transformer.update();
assert.equal(transformer.portraitAction.hidden, false);
assert.equal(transformer.portraitAction.dataset.portraitFor, "b");
transformer.portraitAction.listeners.get("click")();
assert.deepEqual(portraits, ["b"]);
transformer.hover("image");
transformer.update();
assert.equal(transformer.portraitAction.hidden, true);

// Drag guides: edges meet edges against nearby objects in view only, drawn between both objects.
objects.clear();
const box = (id, x, y, extra = {}) => ({
  id, kind: "image", data: { id, kind: "image", layer: "objects", data: {}, ...extra }, minSize: 1,
  serializeTransform: () => ({ x, y, width: 64, height: 64, rotation: 0 }),
});
const map = box("map", 600, 100.5, { layer: "map" });
const path = { ...box("path", 600, 100.5), kind: "path" };
for (const object of [a, box("near", 300, 101), map, path, box("far", 5000, 100.2)]) objects.set(object.id, object);
selection.set(["a"]);
patches.length = 0;
transformer.startMove({ ...event, pointerId: 3 }, "a");
transformer._onMove({ ...event, pointerId: 3, clientX: 110 });
assert.deepEqual(patches.at(-1).patch, { x: 110, y: 101, width: 64, height: 64 });
assert.equal(transformer.guideY.hidden, false);
assert.equal(transformer.guideX.hidden, true);
assert.equal(transformer.guideY.style.transform, "translate(110px, 101px)");
assert.equal(transformer.guideY.style.width, "254px");
// Alt moves freely, and a grid snap wins over the guides.
transformer._onMove({ ...event, pointerId: 3, clientX: 110, altKey: true });
assert.deepEqual([patches.at(-1).patch.y, transformer.guideY.hidden], [100, true]);
transformer.snap = () => ({ x: 120, y: 120 });
transformer._onMove({ ...event, pointerId: 3, clientX: 110 });
assert.deepEqual([patches.at(-1).patch.y, transformer.guideY.hidden], [120, true]);
transformer.snap = () => null;
transformer.finish();
assert.equal(transformer.guideY.hidden, true);

// Only the nearest references across the axis count, and centres meet centres only.
const moved = { x: 0, y: 0, width: 10, height: 10, rotation: 0 };
const bounds = (x, y, width = 10) => rotatedBounds({ x, y, width, height: 10, rotation: 0 });
assert.equal(guideSnap(moved, [bounds(1, 400), bounds(-2, 30)], 3, { nearest: 1 }).guideX.at, -2);
assert.equal(guideSnap(moved, [bounds(1, 400)], 3, { band: 100 }), null);
// An edge 1 px from the moved centre is no match.
assert.equal(guideSnap(moved, [bounds(4, 30, 30)], 3), null);

// Markers: a position marker keeps its size (a frame without handles); an effect resizes, within
// its bounds.
objects.clear();
const markerOf = (id, group) => ({
  id, kind: "marker", fixedSize: group === "position", minSize: group === "effect" ? 32 : 64,
  maxSize: group === "effect" ? 4000 : 64,
  data: { id, kind: "marker", layer: "objects", locked: false, data: { group } },
  serializeTransform: () => ({ x: 0, y: 0, width: 100, height: 100, rotation: 0 }),
});
objects.set("pin", markerOf("pin", "position")).set("fx", markerOf("fx", "effect"));
selection.set(["pin"]);
transformer.update();
assert.equal(frame("pin").classList.contains("has-handles"), false);
selection.set(["fx"]);
transformer.update();
assert.equal(frame("fx").classList.contains("has-handles"), true);
patches.length = 0;
const corner = frame("fx").children.find((child) => child.dataset.handle === "se");
transformer.startHandle({ ...event, pointerId: 5 }, corner);
transformer._onMove({ ...event, pointerId: 5, clientX: 9000, clientY: 9000 });
assert.equal(patches.at(-1).patch.width, 4000, "an effect stops at its largest size");
transformer.finish();

// A battlemap carries markers: an effect turns and scales with it, a position marker only moves.
const battlemap = { id: "bm", kind: "image", layer: "map", x: 0, y: 0, width: 1000, height: 1000, rotation: 0, z: 0,
  data: { grid: { enabled: true, size: 50 } } };
const effect = { id: "e", kind: "marker", layer: "objects", locked: false, x: 225, y: 225, width: 150, height: 150, rotation: 0, z: 1,
  data: { group: "effect" } };
const pin = { id: "p", kind: "marker", layer: "objects", locked: false, x: 568, y: 168, width: 64, height: 64, rotation: 0, z: 1,
  data: { group: "position" } };
assert.deepEqual(tokensOn([battlemap, effect, pin], battlemap).map((object) => object.id), ["e", "p"]);
const turned = { ...battlemap, rotation: 90 };
assert.deepEqual(carriedPatch(effect, battlemap, turned), { x: 625, y: 225, width: 150, height: 150, rotation: 90 });
assert.deepEqual(carriedPatch(pin, battlemap, turned), { x: 768, y: 568, width: 64, height: 64, rotation: 0 });
const grown = { ...battlemap, width: 2000, height: 2000, data: { grid: { enabled: true, size: 100 } } };
assert.equal(carriedPatch(effect, battlemap, grown).width, 300);
assert.equal(carriedPatch(pin, battlemap, grown).width, 64);
assert.equal(keptOnGridChange(effect) && keptOnGridChange(pin), true, "a grid change alone leaves markers as they are");
// A map scaled a lot keeps its effects within 32..4000 px, centred.
const huge = { ...battlemap, width: 40000, height: 40000, data: { grid: { enabled: true, size: 2000 } } };
const carried = carriedPatch(effect, battlemap, huge);
assert.deepEqual([carried.width, carried.height], [4000, 4000]);
assert.equal(carried.x + 2000, carriedTokenBoxCentre(effect, battlemap, huge));

/** The centre x a carried box has before any clamping. */
function carriedTokenBoxCentre(object, before, after) {
  const box = carriedTokenBox(object, before, after, { measure: true });
  return box.x + box.width / 2;
}
