// Escape on the table closes one thing at a time, the most transient first, and the GM info card
// (which no press on the table closes any more) last (Table._onEscape, GmInfos.closeByEscape).
import assert from "node:assert/strict";
import test from "node:test";

import { fakeTable } from "./fakes.mjs";

globalThis.window ??= /** @type {any} */ ({ addEventListener() {}, setTimeout, clearTimeout });
globalThis.HTMLElement ??= class {};
const { GmInfos } = await import("../../static/table/js/GmInfos.js");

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
