// The phasesix plugin's tests, through @taflor/testkit (Taflor SPEC §7.15), as Taflor's bundled
// plugins test theirs. The chips and the successes line are checked through the core's own
// readers (diceResult.js diceKinds, rolledDice, rollSummary) on the cases of the frozen
// apps/table (tests/js/test_dice_log.mjs, test_ui.mjs at main 9736df88).
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { CLIENT_JS, fromTaflor } from "../../_testing/taflor.mjs";
import { classify, evaluate, initiative, MAX_CHAIN, MAX_DICE, parse, rolledDice as ownDice, successes } from "../dice.js";

const { assertOwnNamespace, assertRegisteredAsDeclared, fakeHost, manifestProblems, mountPlugin, readManifest } = await fromTaflor("testkit/index.js");
const { diceKinds, rolledDice, rollSummary } = await fromTaflor(`${CLIENT_JS}diceResult.js`);
const { hooks } = await fromTaflor(`${CLIENT_JS}plugins/hooks.js`);

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);

/** A random source that returns these values in turn. */
const sequence = (...values) => () => values.shift() ?? 0;
/** The random value that throws `face` on a die of `sides`. */
const throwing = (face, sides = 6) => (face - 1) / sides + 0.01;

/**
 * Mount the plugin with its providers handed on to the page's hooks, which the dice tray and the
 * dice log ask (a mounted plugin's hooks are its own; Taflor's test_docs_examples.mjs does the
 * same). Returns the mounted plugin and a function that takes the providers back.
 * @param {string} [lang]
 */
async function mountForPage(lang = "en") {
  const plugin = (await import(new URL("../main.js", import.meta.url).href)).default;
  const page = hooks.forPlugin({ id: "phasesix" });
  const offs = [];
  const wrapped = {
    activate: (ctx) => plugin.activate({
      ...ctx,
      hooks: { ...ctx.hooks, provide: (name, impl) => (offs.push(page.provide(name, impl)), ctx.hooks.provide(name, impl)) },
    }),
  };
  const mounted = await mountPlugin(manifest, { dir, bundled: true, plugin: wrapped, host: fakeHost({ lang }) });
  return {
    mounted,
    async done() {
      await mounted.unmount();
      for (const off of offs) off();
    },
  };
}

/** A die as the server sends it: its faces in throw order, every one that rolled again exploded. */
const die = (...chain) => chain.map((value, index) => ({ value, sides: 6, exploded: index < chain.length - 1 }));
/** A roll of the phasesix system with these dice (from `die`). */
const roll = (dice, phasesix = { minimum: 5, can_crit: true }, extra = {}) => {
  const faces = dice.flat();
  return { roll_string: `${dice.length}d6`, modifier: 0, total: faces.reduce((sum, face) => sum + face.value, 0), dice: faces, classes: [], ext: { phasesix }, ...extra };
};
const kinds = (one) => diceKinds(one, rolledDice(one));

test("the manifest is valid; it registers the dice system phasesix as phasesix:phasesix", async () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  const mounted = await mountPlugin(manifest, { dir, bundled: true });
  assertRegisteredAsDeclared(mounted.registry, { ...manifest, bundled: true });
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, { ...manifest, bundled: true });
  const systems = mounted.registry.registry("diceSystems");
  assert.deepEqual(systems.get("phasesix:phasesix"), { label: "dice.system", parse, evaluate, initiative });
  assert.equal(systems.has("phasesix"), false, "a bare name is the core's");
  assert.deepEqual(mounted.reports, []);
  await mounted.unmount();
  assert.equal(systems.get("phasesix:phasesix"), undefined);
});

