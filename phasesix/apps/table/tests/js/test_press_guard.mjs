// The further presses of a double click that started on the table (pressGuard.js): when chrome
// such as the Inspector opened under the pointer after the first press, they are the table's,
// never a click on the chrome. Table._guardChrome wires the guard to the window.
import assert from "node:assert/strict";
import test from "node:test";

import {
  COUNTED_CLICK_MS, DOUBLE_CLICK_DISTANCE, DOUBLE_CLICK_MS, DOUBLE_TAP_DISTANCE, DOUBLE_TAP_MS, PressGuard,
} from "../../static/table/js/pressGuard.js";

const mouse = (x, y, at, count) => ({ x, y, at, touch: false, count });
const finger = (x, y, at) => ({ x, y, at, touch: true });

test("the second press at the spot within the double-click time is the table's double click", () => {
  const guard = new PressGuard();
  guard.tablePress(mouse(1228, 163, 1000), { objectId: "token" });
  assert.deepEqual(guard.echo(mouse(1228, 163, 1130)), { value: { objectId: "token" }, act: true });
});

test("the guard re-arms at a guarded press: a third click is swallowed, not a second double click", () => {
  const guard = new PressGuard();
  guard.tablePress(mouse(1228, 163, 0), { objectId: "prop" });
  assert.equal(guard.echo(mouse(1228, 163, 120)).act, true);
  // Within the double-click time of the second press, not of the first.
  assert.deepEqual(guard.echo(mouse(1229, 163, 240 + DOUBLE_CLICK_MS - 130)), { value: { objectId: "prop" }, act: false });
  assert.equal(guard.echo(mouse(1229, 163, 2000)), null, "a click long after is a click again");
  // A guarded press held long: the guard counts from its release.
  guard.tablePress(mouse(1228, 163, 0), { objectId: "prop" });
  assert.equal(guard.echo(mouse(1228, 163, 130)).act, true);
  guard.startSwallow(1);
  guard.swallows("pointerup", 1, 1400);
  assert.deepEqual(guard.echo(mouse(1228, 163, 1500)), { value: { objectId: "prop" }, act: false });
});

test("a deliberate click elsewhere, later, or after the pointer left is the chrome's", () => {
  const guard = new PressGuard();
  guard.tablePress(mouse(1228, 163, 1000), { objectId: "token" });
  assert.equal(guard.echo(mouse(1228, 163 + 30, 1150)), null, "another control");
  assert.equal(guard.echo(mouse(1228 + DOUBLE_CLICK_DISTANCE + 1, 163, 1100)), null);
  assert.equal(guard.echo(mouse(1228, 163, 1000 + DOUBLE_CLICK_MS + 1)), null, "after the double-click time");
  assert.equal(guard.echo(mouse(1228, 163, 999)), null, "a press before the table's is none of its");
  guard.tablePress(mouse(1228, 163, 2000), { objectId: "token" });
  guard.moved({ x: 1228 + DOUBLE_CLICK_DISTANCE + 1, y: 163, touch: false });
  assert.equal(guard.echo(mouse(1228, 163, 2100)), null, "the mouse went away in between");
  guard.tablePress(mouse(1228, 163, 3000), { objectId: "token" });
  guard.moved({ x: 1230, y: 164, touch: false });
  assert.equal(guard.echo(mouse(1228, 163, 3100)).act, true, "a jitter is no move");
  guard.tablePress(mouse(1228, 163, 4000), { objectId: "token" });
  guard.forget();
  assert.equal(guard.echo(mouse(1228, 163, 4100)), null, "a drag, ping or pinch has no double click");
});

test("a slow double click counts when the browser counts it, within limits", () => {
  const guard = new PressGuard();
  guard.tablePress(mouse(1228, 163, 0), { objectId: "token" });
  assert.equal(guard.echo(mouse(1228, 163, 800, 1)), null, "the browser saw no double click");
  assert.equal(guard.echo(mouse(1228, 163, 800, 2)).act, true);
  guard.tablePress(mouse(1228, 163, 0), { objectId: "token" });
  assert.equal(guard.echo(mouse(1228, 163, COUNTED_CLICK_MS + 1, 2)), null);
  // A deliberate double click on an Inspector field at that spot a moment later is the field's.
  assert.ok(COUNTED_CLICK_MS <= 1000);
});

test("a finger may land further off, but has less time; mouse and finger never pair", () => {
  const guard = new PressGuard();
  guard.tablePress(finger(200, 700, 0), { objectId: "token" });
  assert.equal(guard.echo(mouse(200, 700, 100)), null);
  assert.equal(guard.echo(finger(200 + DOUBLE_TAP_DISTANCE - 1, 700, DOUBLE_TAP_MS)).act, true);
  guard.tablePress(finger(200, 700, 0), { objectId: "token" });
  assert.equal(guard.echo(finger(200, 700, DOUBLE_TAP_MS + 1)), null);
  assert.equal(new PressGuard().echo(mouse(0, 0, 0)), null, "nothing pressed on the table");
});

