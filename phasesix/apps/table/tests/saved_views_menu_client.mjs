import assert from "node:assert/strict";

import { fakeStore, fakeTable } from "./js/fakes.mjs";

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.listeners = {};
    this.classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => this.classes.add(name)),
      remove: (...names) => names.forEach((name) => this.classes.delete(name)),
      toggle: (name, on = !this.classes.has(name)) => (on ? this.classes.add(name) : this.classes.delete(name), on),
      contains: (name) => this.classes.has(name),
    };
    this.style = { setProperty() {} };
  }
  set className(value) { this.classes = new Set(value.split(" ")); }
  get className() { return [...this.classes].join(" "); }
  setAttribute(name, value) { this.attributes[name] = value; }
  removeAttribute(name) { delete this.attributes[name]; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  click() { for (const listener of this.listeners.click ?? []) listener({ preventDefault() {}, stopPropagation() {} }); }
  cloneNode() { return this; }
}
globalThis.document = { createElement: (tag) => new Element(tag), createElementNS: (_ns, tag) => new Element(tag), activeElement: null };
globalThis.window = { setTimeout: () => 0, clearTimeout() {} };

const { SavedViewsMenu, markerGroups, markerIcon } = await import("../static/table/js/SavedViewsMenu.js");

// A row shows an effect's area art and a position marker's glyph, as the style picker does.
assert.equal(markerIcon("effect", "fire").className, "table-effect table-effect--fire");
assert.equal(markerIcon("position", "pin").tag, "svg");

// The GM's markers first, then each player's, alphabetically by name, then everyone else's as
// "Others" (a former player's, an unknown creator's); rows by label, no empty groups.
const entry = (id, label, ownerId) => ({ id, label, group: "position", style: "pin", color: "#123456", ownerId });
const players = new Map([[7, "zora (Zed)"], [8, "anna (Ash)"], [9, "bert (Bo)"]]);
const colors = (userId) => `colour-${userId}`;
const gms = new Set([1]);
const groups = markerGroups(
  [entry("z1", "Pin", 7), entry("g1", "Torch", 1), entry("a2", "Wolf den", 8), entry("a1", "Camp", 8),
    entry("g2", "Altar", 1), entry("o2", "Old camp", 42), entry("o1", "Grave", null)],
  players,
  colors,
  gms,
);
assert.deepEqual(groups.map((group) => [group.key, group.name, group.color]), [
  ["gm", "Game master", "colour-1"],
  ["8", "anna (Ash)", "colour-8"],
  ["7", "zora (Zed)", "colour-7"],
  ["others", "Others", null],
]);
assert.deepEqual(groups.map((group) => group.markers.map((marker) => marker.id)), [["g2", "g1"], ["a1", "a2"], ["z1"], ["o1", "o2"]]);
// Several GMs share the group, without one colour; a GM who also plays counts as GM.
const coGms = markerGroups([entry("x", "A", 1), entry("y", "B", 7)], players, colors, new Set([1, 7]));
assert.deepEqual(coGms.map((group) => [group.key, group.color, group.markers.length]), [["gm", null, 2]]);
assert.deepEqual(markerGroups([], players, colors, gms), []);

// The table lists the markers its store holds (only what the user sees) that are shown in
// navigation, named or by style, and a click flies there, selecting the marker only for someone
// who may change it.
const marker = (id, createdBy, name = "", navigation = true) => ({
  id, kind: "marker",
  data: { id, kind: "marker", name, x: 100, y: 200, width: 64, height: 64, rotation: 0, locked: false, hidden: false,
    fogged: false, controlled_by: [], created_by_id: createdBy, data: { group: "effect", style: "fire", navigation } },
});
const glides = [];
const table = fakeTable({
  store: fakeStore({ me: { user_id: 7, is_gm: false }, objects: [marker("own", 7, "Campfire"), marker("gm", 1), marker("off", 7, "", false)] }),
  glideTo: (box) => glides.push([box.x, box.y]),
});
assert.deepEqual(table._markerEntries().map(({ id, label, ownerId }) => [id, label, ownerId]), [
  ["own", "Campfire", 7],
  ["gm", "Fire", 1],
]);
table.goToMarker("own");
table.goToMarker("gm");
assert.deepEqual(glides, [[100, 200], [100, 200]]);
assert.deepEqual([...table.selection.ids], ["own"], "another's marker is shown, not selected");

