import assert from "node:assert/strict";

import { fakeStore, fakeTable } from "./js/fakes.mjs";

const { markerGroups } = await import("../static/table/js/SavedViewsMenu.js");

// The GM's markers first (whatever no player placed), then each player's, alphabetically by name,
// rows by label; an owner without markers gets no group.
const entry = (id, label, ownerId) => ({ id, label, group: "position", style: "pin", color: "#123456", ownerId });
const players = new Map([[7, "zora (Zed)"], [8, "anna (Ash)"], [9, "bert (Bo)"]]);
const colors = (userId) => `colour-${userId}`;
const groups = markerGroups(
  [entry("z1", "Pin", 7), entry("g1", "Torch", 1), entry("a2", "Wolf den", 8), entry("a1", "Camp", 8), entry("g2", "Altar", 1)],
  players,
  colors,
);
assert.deepEqual(groups.map((group) => [group.key, group.name, group.color]), [
  ["gm", "Game master", "colour-1"],
  ["8", "anna (Ash)", "colour-8"],
  ["7", "zora (Zed)", "colour-7"],
]);
assert.deepEqual(groups.map((group) => group.markers.map((marker) => marker.id)), [["g2", "g1"], ["a1", "a2"], ["z1"]]);
// Markers of several non-players (a former player, a co-GM) share the GM group, without one colour.
const mixed = markerGroups([entry("x", "A", 1), entry("y", "B", 42), entry("n", "C", null)], players, colors);
assert.deepEqual(mixed.map((group) => [group.key, group.color, group.markers.length]), [["gm", null, 3]]);
assert.deepEqual(markerGroups([], players, colors), []);

// The table lists what its store holds (only what the user sees), named or by style, and a click
// flies there, selecting the marker only for someone who may change it.
const marker = (id, createdBy, name = "") => ({
  id, kind: "marker",
  data: { id, kind: "marker", name, x: 100, y: 200, width: 64, height: 64, rotation: 0, locked: false, hidden: false,
    fogged: false, controlled_by: [], created_by_id: createdBy, data: { group: "effect", style: "fire" } },
});
const glides = [];
const table = fakeTable({
  store: fakeStore({ me: { user_id: 7, is_gm: false }, objects: [marker("own", 7, "Campfire"), marker("gm", 1)] }),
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