test("a guarded press swallows its own events until the click after its release, however long it is held", () => {
  const guard = new PressGuard();
  guard.startSwallow(1);
  assert.equal(guard.swallows("mousedown", null), true);
  assert.equal(guard.swallows("contextmenu", null), true);
  assert.equal(guard.swallows("pointerup", 7), false, "another pointer");
  assert.equal(guard.swallows("click", null), false, "no click before its release");
  assert.equal(guard.swallows("pointerup", 1), true, "its release, whenever it comes");
  assert.equal(guard.swallows("mouseup", null), true);
  assert.equal(guard.swallows("click", null), true);
  assert.equal(guard.swallows("click", null), false, "one click only");
  assert.equal(guard.swallows("dblclick", null), true, "the double click right after it");
  assert.equal(guard.swallows("dblclick", null), false);
  assert.equal(guard.swallow, null);

  guard.startSwallow(1);
  assert.equal(guard.swallows("pointercancel", 1), true, "a cancelled press makes no click");
  assert.equal(guard.swallows("pointerdown", 1), false);
  assert.equal(guard.swallows("click", null), false, "a new press ends what was left");
});

// ---- The wiring (Table._guardChrome) with a window that records its listeners ----------------

const { fakeTable } = await import("./fakes.mjs");

class FakeNode {
  constructor(onTable) {
    this.onTable = onTable;
    this.isConnected = true;
    this.dispatched = [];
  }
  dispatchEvent(event) {
    this.dispatched.push(event.type);
    return true;
  }
}
globalThis.Node ??= FakeNode;
globalThis.MouseEvent ??= class {
  constructor(type, init) {
    Object.assign(this, init, { type });
  }
};

function wired() {
  const listeners = {};
  globalThis.window = { addEventListener: (type, listener) => (listeners[type] ??= []).push(listener) };
  const released = [];
  const transformed = [];
  const table = fakeTable({
    viewport: { contains: (node) => node.onTable },
    transformer: { release: (event) => transformed.push(event.type) },
  });
  const opened = [];
  table._doubleClickOn = (object) => opened.push(object);
  table._guardChrome((event) => released.push(event.type), (event) => released.push(event.type));
  const chrome = new FakeNode(false);
  /** Fire an event at the chrome; whether it was stopped. */
  const fire = (type, fields = {}) => {
    let stopped = false;
    const event = { type, target: chrome, button: 0, pointerId: 1, pointerType: "mouse", clientX: 1228, clientY: 163,
      // A mouse's click and double click count (`detail` >= 1); the keyboard's click is 0.
      timeStamp: 0, detail: type === "click" || type === "dblclick" ? 1 : 0, isTrusted: true,
      preventDefault() {}, stopPropagation() { stopped = true; }, ...fields };
    for (const listener of listeners[type] || []) listener(event);
    return stopped;
  };
  return { table, fire, released, transformed, opened, chrome, listeners };
}

test("the window wiring: a release on the chrome ends the table's press, the second press opens, nothing reaches the chrome", () => {
  const { table, fire, released, transformed } = wired();
  const token = new FakeNode(true);
  // The first press hit the table; its release lands on the Inspector that opened meanwhile.
  table.pressGuard.tablePress({ x: 1228, y: 163, at: 0, touch: false }, { objectId: "token", target: token });
  assert.equal(fire("pointerup", { timeStamp: 80 }), false);
  assert.deepEqual([released, transformed], [["pointerup"], ["pointerup"]]);
  // The second press: replayed on the token, and none of its events reach the chrome.
  assert.equal(fire("pointerdown", { timeStamp: 130 }), true);
  assert.deepEqual(token.dispatched, ["dblclick"]);
  assert.equal(fire("pointerup", { timeStamp: 1400 }), true, "held for more than a second");
  assert.equal(fire("mouseup", { timeStamp: 1400 }), true);
  assert.equal(fire("click", { timeStamp: 1401 }), true);
  assert.equal(fire("dblclick", { timeStamp: 1401 }), true);
  assert.equal(fire("dblclick", { timeStamp: 1401, isTrusted: false }), false, "the table's replay is not swallowed");
  // A third click right after: swallowed, no second replay.
  assert.equal(fire("pointerdown", { timeStamp: 1500 }), true);
  assert.equal(fire("pointerup", { timeStamp: 1520 }), true);
  assert.equal(fire("click", { timeStamp: 1520 }), true);
  assert.deepEqual(token.dispatched, ["dblclick"]);
  // A deliberate click on another control goes through.
  assert.equal(fire("pointerdown", { timeStamp: 1700, clientY: 193 }), false);
  assert.equal(fire("click", { timeStamp: 1720, clientY: 193 }), false);
});

