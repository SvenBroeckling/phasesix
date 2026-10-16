// @ts-check
import { Emitter } from "./Emitter.js";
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
 * @property {{message: string, id?: string}} error
 */

/**
 * All objects on the table, keyed by id. Applies server messages and keeps the last state the
 * server confirmed for each object, so rejected local changes can be reverted.
 *
 * @extends {Emitter<StoreEvents>}
 */
export class ObjectStore extends Emitter {
  constructor() {
    super();
    /** @type {Map<string, TableObject>} */
    this.objects = new Map();
    /** @type {Map<string, ObjectData>} */
    this.confirmed = new Map();
    /** Objects the local user is dragging; remote changes to them are not shown until release. */
    /** @type {Set<string>} */
    this.interacting = new Set();
    /** @type {Me} */
    this.me = { user_id: null, is_gm: false };
    /** @type {TableInfo | null} */
    this.table = null;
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
        this.upsert(message.object);
        break;
      case "object.preview": {
        const object = this.objects.get(message.id);
        if (object && !this.interacting.has(message.id)) {
          object.applyPatch(message.patch);
          this.emit("moved", object);
        }
        break;
      }
      case "object.deleted":
        this.remove(message.id);
        break;
      case "error":
        if (message.id) this.revert(message.id);
        this.emit("error", { message: message.message, id: message.id });
        break;
      default:
        console.warn("[table] unknown message", message);
    }
  }

  /** @param {ObjectData} data */
  upsert(data) {
    this.confirmed.set(data.id, data);
    const existing = this.objects.get(data.id);
    if (!existing) {
      const object = createObject(data);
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

  /** @param {string} id */
  remove(id) {
    const object = this.objects.get(id);
    this.confirmed.delete(id);
    this.interacting.delete(id);
    if (!object) return;
    this.objects.delete(id);
    object.destroy();
    this.emit("removed", object);
  }

  /**
   * Show the last confirmed server state again.
   * @param {string} id
   */
  revert(id) {
    const object = this.objects.get(id);
    const data = this.confirmed.get(id);
    if (!object || !data) return;
    object.setData(data);
    this.emit("changed", object);
    this.emit("moved", object);
  }

  /**
   * Apply a local, not yet confirmed change.
   * @param {string} id
   * @param {ObjectPatch} patch
   */
  patchLocal(id, patch) {
    const object = this.objects.get(id);
    if (!object) return;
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
    this.me = state.me;
    this.table = state.table;
    this.interacting.clear();
    const ids = new Set(state.objects.map((object) => object.id));
    for (const id of [...this.objects.keys()]) {
      if (!ids.has(id)) this.remove(id);
    }
    for (const object of state.objects) this.upsert(object);
    this.emit("state", { me: state.me, table: state.table, first });
  }
}
