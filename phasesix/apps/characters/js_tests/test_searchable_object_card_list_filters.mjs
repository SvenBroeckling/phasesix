// Which card the browser-side card filters of a card list show
// (static/js/searchable_object_card_list.js), run with `node --test` by
// apps.characters.tests.CharacterScriptTests. Only the matching rule is tested
// (card_matches_filters), so the script's ready callback gets a jQuery that never runs it.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const SCRIPT = readFileSync(new URL("../static/js/searchable_object_card_list.js", import.meta.url), "utf8");

const page = vm.createContext({ $: () => {} });
vm.runInContext(SCRIPT, page);
const matches = page.card_matches_filters;

/**
 * A card of the list with its filter values, as the card list renders them
 * (card_filter_attrs): `values` maps each filter's param to its data-filter attribute.
 */
function card(values) {
  return {
    textContent: "",
    classList: { toggle: () => {} },
    getAttribute: (name) => values[name.slice("data-filter-".length)] ?? null,
  };
}

test("a card shows for every chosen filter value it has", () => {
  const foe = card({ role: "bruiser", tier: "2" });
  assert.ok(matches(foe, {}));
  assert.ok(matches(foe, { role: "bruiser" }));
  assert.ok(matches(foe, { role: "bruiser", tier: "2" }));
  assert.ok(!matches(foe, { role: "leader" }));
  assert.ok(!matches(foe, { role: "bruiser", tier: "3" }));
  // A card without a value for a filter shows when nothing of it is chosen, which
  // the filter form spells as "" and chosenFilters leaves out.
  assert.ok(!matches(card({ role: "" }), { tier: "1" }));
});

test("a card in several of a filter's values shows for each of them", () => {
  const foe = card({ world: "nexus tirakan", role: "bruiser" });
  assert.ok(matches(foe, { world: "nexus" }), "its first world");
  assert.ok(matches(foe, { world: "tirakan" }), "its second world");
  assert.ok(!matches(foe, { world: "valken" }), "a world it is not in");
  assert.ok(matches(foe, { world: "tirakan", role: "bruiser" }), "with another filter");
  assert.ok(!matches(foe, { world: "tirakan", role: "leader" }), "one filter misses");
});
