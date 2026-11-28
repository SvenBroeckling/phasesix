// The builders the panels share (ui.js, storedFlag.js, i18n.js tOr, diceResult.js rollExploding):
// what used to differ between the panels' own copies is a parameter now, and behaves as each did.
import assert from "node:assert/strict";
import test from "node:test";

/** As much of an element as the builders touch. */
class FakeElement {
  constructor(tag) {
    this.tagName = tag;
    this.attributes = {};
    this.children = [];
    this.listeners = {};
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  append(...nodes) { this.children.push(...nodes); }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  get classList() { return { add: () => {} }; }
}
const storage = new Map();
globalThis.document = {
  activeElement: null,
  createElement: (tag) => new FakeElement(tag),
  createElementNS: (_ns, tag) => new FakeElement(tag),
  documentElement: { lang: "en" },
};
globalThis.window = {
  localStorage: {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: (key) => storage.delete(key),
  },
};

const { button, element, field, iconButton, initials, setValue } = await import("../../static/table/js/ui.js");
const { readStoredFlag, writeStoredFlag } = await import("../../static/table/js/storedFlag.js");
const { tOr } = await import("../../static/table/js/i18n.js");
const { rollExploding } = await import("../../static/table/js/diceResult.js");

test("elements get a class, text, a title and an accessible name only when one is given", () => {
  assert.equal("className" in element("p"), false);
  assert.deepEqual([element("p", "a b").className, element("p", "a", "").textContent], ["a b", ""]);
  assert.equal(field("Name", element("input"), "").className, "table-panel__field");
  assert.equal(field("Name", element("input"), "is-wide").className, "table-panel__field is-wide");

  let clicks = 0;
  const plain = button("Save", () => clicks++);
  plain.listeners.click();
  assert.deepEqual([plain.type, plain.textContent, "className" in plain, "title" in plain, plain.attributes, clicks], ["button", "Save", false, false, {}, 1]);
  const sign = button("×", () => {}, "close", "Close");
  assert.deepEqual([sign.className, sign.title, sign.attributes], ["close", "Close", { "aria-label": "Close" }]);
  const icon = iconButton("cross", "Close", () => {}, "table-hud__icon");
  assert.deepEqual([icon.className, icon.title, icon.attributes["aria-label"], icon.children.length], ["table-hud__icon", "Close", "Close", 1]);
});

test("initials take two words and fall back for an empty name", () => {
  assert.deepEqual(
    [initials("Sir Aldric of Vane"), initials("  mara "), initials(""), initials(null), initials("   "), initials("", "★"), initials("Wren", "★")],
    ["SA", "M", "?", "?", "?", "★", "W"],
  );
});

test("initials leave out the owner in brackets and characters before a word's first letter", () => {
  assert.deepEqual(
    [
      initials("Späher (Petra-Janine von Hochenstolzen)"),
      initials("Stadtauto (Tilda"),
      initials('Piotr "Vlad" Vladimsolov'),
      initials("(Unbekannt)"),
      initials("- 7th Legion"),
      initials("(…)"),
    ],
    ["S", "S", "PV", "U", "7L", "?"],
  );
});

test("a control the user is editing keeps its value, except a select where asked", () => {
  const control = { type: "text", value: "old" };
  setValue(control, 5);
  assert.equal(control.value, "5");
  document.activeElement = control;
  setValue(control, "new");
  setValue(control, "new", true);
  assert.equal(control.value, "5");
  const choice = { type: "select-one", value: "a" };
  document.activeElement = choice;
  setValue(choice, "b");
  assert.equal(choice.value, "a");
  setValue(choice, "b", true);
  assert.equal(choice.value, "b");
  document.activeElement = null;
});

test("a stored switch keeps only what differs from its default", () => {
  // On by default (cursor sharing, add hidden, GM infos shown): off is "0".
  assert.equal(readStoredFlag("on", true), true);
  writeStoredFlag("on", false, true);
  assert.deepEqual([storage.get("on"), readStoredFlag("on", true)], ["0", false]);
  writeStoredFlag("on", true, true);
  assert.deepEqual([storage.has("on"), readStoredFlag("on", true)], [false, true]);
  // Off by default (the Inspector's sheet): on is "1", and an old "0" still reads as off.
  assert.equal(readStoredFlag("off", false), false);
  writeStoredFlag("off", true, false);
  assert.deepEqual([storage.get("off"), readStoredFlag("off", false)], ["1", true]);
  storage.set("off", "0");
  assert.equal(readStoredFlag("off", false), false);
  // Without storage the default is read and writing does not throw.
  const { localStorage } = window;
  window.localStorage = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() { throw new Error("denied"); } };
  writeStoredFlag("on", false, true);
  assert.deepEqual([readStoredFlag("on", true), readStoredFlag("off", false)], [true, false]);
  window.localStorage = localStorage;
});

test("a label built from data falls back when the key has none", () => {
  assert.deepEqual([tOr("dice.skin.no-such-skin", "No such skin"), tOr("status.offline", "?")], ["No such skin", "Offline"]);
});

test("a 6 rolls again and adds up, highest die first", () => {
  const faces = [3, 6, 6, 2, 1];
  const random = Math.random;
  Math.random = () => (faces.shift() - 1) / 6 + 0.01;
  try {
    assert.deepEqual(rollExploding(3), [{ value: 14, chain: [6, 6, 2] }, { value: 3, chain: [3] }, { value: 1, chain: [1] }]);
  } finally {
    Math.random = random;
  }
});
