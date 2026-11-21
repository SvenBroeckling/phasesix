// @ts-check
import { Access } from "./access.js";
import { Emitter } from "./Emitter.js";
import { carriedPatch, carryChange, keptOnGridChange, tokensOn } from "./objects/grid.js";
import { createObject } from "./objects/registry.js";

/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./types.js").ServerMessage} ServerMessage */
/** @typedef {import("./types.js").Me} Me */
/** @typedef {import("./types.js").TableInfo} TableInfo */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

const TRANSFORM_KEYS = new Set(["x", "y", "width", "height", "rotation"]);

/**
 * @typedef {Object} StoreEvents
 * @property {TableObject} added
 * @property {TableObject} changed  state changed (not emitted for transform-only previews)
 * @property {TableObject} moved  position/size/rotation changed
 * @property {TableObject} removed
 * @property {{me: Me, table: TableInfo, first: boolean}} state  full (re-)sync received
 * @property {TableInfo} table  the table's settings changed (`table.updated`)
 * @property {{message: string, id?: string, code?: string}} error
 * @property {{id: string, action: "set" | "roll", value: number, by: number | null}} die  a die
 *   was set or rolled; emitted right before its upsert, so it can animate to the new value
 * @property {{id: string, kind: string, ms: number}} fling  a die or prop was tossed (`fling` on the upsert):
 *   emitted right before its upsert, after `die`, so it can fly to its new box
 */

/**
 * All objects on the table, keyed by id. Applies server messages and keeps the last state the
 * server confirmed for each object, so rejected local changes can be reverted.
 *
 * It carries the table's `Access` (`store.access`): the state that decides it (`me`, the player
 * permissions) arrives here, and it is updated before the state's objects are.
 *
 * @extends {Emitter<StoreEvents>}
 */
export class ObjectStore extends Emitter {
  /** @param {Access} [access]  what the user sees and may do; a player's without one */
  constructor(access = new Access()) {
    super();
    this.access = access;
    /** @type {Map<string, TableObject>} */
    this.objects = new Map();
    /** @type {Map<string, ObjectData>} */
    this.confirmed = new Map();
    /** Objects the local user is dragging; remote changes to them are not shown until release. */
    /** @type {Set<string>} */
    this.interacting = new Set();
    /** @type {TableInfo | null} */
    this.table = null;
    /** True while a `state` is applied: its objects appear without a fade. */
    this._resetting = false;
    /**
     * True from a `state`'s arrival until its `state` event was handled: whoever follows the
     * access object's `change` and the `state` event alike acts once, on the event.
     */
    this.applyingState = false;
    /**
     * Ids of the tokens a battlemap carries while someone else moves it, per map id: chosen at
     * its first preview, until the server confirms the map again. Reverting the map reverts them.
     * @type {Map<string, string[]>}
     */
    this.carrying = new Map();
  }

  /** Who the user is (the state's `me`); what they may do is `access`'s to say. @returns {Me} */
  get me() {
    return this.access.me;
  }

  set me(me) {
    this.access.me = me;
  }

  /** @param {string} id */
  get(id) {
    return this.objects.get(id);
  }

  /** @returns {TableObject[]} */
  all() {
    return [...this.objects.values()];
  }

  /** @param {ServerMessage} message */
  apply(message) {
    switch (message.type) {
      case "state":
        this._reset(message);
        break;
      case "object.upserted":
        if (message.die) this.emit("die", { id: message.object.id, action: message.die.action, value: message.die.value, by: message.by ?? null });
        if (message.fling) this.emit("fling", { id: message.object.id, kind: message.object.kind, ms: Number(message.fling.ms) || 0 });
        this.upsert(message.object);
        break;
      case "object.preview": {
        const object = this.objects.get(message.id);
        if (object && !this.interacting.has(message.id)) {
          const before = { ...object.data };
          object.applyPatch(message.patch);
          this.emit("moved", object);
          // Only the GM's moves carry hidden tokens (the GM is the campaign's one creator).
          this._carry(before, object, this.access.isGm && message.by === this.access.userId);
        }
        break;
      }
      case "table.updated":
        this.table = message.table;
        this.access.update({ permissions: message.table.player_permissions });
        this.emit("table", message.table);
        break;
      case "object.deleted":
        // Players lose objects the GM hides as deletions: they fade out.
        this.remove(message.id, !this.access.seesHidden);
        break;
      case "error":
        if (message.id) this.revert(message.id);
        this.emit("error", { message: message.message, id: message.id, code: message.code });
        break;
      default:
        console.warn("[table] unknown message", message);
    }
  }

