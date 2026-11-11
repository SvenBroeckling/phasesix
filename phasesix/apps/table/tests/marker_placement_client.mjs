import assert from "node:assert/strict";

globalThis.document = { documentElement: { lang: "en" } };
const { Table } = await import("../static/table/js/Table.js");
const { MARKER_STYLES } = await import("../static/table/js/objects/markerStyles.js");

const calls = [];
const selected = [];
const notices = [];
const table = {
  store: { me: { user_id: 7, is_gm: false } },
  isViewer: false,
  isMaster: false,
  permissions: { edit_all: false },
  camera: { screenToWorld: (x, y) => ({ x: x + 100, y: y - 50 }), center: () => ({ x: 20, y: 30 }) },
  markerPicker: { color: "", open: async () => ({ group: "effect", style: "magic-circle" }) },
  sync: {
    create: async (kind, props) => { calls.push([kind, props]); return "created-marker"; },
    update: (id, patch) => calls.push(["update", id, patch]),
  },
  hud: { notify: (message) => notices.push(message) },
  _selectWhenAdded: (ids) => selected.push(ids),
  selection: {
    has: () => false, remove: (id) => calls.push(["remove-selection", id]),
  },
  actions: { delete: (ids) => calls.push(["delete", ids]) },
  canOpenCharacter: () => false,
  _combatItems: () => [],
  _creditItems: () => [],
  addNote: () => {},
  pullPlayers: () => {},
};
table.canEdit = (object) => Table.prototype.canEdit.call(table, object);
table.canCopyOrDelete = (object) => Table.prototype.canCopyOrDelete.call(table, object);
table._tableMenuItems = (x, y) => Table.prototype._tableMenuItems.call(table, x, y);
table.addMarker = (at) => Table.prototype.addMarker.call(table, at);
table.restyleMarker = (object) => Table.prototype.restyleMarker.call(table, object);
table._markerItems = (object, x, y) => Table.prototype._markerItems.call(table, object, x, y);

const marker = (createdBy, locked = false) => ({
  id: `marker-${createdBy}`, kind: "marker",
  data: { created_by_id: createdBy, locked, hidden: false, fogged: false, controlled_by: [], data: { group: "position", style: "pin", color: "#abc123" } },
});
assert.equal(table.canEdit(marker(7)), true);
assert.equal(table.canCopyOrDelete(marker(7)), true);
assert.equal(table.canEdit(marker(8)), false);
assert.equal(table.canCopyOrDelete(marker(8)), false);
assert.equal(table.canEdit(marker(7, true)), false);
table.permissions.edit_all = true;
assert.equal(table.canEdit(marker(8)), false, "edit_all never changes another player's marker ownership");
table.permissions.edit_all = false;
table.store.me.is_gm = true;
assert.equal(table.canEdit(marker(8)), true);
assert.equal(table.canCopyOrDelete(marker(8, true)), true, "the GM may delete a locked marker");
assert.equal(table.canEdit(marker(8, true)), false, "locked markers are not draggable until unlocked");
table.store.me.is_gm = false;
table.isViewer = true;
assert.equal(table.canEdit(marker(7)), false);
table.isViewer = false;

