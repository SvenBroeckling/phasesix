// @ts-check
/**
 * PhaseSix's dice rules in the browser, as the frozen apps/table had them in `diceResult.js` and
 * `OfflineCombat.js` (decision D13: they left Taflor's core):
 *
 * - A W6 explodes: each 6 rolls again and adds up, so a die is the sum of its chain (6 + 5 = 11).
 *   Other dice (d10, d20) are a single throw (`apps/characters/dice.py`).
 * - A die of 11 or more is a crit, 17 or more a megacrit, as long as the roll can crit (an attack
 *   mode without crits, burst fire, sends `can_crit: false`) and it is a W6 roll
 *   (`campaigns.Roll.shows_crits`). Otherwise a die at or above the minimum is a success, below it
 *   a fail.
 * - The successes line counts the dice at or above the minimum (`campaigns.Roll.successes_count`).
 *
 * The server's dice system `phasesix` (tp/dice.py) rolls the real rolls and puts the minimum and
 * the crit switch into `RollResult.ext.phasesix` (`{minimum, can_crit}`, Taflor E7b). This module
 * only reads them, from frozen copies, plus the `diceSystems` entry for pages that roll in the
 * browser. No imports: the functions are pure and the tests call them directly.
 */

/** A die of at least this value is a crit. */
export const CRIT = 11;
/** A die of at least this value is a megacrit. */
export const MEGACRIT = 17;
/** The minimum of a browser roll without one in its context (`campaigns.Roll.minimum_roll`). */
export const DEFAULT_MINIMUM = 5;
/** At most this many dice per roll, as the core's standard rolls (`dice.MAX_STANDARD_DICE`). */
export const MAX_DICE = 100;
/** An exploding chain stops after this many faces, so a broken random source can't loop. */
export const MAX_CHAIN = 50;

/** `5d6`, `2d6+1`, `d20`, `3W6-2`, like the core's standard rolls (`dice.STANDARD_ROLL`). */
const EXPRESSION = /^\s*(\d{1,3})?\s*[dDwW]\s*(\d{1,4})\s*(?:([+-])\s*(\d{1,4}))?\s*$/;
/** The sides of a roll string, `"3d6+1"` → 6 (`campaigns.Roll.die_sides`). */
const ROLL_SIDES = /^\s*\d*\s*[dDwW]\s*(\d{1,4})/;

/** @typedef {"fail" | "success" | "crit" | "megacrit"} DieClass */
/** @typedef {{value: number, chain: number[], sides?: number}} Die  a die as the core groups it */
/** @typedef {{minimum: number | null, canCrit: boolean}} Rules  what `ext.phasesix` says */

/**
 * The roll's `ext.phasesix` as rules, or null when the roll has none (a roll of another system,
 * of an older server, or a player's copy of a hidden token's roll, whose `ext` is null).
 * @param {any} roll
 * @returns {Rules | null}
 */
export function rulesOf(roll) {
  const own = roll?.ext?.phasesix;
  if (!own || typeof own !== "object" || Array.isArray(own)) return null;
  const minimum = typeof own.minimum === "number" && Number.isFinite(own.minimum) ? own.minimum : null;
  return { minimum, canCrit: own.can_crit !== false };
}

/**
 * The sides of a die: its own, else the roll string's, else a W6 (old rolls named none).
 * @param {{sides?: unknown}} die
 * @param {any} roll
 */
export function sidesOf(die, roll) {
  if (Number.isInteger(die?.sides) && /** @type {number} */ (die.sides) > 0) return /** @type {number} */ (die.sides);
  const match = typeof roll?.roll_string === "string" ? ROLL_SIDES.exec(roll.roll_string) : null;
  return match ? Number(match[1]) : 6;
}

/**
 * How one die counts (`diceResult.dieClass` of the frozen apps/table).
 * @param {number} value  the die's value, the sum of its chain
 * @param {number | null} minimum  null: the roll has none, so a die is neither success nor fail
 * @param {boolean} crits  the die can crit: a W6 of a roll that can crit
 * @returns {DieClass | null}
 */
export function dieClass(value, minimum, crits) {
  if (crits && value >= MEGACRIT) return "megacrit";
  if (crits && value >= CRIT) return "crit";
  if (minimum === null) return null;
  return value >= minimum ? "success" : "fail";
}

/**
 * The `dice.classify` provider: the class of one die for its chip in the tray and the dice log.
 * None without `ext.phasesix`, so a roll without it shows plain chips.
 * @param {Die} die  a frozen copy: `{value, chain, sides?}`
 * @param {any} roll  a frozen copy of the `dice.rolled` or the log entry
 * @returns {DieClass[]}
 */
export function classify(die, roll) {
  const rules = rulesOf(roll);
  const value = Number(die?.value);
  if (!rules || !Number.isFinite(value)) return [];
  const kind = dieClass(value, rules.minimum, rules.canCrit && sidesOf(die, roll) === 6);
  return kind ? [kind] : [];
}

/**
 * The dice of a roll's faces, as the core groups them (`diceResult.rolledDice` of the table
 * client): a face marked `exploded` and the faces after it, up to the first one that did not
 * explode, are one die. A stored die with its own `chain` (old log entries) is kept as it is.
 * Faces that are not whole numbers of at least 1 are dropped.
 * @param {any} roll
 * @returns {Die[]}
 */