  /** @param {ObjectData} data */
  upsert(data) {
    this.confirmed.set(data.id, data);
    // The server carried the tokens too; their own upserts follow.
    this.carrying.delete(data.id);
    const existing = this.objects.get(data.id);
    if (!existing) {
      const object = createObject(data);
      // Players get objects the GM reveals as new ones: they fade in (not those of a state).
      if (!this._resetting && this.table !== null && !this.access.seesHidden) object.fadeIn();
      this.objects.set(data.id, object);
      this.emit("added", object);
      return;
    }
    if (this.interacting.has(data.id)) return;
    // A changed kind needs another class.
    if (existing.kind !== data.kind) {
      this.remove(data.id);
      this.upsert(data);
      return;
    }
    existing.setData(data);
    this.emit("changed", existing);
    this.emit("moved", existing);
  }

  /**
   * Drop an object at once; with `fade` only its element lingers while fading out.
   * @param {string} id
   * @param {boolean} [fade]
   */
  remove(id, fade = false) {
    const object = this.objects.get(id);
    this.confirmed.delete(id);
    this.interacting.delete(id);
    this.carrying.delete(id);
    if (!object) return;
    this.objects.delete(id);
    object.destroy(fade);
    this.emit("removed", object);
  }

  /**
   * Show the last confirmed server state again.
   * @param {string} id
   */
  revert(id) {
    for (const carried of this.carrying.get(id) || []) this.revert(carried);
    this.carrying.delete(id);
    const object = this.objects.get(id);
    const data = this.confirmed.get(id);
    if (!object || !data) return;
    object.setData(data);
    this.emit("changed", object);
    this.emit("moved", object);
  }

  /**
   * The tokens a battlemap carries, judged with the map in its state before a move; remembered
   * until the server confirms the map.
   * @param {ObjectData} map  the map before the move
   * @returns {string[]}
   */
  carriedBy(map) {
    let ids = this.carrying.get(map.id);
    if (!ids) {
      const table = this.all().map((object) => (object.id === map.id ? map : object.data));
      ids = tokensOn(table, map).map((token) => token.id);
      this.carrying.set(map.id, ids);
    }
    return ids;
  }

  /**
   * Carry the tokens on a battlemap along with someone else's preview of it, like the server
   * does with the final change.
   * @param {ObjectData} before  the map before the preview
   * @param {TableObject} map
   * @param {boolean} includeHidden  false when a player moves the map
   */
  _carry(before, map, includeHidden) {
    const change = carryChange(before, map.data);
    if (!change) return;
    for (const id of this.carriedBy(before)) {
      const token = this.objects.get(id);
      if (!token || this.interacting.has(id)) continue;
      if ((token.data.hidden && !includeHidden) || (keptOnGridChange(token.data) && !change.box)) continue;
      token.applyPatch(carriedPatch({ ...token.data, data: token.data.data }, before, map.data));
      this.emit("moved", token);
    }
  }

  /**
   * Apply a local, not yet confirmed change. Nothing changes while the table is read-only: the
   * gates before this (`Access`) keep every tool from getting here, and this holds if one didn't.
   * @param {string} id
   * @param {ObjectPatch} patch
   */
  patchLocal(id, patch) {
    const object = this.objects.get(id);
    if (!object || this.access.readOnly) return;
    object.applyPatch(patch);
    if (Object.keys(patch).some((key) => !TRANSFORM_KEYS.has(key))) this.emit("changed", object);
    this.emit("moved", object);
  }

  /** @param {Iterable<string>} ids */
  beginInteraction(ids) {
    for (const id of ids) this.interacting.add(id);
  }

  /** @param {Iterable<string>} ids */
  endInteraction(ids) {
    for (const id of ids) this.interacting.delete(id);
  }

  /** @param {{me: Me, table: TableInfo, objects: ObjectData[]}} state */
  _reset(state) {
    const first = this.table === null;
    this.applyingState = true;
    try {
      this._replace(state);
      this.emit("state", { me: state.me, table: state.table, first });
    } finally {
      this.applyingState = false;
    }
  }

  /** @param {{me: Me, table: TableInfo, objects: ObjectData[]}} state */
  _replace(state) {
    this.table = state.table;
    this.access.update({ me: state.me, permissions: state.table?.player_permissions });
    this.interacting.clear();
    this.carrying.clear();
    const ids = new Set(state.objects.map((object) => object.id));
    for (const id of [...this.objects.keys()]) {
      if (!ids.has(id)) this.remove(id);
    }
    this._resetting = true;
    try {
      for (const object of state.objects) this.upsert(object);
    } finally {
      this._resetting = false;
    }
  }
}
