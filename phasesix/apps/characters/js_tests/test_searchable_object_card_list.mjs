// The pure helpers of the searchable object card list (static/js/searchable_object_card_list.js),
// run with `node --test` by apps.characters.tests.CharacterScriptTests: the URLs it asks the
// server for and how it reads the server's search answer. The page wiring needs a document,
// so it stays out: the script skips it without one.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const SCRIPT = readFileSync(new URL("../static/js/searchable_object_card_list.js", import.meta.url), "utf8");

const page = vm.createContext({ URL, URLSearchParams });
vm.runInContext(SCRIPT, page);
const { cardListUrl, searchParams, hiddenPanes, showsEmptyState, paneIsFresh, loadFailureShowsError } = page;

test("a request keeps the list's own query and adds the search and its parameters", () => {
  const modal = "/xhr_character_objects/foe?campaign_pk=3&omit_category_list=true&place=plot";
  assert.equal(
    cardListUrl(modal, "q=wolf&tier=2", { pane: "12", offset: 30 }),
    "/xhr_character_objects/foe?campaign_pk=3&omit_category_list=true&place=plot&q=wolf&tier=2&pane=12&offset=30",
  );
  // A list page without a query of its own; empty values are left out.
  assert.equal(cardListUrl("/rules/foes/", "", { pane: "homebrew", offset: "" }), "/rules/foes/?pane=homebrew");
  // Characters the search holds are encoded, not taken as parameters.
  assert.equal(cardListUrl("/rules/foes/", "", { q: "a&b=c" }), "/rules/foes/?q=a%26b%3Dc");
});

test("a search sends its text, the chosen filters and the open tab", () => {
  assert.deepEqual(
    { ...searchParams("wolf", [["role", "bruiser"], ["tier", ""], ["world", "nexus"]], "12") },
    { search: 1, q: "wolf", role: "bruiser", world: "nexus", open: "12" },
  );
  // Only spaces is no search, "Any" ("") is no filter, and without an open tab none is named.
  assert.deepEqual({ ...searchParams("  ", [["tier", ""]], null) }, { search: 1 });
  // The create tab stays open through a search.
  assert.equal(searchParams("x", [], "create").open, "create");
});

test("a narrowed search hides exactly the tabs without a match", () => {
  const answer = { counts: { homebrew: 1, 7: 0, 12: 15 }, narrowed: true, open: "12" };
  assert.deepEqual({ ...hiddenPanes(answer) }, { 7: true, 12: false, homebrew: false });
  // Without narrowing every tab shows, an empty spell origin too.
  assert.deepEqual({ ...hiddenPanes({ ...answer, narrowed: false }) }, { 7: false, 12: false, homebrew: false });
});

test("the list says nothing matches only when a narrowed search finds nothing in a list with objects", () => {
  const nothing = { counts: { homebrew: 0, 7: 0 }, narrowed: true, open: null };
  assert.equal(showsEmptyState(nothing, true), true);
  assert.equal(showsEmptyState(nothing, false), false, "a list without any object");
  assert.equal(showsEmptyState({ ...nothing, narrowed: false }, true), false, "no search");
  // A match in the homebrew tab alone: no tab opens by itself, but there is something to see.
  assert.equal(showsEmptyState({ ...nothing, counts: { homebrew: 1, 7: 0 } }, true), false);
});

test("a tab loads again unless it holds the cards of the current search", () => {
  assert.equal(paneIsFresh({ loaded: true, query: "" }, ""), true, "rendered with the page, no search");
  assert.equal(paneIsFresh({ loaded: true, query: "" }, "q=wolf"), false, "loaded before the search");
  assert.equal(paneIsFresh({ loaded: true, query: "q=wolf" }, "q=wolf"), true);
  assert.equal(paneIsFresh({ loaded: false, query: "" }, ""), false, "a placeholder");
});

test("only a failed load that still counts shows its error and the retry", () => {
  assert.equal(loadFailureShowsError(false, true, true), true);
  // Cancelled by a newer load or a search, replaced by a newer load, or a search started.
  assert.equal(loadFailureShowsError(true, true, true), false);
  assert.equal(loadFailureShowsError(false, false, true), false);
  assert.equal(loadFailureShowsError(false, true, false), false);
});
