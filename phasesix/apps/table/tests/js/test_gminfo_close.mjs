// Escape on the table closes one thing at a time, the most transient first, and the GM info card
// (which no press on the table closes any more) last (Table._onEscape, GmInfos.closeByEscape).
// With the focus on the card read beside the map, every other key is the table's, and Delete
// deletes nothing (GmInfoCard.keysPass, Table._keyOnTable).
import assert from "node:assert/strict";
import test from "node:test";

import { fakeTable } from "./fakes.mjs";

globalThis.window ??= /** @type {any} */ ({ addEventListener() {}, setTimeout, clearTimeout });
globalThis.HTMLElement ??= class {};
/** Just enough DOM: nodes with a parent chain and `closest` by a predicate. */
class FakeNode {
  constructor({ parent = null, matches = () => false, scrolls = false } = {}) {
    this.parentElement = parent;
    this.matches = matches;
    this.scrollHeight = scrolls ? 1000 : 10;
    this.clientHeight = 10;
  }
  closest(selector) {
    for (let node = this; node; node = node.parentElement) if (node.matches(selector)) return node;
    return null;
  }
}
globalThis.Node ??= FakeNode;
globalThis.Element ??= FakeNode;
globalThis.getComputedStyle ??= () => ({ overflowY: "auto" });
const { GmInfos } = await import("../../static/table/js/GmInfos.js");
const { GmInfoCard } = await import("../../static/table/js/GmInfoCard.js");

/**
 * A table with a GM info card, the tools of the Escape order and a log of what closed.
 * @param {{measuring?: boolean, ruler?: boolean, panel?: boolean, card?: "open" | "editing" | null}} [state]
 */
function escapeTable({ measuring = false, ruler = false, panel = false, card = "open" } = {}) {
  const closed = [];
  const gmInfos = {
    openId: card ? "pin" : null,
    card: { isOpen: !!card, editing: card === "editing" },
    close() {
      if (!this.card.isOpen) return false;
      closed.push("card");
      this.card.isOpen = false;
      this.openId = null;
      return true;
    },
  };
  gmInfos.closeByEscape = GmInfos.prototype.closeByEscape;
  const table = fakeTable({
    gmInfos,
    transformer: { isActive: false, cancel: () => closed.push("handle drag") },
    rulerTool: {
      get isMeasuring() { return measuring; },
      get active() { return ruler || measuring; },
      cancel: () => { closed.push("measurement"); measuring = false; },
    },
    mapPanel: { fitting: false, cancelFit: () => closed.push("fit") },
    characterPanel: { get isOpen() { return panel; }, close: () => { closed.push("panel"); panel = false; } },
    pathTool: { drawing: false, editing: false },
  });
  table.setRulerMode = (on) => {
    if (!on) closed.push("ruler");
    ruler = on;
  };
  table.selection.on("change", () => closed.push(`selection ${table.selection.size}`));
  /** One real Escape through the table's key handler; whether it took it. */
  const escape = (fields = {}) => {
    const event = { key: "Escape", code: "Escape", target: null, defaultPrevented: false, ...fields,
      preventDefault() { this.defaultPrevented = true; } };
    table._onKeyDown(/** @type {any} */ (event));
    return event.defaultPrevented;
  };
  return { table, closed, escape };
}

test("Escape closes one thing at a time: measurement, ruler, panel, selection, then the card", () => {
  const { table, closed, escape } = escapeTable({ measuring: true, ruler: true, panel: true });
  table.selection.set(["token"]);
  closed.length = 0;
  for (let press = 0; press < 5; press++) assert.equal(escape(), true, `press ${press + 1} is taken`);
  assert.deepEqual(closed, ["measurement", "ruler", "panel", "selection 0", "card"]);
  assert.equal(escape(), false, "nothing left: the Escape is not taken");
});

test("a selection of just the open pin came with the card: Escape closes the card first", () => {
  const { table, closed, escape } = escapeTable();
  table.selection.set(["pin"]);
  closed.length = 0;
  escape();
  assert.deepEqual(closed, ["card"], "the pin stays selected");
  escape();
  assert.deepEqual(closed, ["card", "selection 0"]);
});

test("the card's form keeps what was typed: Escape on the table deselects and leaves it", () => {
  const { table, closed, escape } = escapeTable({ card: "editing" });
  table.selection.set(["pin"]);
  closed.length = 0;
  escape();
  assert.deepEqual(closed, ["selection 0"]);
  assert.equal(escape(), false);
  assert.equal(table.gmInfos.card.isOpen, true);
});