const empty = Table.prototype._menuAt.call(table, null, 20, 30);
assert.equal(empty.items.length, 1);
assert.equal(empty.items[0].label, "Place a marker here…");
empty.items[0].action();
await new Promise((resolve) => setTimeout(resolve, 0));
assert.deepEqual(calls.shift(), ["marker", {
  name: "Magic circle", x: 88, y: -52, data: { group: "effect", style: "magic-circle" },
}]);
assert.deepEqual(selected, [["created-marker"]]);
assert.deepEqual(notices, ["Placed marker: Magic circle"]);
assert.match(table.markerPicker.color, /^hsl\(/, "the picker previews the player's automatic hue");
const addEntry = Table.prototype._addEntries.call(table).find((entry) => entry.id === "marker");
assert.equal(addEntry.label, "marker.add");
assert.equal(addEntry.when(), true);

const atopNote = Table.prototype._menuAt.call(table, { kind: "note", id: "note-1", data: { controlled_by: [], hidden: false, fogged: false } }, 10, 10);
assert.equal(atopNote.items[0].label, "Place a marker here…");
const atopToken = Table.prototype._menuAt.call(table, { kind: "token", id: "token-1", data: { controlled_by: [], hidden: false, fogged: false } }, 10, 10);
assert.equal(atopToken, null, "the objects-layer marker would be obscured by a token");

const own = Table.prototype._menuAt.call(table, marker(7), 10, 10);
assert.deepEqual(own.select, ["marker-7"], "right-click selection enables ordinary copy/paste");
assert.ok(own.items.some((item) => item.label === "Change marker style: Pin…"));
own.items.find((item) => item.label === "Delete").action();
assert.deepEqual(calls.splice(0), [["delete", ["marker-7"]], ["remove-selection", "marker-7"]]);
const other = Table.prototype._menuAt.call(table, marker(8), 10, 10);
assert.equal(other.items.some((item) => item.label === "Delete" || item.label.startsWith("Change marker style")), false);
table.store.me.is_gm = true;
table.actions.arrangementObjects = () => [];
table._lightItems = () => [];
const gmMenu = Table.prototype._menuAt.call(table, marker(8), 10, 10);
assert.ok(gmMenu.items.some((item) => item.label === "Place a marker here…"));
assert.ok(gmMenu.items.some((item) => item.label === "Change marker style: Pin…"));
assert.ok(gmMenu.items.some((item) => item.label === "Delete"));
table.store.me.is_gm = false;
table.store.get = (id) => id === "marker-7" ? marker(7) : marker(8);
table.canCopy = (object) => Table.prototype.canCopy.call(table, object);
assert.deepEqual(Table.prototype._copyableIds.call(table, ["marker-7", "marker-8"]), ["marker-7"]);

await table.restyleMarker(marker(7));
assert.deepEqual(calls.shift(), ["update", "marker-7", { name: "Magic circle", data: { group: "effect", style: "magic-circle" } }]);
const named = marker(7);
named.data.name = "Mystery gate";
table.store.get = (id) => id === "marker-7" ? named : marker(8);
await table.restyleMarker(named);
assert.deepEqual(calls.shift(), ["update", "marker-7", { data: { group: "effect", style: "magic-circle" } }], "custom names survive restyling");
await table.restyleMarker(marker(8));
assert.equal(calls.length, 0);
// Deleted while the picker was open: nothing is sent for the stale object.
table.store.get = () => undefined;
await table.restyleMarker(marker(7));
assert.equal(calls.length, 0);

table.markerPicker.open = async () => null;
await table.addMarker({ x: 20, y: 30 });
assert.equal(calls.length, 0, "cancel does not create an object");
table.isViewer = true;
await table.addMarker({ x: 20, y: 30 });
assert.equal(calls.length, 0);

const rendered = { kind: "marker", data: { data: { group: "effect", style: "magic-circle" } }, element: { attributes: {}, setAttribute(key, value) { this.attributes[key] = value; } } };
Table.prototype._labelMarker.call(table, rendered);
assert.equal(rendered.element.attributes["aria-label"], "Marker: Magic circle");
assert.equal(rendered.element.title, "Marker: Magic circle");
assert.equal(Object.values(MARKER_STYLES).flat().length, 20);

let shortcutRan = false;
table.markerPicker.pending = Promise.resolve(null);
table.selection.size = 1;
table.deleteSelection = () => { shortcutRan = true; };
Table.prototype._onKeyDown.call(table, { key: "Backspace" });
Table.prototype._onKeyDown.call(table, { key: "Escape" });
Table.prototype._onKeyDown.call(table, { key: "Home" });
assert.equal(shortcutRan, false, "table shortcuts stay behind the modal picker");
