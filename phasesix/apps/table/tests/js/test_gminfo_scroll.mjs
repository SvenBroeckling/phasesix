// Where a GM info card was left scrolled (gmInfoScroll.js): per table and object, for the session,
// capped, and the table still works without storage.
import assert from "node:assert/strict";
import test from "node:test";

import { RESTORE_MS, SCROLL_CAP, SCROLL_KEY, ScrollMemory, ScrollRestore } from "../../static/table/js/gmInfoScroll.js";

/** sessionStorage as a Map; `fail` makes every call throw like a switched-off storage. */
function fakeStorage({ fail = false, full = false } = {}) {
  const data = new Map();
  const check = () => {
    if (fail) throw new Error("SecurityError");
  };
  return {
    data,
    getItem: (key) => (check(), data.has(key) ? data.get(key) : null),
    setItem: (key, value) => {
      check();
      if (full) throw new Error("QuotaExceededError");
      data.set(key, String(value));
    },
    removeItem: (key) => (check(), data.delete(key)),
  };
}

test("positions are kept per table and object, and a new page of the same session reads them", () => {
  const storage = fakeStorage();
  const memory = new ScrollMemory(storage);
  memory.set(1, "note-a", 1204.4);
  memory.set(1, "note-b", 300);
  memory.set(2, "note-a", 80);
  assert.equal(memory.get(1, "note-a"), 1204);
  assert.equal(memory.get(1, "note-b"), 300);
  assert.equal(memory.get(2, "note-a"), 80, "the same object id on another table is its own");
  assert.equal(memory.get(1, "note-c"), 0, "nothing remembered: the top");
  // A reload: a new memory reads the stored entry.
  const again = new ScrollMemory(storage);
  assert.equal(again.get(1, "note-a"), 1204);
  assert.deepEqual(JSON.parse(storage.data.get(SCROLL_KEY)), [["1:note-a", 1204], ["1:note-b", 300], ["2:note-a", 80]]);
  // Scrolled back to the top: the entry goes.
  again.set(1, "note-b", 0);
  assert.equal(new ScrollMemory(storage).get(1, "note-b"), 0);
  assert.equal(JSON.parse(storage.data.get(SCROLL_KEY)).length, 2);
});

test("at most SCROLL_CAP positions stay: the least recently scrolled go first", () => {
  const storage = fakeStorage();
  const memory = new ScrollMemory(storage);
  for (let index = 0; index < SCROLL_CAP; index++) memory.set(7, `note-${index}`, 100 + index);
  memory.set(7, "note-0", 500); // scrolled again: the most recent now
  memory.set(7, "new", 50);
  const stored = JSON.parse(storage.data.get(SCROLL_KEY));
  assert.equal(stored.length, SCROLL_CAP);
  assert.equal(memory.get(7, "note-1"), 0, "the oldest went");
  assert.equal(memory.get(7, "note-0"), 500);
  assert.equal(memory.get(7, "new"), 50);
  assert.deepEqual(stored.at(-1), ["7:new", 50]);
  // A stored list longer than the cap (an older client) is cut when read.
  storage.data.set(SCROLL_KEY, JSON.stringify(Array.from({ length: SCROLL_CAP + 20 }, (_, index) => [`7:x${index}`, index + 1])));
  assert.equal(new ScrollMemory(storage).entries.size, SCROLL_CAP);
});

test("without storage, with a full one or with garbage stored, positions hold for the page", () => {
  for (const storage of [fakeStorage({ fail: true }), fakeStorage({ full: true }), null]) {
    const memory = new ScrollMemory(storage);
    assert.doesNotThrow(() => memory.set(1, "note", 420));
    assert.equal(memory.get(1, "note"), 420);
  }
  const garbage = fakeStorage();
  for (const value of ["{not json", "42", JSON.stringify([["1:a", "x"], ["1:b", -5], [3, 10], ["1:c", 30]])]) {
    garbage.data.set(SCROLL_KEY, value);
    const memory = new ScrollMemory(garbage);
    assert.equal(memory.get(1, "a"), 0);
    assert.equal(memory.get(1, "c"), value.includes("1:c") ? 30 : 0);
  }
  // In a browser whose sessionStorage getter throws, the default storage is none.
  const saved = globalThis.window;
  globalThis.window = Object.defineProperty({}, "sessionStorage", { get() { throw new Error("SecurityError"); } });
  try {
    const memory = new ScrollMemory();
    assert.equal(memory.storage, null);
    memory.set(1, "note", 10);
    assert.equal(memory.get(1, "note"), 10);
  } finally {
    globalThis.window = saved;
  }
});

/** A scrolling text: the browser clamps scrollTop to its length. */
function fakeText(length) {
  let top = 0;
  return {
    length,
    get scrollTop() {
      return top;
    },
    set scrollTop(value) {
      top = Math.max(0, Math.min(value, this.length));
    },
  };
}

test("a reopened text lands at its position, clamped while it is short, and again once it grew", () => {
  const text = fakeText(400); // images not loaded yet
  const restore = new ScrollRestore(text, 1200, 0);
  assert.equal(text.scrollTop, 400, "clamped to the text's length");
  assert.equal(restore.active, true);
  text.length = 2000; // an image loaded
  restore.grew(150);
  assert.equal(text.scrollTop, 1200);
  // A text that got shorter for good (edited): its end.
  const shorter = fakeText(700);
  new ScrollRestore(shorter, 1200, 0);
  assert.equal(shorter.scrollTop, 700);
  // Nothing remembered: the top, and nothing to restore.
  const fresh = fakeText(2000);
  assert.equal(new ScrollRestore(fresh, 0, 0).active, false);
  assert.equal(fresh.scrollTop, 0);
});

test("the user's own scroll is never undone, and restoring ends after RESTORE_MS", () => {
  const text = fakeText(400);
  const restore = new ScrollRestore(text, 1200, 0);
  restore.user();
  text.scrollTop = 100;
  text.length = 2000;
  restore.grew(100);
  assert.equal(text.scrollTop, 100, "the user scrolled: no jump");
  assert.equal(restore.active, false);
  const late = fakeText(400);
  const slow = new ScrollRestore(late, 1200, 0);
  late.length = 2000;
  slow.grew(RESTORE_MS + 1);
  assert.equal(late.scrollTop, 400, "a size change after the restore time moves nothing");
  assert.equal(slow.active, false);
});
