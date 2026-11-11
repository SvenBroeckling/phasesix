import assert from "node:assert/strict";

import { fakeCamera, fakeStore, fakeTable } from "./js/fakes.mjs";

const { MARKER_STYLES } = await import("../static/table/js/objects/markerStyles.js");

const calls = [];
const selected = [];
const notices = [];
const table = fakeTable({
  store: fakeStore({ me: { user_id: 7, is_gm: false } }),
  camera: fakeCamera({ screenToWorld: (x, y) => ({ x: x + 100, y: y - 50 }) }),
  markerPicker: { color: "", pending: null, open: async () => ({ group: "effect", style: "magic-circle" }) },
  sync: {
    create: async (kind, props) => { calls.push([kind, props]); return "created-marker"; },
    update: (id, patch) => calls.push(["update", id, patch]),
    delete: (id) => calls.push(["delete", id]),
  },
  hud: { notify: (message) => notices.push(message) },
  _selectWhenAdded: (ids) => selected.push(ids),
});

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
table.role = "viewer";
assert.equal(table.canEdit(marker(7)), false);
table.role = null;

const empty = table.tableMenu.menuAt(null, 20, 30);
assert.equal(empty.items.length, 1);
assert.equal(empty.items[0].label, "Place a marker here…");
empty.items[0].action();
await new Promise((resolve) => setTimeout(resolve, 0));
// No stored name: each client labels the marker by its style, in its own language. An effect
// covers an area, 200 px off a battlemap, centred on the click.
assert.deepEqual(calls.shift(), ["marker", {
  x: 20, y: -120, width: 200, height: 200, data: { group: "effect", style: "magic-circle" },
}]);
assert.deepEqual(selected, [["created-marker"]]);
assert.deepEqual(notices, ["Placed marker: Magic circle"]);
assert.match(table.markerPicker.color, /^hsl\(/, "the picker previews the player's automatic hue");
const addEntry = table._addEntries().find((entry) => entry.id === "marker");
assert.equal(addEntry.label, "marker.add");
assert.equal(addEntry.when(), true);

const atopNote = table.tableMenu.menuAt({ kind: "note", id: "note-1", data: { controlled_by: [], hidden: false, fogged: false } }, 10, 10);
assert.equal(atopNote.items[0].label, "Place a marker here…");
const atopToken = table.tableMenu.menuAt({ kind: "token", id: "token-1", data: { controlled_by: [], hidden: false, fogged: false } }, 10, 10);
assert.equal(atopToken, null, "the objects-layer marker would be obscured by a token");

const own = table.tableMenu.menuAt(marker(7), 10, 10);
assert.deepEqual(own.select, ["marker-7"], "right-click selection enables ordinary copy/paste");
assert.ok(own.items.some((item) => item.label === "Change marker style: Pin…"));
table.selection.set(["marker-7"]);
own.items.find((item) => item.label === "Delete").action();
assert.deepEqual(calls.splice(0), [["delete", "marker-7"]]);
assert.equal(table.selection.has("marker-7"), false);
const other = table.tableMenu.menuAt(marker(8), 10, 10);
assert.equal(other.items.some((item) => item.label === "Delete" || item.label.startsWith("Change marker style")), false);
table.store.me.is_gm = true;
const gmMenu = table.tableMenu.menuAt(marker(8), 10, 10);
assert.ok(gmMenu.items.some((item) => item.label === "Place a marker here…"));
assert.ok(gmMenu.items.some((item) => item.label === "Change marker style: Pin…"));
assert.ok(gmMenu.items.some((item) => item.label === "Delete"));
table.store.me.is_gm = false;
table.store.objects.set("marker-7", marker(7)).set("marker-8", marker(8));
assert.deepEqual(table._copyableIds(["marker-7", "marker-8"]), ["marker-7"]);

await table.markerTool.restyle(marker(7));
assert.deepEqual(calls.shift(), ["update", "marker-7", { data: { group: "effect", style: "magic-circle" } }]);
// An automatic name from before is dropped, so the new style labels it.
const automatic = marker(7);
automatic.data.name = "Pin";
table.store.objects.set("marker-7", automatic);
await table.markerTool.restyle(automatic);
assert.deepEqual(calls.shift(), ["update", "marker-7", { name: "", data: { group: "effect", style: "magic-circle" } }]);
const named = marker(7);
named.data.name = "Mystery gate";
table.store.objects.set("marker-7", named);
await table.markerTool.restyle(named);
assert.deepEqual(calls.shift(), ["update", "marker-7", { data: { group: "effect", style: "magic-circle" } }], "custom names survive restyling");
await table.markerTool.restyle(marker(8));
assert.equal(calls.length, 0);
// Deleted while the picker was open: nothing is sent for the stale object.
table.store.objects.clear();
await table.markerTool.restyle(marker(7));
assert.equal(calls.length, 0);

table.markerPicker.open = async () => null;
await table.markerTool.add({ x: 20, y: 30 });
assert.equal(calls.length, 0, "cancel does not create an object");
table.role = "viewer";
await table.markerTool.add({ x: 20, y: 30 });
assert.equal(calls.length, 0);

const rendered = { kind: "marker", data: { data: { group: "effect", style: "magic-circle" } }, element: { attributes: {}, setAttribute(key, value) { this.attributes[key] = value; } } };
table.markerTool.label(rendered);
assert.equal(rendered.element.attributes["aria-label"], "Marker: Magic circle");
assert.equal(rendered.element.title, "Marker: Magic circle");
assert.equal(Object.values(MARKER_STYLES).flat().length, 21);

let shortcutRan = false;
table.markerPicker.pending = Promise.resolve(null);
table.selection.set(["marker-7"]);
table.deleteSelection = () => { shortcutRan = true; };
for (const key of ["Backspace", "Escape", "Home"]) table._onKeyDown({ key });
assert.equal(shortcutRan, false, "table shortcuts stay behind the modal picker");

// An effect covers three cells of the battlemap it is placed on, else 200 px; a position marker
// has its fixed size.
const battlemap = { id: "bm", kind: "image", data: { id: "bm", kind: "image", layer: "map", x: 0, y: 0, width: 1000,
  height: 1000, rotation: 0, z: 0, locked: false, hidden: false, fogged: false, controlled_by: [], data: { grid: { enabled: true, size: 50 } } } };
table.store.objects.clear();
table.store.objects.set("bm", battlemap);
assert.equal(table.markerTool.size("effect", { x: 500, y: 500 }), 150);
assert.equal(table.markerTool.size("effect", { x: 5000, y: 500 }), 200);
assert.equal(table.markerTool.size("position", { x: 500, y: 500 }), 64);
// Effects never snap; position markers keep their snap.
const box = { x: 510, y: 510, width: 64, height: 64, rotation: 0 };
assert.equal(table._snap({ kind: "marker", data: { id: "fx", layer: "objects", data: { group: "effect" } } }, box), null);
assert.notEqual(table._snap({ kind: "marker", data: { id: "pin", layer: "objects", data: { group: "position" } } }, box), null);
// The GM gathers the characters on a map or image too, where they clicked.
table.store.me.is_gm = true;
const gathered = [];
table.actions.gatherTokens = (at) => { gathered.push(at); return true; };
table.tableMenu.menuAt(battlemap, 10, 10).items.find((item) => item.label === "Bring character tokens here").action();
assert.deepEqual(gathered, [{ x: 110, y: -40 }]);
table.store.me.is_gm = false;
