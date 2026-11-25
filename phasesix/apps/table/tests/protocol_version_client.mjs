// The protocol version: the socket client names it and stops for good when the server speaks
// another one, and only then. The page then reloads once, without a loop, not in the middle of
// typing or a drag, and never onto a page that does not answer.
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
  location: { protocol: "https:", host: "example.test", href: "https://example.test/table/5/" },
};
// The page itself, as the check before a reload fetches it: a status, "offline" or "hang".
let pageStatus = 200;
const pageRequests = [];
globalThis.fetch = (url, init = {}) => {
  pageRequests.push({ url, cache: init.cache, credentials: init.credentials });
  if (pageStatus === "offline") return Promise.reject(new TypeError("network error"));
  if (pageStatus === "hang") {
    return new Promise((_resolve, reject) => init.signal.addEventListener("abort", () => reject(new Error("aborted"))));
  }
  return Promise.resolve({ ok: pageStatus >= 200 && pageStatus < 300, status: pageStatus });
};
/** Let the promises of a check run. */
const settle = () => new Promise((resolve) => setImmediate(resolve));
const warnings = [];
console.warn = (...args) => warnings.push(args);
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
  assert.deepEqual(seen.protocol, [{ matches: true, lost: false }]);
  assert.deepEqual(seen.messages, ["state"]);
}

// A lost or refused connection is no version change, with or without a `protocol` message
// before: the server restarting (1012, 1001), an error behind the proxy (1011), a failed
// handshake (1006) or a close code nobody knows. It reconnects as ever.
for (const greeted of [true, false]) {
  for (const code of [1006, 1011, 1012, 1001, 4999, undefined]) {
    timers.clear();
    const { sync, seen, socket } = client();
    if (greeted) socket.receive({ type: "protocol", version: PROTOCOL_VERSION });
    socket.end(code);
    assert.equal(seen.status.at(-1), "closed", `close ${code}`);
    assert.equal(sync.outdated, false);
    assert.deepEqual(seen.protocol.filter((payload) => !payload.matches), []);
    assert.equal(timers.size, 1, "a reconnect is scheduled");
  }
}
timers.clear();

// A `protocol` message that names no whole number says nothing about versions: ignored.
for (const version of [undefined, null, String(PROTOCOL_VERSION + 1), PROTOCOL_VERSION + 0.5, { version: 2 }, [2], true, NaN]) {
  const { sync, seen, socket } = client();
  const before = warnings.length;
  socket.receive(version === undefined ? { type: "protocol" } : { type: "protocol", version });
  assert.equal(sync.outdated, false);
  assert.deepEqual(seen.protocol, []);
  assert.notEqual(seen.status.at(-1), "outdated");
  assert.equal(socket.closed, false);
  assert.equal(warnings.length, before + 1);
  // The connection goes on.
  socket.receive(STATE);
  assert.deepEqual(seen.messages, ["state"]);
}
// (Each state started that client's heartbeat.)
timers.clear();

// Another version, older or newer: told once, nothing more is applied, no reconnect.
for (const version of [PROTOCOL_VERSION + 1, PROTOCOL_VERSION - 1]) {
  const { sync, seen, socket } = client();
  socket.receive({ type: "protocol", version });
  assert.deepEqual(seen.protocol, [{ matches: false, lost: false }]);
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
  assert.equal(seen.protocol.length, 1, "told once");
}

// The server's close code alone says the same (the message was lost).
{
  const { seen, socket } = client();
  socket.end(CLOSE_PROTOCOL);
  assert.deepEqual(seen.protocol, [{ matches: false, lost: false }]);
  assert.equal(seen.status.at(-1), "outdated");
  assert.equal(timers.size, 0);
}

