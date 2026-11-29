// @ts-check

/**
 * The rules side of a dice roll, shared by the tray and the result card: how an exploding die's
 * value splits into its chain, and how a die counts (fail, success, crit, megacrit).
 * Follows `apps/characters/dice.py` and `campaigns.Roll`: a die whose running sum is a multiple
 * of 6 explodes into another die, so a stored value is the sum of its chain. Free roll strings
 * can roll other dice ("2d10"); their faces can be above 6, so trust the server's chain.
 */

/** @typedef {import("./types.js").DiceRoll} DiceRoll */
/** @typedef {import("./types.js").RolledDie} RolledDie */
/** @typedef {"fail" | "success" | "crit" | "megacrit"} DieClass */

const CRIT = 11;
const MEGACRIT = 17;

/**
 * The chain of single d6 behind a stored value: 11 → [6, 5], 17 → [6, 6, 5]. Only a fallback
 * for payloads without a chain: it is wrong for other dice.
 * @param {number} value
 * @returns {number[]}
 */
export function chainOf(value) {
  const v = Math.max(1, Math.round(value));
  const chain = Array(Math.floor(v / 6)).fill(6);
  if (v % 6) chain.push(v % 6);
  return chain;
}

/**
 * Roll d6 like the campaign roller: a 6 rolls again and adds up. Highest first.
 * @param {number} count
 * @returns {{value: number, chain: number[]}[]}
 */
export function rollExploding(count) {
  return Array.from({ length: count }, () => {
    let value = 0;
    let face;
    do {
      face = 1 + Math.floor(Math.random() * 6);
      value += face;
    } while (face === 6);
    return { value, chain: chainOf(value) };
  }).sort((a, b) => b.value - a.value);
}

/**
 * The dice of a payload, each with a chain that adds up to its value (rebuilt as d6 when the
 * server's chain is missing or does not match).
 * @param {Pick<DiceRoll, "dice">} roll
 * @returns {RolledDie[]}
 */
export function rolledDice(roll) {
  return (Array.isArray(roll.dice) ? roll.dice : []).flatMap((die) => {
    const value = Number(die?.value);
    if (!Number.isFinite(value) || value < 1) return [];
    const chain = Array.isArray(die.chain) ? die.chain.map(Number) : [];
    const valid =
      chain.length > 0 &&
      chain.every((face) => Number.isInteger(face) && face >= 1) &&
      chain.reduce((sum, face) => sum + face, 0) === value;
    return [{ value, chain: valid ? chain : chainOf(value) }];
  });
}

/**
 * @param {number} value
 * @param {number} minimum  the roll's minimum_roll
 * @param {boolean} [canCrit]  false for an attack mode without crits (burst fire): 11+ is a success
 * @returns {DieClass}
 */
export function dieClass(value, minimum, canCrit = true) {
  if (canCrit && value >= MEGACRIT) return "megacrit";
  if (canCrit && value >= CRIT) return "crit";
  return value >= minimum ? "success" : "fail";
}

/**
 * Whether a roll's dice can crit: only an explicit `can_crit: false` (an attack mode without
 * crits, `campaigns.Roll.can_crit`) turns them off; older payloads lack the field.
 * @param {{can_crit?: boolean}} roll
 */
export function canCrit(roll) {
  return roll.can_crit !== false;
}

/**
 * Dice that reach the minimum, as `campaigns.Roll.successes_count`.
 * @param {RolledDie[]} dice
 * @param {number} minimum
 */
export function successCount(dice, minimum) {
  return dice.filter((die) => die.value >= minimum).length;
}

/**
 * A roll's dice as the dice log writes them, like the roll list of the character and campaign
 * pages (`campaigns/_dice_socket_results.html`): one number per die, an exploded die as its sum
 * ("8", not "6 + 2"), classed like the result card's chips. `chain` keeps the single throws of an
 * exploded die ("6 + 2") for its tooltip, empty for a die that did not explode.
 * @param {Pick<DiceRoll, "dice" | "minimum_roll" | "can_crit">} roll  a `dice.rolled` or a dice log entry
 * @returns {{text: string, kind: DieClass, chain: string}[]}
 */
export function logDice(roll) {
  const minimum = Number(roll.minimum_roll) || 0;
  const crits = canCrit(roll);
  return rolledDice(roll).map((die) => ({
    text: String(die.value),
    kind: dieClass(die.value, minimum, crits),
    chain: die.chain.length > 1 ? die.chain.join(" + ") : "",
  }));
}

/**
 * The running sum of a chain for the badge: "6 + …" while it explodes, "6 + 5 = 11" at the end
 * ("9" for a single die above 6).
 * @param {number[]} faces  the faces landed so far
 * @param {boolean} done  the chain is complete
 */
export function chainText(faces, done) {
  const sum = faces.reduce((total, face) => total + face, 0);
  if (done && faces.length === 1) return String(sum);
  return done ? `${faces.join(" + ")} = ${sum}` : `${faces.join(" + ")} + …`;
}