export function rolledDice(roll) {
  const faces = Array.isArray(roll?.dice) ? roll.dice : [];
  /** @type {Die[]} */
  const dice = [];
  /** @type {number[]} */
  let chain = [];
  const close = () => {
    if (chain.length) dice.push({ value: chain.reduce((sum, face) => sum + face, 0), chain });
    chain = [];
  };
  for (const face of faces) {
    const value = Number(face?.value);
    // No die shows less than 1 (the frozen rolledDice dropped such values too).
    if (!Number.isInteger(value) || value < 1) continue;
    if (Array.isArray(face.chain) && face.chain.length > 1) {
      close();
      dice.push({ value, chain: face.chain.map(Number) });
      continue;
    }
    chain.push(value);
    if (face.exploded !== true) close();
  }
  close();
  return dice;
}

/**
 * What the successes line says: the dice at or above the minimum and the minimum, or null when
 * the roll has no `ext.phasesix` or no minimum in it.
 * @param {any} roll
 * @returns {{count: number, minimum: number} | null}
 */
export function successes(roll) {
  const rules = rulesOf(roll);
  if (!rules || rules.minimum === null) return null;
  const minimum = rules.minimum;
  return { count: rolledDice(roll).filter((die) => die.value >= minimum).length, minimum };
}

/**
 * The `dice.summary` provider, with the plugin's `t`: "Successes: 3 (on 5+)", plain text. None
 * for an initiative roll: only its total counts.
 * @param {(key: string, vars?: Record<string, unknown>) => string} t
 * @returns {(roll: any) => string | null}
 */
export function summaryWith(t) {
  return (roll) => {
    if (roll?.initiative === true) return null;
    const line = successes(roll);
    return line ? t("dice.successes", line) : null;
  };
}

/**
 * The roll's own classes from its dice, for `RollResult.classes`: megacrit and crit when a die
 * is one, then success when a die reached the minimum, else fail (the result card of the frozen
 * apps/table: `is-megacrit`, `is-crit`, `is-fail`).
 * @param {number[]} values  the dice's values
 * @param {number} minimum
 * @param {boolean} crits
 * @returns {DieClass[]}
 */
export function rollClasses(values, minimum, crits) {
  const kinds = new Set(values.map((value) => dieClass(value, minimum, crits)));
  /** @type {DieClass[]} */
  const classes = [];
  if (kinds.has("megacrit")) classes.push("megacrit");
  if (kinds.has("crit")) classes.push("crit");
  classes.push(values.some((value) => value >= minimum) ? "success" : "fail");
  return classes;
}

/**
 * @typedef {{expression: string, count: number, sides: number, modifier: number}} Plan
 */

/**
 * The `diceSystems` entry's parser: `NdS` and `NdS±M`.
 * @param {string} expression
 * @returns {Plan}  throws a RangeError when PhaseSix can't roll it
 */
export function parse(expression) {
  const match = typeof expression === "string" ? EXPRESSION.exec(expression) : null;
  const count = Number(match?.[1] || 1);
  const sides = Number(match?.[2]);
  if (!match || count < 1 || count > MAX_DICE || sides < 2) throw new RangeError(`not a PhaseSix roll: ${JSON.stringify(expression)}`);
  const modifier = Number(match[4] || 0) * (match[3] === "-" ? -1 : 1);
  return { expression: expression.trim(), count, sides, modifier };
}

/**
 * One die's chain: a W6 rolls again on each 6.
 * @param {number} sides
 * @param {() => number} random  values in [0, 1)
 */
function throwDie(sides, random) {
  const chain = [];
  let face;
  do {
    face = 1 + Math.floor(random() * sides);
    chain.push(face);
  } while (sides === 6 && face === 6 && chain.length < MAX_CHAIN);
  return chain;
}

/**
 * The `diceSystems` entry's roll, in the server's shape (`RollResult`): the dice highest first
 * like the campaign roller, each die's faces in a row with every face that rolled again marked
 * `exploded`, the roll's classes, and `ext.phasesix` for the chips and the successes line.
 * @param {Plan} plan
 * @param {{minimum?: unknown, can_crit?: unknown}} context  the roll's minimum and crit switch, if any
 * @param {() => number} random  values in [0, 1)
 */
export function evaluate(plan, context, random) {
  const minimum = Number.isInteger(context?.minimum) && /** @type {number} */ (context.minimum) >= 0 ? /** @type {number} */ (context.minimum) : DEFAULT_MINIMUM;
  const canCrit = context?.can_crit !== false;
  const chains = Array.from({ length: plan.count }, () => throwDie(plan.sides, random));
  const sum = (/** @type {number[]} */ chain) => chain.reduce((total, face) => total + face, 0);
  chains.sort((a, b) => sum(b) - sum(a));
  const values = chains.map(sum);
  return {
    expression: plan.expression,
    dice: chains.flatMap((chain) => chain.map((value, index) => ({ sides: plan.sides, value, exploded: index < chain.length - 1 }))),
    total: values.reduce((total, value) => total + value, 0) + plan.modifier,
    classes: rollClasses(values, minimum, canCrit && plan.sides === 6),
    detail: { modifier: plan.modifier },
    ext: { phasesix: { minimum, can_crit: canCrit } },
  };
}

/**
 * How a token's source rolls initiative in the browser: as its record says when the server sent
 * a spec (`SourceRecord.initiative`: quickness or dexterity d6, `combat.initiative_dice`), else
 * the rule of the frozen apps/table's `OfflineCombat`: 3W6 for characters and pets, whose players
 * roll for them, 2W6 for everyone else. Both explode.
 * @param {any} record  the token's source, or null
 * @returns {{expression: string, tiebreak?: number[]}}
 */
export function initiative(record) {
  const own = record?.initiative;
  if (own && typeof own === "object" && typeof own.expression === "string") return own;
  return { expression: record?.kind === "character" || record?.kind === "pet" ? "3d6" : "2d6" };
}
