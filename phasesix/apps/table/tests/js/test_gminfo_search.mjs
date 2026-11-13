import assert from "node:assert/strict";
import test from "node:test";

import { matchRanges, search, snippet } from "../../static/table/js/GmInfoSearch.js";

/** An entry as `GmInfoSearch.entries()` makes it. */
function entry(id, title, text, { map = null, mapOrder = Infinity, section = false, order = 0 } = {}) {
  return {
    id, title, text, icon: "info", section, order, anchor: { x: 0, y: 0 },
    mapId: map, mapName: map ?? "On the table", mapOrder,
  };
}

const ids = (groups) => groups.map((group) => [group.name, group.hits.map((hit) => hit.entry.id)]);

test("title hits come before text hits, accents and case ignored, every term must match", () => {
  const entries = [
    entry("a", "Gerüchte", "Der Wirt spricht vom Brunnen.", { map: "Krug", mapOrder: 1, order: 0 }),
    entry("b", "Was im Brunnen liegt", "Varns Tagebuch", { map: "Posten", mapOrder: 0, order: 1 }),
    entry("c", "Das Flüstern", "aus jedem BRÜNNEN der Stadt", { order: 2 }),
    entry("d", "Wache", "nichts", { map: "Posten", mapOrder: 0, order: 3 }),
  ];

  assert.deepEqual(ids(search(entries, "brunnen")), [["Posten", ["b"]], ["Krug", ["a"]], ["On the table", ["c"]]]);
  assert.deepEqual(ids(search(entries, "  BRÜNNEN  wirt ")), [["Krug", ["a"]]]);
  assert.deepEqual(search(entries, "drache"), []);
});

test("an empty query lists everything: maps bottom to top, sections first, the table last", () => {
  const entries = [
    entry("loose", "Überblick", "", { order: 0 }),
    entry("top", "Turm", "", { map: "Turm", mapOrder: 2, order: 1 }),
    entry("low", "Keller", "", { map: "Keller", mapOrder: 0, order: 2 }),
    entry("chapter", "Kapitel 1", "", { map: "Keller", mapOrder: 0, section: true, order: 3 }),
  ];

  assert.deepEqual(ids(search(entries, "")), [
    ["Keller", ["chapter", "low"]],
    ["Turm", ["top"]],
    ["On the table", ["loose"]],
  ]);
});

test("marks and snippets point into the original, accented text", () => {
  assert.deepEqual(matchRanges("Hôtel Lambert, ein HOTEL", ["hotel"]), [[0, 5], [19, 24]]);
  assert.deepEqual(matchRanges("Straße", ["strasse"]), []);

  const text = `${"Vorrede ".repeat(20)}Am Grund des Brünnens liegt die Seite.`;
  const part = snippet(text, ["brunnen"]);
  assert.ok(part.text.startsWith("… "));
  const [[start, end]] = part.ranges;
  assert.equal(part.text.slice(start, end), "Brünnen");
  assert.ok(part.text.length < text.length);
  assert.equal(snippet("Kurz.", []).text, "Kurz.");
});