test("the chips match the old dice log: one class per die, by the minimum, crit at 11, megacrit at 17", async () => {
  const page = await mountForPage();
  try {
    // plain dice are classed by the minimum roll
    assert.deepEqual(kinds(roll([die(5), die(4), die(1)])), ["success", "fail", "fail"]);
    // a die that exploded once or twice is its sum
    assert.deepEqual(kinds(roll([die(6, 2)])), ["success"]);
    assert.deepEqual(kinds(roll([die(6, 5)])), ["crit"]);
    assert.deepEqual(kinds(roll([die(6, 6, 5)])), ["megacrit"]);
    assert.deepEqual(kinds(roll([die(6, 6, 1)])), ["crit"]);
    // mixed rolls keep the server's order; a modifier stays out of the dice
    const mixed = roll([die(6, 6, 5), die(6, 2), die(5), die(3), die(1)], undefined, { roll_string: "5d6+2", modifier: 2 });
    assert.deepEqual(rolledDice(mixed).map((one) => one.value), [17, 8, 5, 3, 1]);
    assert.deepEqual(kinds(mixed), ["megacrit", "success", "success", "fail", "fail"]);
    // an attack mode without crits (burst fire) shows 11+ as plain successes
    assert.deepEqual(kinds(roll([die(6, 6, 5), die(6, 5), die(3)], { minimum: 5, can_crit: false })), ["success", "success", "fail"]);
    // an ext without can_crit still crits
    assert.deepEqual(kinds(roll([die(6, 5)], { minimum: 5 })), ["crit"]);
    // other dice never crit: a d12's 11 or a d20's 17 is a success (campaigns.Roll.shows_crits)
    const d12 = { roll_string: "2d12", total: 13, dice: [{ value: 11, sides: 12, exploded: false }, { value: 2, sides: 12, exploded: false }], classes: [], ext: { phasesix: { minimum: 5, can_crit: true } } };
    assert.deepEqual(kinds(d12), ["success", "fail"]);
    // an old log entry's die with its chain and without sides is a W6 die of the roll string
    assert.deepEqual(kinds(roll([[{ value: 11, chain: [6, 5] }], [{ value: 10, chain: [10] }]])), ["crit", "success"]);
    assert.deepEqual(kinds({ ...roll([[{ value: 11, chain: [6, 5] }]]), roll_string: "1d12" }), ["success"]);
    // a roll for a hidden token reads the same for the GM as before; players get ext null
    const gm = roll([die(6, 3), die(2)]);
    assert.deepEqual(kinds(gm), ["success", "fail"]);
    assert.deepEqual(kinds({ ...gm, ext: null }), ["plain", "plain"]);
    assert.deepEqual(kinds(roll([])), []);
    // faces below 1 are no dice: neither a chip nor a success
    const zero = roll([die(5), [{ value: 0, sides: 6, exploded: false }], [{ value: -2, sides: 6, exploded: false }]]);
    assert.deepEqual(ownDice(zero).map((one) => one.value), [5]);
    assert.deepEqual(successes(zero), { count: 1, minimum: 5 });
    assert.deepEqual(page.mounted.reports, []);
  } finally {
    await page.done();
  }
});

test("the successes line is the old card's, in the reader's language", async () => {
  const en = await mountForPage("en");
  try {
    assert.equal(rollSummary(roll([die(5), die(4), die(1)])), "Successes: 1 (on 5+)");
    assert.equal(rollSummary(roll([die(6, 6, 5), die(6, 2), die(5), die(3), die(1)])), "Successes: 3 (on 5+)");
    // burst fire changes the chips, never the count
    assert.equal(rollSummary(roll([die(6, 6, 5), die(6, 5), die(3)], { minimum: 5, can_crit: false })), "Successes: 2 (on 5+)");
    assert.equal(rollSummary(roll([die(2), die(1)], { minimum: 3, can_crit: true })), "Successes: 0 (on 3+)");
    // an old log entry's dice with their chains count by their sums
    assert.equal(rollSummary(roll([[{ value: 11, chain: [6, 5] }], [{ value: 4 }]], { minimum: 6 })), "Successes: 1 (on 6+)");
    // an initiative roll counts its total only
    assert.equal(rollSummary({ ...roll([die(5), die(4)]), initiative: true }), null);
  } finally {
    await en.done();
  }
  const de = await mountForPage("de");
  try {
    assert.equal(rollSummary(roll([die(5), die(4), die(1)])), "Erfolge: 1 (ab 5)");
  } finally {
    await de.done();
  }
  assert.equal(rollSummary(roll([die(5)])), null, "without the plugin, no line");
});

test("a roll without ext.phasesix shows plain chips and no line, without an error", async () => {
  const page = await mountForPage();
  try {
    const plain = (ext) => ({ roll_string: "2d6", total: 7, dice: [{ value: 6, sides: 6, exploded: true }, { value: 1, sides: 6, exploded: false }], classes: [], ...(ext === undefined ? {} : { ext }) });
    for (const ext of [undefined, null, {}, { standard: {} }, { phasesix: null }, { phasesix: [5] }, { phasesix: "5" }]) {
      assert.deepEqual(kinds(plain(ext)), ["plain"], JSON.stringify(ext));
      assert.equal(rollSummary(plain(ext)), null, JSON.stringify(ext));
    }
    // ext.phasesix without a minimum: crits still mark, nothing is a success or a fail, no line
    assert.deepEqual(kinds(roll([die(6, 6, 5), die(6, 5), die(4)], {})), ["megacrit", "crit", "plain"]);
    assert.equal(rollSummary(roll([die(4)], { minimum: "5" })), null);
    // nothing reached the error budget
    assert.deepEqual(page.mounted.reports, []);
    assert.deepEqual(page.mounted.logged, []);
  } finally {
    await page.done();
  }
});

