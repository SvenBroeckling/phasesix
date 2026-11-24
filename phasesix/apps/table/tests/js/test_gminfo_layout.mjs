import assert from "node:assert/strict";
import test from "node:test";

import { CARD_EDGE, CARD_GAP, CARD_HUD_ROOM, CARD_MIN_WIDTH, CARD_TOP, comesApart, groupPins, placeCard, sectionOf, zoomScale } from "../../static/table/js/gmInfoLayout.js";

/** A pin at a table point, seen at `scale` (the screen point is the table point times it). */
function pin(id, x, y, { section = false, scale = 1, reach } = {}) {
  return { id, section, anchor: { x, y }, at: { x: x * scale, y: y * scale }, reach };
}

const ids = (pins) => pins.map((p) => p.id);
const folds = (folded) => Object.fromEntries([...folded].map(([section, members]) => [section.id, ids(members)]));

test("a column below a section folds into it zoomed out; entries away from it stay", () => {
  const scale = 0.25;
  const pins = [
    pin("intro", 0, 0, { section: true, scale }),
    // 128 px apart: 32 px on screen, closer than 40.
    ...["a", "b", "c"].map((id, i) => pin(id, 0, 128 * (i + 1), { scale })),
    pin("far", 3000, 128, { scale }),
    pin("next", 0, 1600, { section: true, scale }),
    pin("d", 0, 1728, { scale }),
  ];

  const { folded, chips } = groupPins(pins, 40);
  assert.deepEqual(folds(folded), { intro: ["a", "b", "c"], next: ["d"] });
  assert.deepEqual(chips, []);

  // A selected entry stays out of the fold but still links the column: the rest stays folded.
  const kept = groupPins(pins, 40, (p) => p.id === "b");
  assert.deepEqual(folds(kept.folded), { intro: ["a", "c"], next: ["d"] });

  // With labels the pins don't touch: nothing groups.
  const near = pins.map((p) => ({ ...p, at: { x: p.anchor.x * 0.5, y: p.anchor.y * 0.5 } }));
  assert.equal(groupPins(near, 22).folded.size, 0);
});

test("entries without a section nearby become a chip on their first entry in reading order", () => {
  const pins = [pin("low", 110, 130), pin("top", 120, 100), pin("left", 100, 130), pin("alone", 400, 100)];

  const { folded, chips } = groupPins(pins, 40);
  assert.equal(folded.size, 0);
  assert.equal(chips.length, 1);
  assert.equal(chips[0].at.id, "top");
  assert.deepEqual(ids(chips[0].members), ["top", "left", "low"]);
});

test("each entry folds into its own section when two sections touch, else the nearest one", () => {
  const sections = [pin("one", 0, 0, { section: true }), pin("two", 0, 60, { section: true })];
  const entries = [pin("of-one", 30, 30), pin("of-two", 30, 90), pin("above-both", 20, -30)];

  assert.equal(sectionOf(entries[0], sections)?.id, "one");
  assert.equal(sectionOf(entries[1], sections)?.id, "two");
  assert.equal(sectionOf(entries[2], sections), null);
  assert.deepEqual(folds(groupPins([...sections, ...entries], 45).folded), {
    one: ["above-both", "of-one"],
    two: ["of-two"],
  });
});

test("an entry on a section's heading folds into it, sections never into each other", () => {
  const section = pin("chapter", 0, 0, { section: true, reach: { right: 200, half: 16 } });
  const pins = [section, pin("on-heading", 150, 5), pin("below-heading", 150, 40), pin("other", 120, -8, { section: true })];

  const { folded, chips } = groupPins(pins, 20);
  assert.deepEqual(folds(folded), { chapter: ["on-heading"] });
  assert.deepEqual(chips, []);
});

test("zooming offers to bring pins apart only when it can", () => {
  const view = { width: 1280, height: 800 };
  const limits = { margin: 160, min: 0.375, max: 6 };
  const column = [{ x: 0, y: 0 }, { x: 0, y: 128 }, { x: 0, y: 256 }];
  const scale = zoomScale(column, view, limits);
  assert.equal(scale, 800 / (256 + 320));
  assert.ok(comesApart(column, scale, 22));

  // Created on the same spot, or 2 px apart: even the closest zoom keeps them together.
  const stacked = [{ x: 500, y: 500 }, { x: 502, y: 500 }];
  assert.equal(zoomScale(stacked, view, limits), 800 / 320);
  assert.equal(comesApart(stacked, zoomScale(stacked, view, limits), 22), false);
  assert.equal(zoomScale([{ x: 0, y: 0 }, { x: 40000, y: 0 }], view, limits), 0.375);
  assert.equal(zoomScale([{ x: 0, y: 0 }], { width: 1e5, height: 1e5 }, limits), 6);
});

// ---- The open card (placeCard) ----

