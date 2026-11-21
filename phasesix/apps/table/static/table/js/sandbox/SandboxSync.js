// @ts-check
import { rollExploding } from "../diceResult.js";
import { OfflineSync } from "../OfflineSync.js";

/** @typedef {import("../types.js").DicePreferences} DicePreferences */
/** @typedef {import("../types.js").DiceRoll} DiceRoll */
/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").ServerMessage} ServerMessage */

/**
 * The sandbox's own roll (`sandbox.py`): `dice` d6, every die of at least `minimum` a success.
 * @typedef {{header: string, dice: number, minimum: number}} SandboxRoll
 */

/**
 * How the visitor's rolls look: the Dice settings, and the colour of a "player" tint (null: the
 * automatic one).
 * @typedef {DicePreferences & {player_color: string | null}} RollLook
 */

/**
 * The server of the "Try the table" sandbox: OfflineSync with the page's demo scene, so the table
 * works as it does offline and nothing leaves the browser. It also rolls the dice of the
 * sandbox bar, and every roll, initiative included, shows the visitor's dice settings.
 */
export class SandboxSync extends OfflineSync {
  /**
   * @param {ConstructorParameters<typeof OfflineSync>[0] & {roll: SandboxRoll,
   *   savedViews?: import("../types.js").SavedView[]}} options  `savedViews`: the views the
   *   scene comes with; the visitor's own are added to them, in memory
   */
  constructor({ roll, savedViews = [], ...options }) {
    super(options);
    this.roll = roll;
    this.savedViews = savedViews;
    /** The look of the visitor's rolls; the page sets it once the table has its settings. */
    /** @type {() => RollLook | null} */
    this.rollLook = () => null;
  }

  /**
   * Roll the sandbox's dice like the campaign roller: a 6 explodes. The dice land on the token,
   * if one is given, else in the middle of the table.
   * @param {ObjectData | null} token
   */
  rollDice(token) {
    const dice = rollExploding(this.roll.dice);
    this._reply({
      type: "dice.rolled",
      roll_id: crypto.randomUUID(),
      at: Date.now(),
      by_user_id: this.me.user_id,
      character_id: token?.character_id ?? null,
      foe_token_id: token?.foe_id != null ? token.id : null,
      header: this.roll.header,
      description: "",
      roll_string: `${this.roll.dice}d6`,
      modifier: 0,
      minimum_roll: this.roll.minimum,
      total: dice.reduce((sum, die) => sum + die.value, 0),
      dice,
      skin: "",
      effects: {},
    });
  }

  /** A die the visitor places is in their dice skin, like the scene's own die. */
  _dieSkin() {
    return this.rollLook()?.skin || super._dieSkin();
  }

  /**
   * Every roll, the combat tracker's too, in the visitor's dice settings.
   * @param {ServerMessage} message
   */
  _reply(message) {
    const look = message.type === "dice.rolled" ? this.rollLook() : null;
    super._reply(look ? { ...message, ...look } : message);
  }
}
