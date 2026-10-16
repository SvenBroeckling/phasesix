// @ts-check
import { chainOf } from "./diceResult.js";

/** @typedef {import("./types.js").Combat} Combat */
/** @typedef {import("./types.js").CombatRequest} CombatRequest */
/** @typedef {import("./types.js").DiceRoll} DiceRoll */
/** @typedef {import("./types.js").Me} Me */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").TokenSource} TokenSource */

/**
 * @typedef {Object} OfflineCombatant
 * @property {string} token_id
 * @property {number | null} initiative
 * @property {number} tiebreak
 */

/**
 * @typedef {Object} OfflineCombatState
 * @property {number} round
 * @property {boolean} started
 * @property {string | null} active
 * @property {OfflineCombatant[]} combatants  in join order
 */

/**
 * The combat seed of the dev harness: like a snapshot, without `rolled`.
 * @typedef {{round?: number, started?: boolean, active?: string | null,
 *   combatants: {token_id: string, initiative: number | null}[]}} CombatSeed
 */

/**
 * @typedef {{combat?: Combat | null, roll?: DiceRoll, error?: {message: string, code?: string}}} CombatAnswer
 *   `combat`: the new snapshot when anything changed (null: the combat ended)
 */

/**
 * The server's combat rules for OfflineSync (contract-combat.md): permissions, order, rounds and
 * the per-group snapshot. Rolls are 3d6 for characters and 2d6 for everyone else.
 */
export class OfflineCombat {
  /**
   * @param {{me: Me, objects: Map<string, ObjectData>, sources: TokenSource[], rollOnSite?: boolean,
   *   seed?: CombatSeed | null}} options
   */
  constructor({ me, objects, sources, rollOnSite = true, seed = null }) {
    this.me = me;
    this.objects = objects;
    this.sources = sources;
    this.rollOnSite = rollOnSite;
    /** @type {OfflineCombatState | null} */
    this.state = seed
      ? {
          round: seed.round ?? 1,
          started: !!seed.started,
          active: seed.active ?? null,
          combatants: seed.combatants.map((entry) => ({ ...entry, tiebreak: Math.random() })),
        }
      : null;
  }

  /**
   * The snapshot as the local user's group receives it.
   * @returns {Combat | null}
   */
  snapshot() {
    const state = this.state;
    if (!state) return null;
    const visible = this._ordered().filter((entry) => this.me.is_gm || this._visible(entry.token_id));
    let active = state.active;
    if (active && !visible.some((entry) => entry.token_id === active)) active = "hidden";
    return {
      round: state.round,
      started: state.started,
      active,
      combatants: visible.map(({ token_id, initiative }) => ({ token_id, initiative, rolled: initiative !== null })),
    };
  }

  /**
   * @param {CombatRequest} request
   * @returns {CombatAnswer}
   */
  handle(request) {
    const gm = this.me.is_gm;
    const state = this.state;
    switch (request.type) {
      case "combat.add": {
        const ids = this._tokens(request.token_ids);
        if (!ids) return denied();
        const combat = state || (this.state = { round: 1, started: false, active: null, combatants: [] });
        for (const id of ids) {
          if (!combat.combatants.some((entry) => entry.token_id === id)) {
            combat.combatants.push({ token_id: id, initiative: null, tiebreak: Math.random() });
          }
        }
        return { combat: this.snapshot() };
      }
      case "combat.remove": {
        const ids = state && this._tokens(request.token_ids);
        if (!state || !ids) return denied();
        for (const id of ids) this.dropToken(id);
        return { combat: this.snapshot() };
      }
      case "combat.roll": {
        if (!state) return denied();
        const ids =
          "who" in request
            ? gm
              ? state.combatants.filter((entry) => entry.initiative === null && !this._isPc(entry.token_id)).map((entry) => entry.token_id)
              : null
            : this._tokens(request.token_ids)?.filter((id) => state.combatants.some((entry) => entry.token_id === id));
        if (!ids) return denied();
        if (!ids.length) return {};
        if (!this.rollOnSite) return { error: { message: "Roll your dice and enter the result", code: "combat.manual" } };
        /** @type {DiceRoll | undefined} */
        let roll;
        for (const id of ids) {
          roll = this._roll(id);
          this._entry(id).initiative = roll.total;
        }
        this._autoBegin();
        return { combat: this.snapshot(), roll };
      }
      case "combat.set_initiative": {
        const ids = state && this._tokens([request.token_id]);
        const value = Number(request.value);
        if (!state || !ids || !Number.isInteger(value) || value < -99 || value > 999) return denied();
        const entry = state.combatants.find((candidate) => candidate.token_id === request.token_id);
        if (!entry) return denied();
        entry.initiative = value;
        this._autoBegin();
        return { combat: this.snapshot() };
      }
      case "combat.begin":
        if (!state || !gm) return denied();
        this._begin();
        return { combat: this.snapshot() };
      case "combat.next":
      case "combat.prev": {
        if (!state?.started) return denied();
        const mine = state.active !== null && this._mayControl(state.active);
        if (!gm && !(request.type === "combat.next" && mine)) return denied();
        this._step(request.type === "combat.next" ? 1 : -1);
        return { combat: this.snapshot() };
      }
      case "combat.activate":
        if (!state?.started || !gm || !state.combatants.some((entry) => entry.token_id === request.token_id)) return denied();
        state.active = request.token_id;
        return { combat: this.snapshot() };
      case "combat.end":
        if (!state || !gm) return denied();
        this.state = null;
        return { combat: null };
      default:
        return denied();
    }
  }

