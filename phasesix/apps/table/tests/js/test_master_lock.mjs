// A master plot's table opens locked (MasterLock.js): the card unlocks it, the pill locks it
// again, and nothing of it shows on other tables. With it, what the sync does when the table
// becomes read-only: nothing made before is lost, nothing new goes out.
import assert from "node:assert/strict";
import test from "node:test";

/** Just enough DOM for the card and the pill. */
class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.listeners = {};
    this.hidden = false;
    this.className = "";
    this.textContent = "";
    this.classList = { add() {} };
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  append(...children) { this.children.push(...children); }
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  contains(node) { return node === this || this.children.some((child) => child.contains?.(node)); }
  focus() { globalThis.document.activeElement = this; }
  click() { for (const listener of this.listeners.click ?? []) listener({}); }
}
globalThis.document = {
  documentElement: { lang: "en" },
  activeElement: null,
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
  addEventListener() {},
};
globalThis.window = { setTimeout, clearTimeout };
globalThis.WebSocket = { OPEN: 1 };

const { Access } = await import("../../static/table/js/access.js");
const { MasterLock } = await import("../../static/table/js/MasterLock.js");
const { SyncClient } = await import("../../static/table/js/SyncClient.js");

const GM = { user_id: 1, is_gm: true };
const shown = (lock) => [!lock.element.hidden, !lock.card.hidden, !lock.pill.hidden];

test("a master table opens locked, unlocks with the card and locks again with the pill", () => {
  const access = new Access({ me: GM });
  const lock = new MasterLock({ root: new Element("div"), access });
  assert.deepEqual(shown(lock), [false, false, false], "nothing before the table is known");

  lock.begin({ master: true });
  assert.deepEqual([access.locked, access.readOnly, access.seesHidden], [true, true, true]);
  assert.deepEqual(shown(lock), [true, true, false]);
  assert.equal(lock.card.attributes["aria-labelledby"], "table-masterlock-title");

  // The keyboard stays on the button that takes the pressed one's place.
  lock.unlockButton.focus();
  lock.unlockButton.click();
  assert.deepEqual([access.locked, access.mayManage], [false, true]);
  assert.deepEqual(shown(lock), [true, false, true]);
  assert.equal(document.activeElement, lock.lockButton);

  lock.lockButton.click();
  assert.deepEqual([access.locked, access.mayManage], [true, false]);
  assert.deepEqual(shown(lock), [true, true, false]);
  assert.equal(document.activeElement, lock.unlockButton);

  // A lock set elsewhere shows too: the card follows the access object.
  access.setLocked(false);
  assert.deepEqual(shown(lock), [true, false, true]);
});

test("other tables, and a master's visitors, are never locked by it", async (t) => {
  for (const [name, me, role, table] of [
    ["a campaign's GM", GM, null, { master: false }],
    ["a campaign's player", { user_id: 2, is_gm: false }, null, {}],
    ["a master's preview", { user_id: null, is_gm: false, role: "preview" }, "preview", { master: true }],
  ]) {
    await t.test(name, () => {
      const access = new Access({ me, role });
      const lock = new MasterLock({ root: new Element("div"), access });
      lock.begin(table);
      lock.setLocked(true);
      assert.equal(access.locked, false);
      assert.deepEqual(shown(lock), [false, false, false]);
    });
  }
});

/** A SyncClient without its constructor: only what sending needs. */
function client(open) {
  const wire = [];
  const sync = Object.assign(Object.create(SyncClient.prototype), {
    readOnly: false,
    config: { upload_url: "/upload/", csrf_token: "" },
    socket: open ? { readyState: 1, send: (text) => wire.push(JSON.parse(text)) } : null,
    _pendingPreviews: new Map(),
    _lastPreview: new Map(),
    _previewTimer: 0,
    _queuedUpdates: new Map(),
    _queuedDeletes: new Set(),
    _queuedCreates: [],
    _emitQueued() {},
  });
  return { sync, wire };
}

test("locking keeps what was queued while offline and sends it on reconnect", () => {
  const { sync, wire } = client(false);
  sync.update("a", { x: 1 });
  sync.delete("b");
  sync.setReadOnly(true);
  // Made while locked: dropped, not queued.
  sync.update("c", { x: 3 });
  sync.delete("d");
  assert.deepEqual([[...sync._queuedUpdates.keys()], [...sync._queuedDeletes]], [["a"], ["b"]]);

  sync.socket = { readyState: 1, send: (text) => wire.push(JSON.parse(text)) };
  sync._flushQueue();
  assert.deepEqual(wire, [{ type: "object.delete", id: "b" }, { type: "object.update", id: "a", patch: { x: 1 } }]);
  sync.update("e", { x: 5 });
  assert.equal(wire.length, 2, "still locked: nothing new goes out");
});

test("locking sends the pending previews first, then nothing", async () => {
  const { sync, wire } = client(true);
  sync._lastPreview.set("a", performance.now());
  sync.preview("a", { x: 7 });
  assert.deepEqual(wire, [], "throttled: it waits for its tick");
  sync.setReadOnly(true);
  assert.deepEqual(wire, [{ type: "object.preview", id: "a", patch: { x: 7 } }]);
  sync.preview("a", { x: 8 });
  sync.update("a", { x: 8 });
  assert.equal(wire.length, 1);
  await assert.rejects(sync.upload({}, 0, 0), /read-only/);
  sync.setReadOnly(false);
  sync.update("a", { x: 9 });
  assert.deepEqual(wire.at(-1), { type: "object.update", id: "a", patch: { x: 9 } });
});