const VIEW = { width: 1270, height: 900 };
const CARD = { width: 382, height: 544 };
/** The Inspector at the right edge and the character panel at 1270 px (table.css). */
const INSPECTOR = { left: 1014, top: 64, right: 1254, bottom: 617 };
const PANEL = { left: 850, top: 0, right: 1270, bottom: 900 };
const overlaps = (x, y, box) => x < box.right && x + CARD.width > box.left && y < box.bottom && y + CARD.height > box.top;

test("the card opens right of its pin, else left of it, and never covers the pin", () => {
  assert.deepEqual(placeCard(CARD, VIEW, [], { pin: { x: 400, y: 300 } }), { x: 400 + CARD_GAP, y: 268, width: CARD.width, side: "right" });
  const left = placeCard(CARD, VIEW, [], { pin: { x: 1100, y: 300 } });
  assert.deepEqual(left, { x: 1100 - CARD_GAP - CARD.width, y: 268, width: CARD.width, side: "left" });
  // Low pins: above the HUD bar; high ones: below the lock strip.
  assert.equal(placeCard(CARD, VIEW, [], { pin: { x: 400, y: 880 } }).y, VIEW.height - CARD.height - CARD_HUD_ROOM);
  assert.equal(placeCard(CARD, VIEW, [], { pin: { x: 400, y: 10 } }).y, CARD_TOP);
});

test("the card keeps clear of the chrome, narrower where the room is short, its close button never covered", () => {
  // Right of the pin the Inspector is in the way: the card goes left of the pin.
  const beside = placeCard(CARD, VIEW, [INSPECTOR], { pin: { x: 700, y: 300 } });
  assert.deepEqual([beside.x, beside.side], [700 - CARD_GAP - CARD.width, "left"]);
  assert.ok(!overlaps(beside.x, beside.y, INSPECTOR));
  // Room right of the pin, but not right beside it: as close as there is room, without a beak.
  const off = placeCard(CARD, VIEW, [{ left: 420, top: 250, right: 470, bottom: 300 }], { pin: { x: 400, y: 300 } });
  assert.deepEqual([off.x, off.side], [478, null]);
  // Only the left of the pin is free.
  const left = placeCard(CARD, VIEW, [PANEL], { pin: { x: 700, y: 300 } });
  assert.deepEqual([left.x, left.side], [700 - CARD_GAP - CARD.width, "left"]);
  // A panel above or below the card's rows is no obstacle.
  assert.equal(placeCard(CARD, VIEW, [{ left: 0, top: 0, right: 1270, bottom: 40 }], { pin: { x: 400, y: 300 } }).side, "right");
  // Little room (800 px with the Inspector): narrower, beside the pin, its close button clear.
  const inspector800 = { left: 544, top: 64, right: 784, bottom: 496 };
  const narrow = placeCard(CARD, { width: 800, height: 560 }, [inspector800], { pin: { x: 365, y: 150 } });
  assert.deepEqual(narrow, { x: CARD_EDGE, y: CARD_TOP, width: 365 - CARD_GAP - CARD_EDGE, side: "left" });
  assert.ok(narrow.width >= CARD_MIN_WIDTH);
  // Only the pin's own spot is wide enough: over the pin rather than under the chrome.
  const over = placeCard(CARD, { width: 640, height: 700 }, [{ left: 340, top: 0, right: 640, bottom: 700 }], { pin: { x: 170, y: 300 } });
  assert.deepEqual([over.x, over.width], [CARD_EDGE, 340 - 8 - CARD_EDGE]);
  // Nothing free at all: inside the view, beside the pin when it fits.
  const none = placeCard(CARD, { width: 800, height: 700 }, [{ left: 0, top: 0, right: 800, bottom: 700 }], { pin: { x: 300, y: 300 } });
  assert.deepEqual([none.x, none.width], [300 + CARD_GAP, CARD.width]);
});

test("a detached card stays where it is, and moves sideways just enough when chrome opens over it", () => {
  const at = { x: 500, y: 200 };
  assert.deepEqual(placeCard(CARD, VIEW, [], { at }), { x: 500, y: 200, width: CARD.width, side: null });
  assert.deepEqual(placeCard(CARD, VIEW, [INSPECTOR], { at }), { x: 500, y: 200, width: CARD.width, side: null }, "clear of it already");
  const moved = placeCard(CARD, VIEW, [PANEL], { at });
  assert.deepEqual(moved, { x: PANEL.left - 8 - CARD.width, y: 200, width: CARD.width, side: null });
  // The window got smaller: back inside the view.
  const small = placeCard(CARD, { width: 700, height: 600 }, [], { at: { x: 600, y: 400 } });
  assert.deepEqual(small, { x: 700 - CARD_EDGE - CARD.width, y: CARD_TOP, width: CARD.width, side: null });
});

