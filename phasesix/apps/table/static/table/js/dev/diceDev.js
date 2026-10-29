// @ts-check
import { chainOf } from "../diceResult.js";
import { diceEffectNames } from "../DiceEffects.js";
import { setReduceEffects } from "../effectSettings.js";
import { diceSkinNames } from "../diceSkins.js";

/** @typedef {import("../types.js").DiceRoll} DiceRoll */

/**
 * Fake `dice.rolled` messages for the dev harness: big pools, long chains, megacrits, both skins
 * and every effect. `window.fakeRoll(options)` is there for scripted checks too.
 */

const sync = /** @type {any} */ (window).sync;
let rollId = 0;

/** A d6 that explodes on 6, like apps/characters/dice.py. */
function rollSingle() {
  let value = 1 + Math.floor(Math.random() * 6);
  while (value % 6 === 0) value += 1 + Math.floor(Math.random() * 6);
  return value;
}

/**
 * @param {{count?: number, values?: number[], skin?: string, effects?: Record<string, string>,
 *   effect_tint?: "event" | "player", player_color?: string | null,
 *   character_id?: number | null, foe_token_id?: string | null, header?: string,
 *   minimum_roll?: number, modifier?: number, dice?: {value: number, chain: number[]}[]}} [options]
 * @returns {DiceRoll}
 */
function fakeRoll(options = {}) {
  const values = options.dice?.map((die) => die.value) || options.values || Array.from({ length: options.count || 6 }, rollSingle).sort((a, b) => b - a);
  const modifier = options.modifier || 0;
  /** @type {DiceRoll} */
  const roll = {
    type: "dice.rolled",
    roll_id: ++rollId,
    at: Date.now(),
    by_user_id: 2,
    character_id: options.character_id === undefined ? 11 : options.character_id,
    foe_token_id: options.foe_token_id ?? null,
    header: options.header || "Perception",
    description: "",
    roll_string: `${values.length}d6${modifier ? (modifier > 0 ? `+${modifier}` : modifier) : ""}`,
    modifier,
    minimum_roll: options.minimum_roll ?? 5,
    total: values.reduce((sum, value) => sum + value, 0) + modifier,
    dice: options.dice || values.map((value) => ({ value, chain: chainOf(value) })),
    skin: options.skin || skinSelect.value,
    effects: options.effects || effectsFromPanel(),
    effect_tint: options.effect_tint || /** @type {"event" | "player"} */ (tintSelect.value),
    player_color: options.player_color !== undefined ? options.player_color : colorSelect.value === "auto" ? null : colorSelect.value,
  };
  sync.emit("message", roll);
  return roll;
}

const params = new URLSearchParams(window.location.search);
const panel = document.createElement("div");
panel.className = "dice-dev";
panel.hidden = params.get("panel") === "0";

const skinSelect = select(diceSkinNames());
const effectSelects = Object.fromEntries(
  ["one", "six", "explode", "crit", "megacrit"].map((event) => [event, select(diceEffectNames(), { one: "shake", six: "glow", explode: "burst", crit: "glow", megacrit: "flash" }[event])]),
);
const anchorSelect = select(["Sir Aldric (token)", "no token"]);
// The roller's effect colour: the events' own or theirs (chosen, or automatic from the user id).
const tintSelect = select(["event", "player"]);
const colorSelect = select(["auto", "#4fb3ff", "#ff6fcf", "#4cd964", "#feca57"]);

function effectsFromPanel() {
  return Object.fromEntries(Object.entries(effectSelects).map(([event, element]) => [event, element.value]));
}

const anchor = () => (anchorSelect.value === "no token" ? { character_id: null } : { character_id: 11 });

panel.append(
  label("Skin", skinSelect),
  ...Object.entries(effectSelects).map(([event, element]) => label(`Effect: ${event}`, element)),
  label("Anchor", anchorSelect),
  label("Effect colour", tintSelect),
  label("Player colour", colorSelect),
  button("6 dice", () => fakeRoll({ count: 6, ...anchor() })),
  button("36 dice", () => fakeRoll({ count: 36, ...anchor() })),
  button("Chain 6 + 5", () => fakeRoll({ values: [11, 4, 2], ...anchor() })),
  button("Chain 6 + 6 + 5 (megacrit)", () => fakeRoll({ values: [17, 5, 3], ...anchor() })),
  button("Long chain 6×4 + 3", () => fakeRoll({ values: [27, 1], ...anchor() })),
  // 2d10 from a free roll string: a 6 explodes there too, faces above 6 land blank on a d6.
  button("d10 pool (6 + 10, 9)", () => fakeRoll({ dice: [{ value: 16, chain: [6, 10] }, { value: 9, chain: [9] }], header: "2d10", ...anchor() })),
  button("Ones (fail)", () => fakeRoll({ values: [1, 1, 2], ...anchor() })),
  button("Two rolls at once", () => {
    fakeRoll({ count: 4, ...anchor() });
    fakeRoll({ count: 5, header: "Stealth", character_id: null, skin: skinSelect.value === "light" ? "dark" : "light" });
  }),
  label("Reduce effects", checkbox((checked) => setReduceEffects(checked))),
);
document.body.append(panel);
const toggle = button("Dice", () => (panel.hidden = !panel.hidden));
toggle.className = "dice-dev__toggle";
toggle.hidden = params.get("panel") === "0";
document.body.append(toggle);
Object.assign(window, { fakeRoll });

/**
 * @param {string[]} options
 * @param {string} [selected]
 */
function select(options, selected) {
  const element = document.createElement("select");
  for (const option of options) element.append(new Option(option, option, false, option === selected));
  return element;
}

/**
 * @param {string} text
 * @param {HTMLElement} control
 */
function label(text, control) {
  const element = document.createElement("label");
  element.append(`${text} `, control);
  return element;
}

/**
 * @param {string} text
 * @param {() => void} onClick
 */
function button(text, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = text;
  element.addEventListener("click", onClick);
  return element;
}

/** @param {(checked: boolean) => void} onChange */
function checkbox(onChange) {
  const element = document.createElement("input");
  element.type = "checkbox";
  element.addEventListener("change", () => onChange(element.checked));
  return element;
}
