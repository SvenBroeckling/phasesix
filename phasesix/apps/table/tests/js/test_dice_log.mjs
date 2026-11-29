// How the dice log writes a roll's dice (diceResult.js logDice): one number per die, an exploded
// die as its sum like the roll list of the character page, its single throws kept for the tooltip.
import assert from "node:assert/strict";
import test from "node:test";

import { logDice } from "../../static/table/js/diceResult.js";

/** A dice log entry (`dice.roll_entry`) with these dice, as the server sends them. */
const entry = (dice, extra = {}) => ({
  roll_id: 1, at: 0, roller: "Nimriel", pet: null, header: "Bow", description: "", roll_string: `${dice.length}d6`,
  modifier: 0, minimum_roll: 5, total: dice.reduce((sum, die) => sum + die.value, 0), dice, ...extra,
});
const die = (...chain) => ({ value: chain.reduce((sum, face) => sum + face, 0), chain });
const shown = (roll) => logDice(roll).map(({ text, kind, chain }) => [text, kind, chain]);

test("plain dice are their values, classed by the minimum roll", () => {
  assert.deepEqual(shown(entry([die(5), die(4), die(1)])), [["5", "success", ""], ["4", "fail", ""], ["1", "fail", ""]]);
});

test("a die that exploded once is its sum, with its throws for the tooltip", () => {
  assert.deepEqual(shown(entry([die(6, 2)])), [["8", "success", "6 + 2"]]);
  assert.deepEqual(shown(entry([die(6, 5)])), [["11", "crit", "6 + 5"]]);
});

test("a die that exploded twice is its sum too", () => {
  assert.deepEqual(shown(entry([die(6, 6, 5)])), [["17", "megacrit", "6 + 6 + 5"]]);
  assert.deepEqual(shown(entry([die(6, 6, 1)])), [["13", "crit", "6 + 6 + 1"]]);
});

test("an attack mode without crits (burst fire) shows 11+ as plain successes", () => {
  const burst = entry([die(6, 6, 5), die(6, 5), die(3)], { can_crit: false });
  assert.deepEqual(logDice(burst).map((one) => one.kind), ["success", "success", "fail"]);
  // Older entries without the field still crit.
  assert.deepEqual(logDice(entry([die(6, 5)])).map((one) => one.kind), ["crit"]);
});

test("mixed rolls keep the dice in the server's order, a modifier stays out of the dice", () => {
  const roll = entry([die(6, 6, 5), die(6, 2), die(5), die(3), die(1)], { roll_string: "5d6+2", modifier: 2 });
  assert.deepEqual(logDice(roll).map((one) => one.text), ["17", "8", "5", "3", "1"]);
  assert.deepEqual(logDice(roll).map((one) => one.kind), ["megacrit", "success", "success", "fail", "fail"]);
});

test("a roll for a hidden token reads the same for players, and a roll without dice shows none", () => {
  const gm = entry([die(6, 3), die(2)]);
  // The players' copy of `dice.rolled` drops only the ids that would point at the hidden token.
  const players = { ...gm, type: "dice.rolled", character_id: null, foe_token_id: null, character_foe_id: null };
  assert.deepEqual(shown(players), shown(gm));
  assert.deepEqual(shown(entry([], { roll_string: "-1d6" })), []);
});

test("a payload without a chain falls back to the d6 chain; other dice are never split", () => {
  assert.deepEqual(shown(entry([{ value: 9 }])), [["9", "success", "6 + 3"]]);
  assert.deepEqual(shown(entry([{ value: 10, chain: [10] }], { roll_string: "1d10" })), [["10", "success", ""]]);
});