  /**
   * A deleted token leaves the combat (CASCADE); the turn passes on if it was active.
   * @param {string} id
   * @returns {boolean} whether the combat changed
   */
  dropToken(id) {
    const state = this.state;
    const index = state ? state.combatants.findIndex((entry) => entry.token_id === id) : -1;
    if (!state || index < 0) return false;
    if (state.active === id) {
      const order = this._ordered();
      const next = order[order.findIndex((entry) => entry.token_id === id) + 1] || order[0];
      state.active = next && next.token_id !== id ? next.token_id : null;
    }
    state.combatants.splice(index, 1);
    return true;
  }

  _begin() {
    const state = /** @type {OfflineCombatState} */ (this.state);
    state.started = true;
    state.round = 1;
    state.active = this._ordered()[0]?.token_id ?? null;
  }

  _autoBegin() {
    const state = this.state;
    if (state && !state.started && state.combatants.length && state.combatants.every((entry) => entry.initiative !== null)) {
      this._begin();
    }
  }

  /** @param {1 | -1} step */
  _step(step) {
    const state = /** @type {OfflineCombatState} */ (this.state);
    const order = this._ordered();
    if (!order.length) return;
    const index = order.findIndex((entry) => entry.token_id === state.active);
    let next = index < 0 ? 0 : index + step;
    if (next >= order.length) {
      next = 0;
      state.round += 1;
    } else if (next < 0) {
      next = order.length - 1;
      state.round = Math.max(1, state.round - 1);
    }
    state.active = order[next].token_id;
  }

  /** By initiative and tiebreak once started (unrolled last), else in join order. */
  _ordered() {
    const state = this.state;
    if (!state) return [];
    if (!state.started) return [...state.combatants];
    return [...state.combatants].sort((a, b) => {
      if ((a.initiative === null) !== (b.initiative === null)) return a.initiative === null ? 1 : -1;
      return (b.initiative ?? 0) - (a.initiative ?? 0) || b.tiebreak - a.tiebreak;
    });
  }

  /** @param {string} id */
  _entry(id) {
    return /** @type {OfflineCombatant} */ (this.state?.combatants.find((entry) => entry.token_id === id));
  }

  /**
   * The ids when every one is a token the local user controls, else null.
   * @param {unknown} ids
   * @returns {string[] | null}
   */
  _tokens(ids) {
    if (!Array.isArray(ids) || !ids.length) return null;
    const valid = ids.every((id) => this.objects.get(id)?.kind === "token" && this._mayControl(id));
    return valid ? [...new Set(ids)] : null;
  }

  /** @param {string} id */
  _mayControl(id) {
    const object = this.objects.get(id);
    if (!object) return false;
    if (this.me.is_gm) return true;
    return !object.hidden && this.me.user_id !== null && object.controlled_by.includes(this.me.user_id);
  }

  /** @param {string} id */
  _visible(id) {
    const object = this.objects.get(id);
    return !!object && !object.hidden;
  }

  /**
   * A PC token: linked to a player's character or to its pet (the player rolls for both).
   * @param {string} id
   */
  _isPc(id) {
    if (this.objects.get(id)?.character_foe_id != null) return true;
    const characterId = this.objects.get(id)?.character_id;
    return characterId != null && this.sources.some((source) => source.kind === "character" && source.id === characterId);
  }

  /**
   * @param {string} id
   * @returns {DiceRoll}
   */
  _roll(id) {
    const object = /** @type {ObjectData} */ (this.objects.get(id));
    const count = this._isPc(id) ? 3 : 2;
    const dice = Array.from({ length: count }, () => {
      let value = 0;
      let face;
      do {
        face = 1 + Math.floor(Math.random() * 6);
        value += face;
      } while (face === 6);
      return { value, chain: chainOf(value) };
    }).sort((a, b) => b.value - a.value);
    const hidden = object.hidden && !this.me.is_gm;
    return {
      type: "dice.rolled",
      roll_id: crypto.randomUUID(),
      at: Date.now(),
      by_user_id: this.me.user_id,
      character_id: object.character_id,
      foe_token_id: object.foe_id != null ? object.id : null,
      header: "Initiative",
      description: object.name,
      roll_string: `${count}d6`,
      modifier: 0,
      minimum_roll: 5,
      total: dice.reduce((sum, die) => sum + die.value, 0),
      dice,
      skin: "",
      effects: {},
      ...(hidden ? {} : { token_id: id }),
      initiative: true,
    };
  }
}

/** @returns {CombatAnswer} */
function denied() {
  return { error: { message: "Not allowed" } };
}
