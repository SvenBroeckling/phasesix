// The client's conversion (objects/convert.js, used by OfflineSync and the sandbox) follows the
// server's rules: the same cases as test_gminfo's test_a_note_converts_to_gm_info_by_the_rules_and_back.
import assert from "node:assert/strict";
import test from "node:test";

import { converted, convertRefusal, GM_INFO_MAX_TEXT, noteHeight } from "../../static/table/js/objects/convert.js";

const note = (name, text, width) => ({
  id: "n", kind: "note", name, x: 100, y: 50, width, height: 150, rotation: 10, z: 7, layer: "tokens",
  hidden: false, locked: true, fogged: false, controlled_by: [3], html: "<p>old</p>",
  data: { text, style: "parchment", font: "serif", color: "#112233" },
});

test("a note becomes GM info by the server's rules and back", () => {
  for (const [name, text, width, heading, section] of [
    ["Was wirklich geschah (SL)", "Varn lied.", 360, "Was wirklich geschah", false],
    [" Cellar (Spielleitung) ", "Dark", 360, "Cellar", false],
    ["", "\n## *The key*\n\nUnder the stairs.", 360, "The key", false],
    ["Titel: II", "## II · Bayard\n*Stadttor*", 1536, "II · Bayard", true],
    ["Titel: II", "One\nTwo\nThree", 1536, "Titel: II", false],
  ]) {
    const info = converted(note(name, text, width), "gminfo");
    assert.deepEqual(
      [info.kind, info.name, info.x, info.y, info.width, info.height, info.rotation, info.layer, info.hidden],
      ["gminfo", heading, 108, 58, 32, 32, 0, "objects", true],
    );
    assert.deepEqual(info.data, { text, icon: "info", section });
    assert.deepEqual([info.id, info.z, info.locked, info.controlled_by, "html" in info], ["n", 7, true, [], false]);
    const back = converted(info, "note");
    assert.deepEqual([back.kind, back.x, back.y, back.width, back.height, back.hidden], ["note", 100, 50, 360, noteHeight(text), true]);
    assert.deepEqual(back.data, { text });
  }
});

test("only notes become GM info, only GM info a note, and an over-long text is refused", () => {
  assert.equal(convertRefusal(note("A", "text", 360), "gminfo"), null);
  assert.ok(convertRefusal(note("A", "text", 360), "note"));
  assert.ok(convertRefusal({ ...note("A", "", 360), kind: "token" }, "gminfo"));
  assert.ok(convertRefusal(note("A", "x".repeat(GM_INFO_MAX_TEXT + 1), 360), "gminfo"));
  assert.equal(convertRefusal(note("A", "x".repeat(GM_INFO_MAX_TEXT), 360), "gminfo"), null);
});

test("a selection of more than MAX_CONVERT converts in batches, and stops at a refused one", async () => {
  const { fakeStore, fakeTable } = await import("./fakes.mjs");
  const { MAX_CONVERT } = await import("../../static/table/js/objects/convert.js");
  const ids = Array.from({ length: 120 }, (_, index) => `n${index}`);
  const objects = ids.map((id) => ({ id, kind: "gminfo", data: { id, kind: "gminfo", data: {} } }));
  for (const [refusedBatch, converted] of [[null, 120], [1, 50]]) {
    const batches = [];
    const sync = { convert: async (batch) => { batches.push(batch.length); return batches.length - 1 === refusedBatch ? [] : batch; } };
    const notices = [];
    const table = fakeTable({ store: fakeStore({ me: { is_gm: true }, objects }), sync, hud: { notify: (text) => notices.push(text) } });
    await table.convertObjects(ids, "note");
    assert.deepEqual(batches, refusedBatch === null ? [MAX_CONVERT, MAX_CONVERT, 20] : [MAX_CONVERT, MAX_CONVERT]);
    assert.equal(table.selection.size, converted);
    assert.equal(notices.length, 1);
  }
});
