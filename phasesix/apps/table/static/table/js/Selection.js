// @ts-check
import { Emitter } from "./Emitter.js";

/**
 * The set of selected object ids. Emits `change` with the current ids after every change.
 *
 * @extends {Emitter<{change: string[]}>}
 */
export class Selection extends Emitter {
  constructor() {
    super();
    /** @type {Set<string>} */
    this.ids = new Set();
  }

  get size() {
    return this.ids.size;
  }

  /** @param {string} id */
  has(id) {
    return this.ids.has(id);
  }

  /** @param {Iterable<string>} ids */
  set(ids) {
    const next = new Set(ids);
    if (next.size === this.ids.size && [...next].every((id) => this.ids.has(id))) return;
    this.ids = next;
    this._changed();
  }

  /** @param {Iterable<string>} ids */
  add(ids) {
    const before = this.ids.size;
    for (const id of ids) this.ids.add(id);
    if (this.ids.size !== before) this._changed();
  }

  /** @param {string} id */
  toggle(id) {
    if (!this.ids.delete(id)) this.ids.add(id);
    this._changed();
  }

  /** @param {string} id */
  remove(id) {
    if (this.ids.delete(id)) this._changed();
  }

  clear() {
    if (this.ids.size === 0) return;
    this.ids.clear();
    this._changed();
  }

  _changed() {
    this.emit("change", [...this.ids]);
  }
}
