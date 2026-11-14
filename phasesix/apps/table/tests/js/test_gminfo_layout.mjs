import assert from "node:assert/strict";
import test from "node:test";

import { groupPins, sectionOf } from "../../static/table/js/gmInfoLayout.js";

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
