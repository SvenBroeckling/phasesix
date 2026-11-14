import assert from "node:assert/strict";

import { fakeCamera, fakeStore, fakeTable } from "./js/fakes.mjs";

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
const actions = new GmActions(fakeStore(), sync);
assert.equal(actions.gatherTokens({ x: 125.25, y: -90.5 }), true);
assert.deepEqual(sent, [{ x: 125.25, y: -90.5 }]);
sent.length = 0;

const notices = [];
const table = fakeTable({
  store: fakeStore({ me: { is_gm: true, user_id: 7 } }),
  camera: fakeCamera({ screenToWorld: (x, y) => ({ x: x / 2 + 100, y: y / 2 - 100 }) }),
  actions,
  hud: { notify: (...parts) => notices.push(parts) },
});
const gatherItem = () => table.tableMenu.tableItems(50, 20).find((item) => item.label === "Bring character tokens here");
const gather = gatherItem();
assert.equal(gather.separator, true);
assert.equal(table.tableMenu.tableItems(50, 20).filter((item) => item.separator).length, 1, "one separator before the GM's gather and pull");
gather.action();
assert.deepEqual(sent, [{ x: 125, y: -90 }]);
assert.equal(notices.length, 0);

table.store.me.is_gm = false;
assert.equal(gatherItem(), undefined);
assert.equal(table.tableMenu.menuAt(null, 50, 20).items[0].label, "Place a marker here…");
table.store.me.is_gm = true;
table.store.table = { master: true };
assert.equal(gatherItem(), undefined, "a master table has no players to gather");

table.store.table = { master: false };
table.actions = { gatherTokens: () => false };
gatherItem().action();
assert.equal(notices.at(-1)[0], "Offline");
notices.length = 0;
assert.equal(table._onLiveMessage({ type: "tokens.gathered", moved: 4, locked: 2 }), true);
assert.deepEqual(notices, [["Tokens moved: 4. Locked left in place: 2.", "info"]]);
