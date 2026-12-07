// The phasesix plugin's token overlays: a character's status effects and civic stars, drawn by the
// plugin in the place of Taflor's built-in ones (tokenOverlays, Taflor 0.8.0). The cases follow
// Taflor's own tests of the built-ins (tests/js/test_token_overlays.mjs), so the plugin draws what
// the core drew.
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { CLIENT_JS, fromTaflor } from "../../_testing/taflor.mjs";

// Taflor's small DOM for node tests: it installs `document` before the client modules load.
const { Element } = await fromTaflor("server/taflor_server/tests/js/dom.mjs");
const { fakeHost, mountPlugin, readManifest } = await fromTaflor("testkit/index.js");
const { registries } = await fromTaflor(`${CLIENT_JS}plugins/registry.js`);
const { activeOverlays, hideSwitches, hideSwitchLabel, TokenOverlays } = await fromTaflor(`${CLIENT_JS}objects/tokenOverlays.js`);
await fromTaflor(`${CLIENT_JS}objects/builtinOverlays.js`);
const { MAX_STATUS_BADGES, readCivic, readStatusEffects } = await import("../overlays.js");

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);

/** A token's object data. */
const token = (data = {}) => ({ id: "t-1", kind: "token", name: "Wren", layer: "tokens", x: 0, y: 0, width: 64, height: 64, z: 1, data });
const CIVIC = { civic: { score: 62, stars: 3 } };
const EFFECTS = (count, value = 1) => ({
  status_effects: Array.from({ length: count }, (_, i) => ({ name: { en: `E${i}`, de: `W${i}` }, icon: "fas fa-tint", color: "danger", value })),
});

/** The overlays of a fresh token, rendered for `object`. */
function rendered(object) {
  const overlays = new TokenOverlays(new Element("div"));
  overlays.render(object);
  return overlays;
}
/** The shown overlay elements of a slot, in order. */
const inSlot = (overlays, name) => overlays.slots.get(name)?.children.filter((element) => !element.hidden) ?? [];
/** The overlays a token may show: [id, owner, slot, key, hiddenBy]. */
const active = () => activeOverlays().map((overlay) => [overlay.id, overlay.owner, overlay.info.slot, overlay.info.key, overlay.info.hiddenBy]);

/**
 * Mount the plugin on the page's own registries, where the table finds its overlays, for one test.
 * @param {import("node:test").TestContext} t
 */
async function mounted(t, lang = "en") {
  document.documentElement.lang = lang;
  const plugin = await mountPlugin(manifest, { dir, bundled: true, host: fakeHost({ lang }), registries });
  t.after(async () => {
    await plugin.unmount();
    document.documentElement.lang = "en";
  });
  return plugin;
}

test("the plugin's overlays take the place of the core's, with the same slots, keys and switches", async (t) => {
  const core = [
    ["status", "core", "right", "status_effects", "hide_status"],
    ["civic", "core", "above", "civic", "hide_civic"],
  ];
  assert.deepEqual(active(), core);
  const plugin = await mounted(t);
  assert.deepEqual(active(), [
    ["phasesix:status", "phasesix", "right", "status_effects", "hide_status"],
    ["phasesix:civic", "phasesix", "above", "civic", "hide_civic"],
  ]);
  // The GM keeps both switches, status effects first, named in the reader's language.
  assert.deepEqual(hideSwitches().map((one) => [one.key, one.keys, hideSwitchLabel(one)]), [
    ["hide_status", ["status_effects"], "Players see status effects"],
    ["hide_civic", ["civic"], "Players see civic stars"],
  ]);
  assert.deepEqual(plugin.reports, []);
  await plugin.unmount();
  assert.deepEqual(active(), core, "switched off, the core draws them again");
});

test("the core's built-ins no longer draw once the plugin is on", async (t) => {
  await mounted(t);
  const overlays = rendered(token({ ...CIVIC, ...EFFECTS(2) }));
  assert.deepEqual([...overlays.elements.keys()], ["phasesix:status", "phasesix:civic"]);
  const all = [...overlays.slots.values()].flatMap((slot) => slot.children);
  assert.equal(all.length, 2, "one element per overlay");
  for (const element of all) {
    assert.ok(!element.classList.contains("table-token__civic") && !element.classList.contains("table-token__status"), element.className);
  }
});

