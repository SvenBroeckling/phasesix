import assert from "node:assert/strict";
import { Selection } from "../static/table/js/Selection.js";
import { arrangePositions, rotatedBounds } from "../static/table/js/selectionGeometry.js";
import { GmActions } from "../static/table/js/GmActions.js";

import { fakeStore, fakeTable } from "./js/fakes.mjs";
import { Marquee } from "../static/table/js/Marquee.js";

// Just enough DOM for the marquee's box.
const element = () => ({ className: "", hidden: false, dataset: {}, style: {}, textContent: "",
  children: [], append(...nodes) { this.children.push(...nodes); } });
globalThis.document.createElement = element;
globalThis.window = { addEventListener() {} };
/** A box selection on a fake table; `press` makes its pointer events. */
const newMarquee = (overrides) => new Marquee(fakeTable({ overlay: element(), ...overrides }));
const press = (x, y, extra = {}) => ({ pointerId: 1, clientX: x, clientY: y, shiftKey: false, altKey: false,
  preventDefault() {}, ...extra });

const saved = new Map();
globalThis.sessionStorage = { getItem: (key) => saved.get(key) || null, setItem: (key, value) => saved.set(key, value) };
const selection = new Selection("table-1");
assert.equal(selection.mode, "tokens");
assert.equal(selection.modeFor(true), "all");
selection.setMode("all");
assert.equal(new Selection("table-1").mode, "all");
assert.equal(selection.modeFor(true), "tokens");

const obj = (id, x, y, width, height, rotation = 0, extra = {}) => ({ id, kind: "image",
  data: { id, x, y, width, height, rotation, layer: "objects", locked: false, hidden: false, fogged: false, data: {}, ...extra } });
const a = obj("a", 0, 0, 40, 20, 90);
const b = obj("b", 100, 30, 20, 20);
const c = obj("c", 50, 80, 30, 30);
assert.equal(Math.round(rotatedBounds(a.data).width), 20);
assert.equal(Math.round(rotatedBounds(a.data).height), 40);
const movedBounds = (object, positions) => rotatedBounds({ ...object.data, ...positions.get(object.id) });
const left = arrangePositions([a, b], "left");
assert.equal(Math.round(movedBounds(a, left).minX), Math.round(movedBounds(b, left).minX));
for (const [action, edge] of [["right", "maxX"], ["top", "minY"], ["bottom", "maxY"], ["centerX", "cx"]]) {
  const placed = arrangePositions([a, b], action);
  assert.ok(Math.abs(movedBounds(a, placed)[edge] - movedBounds(b, placed)[edge]) < 0.01, action);
}
const center = arrangePositions([a, b], "centerY");
assert.equal(movedBounds(a, center).cy, movedBounds(b, center).cy);
const distributed = arrangePositions([a, c, b], "distributeX");
assert.equal(distributed.has("a"), false);
assert.equal(distributed.has("b"), false);
const sorted = [a, c, b].map((object) => movedBounds(object, distributed)).sort((one, two) => one.minX - two.minX);
assert.ok(Math.abs((sorted[1].minX - sorted[0].maxX) - (sorted[2].minX - sorted[1].maxX)) < 0.01);
assert.equal(arrangePositions([a, b], "distributeX").size, 0);
const distributedY = arrangePositions([a, b, c], "distributeY");
assert.equal(distributedY.size, 1);

const originalCenter = (items) => {
  const boxes = items.map((item) => rotatedBounds(item.data));
  return [(Math.min(...boxes.map((box) => box.minX)) + Math.max(...boxes.map((box) => box.maxX))) / 2,
    (Math.min(...boxes.map((box) => box.minY)) + Math.max(...boxes.map((box) => box.maxY))) / 2];
};
for (const action of ["lineX", "lineY", "circle", "rectangle"]) {
  const positions = arrangePositions([a, b, c], action);
  const formed = [a, b, c].map((item) => ({ ...item, data: { ...item.data, ...positions.get(item.id) } }));
  const [cx, cy] = originalCenter(formed);
  const [beforeX, beforeY] = originalCenter([a, b, c]);
  assert.ok(Math.abs(cx - beforeX) < 0.01, action);
  assert.ok(Math.abs(cy - beforeY) < 0.01, action);
  const boxes = formed.map((item) => rotatedBounds(item.data));
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    assert.ok(boxes[i].maxX <= boxes[j].minX || boxes[j].maxX <= boxes[i].minX ||
      boxes[i].maxY <= boxes[j].minY || boxes[j].maxY <= boxes[i].minY, action);
  }
}

// A horizontal line keeps the left-to-right order whatever the heights.
const inLine = [obj("one", 0, 10, 20, 20), obj("two", 300, 5, 20, 20), obj("three", 600, 8, 20, 20)];
const line = arrangePositions(inLine, "lineX");
assert.deepEqual(inLine.map((item) => item.id).sort((p, q) => line.get(p).x - line.get(q).x), ["one", "two", "three"]);