test("the window wiring: a slow double click is caught by the browser's click count", () => {
  const { table, fire, opened, chrome } = wired();
  const token = new FakeNode(true);
  token.isConnected = false;
  table.pressGuard.tablePress({ x: 1228, y: 163, at: 0, touch: false }, { objectId: "token", target: token });
  assert.equal(fire("pointerdown", { timeStamp: 800 }), false, "past the double-click time");
  assert.equal(fire("mousedown", { timeStamp: 800, detail: 2 }), true, "but counted by the browser");
  assert.equal(opened.length, 1, "a target that left the table: the double click runs on the object");
  assert.equal(fire("pointerup", { timeStamp: 900 }), true);
  assert.equal(fire("click", { timeStamp: 900 }), true);
  assert.equal(chrome.dispatched.length, 0);
});

test("a click from the keyboard is never swallowed, and a key ends the wait for a release's click", () => {
  const guard = new PressGuard();
  guard.startSwallow(1);
  assert.equal(guard.swallows("pointerup", 1), true);
  // The release made no click (the pointer left, a drag): Enter on a button makes the next one.
  assert.equal(guard.swallows("click", null, 900, 0), false, "a keyboard click (detail 0)");
  assert.equal(guard.swallow?.stage, "released", "a mouse click may still follow");
  guard.keyPressed();
  assert.equal(guard.swallow, null, "a key press ends the wait");
  assert.equal(guard.swallows("click", null, 950, 1), false, "the next mouse click is a click again");
  // A press still held keeps its events, keys or not.
  guard.startSwallow(1);
  guard.keyPressed();
  assert.equal(guard.swallows("pointerup", 1), true);
  assert.equal(guard.swallows("click", null, 1000, 1), true, "its own click, from the mouse");
});

test("the window wiring: Enter after a release that made no click activates the focused button", () => {
  const { table, fire, listeners } = wired();
  const token = new FakeNode(true);
  table.pressGuard.tablePress({ x: 1228, y: 163, at: 0, touch: false }, { objectId: "token", target: token });
  assert.equal(fire("pointerdown", { timeStamp: 130 }), true);
  assert.equal(fire("pointerup", { timeStamp: 200 }), true);
  // No click came (the release left the button). Enter on a focused button: its keydown, then its click.
  assert.ok(listeners.keydown?.length, "the guard listens to keys");
  fire("keydown", { timeStamp: 3000 });
  assert.equal(fire("click", { timeStamp: 3001, detail: 0 }), false);
  assert.equal(table.pressGuard.swallow, null);
});

test("the window wiring: the GM info card that opened under a finger's double-tap gets nothing of its second tap", () => {
  const { table, fire, listeners } = wired();
  // The card lies on the table (its overlay), so its presses are the table's unless it is open.
  const card = new FakeNode(true);
  table.gmInfos = { card: { isOpen: true, element: { contains: (node) => node === card } } };
  const pin = new FakeNode(true);
  table.pressGuard.tablePress({ x: 236, y: 650, at: 0, touch: true }, { objectId: "pin", target: pin });
  const opened = [];
  table._doubleClickOn = (object) => opened.push(object);
  const tap = (type, fields) => {
    let stopped = false;
    const event = { type, target: card, button: 0, pointerId: 2, pointerType: "touch", clientX: 240, clientY: 655, timeStamp: 120,
      detail: type === "click" ? 1 : 0, isTrusted: true, preventDefault() {}, stopPropagation() { stopped = true; }, ...fields };
    for (const listener of listeners[type] || []) listener(event);
    return stopped;
  };
  assert.equal(tap("pointerdown"), true, "the second tap lands on the card: the table's double-tap");
  assert.deepEqual(pin.dispatched, ["dblclick"], "replayed on the pin: its form opens");
  assert.equal(tap("pointerup"), true);
  assert.equal(tap("click"), true, "no button of the card is clicked");
  // A deliberate tap on the card later is the card's.
  assert.equal(tap("pointerdown", { timeStamp: 900, pointerId: 3 }), false);
  // A closed card is no chrome: a press on the table is the table's own.
  table.gmInfos.card.isOpen = false;
  table.pressGuard.tablePress({ x: 236, y: 650, at: 1000, touch: true }, { objectId: "pin", target: pin });
  assert.equal(fire("pointerdown", { target: card, pointerType: "touch", clientX: 236, clientY: 650, timeStamp: 1100 }), false);
});