// Changes that waited for the connection are lost with a server of another version, and said so;
// nothing stays queued, and a read-only sync (the table's answer to "outdated") queues no more.
{
  const { sync, seen, socket } = client();
  socket.receive({ type: "protocol", version: PROTOCOL_VERSION });
  socket.end(1012);
  timers.clear();
  let queuedEvents = 0;
  sync.on("queued", () => queuedEvents++);
  sync.update("a", { x: 1 });
  sync.delete("b");
  assert.equal(sync.queuedCount, 2);
  sync.connect();
  sockets.at(-1).receive({ type: "protocol", version: PROTOCOL_VERSION + 1 });
  assert.deepEqual(seen.protocol.at(-1), { matches: false, lost: true });
  assert.equal(sync.queuedCount, 0);
  sync.setReadOnly(true);
  queuedEvents = 0;
  sync.update("a", { x: 2 });
  sync.delete("c");
  sync.create("note", {});
  assert.deepEqual([sync.queuedCount, queuedEvents], [0, 0], "no change waits for a reconnect that never comes");
  // (The dropped create still waits for its answer's timeout.)
  timers.clear();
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
/** `random`: the source that spreads the retry pauses; 0.5 leaves them as they are written. */
function page(storage, random = () => 0.5) {
  const root = new Element("div");
  const state = { reloads: 0 };
  const reload = new ProtocolReload({ root, storage, now: () => clock, random, reload: () => { state.reloads += 1; } });
  const text = () => root.all().filter((element) => element.tagName === "P").map((element) => element.textContent).join("|");
  const button = () => root.all().find((element) => element.tagName === "BUTTON") || null;
  return { reload, state, root, text, button };
}
const attempts = (storage) => JSON.parse(storage.getItem("table.protocolReload") || "null")?.attempts ?? 0;
const NOTHING = "Nothing can be changed here until it has reloaded.";
const RETRY = "It tries again on its own in a while.";
const RELOADING = "The table was updated. This page reloads now.";
const STALE = `The table was updated, but this page still has the old version. ${NOTHING}`;
const UNREACHABLE = `The table was updated, but the page cannot be loaded right now. ${NOTHING}`;
const LOST = "Changes made while the connection was down were not saved.";

// First mismatch, the page answers: a notice, and the page reloads at once.
pageStatus = 200;
let storage = tabStorage();
let first = page(storage);
first.reload.mismatched();
assert.equal(first.text(), RELOADING);
assert.equal(first.button(), null);
assert.equal(first.state.reloads, 0, "not before the page has answered");
await settle();
assert.equal(first.state.reloads, 1);
assert.deepEqual(pageRequests.at(-1), { url: "https://example.test/table/5/", cache: "no-store", credentials: "same-origin" });
assert.equal(attempts(storage), 1);
first.reload.mismatched();
await settle();
assert.equal(first.state.reloads, 1, "one page reloads once");

// The reload did not help: no second reload at once, a button, and a retry after a pause.
let second = page(storage);
second.reload.mismatched();
await settle();
assert.equal(second.state.reloads, 0, "no reload loop");
assert.equal(second.text(), `${STALE} ${RETRY}`);
assert.ok(second.button());
advance(14000);
await settle();
assert.equal(second.state.reloads, 0);
advance(1000);
await settle();
assert.equal(second.state.reloads, 1, "it tries again after 15 s");
// And then with a longer pause.
let third = page(storage);
third.reload.mismatched();
advance(59000);
await settle();
assert.equal(third.state.reloads, 0);
advance(1000);
await settle();
assert.equal(third.state.reloads, 1, "then after a minute");
// The pauses stop growing at the last one.
storage.setItem("table.protocolReload", JSON.stringify({ attempts: 9, at: clock }));
let late = page(storage);
late.reload.mismatched();
advance(15 * 60000 - 1000);
await settle();
assert.equal(late.state.reloads, 0);
advance(1000);
await settle();
assert.equal(late.state.reloads, 1);
timers.clear();

// The pauses are spread by a quarter either way, so the tabs of a table don't all ask at once:
// the same 15 s pause is 11.25 s for one tab and nearly 18.75 s for another.
for (const [random, pause] of [[0, 11250], [0.5, 15000], [0.9999, 18749]]) {
  const spreadStorage = tabStorage();
  spreadStorage.setItem("table.protocolReload", JSON.stringify({ attempts: 1, at: clock }));
  const spread = page(spreadStorage, () => random);
  spread.reload.mismatched();
  await settle();
  const [timer] = [...timers.values()];
  assert.equal(timers.size, 1);
  assert.equal(timer.delay, pause, `random ${random}`);
  advance(pause - 1);
  await settle();
  assert.equal(spread.state.reloads, 0);
  advance(1);
  await settle();
  assert.equal(spread.state.reloads, 1);
  timers.clear();
}
// The longest pause is spread too, and the page's own source is Math.random.
{
  const spreadStorage = tabStorage();
  spreadStorage.setItem("table.protocolReload", JSON.stringify({ attempts: 9, at: clock }));
  const spread = page(spreadStorage, () => 0);
  spread.reload.mismatched();
  await settle();
  assert.equal([...timers.values()][0].delay, 15 * 60000 * 0.75);
  timers.clear();
  const own = new ProtocolReload({ root: new Element("div"), storage: tabStorage(), now: () => clock });
  assert.equal(own.random, Math.random);
  const delays = new Set();
  for (let run = 0; run < 20; run++) { own._retryLater(1); const delay = [...timers.values()].at(-1).delay; assert.ok(delay >= 11250 && delay <= 18750, String(delay)); delays.add(delay); }
  assert.ok(delays.size > 1, "the page's pauses differ from try to try");
  timers.clear();
}

// The button reloads now.
let asked = page(storage);
asked.reload.mismatched();
asked.button().listeners.click();
await settle();
assert.equal(asked.state.reloads, 1);
advance(60 * 60000);
await settle();
assert.equal(asked.state.reloads, 1, "the pending retry is gone with the button's reload");

// The matching version forgets the reloads: the next mismatch is a first one again.
page(storage).reload.matched();
assert.equal(storage.values.size, 0);
let fresh = page(storage);
fresh.reload.mismatched();
await settle();
assert.equal(fresh.state.reloads, 1);
// So does a note from long ago (another visit in this tab).
advance(31 * 60000);
let later = page(storage);
later.reload.mismatched();
await settle();
assert.equal(later.state.reloads, 1);

// The page does not answer (the web processes restart): no reload, whatever the error, and no
// note of a reload that never happened. It says so and asks again after the growing pauses.
for (const status of [500, 502, 503, 404, "offline"]) {
  pageStatus = status;
  storage = tabStorage();
  const down = page(storage);
  const requests = pageRequests.length;
  down.reload.mismatched();
  await settle();
  assert.equal(down.state.reloads, 0, `no reload onto ${status}`);
  assert.equal(pageRequests.length, requests + 1);
  assert.equal(attempts(storage), 0, "nothing was reloaded, nothing is noted");
  assert.equal(down.text(), `${UNREACHABLE} ${RETRY}`);
  // The button goes through the same check, and the notice stays.
  down.button().listeners.click();
  await settle();
  assert.equal(down.state.reloads, 0);
  assert.equal(down.text(), `${UNREACHABLE} ${RETRY}`);
  timers.clear();
}
// The retries: 15 s after the first failed check, a minute after the second, then the page is
// back and the reload happens, noted once as the first.
pageStatus = 502;
storage = tabStorage();
let waiting = page(storage);
waiting.reload.mismatched();
await settle();
advance(15000);
await settle();
assert.deepEqual([waiting.state.reloads, waiting.reload.failures], [0, 2]);
advance(59000);
await settle();
assert.equal(waiting.reload.failures, 2, "the second pause is a minute");
pageStatus = 200;
advance(1000);
await settle();
assert.equal(waiting.state.reloads, 1);
assert.equal(attempts(storage), 1);
assert.equal(timers.size, 0);
// A page that does not answer in time counts as down too.
pageStatus = "hang";
storage = tabStorage();
let slow = page(storage);
slow.reload.mismatched();
await settle();
assert.equal(slow.text(), RELOADING);
advance(10000);
await settle();
assert.equal(slow.state.reloads, 0);
assert.equal(slow.text(), `${UNREACHABLE} ${RETRY}`);
timers.clear();
pageStatus = 200;

// Lost changes are named in every notice.
storage = tabStorage();
let lossy = page(storage);
lossy.reload.mismatched(true);
assert.equal(lossy.text(), `${RELOADING} ${LOST}`);
await settle();

// Typing: the reload waits until the text field is left ...
storage = tabStorage();
let typing = page(storage);
document.activeElement = { tagName: "TEXTAREA" };
typing.reload.mismatched();
assert.equal(typing.text(), RELOADING);
advance(1000);
await settle();
assert.equal(typing.state.reloads, 0, "not while the user types");
document.activeElement = { tagName: "BODY" };
advance(250);
await settle();
assert.equal(typing.state.reloads, 1);
// ... a few seconds at most.
storage = tabStorage();
let stuck = page(storage);
document.activeElement = { tagName: "DIV", isContentEditable: true };
stuck.reload.mismatched();
advance(4500);
await settle();
assert.equal(stuck.state.reloads, 0);
advance(750);
await settle();
assert.equal(stuck.state.reloads, 1, "after five seconds it reloads anyway");
// A checkbox is no text; a held pointer is a drag.
document.activeElement = { tagName: "INPUT", type: "checkbox" };
storage = tabStorage();
let dragging = page(storage);
windowListeners.pointerdown({ pointerId: 3 });
dragging.reload.mismatched();
advance(500);
await settle();
assert.equal(dragging.state.reloads, 0, "not during a drag");
windowListeners.pointerup({ pointerId: 3 });
advance(250);
await settle();
assert.equal(dragging.state.reloads, 1);
document.activeElement = null;

// Without a working sessionStorage it cannot know about earlier reloads: it never reloads on its
// own, the button does, if the page answers.
const broken = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() { throw new Error("denied"); } };
for (const unusable of [null, broken]) {
  const blind = page(unusable);
  blind.reload.matched();
  blind.reload.mismatched();
  advance(60 * 60000);
  await settle();
  assert.equal(blind.state.reloads, 0);
  assert.equal(blind.text(), STALE);
  pageStatus = 503;
  blind.button().listeners.click();
  await settle();
  assert.equal(blind.state.reloads, 0);
  assert.equal(blind.text(), UNREACHABLE, "no retry is promised without a memory of reloads");
  assert.equal(timers.size, 0);
  pageStatus = 200;
  blind.button().listeners.click();
  await settle();
  assert.equal(blind.state.reloads, 1);
}
// A storage that reads but cannot write (full): the same.
const full = { getItem: () => null, setItem() { throw new Error("quota"); }, removeItem() {} };
const unsaved = page(full);
unsaved.reload.mismatched();
await settle();
assert.equal(unsaved.state.reloads, 0);
assert.equal(unsaved.text(), STALE);
assert.ok(unsaved.button());

// A sync's events drive it.
storage = tabStorage();
const wired = page(storage);
const { socket: wiredSocket, sync: wiredSync } = client();
wired.reload.watch(wiredSync);
wiredSocket.receive({ type: "protocol", version: PROTOCOL_VERSION + 1 });
await settle();
assert.equal(wired.state.reloads, 1);

console.log(JSON.stringify({ protocolVersion: PROTOCOL_VERSION, closeCode: CLOSE_PROTOCOL }));