test("an Escape a menu, picker, the panel or the card already took closes nothing on the table", () => {
  const { table, closed, escape } = escapeTable({ panel: true });
  table.selection.set(["token"]);
  closed.length = 0;
  escape({ defaultPrevented: true });
  assert.deepEqual(closed, []);
});

// ---- Keys with the focus on the card ----

/** The card on the viewport: the article (a dialog), its scrolling text, its × and a token. */
function cardDom() {
  const viewport = new FakeNode();
  const card = new FakeNode({ parent: viewport, matches: (selector) => selector.includes("[role='dialog']") });
  const text = new FakeNode({ parent: card, scrolls: true });
  const close = new FakeNode({ parent: card, matches: (selector) => selector.startsWith("button") });
  const inside = (node) => { for (let n = node; n; n = n.parentElement) if (n === card) return true; return false; };
  return { viewport, card, text, close, inside };
}

/** A key event at `target`; what stopped or prevented it. */
function keyEvent(key, target, fields = {}) {
  return { key, code: key.startsWith("Arrow") ? key : `Key${key.toUpperCase()}`, target, repeat: false, ctrlKey: false, metaKey: false,
    altKey: false, shiftKey: false, isComposing: false, defaultPrevented: false, stopped: false,
    preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; }, ...fields };
}

test("read beside the map, the card passes the table its keys: Escape stays its own, the form and buttons keep theirs", () => {
  const dom = cardDom();
  const closed = [];
  const card = Object.assign(Object.create(GmInfoCard.prototype), {
    element: { contains: dom.inside }, editing: false, actions: { close: () => closed.push("card") },
    _text: { clientHeight: 400, scrolled: 0, scrollBy({ top }) { this.scrolled += top; } }, _restoring: null,
  });
  for (const key of ["ArrowRight", "m", "r", "Delete", " "]) {
    for (const target of [dom.card, dom.text]) {
      const event = keyEvent(key, target);
      card._onKey(event);
      assert.equal(event.stopped, false, `${key} reaches the table`);
    }
  }
  const page = keyEvent("PageDown", dom.text);
  card._onKey(page);
  assert.deepEqual([page.defaultPrevented, card._text.scrolled], [true, 360], "PageDown scrolls the text");
  const onButton = keyEvent("m", dom.close);
  card._onKey(onButton);
  assert.equal(onButton.stopped, true, "a key on the card's button stays there");
  card.editing = true;
  const typed = keyEvent("m", dom.card);
  card._onKey(typed);
  assert.equal(typed.stopped, true, "with the form open nothing is the table's");
  card.editing = false;
  const escape = keyEvent("Escape", dom.text);
  card._onKey(escape);
  assert.deepEqual([closed, escape.stopped], [["card"], true], "Escape closes the card and nothing behind it");
});

test("with the focus on the card the arrows pan, M measures, and Delete deletes no selection", () => {
  const dom = cardDom();
  const panned = [];
  const ruler = [];
  let deleted = 0;
  const table = fakeTable({
    viewport: { contains: (node) => node === dom.viewport || dom.inside(node) },
    overlay: { contains: () => false },
    gmInfos: { openId: "pin", card: { element: { contains: dom.inside }, keysPass: (target) => dom.inside(target) && target !== dom.close } },
    pathTool: { drawing: false, editing: false },
    rulerTool: { active: false },
    diceKeys: { key: () => false },
  });
  table._setPanKey = (code, on) => panned.push([code, on]);
  table._setKeyPanFast = () => {};
  table.setRulerMode = (on) => ruler.push(on);
  table.deleteSelection = () => deleted++;
  // The card is a dialog and its text scrolls: neither holds the arrows back.
  const arrow = keyEvent("ArrowRight", dom.text);
  table._onKeyDown(arrow);
  assert.deepEqual(panned, [["ArrowRight", true]]);
  assert.equal(arrow.defaultPrevented, true);
  table._onKeyDown(keyEvent("m", dom.card));
  assert.deepEqual(ruler, [true]);
  for (const selected of [["pin"], ["token"]]) {
    table.selection.set(selected);
    for (const key of ["Delete", "Backspace"]) table._onKeyDown(keyEvent(key, dom.text, { code: key }));
  }
  assert.equal(deleted, 0, "neither its own pin nor a selected token");
  // On the map itself Delete still deletes.
  table._onKeyDown(keyEvent("Delete", dom.viewport, { code: "Delete" }));
  assert.equal(deleted, 1);
});
