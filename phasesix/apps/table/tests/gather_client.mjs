import assert from "node:assert/strict";

globalThis.document = { documentElement: { lang: "en" } };
const { Table } = await import("../static/table/js/Table.js");
const { GmActions } = await import("../static/table/js/GmActions.js");
const { SyncClient } = await import("../static/table/js/SyncClient.js");

const wire = [];
const client = { readOnly: false, _send: (message) => { wire.push(message); return true; } };
assert.equal(SyncClient.prototype.gatherTokens.call(client, { x: 12.5, y: -7 }), true);
assert.deepEqual(wire, [{ type: "tokens.gather", x: 12.5, y: -7 }]);
client.readOnly = true;
assert.equal(SyncClient.prototype.gatherTokens.call(client, { x: 0, y: 0 }), false);
assert.equal(wire.length, 1);

const sent = [];
const sync = { gatherTokens: (point) => { sent.push(point); return true; } };
const actions = new GmActions({}, sync);
assert.equal(actions.gatherTokens({ x: 125.25, y: -90.5 }), true);
assert.deepEqual(sent, [{ x: 125.25, y: -90.5 }]);
sent.length = 0;

const notices = [];
const table = {
  store: { me: { is_gm: true, user_id: 7 } },
  isMaster: false,
  camera: { screenToWorld: (x, y) => ({ x: x / 2 + 100, y: y / 2 - 100 }) },
  actions,
  hud: { notify: (...parts) => notices.push(parts) },
  addNote() {}, pullPlayers() {},
};
const items = Table.prototype._tableMenuItems.call(table, 50, 20);
const gather = items.find((item) => item.label === "Bring character tokens here");
assert.ok(gather);
assert.equal(gather.separator, true);
assert.deepEqual(items.filter((item) => item.separator).length, 1, "one separator before the GM's gather and pull");
gather.action();
assert.deepEqual(sent, [{ x: 125, y: -90 }]);
assert.equal(notices.length, 0);

table.store.me.is_gm = false;
assert.equal(Table.prototype._tableMenuItems.call(table, 50, 20).some((item) => item.label === "Bring character tokens here"), false);
table._creditItems = () => [];
table._combatItems = () => [];
table.permissions = { edit_all: false };
table.canOpenCharacter = () => false;
table._tableMenuItems = (x, y) => Table.prototype._tableMenuItems.call(table, x, y);
assert.equal(Table.prototype._menuAt.call(table, null, 50, 20).items[0].label, "Place a marker here…");
table.store.me.is_gm = true;
table.isMaster = true;
assert.equal(Table.prototype._tableMenuItems.call(table, 50, 20).some((item) => item.label === "Bring character tokens here"), false);

table.isMaster = false;
table.actions = { gatherTokens: () => false };
Table.prototype._tableMenuItems.call(table, 50, 20).find((item) => item.label === "Bring character tokens here").action();
assert.equal(notices.at(-1)[0], "Offline");
notices.length = 0;
assert.equal(Table.prototype._onLiveMessage.call(table, { type: "tokens.gathered", moved: 4, locked: 2 }), true);
assert.deepEqual(notices, [["Tokens moved: 4. Locked left in place: 2.", "info"]]);