// Every battlemap (a map-layer object with a grid on, image or map) stays put; a map without a
// grid is no battlemap.
const rows = [a, b, obj("locked", 200, 0, 20, 20, 0, { locked: true }),
  obj("grid", 300, 0, 100, 100, 0, { layer: "map", data: { grid: { size: 20 } } }),
  obj("imageGrid", 400, 0, 100, 100, 0, { layer: "map", data: { grid: { size: 20 } } }),
  obj("plain", 500, 0, 100, 100, 0, { layer: "map", data: { grid: { size: 20, enabled: false } } })];
rows[3].kind = "map";
rows[5].kind = "map";
const updates = [];
const store = { get: (id) => rows.find((row) => row.id === id), patchLocal: (id, patch) => {
  Object.assign(store.get(id).data, patch);
} };
const actions = new GmActions(store, { update: (id, patch) => updates.push([id, patch]) }, () => {}, {
  canArrange: (object) => object.id !== "forbidden",
});
assert.deepEqual(actions.arrangementObjects(rows.map((row) => row.id)).map((row) => row.id), ["a", "b", "plain"]);
actions.arrange(["a", "b", "locked", "grid", "imageGrid"], "left");
assert.deepEqual(updates.map(([id]) => id), ["b"]);
assert.deepEqual(Object.keys(updates[0][1]).sort(), ["x", "y"]);
// On a grid that snaps, each result lands like a dragged object; off it, it stays as arranged.
updates.length = 0;
const snapping = new GmActions(store, { update: (id, patch) => updates.push([id, patch]) }, () => {}, {
  snap: (object, box) => object.id === "b" ? { x: Math.round(box.x / 50) * 50, y: Math.round(box.y / 50) * 50 || 0 } : null,
});
b.data.x = 130;
snapping.arrange(["a", "b"], "top");
assert.deepEqual(updates, [["b", { x: 150, y: 0 }]]);

function marquee(objects, mode, alt, gm = true) {
  const box = newMarquee({ store: fakeStore({ me: { is_gm: gm }, objects }) });
  box.table.selection.setMode(mode);
  box.start(press(0, 0), null);
  box.move(press(400, 400, { altKey: alt }));
  assert.equal(box.element.hidden, false, "a drag shows the box");
  box.end(press(400, 400, { altKey: alt }));
  assert.equal(box.element.hidden, true);
  return [...box.table.selection.ids];
}
const tokens = [obj("token", 10, 10, 20, 20), obj("note", 20, 20, 20, 20),
  obj("hidden", 30, 30, 20, 20, 0, { hidden: true }), obj("locked", 40, 40, 20, 20, 0, { locked: true })];
tokens[0].kind = tokens[2].kind = "token";
assert.deepEqual(marquee(tokens, "tokens", false, false), ["token"]);
assert.deepEqual(marquee(tokens, "tokens", true, false), ["token", "note"]);
assert.deepEqual(marquee(tokens, "all", true, false), ["token"]);
assert.deepEqual(marquee(tokens, "all", false, true), ["token", "note", "hidden"]);
// A click (no drag) selects a locked object for the GM, for its Inspector; never for a player.
function click(target, gm) {
  const box = newMarquee({ store: fakeStore({ me: { is_gm: gm } }) });
  box.start(press(0, 0), target);
  box.move(press(2, 1));
  box.end(press(2, 1));
  return [...box.table.selection.ids];
}
assert.deepEqual(click(tokens[3], true), ["locked"]);
assert.deepEqual(click(tokens[3], false), []);
assert.deepEqual(click(tokens[2], false), []);
assert.deepEqual(click(tokens[1], false), ["note"]);
const player = fakeTable({ store: fakeStore({ me: { is_gm: false, user_id: 1 } }) });
player.permissions.edit_all = true;
assert.equal(player.canEdit(obj("fogged", 0, 0, 10, 10, 0, { fogged: true })), false);
const preview = newMarquee({ selection });
preview.showMode(true);
assert.equal(preview.element.dataset.mode, "tokens");
assert.equal(preview.modeLabel.textContent, "Tokens");
// The GM's arrange entries follow the selection: two objects align, three distribute.
const menuTable = fakeTable({ store: fakeStore({ me: { is_gm: true }, table: { master: true }, objects: [a, b, c] }) });
const labelsFor = (selected) => {
  menuTable.selection.set(selected.map((object) => object.id));
  return menuTable.tableMenu.menuAt(a, 0, 0).items.map((item) => item.label);
};
let labels = labelsFor([a, b]);
assert.ok(labels.includes("Align left edges"));
assert.ok(labels.includes("Arrange in a circle"));
assert.equal(labels.includes("Distribute horizontally"), false);
assert.ok(labelsFor([a, b, c]).includes("Distribute horizontally"));
assert.equal(labelsFor([a]).includes("Align left edges"), false);