test("civic stars above the head: the score in the title, as many stars lit as it has", async (t) => {
  await mounted(t);
  const overlays = rendered(token(CIVIC));
  const [stars] = inSlot(overlays, "above");
  assert.equal(stars.dataset.overlay, "phasesix--civic");
  assert.ok(stars.classList.contains("phasesix-civic"));
  assert.equal(stars.title, "Civic score 62 (3 of 5 stars)");
  const lit = stars.querySelectorAll("path").map((path) => path.classList.contains("is-lit"));
  assert.deepEqual(lit, [true, true, true, false, false]);
  assert.equal(stars.classList.contains("is-unrated"), false);
  // Unrated: five unlit stars and its own title. The same element, rebuilt nothing.
  const svg = stars.children[0];
  const object = token({ civic: { score: 0, stars: 0 } });
  overlays.render(object);
  assert.equal(stars.children[0], svg);
  assert.ok(stars.classList.contains("is-unrated"));
  assert.equal(stars.title, "Civic score: unrated");
  assert.equal(stars.querySelectorAll(".is-lit").length, 0);
  // No civic score, or a broken one: no stars, and the slot hides.
  for (const civic of [undefined, null, "x", { score: "x", stars: 2 }, { score: 5 }]) {
    object.data = { civic };
    overlays.render(object);
    assert.equal(overlays.slots.get("above").hidden, true, JSON.stringify(civic));
  }
  // Out of range values are clamped.
  assert.deepEqual(readCivic({ civic: { score: 250, stars: 9 } }), { score: 100, stars: 5 });
});

test("status discs down the right edge: at most four places, the last counting the rest", async (t) => {
  await mounted(t);
  const overlays = rendered(token(EFFECTS(6)));
  const [discs] = inSlot(overlays, "right");
  assert.equal(discs.dataset.overlay, "phasesix--status");
  assert.equal(discs.children.length, MAX_STATUS_BADGES, "three effects and a +3");
  const [first] = discs.children;
  assert.equal(first.dataset.color, "danger");
  assert.equal(first.children[0].className, "fas fa-tint");
  assert.equal(first.getAttribute("aria-label"), "E0");
  const more = discs.children.at(-1);
  assert.equal(more.textContent, "+3");
  assert.equal(more.title, "E3, E4, E5");
  assert.equal(more.getAttribute("aria-label"), "3 more status effects");
  // Four fit without a count; a stacked effect shows its number.
  const object = token(EFFECTS(4, 3));
  overlays.render(object);
  assert.equal(discs.children.length, 4);
  assert.equal(discs.children[0].children[1].textContent, "3");
  assert.equal(discs.children[0].getAttribute("aria-label"), "E0: 3");
  // None, or none the plugin can draw: no discs.
  object.data = { status_effects: [{ name: { en: "Bad" }, icon: "fa-tint onclick=x" }] };
  overlays.render(object);
  assert.equal(overlays.slots.get("right").hidden, true);
  assert.deepEqual(readStatusEffects({ status_effects: [{ name: {}, icon: "far fa-eye", color: "pink", value: 500 }] }), [
    { name: "", icon: "far fa-eye", color: "white", value: 99 },
  ]);
});

test("what the GM hid from players looks dimmed to the GM, with a note in the title", async (t) => {
  await mounted(t);
  const overlays = rendered(token({ ...CIVIC, ...EFFECTS(1), hide_civic: true }));
  const stars = overlays.elements.get("phasesix:civic");
  assert.ok(stars.classList.contains("is-hidden-from-players"));
  assert.equal(stars.title, "Civic score 62 (3 of 5 stars) (hidden from players)");
  const discs = overlays.elements.get("phasesix:status");
  assert.equal(discs.classList.contains("is-hidden-from-players"), false);
  overlays.render(token({ ...CIVIC, ...EFFECTS(1), hide_status: true }));
  assert.ok(discs.classList.contains("is-hidden-from-players"));
  assert.equal(stars.classList.contains("is-hidden-from-players"), false);
});

test("in German: the titles, the switches and the effects' names", async (t) => {
  await mounted(t, "de");
  const overlays = rendered(token({ ...CIVIC, ...EFFECTS(5) }));
  assert.equal(overlays.elements.get("phasesix:civic").title, "Bürgerwert 62 (3 von 5 Sternen)");
  const discs = overlays.elements.get("phasesix:status");
  assert.equal(discs.children[0].title, "W0");
  assert.equal(discs.children.at(-1).getAttribute("aria-label"), "2 weitere Statuseffekte");
  assert.deepEqual(hideSwitches().map((one) => one.label), ["Statuseffekte", "Bürgerwert-Sterne"]);
});
