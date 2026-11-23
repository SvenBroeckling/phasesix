// The second press of a double click that started on the table (pressGuard.js): when chrome such
// as the Inspector opened under the pointer after the first press, that second press is the table's
// double click, never a click on the chrome. Table._guardChrome wires it to the window.
import assert from "node:assert/strict";
import test from "node:test";

import {
  DOUBLE_CLICK_DISTANCE, DOUBLE_CLICK_MS, DOUBLE_TAP_DISTANCE, DOUBLE_TAP_MS, PressGuard,
} from "../../static/table/js/pressGuard.js";

const mouse = (x, y, at) => ({ x, y, at, touch: false });
const finger = (x, y, at) => ({ x, y, at, touch: true });

test("a second press at the spot within the double-click time is the table's", () => {
  const guard = new PressGuard();
  guard.tablePress(mouse(1236, 163, 1000), { objectId: "token" });
  assert.deepEqual(guard.echo(mouse(1236, 163, 1130)), { objectId: "token" });
  // Only once: a third press is a click on the chrome again.
  assert.equal(guard.echo(mouse(1236, 163, 1200)), null);
});

test("a deliberate click elsewhere or later reaches the chrome", () => {
  const guard = new PressGuard();
  guard.tablePress(mouse(1236, 163, 1000), { objectId: "token" });
  assert.equal(guard.echo(mouse(1236 + DOUBLE_CLICK_DISTANCE + 1, 163, 1100)), null, "another spot");
  assert.equal(guard.echo(mouse(1236, 163, 1000 + DOUBLE_CLICK_MS + 1)), null, "after the double-click time");
  assert.equal(guard.echo(mouse(1236, 163, 999)), null, "a press before the table's is none of its");
  guard.tablePress(mouse(1236, 163, 2000), { objectId: "token" });
  guard.forget();
  assert.equal(guard.echo(mouse(1236, 163, 2100)), null, "a forgotten press has no double click");
});

test("a finger may land further off, but has less time; mouse and finger never pair", () => {
  const guard = new PressGuard();
  guard.tablePress(finger(200, 700, 0), { objectId: "token" });
  assert.equal(guard.echo(mouse(200, 700, 100)), null);
  guard.tablePress(finger(200, 700, 0), { objectId: "token" });
  assert.deepEqual(guard.echo(finger(200 + DOUBLE_TAP_DISTANCE - 1, 700, DOUBLE_TAP_MS)), { objectId: "token" });
  guard.tablePress(finger(200, 700, 0), { objectId: "token" });
  assert.equal(guard.echo(finger(200, 700, DOUBLE_TAP_MS + 1)), null);
});

test("nothing pressed on the table: no press is guarded", () => {
  assert.equal(new PressGuard().echo(mouse(0, 0, 0)), null);
});
