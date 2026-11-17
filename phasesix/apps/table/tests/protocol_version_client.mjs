// The protocol version: the socket client names it, stops for good when the server speaks another
// one, and the page then reloads once, without a loop, and not in the middle of typing or a drag.
// Prints the client's constants; test_js_clients.py compares them with the server's.
import assert from "node:assert/strict";

class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.parent = null;
    this.textContent = "";
  }
  append(...children) {
    for (const child of children) {
      child.parent = this;
      this.children.push(child);
    }
  }
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this);
    this.parent = null;
  }
  setAttribute(key, value) { this.attributes[key] = value; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  /** Every element below this one, depth first. */
  all() { return this.children.flatMap((child) => [child, ...child.all()]); }
}

// One clock for timers and `now`: `advance` runs what falls due on the way.
let clock = 1_000_000;
let nextTimer = 0;
const timers = new Map();
function advance(ms) {
  const end = clock + ms;
  for (;;) {
    const due = [...timers].filter(([, timer]) => timer.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
    if (!due) break;
    timers.delete(due[0]);
    clock = Math.max(clock, due[1].at);
    due[1].callback();
  }
  clock = end;
}
const windowListeners = {};
globalThis.window = {
  setTimeout: (callback, delay = 0) => {
    timers.set(++nextTimer, { at: clock + delay, callback, delay });
    return nextTimer;
  },
  clearTimeout: (id) => timers.delete(id),
  addEventListener: (type, listener) => { windowListeners[type] = listener; },
  location: { protocol: "https:", host: "example.test" },
};
globalThis.document = {
  documentElement: { lang: "en" },
  visibilityState: "visible",
  activeElement: null,
  addEventListener() {},
  createElement: (tag) => new Element(tag),
};
globalThis.performance = { now: () => clock };

/** The sockets the client opened; a test plays the server on the last one. */
const sockets = [];
globalThis.WebSocket = class {
  static OPEN = 1;
  constructor(url) {
    this.url = url;
    this.readyState = 1;
    this.sent = [];
    this.listeners = {};
    this.closed = false;
    sockets.push(this);
  }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  send(text) { this.sent.push(JSON.parse(text)); }
  close() { this.closed = true; }
  /** The server sends a message. */
  receive(message) { this.listeners.message({ data: JSON.stringify(message) }); }
  /** The connection ends with a close code. */
  end(code) {
    this.readyState = 3;
    this.listeners.close({ code });
  }
};

const { CLOSE_PROTOCOL, PROTOCOL_VERSION, ProtocolReload } = await import("../static/table/js/protocolVersion.js");
const { SyncClient } = await import("../static/table/js/SyncClient.js");
const STATE = { type: "state", server_time: 0, objects: [] };

/** A connected client with what it told its listeners. */
function client(url = "wss://example.test/ws/table/5/") {
  const sync = new SyncClient({ ws_url: url });
  const seen = { status: [], protocol: [], messages: [] };
  sync.on("status", (status) => seen.status.push(status));
  sync.on("protocol", (payload) => seen.protocol.push(payload));
  sync.on("message", (message) => seen.messages.push(message.type));
  sync.connect();
  return { sync, seen, socket: sockets.at(-1) };
}

// The socket URL names the version, for an absolute URL and for a path.
assert.equal(client().socket.url, `wss://example.test/ws/table/5/?v=${PROTOCOL_VERSION}`);
assert.equal(client("/ws/table/5/").socket.url, `wss://example.test/ws/table/5/?v=${PROTOCOL_VERSION}`);

// The same version: the table goes on as usual, the `protocol` message stays inside the client.
{
  const { seen, socket } = client();
  socket.receive({ type: "protocol", version: PROTOCOL_VERSION });
  socket.receive(STATE);
  assert.deepEqual(seen.protocol, [{ matches: true }]);
  assert.deepEqual(seen.messages, ["state"]);
  // A lost connection is retried, as before.
  timers.clear();
  socket.end(1006);
  assert.equal(seen.status.at(-1), "closed");
  assert.equal(timers.size, 1, "a reconnect is scheduled");
  timers.clear();
}

// Another version, older or newer: told once, nothing more is applied, no reconnect.
for (const version of [PROTOCOL_VERSION + 1, PROTOCOL_VERSION - 1, undefined]) {
  const { sync, seen, socket } = client();
  socket.receive({ type: "protocol", version });
  assert.deepEqual(seen.protocol, [{ matches: false }]);
  assert.equal(seen.status.at(-1), "outdated");
  assert.equal(socket.closed, true);
  socket.receive(STATE);
  assert.deepEqual(seen.messages, [], "the state of another version is not applied");
  socket.end(CLOSE_PROTOCOL);
  assert.equal(seen.status.at(-1), "outdated", "not shown as a lost connection");
  assert.equal(timers.size, 0, "no reconnect");
  const before = sockets.length;
  sync.connect();
  assert.equal(sockets.length, before, "it stays closed");
  assert.deepEqual(seen.protocol, [{ matches: false }], "told once");
}

// The close code alone says the same (the message was lost).
{
  const { seen, socket } = client();
  socket.end(CLOSE_PROTOCOL);
  assert.deepEqual(seen.protocol, [{ matches: false }]);
  assert.equal(seen.status.at(-1), "outdated");
  assert.equal(timers.size, 0);
}

// The reload. Each `page()` is the page after a (re)load: same tab, same sessionStorage.
function tabStorage() {
  const values = new Map();
  return {
    values,
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  };
}
function page(storage) {
  const root = new Element("div");
  const state = { reloads: 0 };
  const reload = new ProtocolReload({ root, storage, now: () => clock, reload: () => { state.reloads += 1; } });
  const texts = () => root.all().filter((element) => element.tagName === "P").map((element) => element.textContent);
  const button = () => root.all().find((element) => element.tagName === "BUTTON") || null;
  return { reload, state, root, texts, button };
}
const RELOADING = "The table was updated. This page reloads now.";
const STALE = "The table was updated, but this page still has the old version. It tries again on its own in a while.";

// First mismatch: a notice, and the page reloads at once.
let storage = tabStorage();
let first = page(storage);
first.reload.mismatched();
assert.equal(first.state.reloads, 1);
assert.deepEqual(first.texts(), [RELOADING]);
assert.equal(first.button(), null);
first.reload.mismatched();
assert.equal(first.state.reloads, 1, "one page reloads once");

// The reload did not help: no second reload at once, a button, and a retry after a pause.
let second = page(storage);
second.reload.mismatched();
assert.equal(second.state.reloads, 0, "no reload loop");
assert.deepEqual(second.texts(), [STALE]);
assert.ok(second.button());
advance(14000);
assert.equal(second.state.reloads, 0);
advance(1000);
assert.equal(second.state.reloads, 1, "it tries again after 15 s");
// And then with a longer pause.
let third = page(storage);
third.reload.mismatched();
advance(59000);
assert.equal(third.state.reloads, 0);
advance(1000);
assert.equal(third.state.reloads, 1, "then after a minute");
// The pauses stop growing at the last one.
storage.setItem("table.protocolReload", JSON.stringify({ attempts: 9, at: clock }));
let late = page(storage);
late.reload.mismatched();
advance(15 * 60000 - 1000);
assert.equal(late.state.reloads, 0);
advance(1000);
assert.equal(late.state.reloads, 1);
timers.clear();

// The button reloads now.
let asked = page(storage);
asked.reload.mismatched();
asked.button().listeners.click();
assert.equal(asked.state.reloads, 1);
advance(60 * 60000);
assert.equal(asked.state.reloads, 1, "the pending retry is gone with the button's reload");

// The matching version forgets the reloads: the next mismatch is a first one again.
page(storage).reload.matched();
assert.equal(storage.values.size, 0);
let fresh = page(storage);
fresh.reload.mismatched();
assert.equal(fresh.state.reloads, 1);
// So does a note from long ago (another visit in this tab).
advance(31 * 60000);
let later = page(storage);
later.reload.mismatched();
assert.equal(later.state.reloads, 1);

// Typing: the reload waits until the text field is left ...
storage = tabStorage();
let typing = page(storage);
document.activeElement = { tagName: "TEXTAREA" };
typing.reload.mismatched();
assert.deepEqual(typing.texts(), [RELOADING]);
advance(1000);
assert.equal(typing.state.reloads, 0, "not while the user types");
document.activeElement = { tagName: "BODY" };
advance(250);
assert.equal(typing.state.reloads, 1);
// ... a few seconds at most.
storage = tabStorage();
let stuck = page(storage);
document.activeElement = { tagName: "DIV", isContentEditable: true };
stuck.reload.mismatched();
advance(4500);
assert.equal(stuck.state.reloads, 0);
advance(750);
assert.equal(stuck.state.reloads, 1, "after five seconds it reloads anyway");
// A checkbox is no text; a held pointer is a drag.
document.activeElement = { tagName: "INPUT", type: "checkbox" };
storage = tabStorage();
let dragging = page(storage);
windowListeners.pointerdown({ pointerId: 3 });
dragging.reload.mismatched();
advance(500);
assert.equal(dragging.state.reloads, 0, "not during a drag");
windowListeners.pointerup({ pointerId: 3 });
advance(250);
assert.equal(dragging.state.reloads, 1);
document.activeElement = null;

// Without a working sessionStorage it cannot know about earlier reloads: it never reloads on its
// own, the button does.
const broken = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() { throw new Error("denied"); } };
for (const unusable of [null, broken]) {
  const blind = page(unusable);
  blind.reload.matched();
  blind.reload.mismatched();
  advance(60 * 60000);
  assert.equal(blind.state.reloads, 0);
  assert.deepEqual(blind.texts(), [STALE]);
  blind.button().listeners.click();
  assert.equal(blind.state.reloads, 1);
}
// A storage that reads but cannot write (full): the same.
const full = { getItem: () => null, setItem() { throw new Error("quota"); }, removeItem() {} };
const unsaved = page(full);
unsaved.reload.mismatched();
assert.equal(unsaved.state.reloads, 0);
assert.deepEqual(unsaved.texts(), [STALE]);
assert.ok(unsaved.button());

// A sync's events drive it.
storage = tabStorage();
const wired = page(storage);
const { socket: wiredSocket, sync: wiredSync } = client();
wired.reload.watch(wiredSync);
wiredSocket.receive({ type: "protocol", version: PROTOCOL_VERSION + 1 });
assert.equal(wired.state.reloads, 1);

console.log(JSON.stringify({ protocolVersion: PROTOCOL_VERSION, closeCode: CLOSE_PROTOCOL }));