// Whoever may change a marker switches "Show in navigation" in its menu, a checkable item.
const updates = [];
table.sync = { update: (id, patch) => updates.push([id, patch]) };
const own = table.store.get("off");
const item = table.tableMenu.markerItems(own, 0, 0).find((entry) => entry.label === "Show in navigation");
assert.equal(item.checked, false);
item.action();
assert.deepEqual(updates, [["off", { data: { navigation: true } }]]);
assert.equal(table.tableMenu.markerItems(table.store.get("gm"), 0, 0).some((entry) => entry.label === "Show in navigation"), false);

// The start view row at the top of the popup. The GM without a start view gets one button that
// makes the view on screen the start view; with one, go (named after the saved view it sits on),
// replace it with the view on screen, and × twice to remove it. Players only go there.
const all = (element) => [element, ...element.children.flatMap((child) => (child instanceof Element ? all(child) : []))];
const part = (row, name) => all(row).find((element) => element.dataset.part === name);
const starts = [];
const here = { x: 10, y: 20, scale: 1.5 };
const menu = new SavedViewsMenu(new Element("div"), new Element("button"), {
  go: (view) => starts.push(["go", view]),
  setStart: (view) => starts.push(["set", view]),
  current: () => here,
});
menu.setState({ views: [], startView: null, canSetStart: true });
menu._renderStart();
assert.ok(menu.startRow.classes.has("is-gm"));
assert.deepEqual(["go", "replace", "clear"].map((name) => part(menu.startRow, name)), [undefined, undefined, undefined]);
part(menu.startRow, "use").click();
assert.deepEqual(starts.pop(), ["set", here]);

const hall = { id: "hall", name: "Hall", x: 1, y: 2, scale: 0.5 };
menu.setState({ views: [hall], startView: { x: 1, y: 2, scale: 0.5 }, canSetStart: true });
menu._renderStart();
assert.equal(part(menu.startRow, "use"), undefined);
assert.ok(all(part(menu.startRow, "go")).some((element) => element.textContent === "Start view: Hall"));
part(menu.startRow, "go").click();
assert.deepEqual(starts.pop(), ["go", { x: 1, y: 2, scale: 0.5 }]);
part(menu.startRow, "replace").click();
assert.deepEqual(starts.pop(), ["set", here]);
part(menu.startRow, "clear").click();
assert.equal(starts.length, 0, "the first × only arms");
assert.ok(menu.startRow.classes.has("is-armed"));
part(menu.startRow, "clear").click();
assert.deepEqual(starts.pop(), ["set", null]);

menu.setState({ views: [], startView: { x: 1, y: 2, scale: 0.5 }, canSetStart: false });
menu._renderStart();
assert.ok(!menu.startRow.classes.has("is-gm"));
assert.ok(part(menu.startRow, "go"));
assert.deepEqual(["use", "replace", "clear"].map((name) => part(menu.startRow, name)), [undefined, undefined, undefined]);
menu.setState({ views: [], startView: null, canSetStart: false });
menu._renderStart();
assert.deepEqual(menu.startRow.children.map((element) => element.tag), ["p"]);

// Without views the popup says "No saved views yet." only where one can be saved: a preview and
// a locked table (`canSave` false) show neither that line nor the save form.
for (const [canSave, views, emptyShown, formShown, listShown] of [
  [true, [], true, true, false],
  [false, [], false, false, false],
  [false, [{ id: "a", name: "Inn", x: 0, y: 0, scale: 1 }], false, false, true],
  [true, [{ id: "a", name: "Inn", x: 0, y: 0, scale: 1 }], false, true, true],
]) {
  menu.setState({ views, startView: null, canSetStart: false, canSave });
  menu._render();
  assert.deepEqual([!menu.empty.hidden, !menu.form.hidden, !menu.list.hidden], [emptyShown, formShown, listShown], `canSave ${canSave}, ${views.length} views`);
}
