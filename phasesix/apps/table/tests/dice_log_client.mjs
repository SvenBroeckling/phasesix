import assert from "node:assert/strict";

class Element {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this._text = "";
    this.classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => this.classes.add(name)),
      toggle: (name, enabled) => enabled ? this.classes.add(name) : this.classes.delete(name),
    };
    this.style = { values: {}, setProperty: (key, value) => { this.style.values[key] = value; } };
  }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); }
  set innerHTML(_value) { throw new Error("Roll text must never be parsed as HTML"); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = [...children]; this._text = ""; }
  setAttribute(key, value) { this.attributes[key] = value; }
  addEventListener(key, listener) { this.listeners[key] = listener; }
  click() { this.listeners.click?.(); }
}

globalThis.document = { createElement: (tag) => new Element(tag), documentElement: { lang: "en" } };
globalThis.location = { href: "https://example.test/table/1/" };
globalThis.matchMedia = () => ({ matches: false });
const requests = [];
globalThis.fetch = (url, init) => new Promise((resolve) => requests.push({ url: String(url), init, resolve }));
const answer = (index, body) => requests[index].resolve({
  ok: true, status: 200, redirected: false, type: "basic",
  headers: { get: () => "application/json" }, json: async () => body,
});
const tick = () => new Promise((resolve) => setImmediate(resolve));
const entry = (id, extra = {}) => ({
  roll_id: id, roller: "Aldric", character: { id: 5, name: "Aldric" }, pet: null,
  label: "Strike", description: "", roll_string: "1d6", modifier: 0,
  minimum_roll: 0, dice: [{ value: 4, chain: [4] }], total: 4, at: 1700000000000,
  ...extra,
});

const { DiceLog } = await import("../static/table/js/DiceLog.js");
const { Table } = await import("../static/table/js/Table.js");
const root = new Element("div");
const store = { all: () => [{ kind: "token", data: { character_id: 5, name: "Aldric" } }] };
const log = new DiceLog({ root, url: "/table/1/dice-log/", players: [], store, myCharacters: [] });
assert.equal(log.body.hidden, false, "desktop shows recent rolls");
assert.equal(log.element.hidden, true, "no history request before the authorized table state");
assert.equal(requests.length, 0);
log.setEnabled(false);
assert.equal(requests.length, 0, "a master plot table never requests campaign history");

log.setEnabled(true);
assert.equal(requests.length, 1);
assert.equal(requests[0].init.credentials, "same-origin");
answer(0, { rolls: [entry(3), entry(2)], next_before: 2 });
await tick();
assert.deepEqual(log.list.children.map((row) => row.children[1].textContent), ["Strike", "Strike"]);
assert.equal(log.older.hidden, false);

// A live roll appears immediately. The overlapping history refresh corrects its provisional name.
const live = { type: "dice.rolled", roll_id: 4, by_user_id: 9, character_id: 5,
  character_foe_id: null, header: "<img src=x onerror=alert(1)>", description: "<script>bad()</script>",
  roll_string: "1d6", modifier: 0, minimum_roll: 0, dice: [{ value: 6, chain: [6] }],
  total: 6, at: 1700000001000, player_color: "#ff6b6b" };
log.addLive(live);
assert.equal(log.list.children.length, 3);
assert.equal(log.list.children[0].children[1].textContent, live.header);
assert.equal(log.list.children[0].children[4].textContent, live.description);
assert.equal(log.list.children[0].style.values["--roll-color"], "#ff6b6b");
answer(1, { rolls: [entry(4, { roller: "Saved name", label: "Saved roll" }), entry(3)], next_before: 3 });
await tick();
assert.equal(log.list.children.length, 3, "overlapping live/history IDs dedupe");
assert.equal(log.list.children[0].children[0].children[0].textContent, "Saved name");
assert.equal(log.nextBefore, 2, "refresh keeps the original older-page cursor");

log.older.click();
assert.equal(requests[2].url, "https://example.test/table/1/dice-log/?before=2");
answer(2, { rolls: [entry(1, { label: "Older" })], next_before: null });
await tick();
assert.deepEqual(log.list.children.map((row) => row.children[1].textContent), ["Saved roll", "Strike", "Strike", "Older"]);
assert.equal(log.older.hidden, true);

// A reconnect requests the newest page and merges missed rolls by roll_id.
log.setEnabled(true);
answer(3, { rolls: [entry(5, { label: "Missed" }), entry(4)], next_before: 4 });
await tick();
assert.equal(log.list.children.length, 5);
assert.equal(log.list.children[0].children[1].textContent, "Missed");

// Disable for a master/unauthorized state, discarding stale rows and cancelling an in-flight page.
log.setEnabled(true);
log.setEnabled(false);
answer(4, { rolls: [entry(6)], next_before: null });
await tick();
assert.equal(log.element.hidden, true);
assert.equal(log.list.children.length, 0);

// Failed initial load offers an actual retry control.
log.setEnabled(true);
requests[5].resolve({ ok: false, status: 403, redirected: false, type: "basic",
  headers: { get: () => "application/json" }, json: async () => ({ error: "denied" }) });
await tick();
assert.equal(log.retry.hidden, false);
log.retry.click();
answer(6, { rolls: [], next_before: null });
await tick();
assert.equal(log.retry.hidden, true);
assert.equal(log.status.textContent, "No rolls yet");

// Phone starts as a collapsed bottom sheet; its handle still opens and closes by touch/click.
globalThis.matchMedia = () => ({ matches: true });
const phone = new DiceLog({ root: new Element("div"), url: "/table/1/dice-log/", players: [], store, myCharacters: [] });
assert.equal(phone.body.hidden, true);
assert.equal(phone.toggle.attributes["aria-expanded"], "false");
phone.toggle.click();
assert.equal(phone.body.hidden, false);
assert.equal(phone.toggle.attributes["aria-expanded"], "true");
phone.toggle.click();
assert.equal(phone.body.hidden, true);

// Table state gates the panel before any request; live rolls still feed the existing DiceTray.
const gates = [];
const fake = {
  diceLog: { setEnabled: (enabled) => gates.push(enabled), addLive: (roll) => gates.push(roll.roll_id) },
  cloth: { apply() {} }, clothPattern: { apply() {} }, effects: { apply() {} },
  ghostCursors: { setEnabled() {} }, settings: { setTable() {} },
  store: { me: { user_id: 1, is_gm: false }, all: () => [] },
  measureBar: { update() {} }, pathBar: { update() {} }, inspector: { update() {} },
  addMenu: { hasEntries: false, close() {} }, hud: { setAdd() {}, setViews() {} },
  savedViewsMenu: { setEnabled() {} }, _showSavedViews() {},
  characterPanel: null, dice: { roll: () => Promise.resolve() },
};
Table.prototype._applyTable.call(fake, { master: true });
Table.prototype._applyTable.call(fake, { master: false });
fake.store.me.user_id = null;
Table.prototype._applyTable.call(fake, { master: false });
Table.prototype._onDiceRolled.call(fake, live);
assert.deepEqual(gates, [false, true, false, 4]);

let animations = 0;
Table.prototype._onDiceRolled.call({
  diceLog: null,
  characterPanel: null,
  dice: { roll: () => { animations++; return Promise.resolve(); } },
}, live);
assert.equal(animations, 1, "without an entitled log, only DiceTray handles the live roll");
