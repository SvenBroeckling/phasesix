import assert from "node:assert/strict";
import { Selection } from "../static/table/js/Selection.js";
import { arrangePositions, guideSnap, rotatedBounds } from "../static/table/js/selectionGeometry.js";
import { GmActions } from "../static/table/js/GmActions.js";
import { Transformer } from "../static/table/js/Transformer.js";

globalThis.document = { documentElement: { lang: "en" } };
const { Table } = await import("../static/table/js/Table.js");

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
const guide = guideSnap(obj("drag", 19, 0, 10, 10).data, [obj("fixed", 30, 20, 10, 10).data], 2);
assert.equal(guide.x, 20);
assert.equal(guide.guideX, 30);
assert.equal(guideSnap(obj("drag", 19, 0, 10, 10).data, [obj("fixed", 30, 20, 10, 10).data], 0.5), null);

const rows = [a, b, obj("locked", 200, 0, 20, 20, 0, { locked: true }),
  obj("grid", 300, 0, 100, 100, 0, { layer: "map", data: { grid: { size: 20 } } })];
rows[3].kind = "map";
const updates = [];
const store = { get: (id) => rows.find((row) => row.id === id), patchLocal: (id, patch) => {
  Object.assign(store.get(id).data, patch);
} };
const actions = new GmActions(store, { update: (id, patch) => updates.push([id, patch]) }, () => {}, {
  canArrange: (object) => object.id !== "forbidden",
});
assert.deepEqual(actions.arrangementObjects(rows.map((row) => row.id)).map((row) => row.id), ["a", "b"]);
actions.arrange(rows.map((row) => row.id), "left");
assert.deepEqual(updates.map(([id]) => id), ["b"]);
assert.deepEqual(Object.keys(updates[0][1]).sort(), ["x", "y"]);

function marquee(objects, mode, alt, gm = true) {
  const chosen = new Selection();
  chosen.setMode(mode);
  const table = { _marquee: { pointerId: 1, startX: 0, startY: 0, additive: false, dragged: true },
    marqueeElement: { hidden: false }, camera: { screenToWorld: (x, y) => ({ x, y }) },
    store: { all: () => objects, me: { is_gm: gm } }, selection: chosen };
  Table.prototype._onMarqueeEnd.call(table, { pointerId: 1, clientX: 400, clientY: 400, altKey: alt });
  return [...chosen.ids];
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
  const chosen = new Selection();
  const table = { _marquee: { pointerId: 1, startX: 0, startY: 0, additive: false, dragged: false, clickTarget: target },
    marqueeElement: { hidden: false }, store: { me: { is_gm: gm } }, selection: chosen,
    _clickSelectable: Table.prototype._clickSelectable };
  Table.prototype._onMarqueeEnd.call(table, { pointerId: 1, clientX: 0, clientY: 0, altKey: false });
  return [...chosen.ids];
}
assert.deepEqual(click(tokens[3], true), ["locked"]);
assert.deepEqual(click(tokens[3], false), []);
assert.deepEqual(click(tokens[2], false), []);
assert.deepEqual(click(tokens[1], false), ["note"]);
assert.equal(Table.prototype.canEdit.call({ store: { me: { is_gm: false, user_id: 1 } }, isViewer: false,
  permissions: { edit_all: true } }, obj("fogged", 0, 0, 10, 10, 0, { fogged: true })), false);
const preview = { selection, marqueeElement: { dataset: {} }, marqueeModeLabel: { textContent: "" } };
Table.prototype._showMarqueeMode.call(preview, true);
assert.equal(preview.marqueeElement.dataset.mode, "tokens");
assert.equal(preview.marqueeModeLabel.textContent, "Tokens");
const menuTable = { store: { me: { is_gm: true } }, selection: { has: () => true },
  camera: { screenToWorld: (x, y) => ({ x, y }) },
  canOpenCharacter: () => false, canEdit: () => true, isMaster: true,
  _selectedObjects: () => [a, b], _combatItems: () => [], _lightItems: () => [], _creditItems: () => [] };
menuTable._markerItems = (object, x, y) => Table.prototype._markerItems.call(menuTable, object, x, y);
menuTable.actions = { arrangementObjects: () => menuTable._selectedObjects(), arrange() {} };
let labels = Table.prototype._menuAt.call(menuTable, a, 0, 0).items.map((item) => item.label);
assert.ok(labels.includes("Align left edges"));
assert.ok(labels.includes("Arrange in a circle"));
assert.equal(labels.includes("Distribute horizontally"), false);
menuTable._selectedObjects = () => [a, b, c];
labels = Table.prototype._menuAt.call(menuTable, a, 0, 0).items.map((item) => item.label);
assert.ok(labels.includes("Distribute horizontally"));
menuTable._selectedObjects = () => [a];
labels = Table.prototype._menuAt.call(menuTable, a, 0, 0).items.map((item) => item.label);
assert.equal(labels.includes("Align left edges"), false);

const primary = obj("primary", 0, 0, 10, 10);
const fixed = obj("fixed", 30, 20, 10, 10);
const shown = [];
const transformer = Object.create(Transformer.prototype);
transformer._editableSelection = () => [primary];
transformer.selection = { ids: new Set(["primary"]) };
transformer.store = { all: () => [primary, fixed], me: { is_gm: true } };
transformer.camera = { scale: 1, screenToWorld: (x, y) => ({ x, y }) };
transformer._showGuides = (value) => shown.push(value);
transformer.trail = () => {};
transformer._begin = (_event, _objects, compute) => {
  transformer.move = (altKey = false) => compute({ clientX: 19, clientY: 0, altKey })(primary.serializeTransform(), primary.id);
};
primary.serializeTransform = () => ({ x: primary.data.x, y: primary.data.y, width: 10, height: 10, rotation: 0 });
fixed.serializeTransform = () => ({ x: fixed.data.x, y: fixed.data.y, width: 10, height: 10, rotation: 0 });
transformer.snap = () => null;
transformer.startMove({ clientX: 0, clientY: 0 }, primary.id);
assert.equal(transformer.move().x, 20);
assert.equal(shown.at(-1).guideX, 30);
transformer.camera.scale = 10;
assert.equal(transformer.move().x, 19);
transformer.camera.scale = 1;
assert.equal(transformer.move(true).x, 19);
assert.equal(shown.at(-1), null);
transformer.snap = () => ({ x: 16, y: 0 });
assert.equal(transformer.move().x, 16);
assert.equal(shown.at(-1), null);
transformer.guideX = { hidden: true, style: {} };
transformer.guideY = { hidden: true, style: {} };
transformer.camera.worldToScreen = (x, y) => ({ x: x * 2, y: y * 2 });
Transformer.prototype._showGuides.call(transformer, { guideX: 30, guideY: 20 });
assert.equal(transformer.guideX.style.transform, "translateX(60px)");
assert.equal(transformer.guideY.style.transform, "translateY(40px)");
Transformer.prototype._showGuides.call(transformer, null);
assert.equal(transformer.guideX.hidden, true);
assert.equal(transformer.guideY.hidden, true);