test("classify reads frozen copies and the summary is plain text well under 200 characters", async () => {
  const frozen = Object.freeze({ value: 11, chain: Object.freeze([6, 5]), sides: 6 });
  const one = Object.freeze({ ...roll([die(6, 5)]), ext: Object.freeze({ phasesix: Object.freeze({ minimum: 5, can_crit: true }) }) });
  assert.deepEqual(classify(frozen, one), ["crit"]);
  const page = await mountForPage();
  try {
    const many = roll(Array.from({ length: MAX_DICE }, () => die(6, 6, 6, 6, 5)), { minimum: 99999 });
    const line = rollSummary(many);
    assert.equal(line, "Successes: 0 (on 99999+)");
    assert.ok([...line].length <= 200 && !/[<>]/.test(line));
  } finally {
    await page.done();
  }
});

test("the browser system parses NdS and NdS±M, and nothing else", () => {
  assert.deepEqual(parse(" 5d6+2 "), { expression: "5d6+2", count: 5, sides: 6, modifier: 2 });
  assert.deepEqual(parse("W6"), { expression: "W6", count: 1, sides: 6, modifier: 0 });
  assert.deepEqual(parse("2d10 - 1"), { expression: "2d10 - 1", count: 2, sides: 10, modifier: -1 });
  for (const bad of ["", "2d", "d1", "0d6", `${MAX_DICE + 1}d6`, "2d6!", "2d6+1d4", null]) {
    assert.throws(() => parse(/** @type {any} */ (bad)), RangeError, String(bad));
  }
});

test("a 6 rolls again and adds up, highest die first, faces in throw order (old rollExploding)", () => {
  const result = evaluate(parse("3d6"), {}, sequence(...[3, 6, 6, 2, 1].map((face) => throwing(face))));
  assert.deepEqual(result, {
    expression: "3d6",
    dice: [
      { sides: 6, value: 6, exploded: true },
      { sides: 6, value: 6, exploded: true },
      { sides: 6, value: 2, exploded: false },
      { sides: 6, value: 3, exploded: false },
      { sides: 6, value: 1, exploded: false },
    ],
    total: 18,
    classes: ["crit", "success"],
    detail: { modifier: 0 },
    ext: { phasesix: { minimum: 5, can_crit: true } },
  });
  // the core groups the faces back into the old dice
  assert.deepEqual(rolledDice(result).map(({ value, chain }) => ({ value, chain })), [{ value: 14, chain: [6, 6, 2] }, { value: 3, chain: [3] }, { value: 1, chain: [1] }]);
  // the ext is JSON as the server's clean_ext wants it
  assert.deepEqual(JSON.parse(JSON.stringify(result.ext)), result.ext);
});

test("the browser roll's classes, minimum, crit switch and modifier", () => {
  const faces = (...values) => sequence(...values.map((face) => throwing(face)));
  const megacrit = evaluate(parse("2d6+1"), { minimum: 4, can_crit: true }, faces(6, 6, 5, 2));
  assert.deepEqual([megacrit.total, megacrit.classes, megacrit.ext], [20, ["megacrit", "success"], { phasesix: { minimum: 4, can_crit: true } }]);
  const burst = evaluate(parse("2d6"), { minimum: 5, can_crit: false }, faces(6, 5, 1));
  assert.deepEqual([burst.classes, burst.ext.phasesix.can_crit], [["success"], false]);
  const failed = evaluate(parse("2d6-3"), { minimum: 6 }, faces(2, 5));
  assert.deepEqual([failed.total, failed.classes], [4, ["fail"]]);
  // other dice never explode or crit
  const d20 = evaluate(parse("1d20"), {}, sequence(throwing(20, 20)));
  assert.deepEqual([d20.dice, d20.classes], [[{ sides: 20, value: 20, exploded: false }], ["success"]]);
  // a random source stuck on 6 ends the chain
  const stuck = evaluate(parse("1d6"), {}, () => 0.99);
  assert.equal(stuck.dice.length, MAX_CHAIN);
  assert.equal(stuck.dice.at(-1).exploded, false);
});

test("initiative rolls the source's own spec, else 3d6 for characters and pets and 2d6 for everyone else", () => {
  // the server's spec for the source (SourceRecord.initiative) comes first
  const own = { expression: "4d6", tiebreak: [3, 2] };
  assert.equal(initiative({ kind: "character", initiative: own }), own);
  assert.deepEqual(initiative({ kind: "foe", initiative: { expression: "2d6" } }), { expression: "2d6" });
  // without one, the old OfflineCombat rule
  assert.deepEqual(initiative({ kind: "character", group: "npc" }), { expression: "3d6" });
  assert.deepEqual(initiative({ kind: "pet", initiative: null }), { expression: "3d6" });
  assert.deepEqual(initiative({ kind: "foe", initiative: { expression: 4 } }), { expression: "2d6" });
  assert.deepEqual(initiative({ kind: "vehicle" }), { expression: "2d6" });
  assert.deepEqual(initiative(null), { expression: "2d6" });
});
