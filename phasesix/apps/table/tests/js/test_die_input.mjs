// The dice keys' logic (dieInput.js): digits typed over a die and the pace of sets and rolls under the
// server's limit.
import assert from "node:assert/strict";
import test from "node:test";

import { DieDigits, dieDigit, DiePacer } from "../../static/table/js/dieInput.js";

/** Fake timers: `run()` fires what is due by `at` ms. */
function clock() {
  let now = 0;
  /** @type {{at: number, fn: () => void, id: number}[]} */
  let timers = [];
  let next = 1;
  return {
    now: () => now,
    timers: {
      set: (fn, ms) => {
        timers.push({ at: now + ms, fn, id: next });
        return next++;
      },
      clear: (id) => {
        timers = timers.filter((timer) => timer.id !== id);
      },
    },
    run(ms) {
      const end = now + ms;
      for (;;) {
        timers.sort((a, b) => a.at - b.at);
        const due = timers[0];
        if (!due || due.at > end) break;
        timers.shift();
        now = due.at;
        due.fn();
      }
      now = end;
    },
  };
}

/**
 * Keys typed over one die, with pauses: "1", "7" types together, "1 _" waits out the window.
 * Each case: sides, keys, the values set (in order).
 */
const CASES = [
  [6, "1", [1]],
  [6, "6", [6]],
  [6, "7", []],
  [6, "0", []],
  [6, "1 2", [1, 2]],
  [4, "4", [4]],
  [4, "5", []],
  [8, "8", [8]],
  [8, "0", []],
  [10, "1 _", [1]],
  [10, "1 0", [10]],
  [10, "0", [10]],
  [10, "9", [9]],
  [10, "1 5", [5]],
  [12, "1 _", [1]],
  [12, "1 2", [12]],
  [12, "1 1", [11]],
  [12, "1 3", [3]],
  [12, "2", [2]],
  [12, "0", []],
  [20, "3", [3]],
  [20, "9", [9]],
  [20, "1 _", [1]],
  [20, "1 9", [19]],
  [20, "2 _", [2]],
  [20, "2 0", [20]],
  [20, "2 5", [5]],
  [20, "2 1 _", [1]],
  [20, "0", []],
  [20, "1 _ 7", [1, 7]],
];

test("digits over a die set its value, waiting for a second digit only where it can still count", () => {
  for (const [sides, keys, expected] of CASES) {
    const time = clock();
    /** @type {number[]} */
    const set = [];
    /** @type {(string | null)[]} */
    const shown = [];
    const digits = new DieDigits({ set: (_id, value) => set.push(value), show: (_id, digit) => shown.push(digit), timers: time.timers });
    for (const key of keys.split(" ")) {
      if (key === "_") time.run(700);
      else {
        digits.press("die", sides, key);
        time.run(100);
      }
    }
    time.run(700);
    assert.deepEqual(set, expected, `d${sides}: ${keys}`);
    // Every digit shown while it waited is taken down again.
    assert.equal(shown.filter((digit) => digit !== null).length, shown.filter((digit) => digit === null).length, `d${sides}: ${keys}`);
  }
});

test("a waiting digit is set when the mouse leaves or another die gets a key, and dropped on demand", () => {
  const time = clock();
  /** @type {string[]} */
  const set = [];
  const digits = new DieDigits({ set: (id, value) => set.push(`${id}=${value}`), show: () => {}, timers: time.timers });
  digits.press("a", 20, "1");
  digits.leave("a");
  assert.deepEqual(set, [], "still over the same die");
  digits.leave(null);
  assert.deepEqual(set, ["a=1"]);
  digits.press("a", 20, "2");
  digits.press("b", 20, "5");
  assert.deepEqual(set, ["a=1", "a=2", "b=5"]);
  digits.press("b", 12, "1");
  digits.drop();
  time.run(1000);
  assert.deepEqual(set, ["a=1", "a=2", "b=5"]);
  // The single-digit rule as a function.
  assert.deepEqual(dieDigit(20, null, "1"), { value: null, pending: "1" });
  assert.deepEqual(dieDigit(20, "1", "4"), { value: 14, pending: null });
});

test("sets and rolls stay under the server's limit: the rest waits, one request per die", () => {
  const time = clock();
  /** @type {string[]} */
  const sent = [];
  /** @type {number[]} */
  const at = [];
  const pacer = new DiePacer({
    send: (id, action, value) => {
      sent.push(`${id}:${action}${value ?? ""}`);
      at.push(time.now());
      return true;
    },
    limit: 5,
    windowMs: 2000,
    now: time.now,
    timers: time.timers,
  });
  // A selection of eight dice rolled at once: five now, three as the slots free.
  for (let die = 1; die <= 8; die++) pacer.request(`d${die}`, "roll");
  assert.equal(sent.length, 5);
  assert.equal(pacer.waiting, 3);
  time.run(5000);
  assert.equal(sent.length, 8);
  for (let index = 5; index < at.length; index++) assert.ok(at[index] - at[index - 5] >= 2000, "never more than five in a window");
  // A die whose requests pile up keeps only the newest: the last value of a spinning field.
  for (let die = 1; die <= 5; die++) pacer.request(`x${die}`, "roll");
  for (const value of [3, 4, 5, 6]) pacer.request("field", "set", value);
  pacer.request("held", "roll");
  pacer.request("held", "roll");
  time.run(5000);
  assert.deepEqual(sent.slice(13), ["field:set6", "held:roll"]);
  // A refusal the server still sends: that request goes out once more when a slot frees, a
  // second refusal of it does not.
  time.run(5000);
  pacer.request("late", "set", 4);
  assert.equal(sent.filter((request) => request === "late:set4").length, 1);
  assert.equal(pacer.refused("late"), true);
  time.run(5000);
  assert.equal(sent.filter((request) => request === "late:set4").length, 2, "sent once more");
  assert.equal(pacer.refused("late"), false);
  assert.equal(pacer.refused("never-sent"), false);
  // The connection goes: what waits is given up, and said once.
  /** @type {number[]} */
  const dropped = [];
  const busy = new DiePacer({ send: () => true, onDropped: (count) => dropped.push(count), limit: 1, windowMs: 2000, now: time.now, timers: time.timers });
  for (const id of ["a", "b", "c"]) busy.request(id, "roll");
  busy.drop();
  busy.drop();
  assert.deepEqual([busy.waiting, dropped], [0, [2]]);
  // Offline: nothing goes out and the caller hears so.
  const offline = new DiePacer({ send: () => false, now: time.now, timers: time.timers });
  assert.equal(offline.request("a", "roll"), false);
});
