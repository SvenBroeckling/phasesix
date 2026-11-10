// @ts-check
import { Emitter } from "./Emitter.js";

/**
 * The set of selected object ids. Emits `change` with the current ids after every change.
 *
 * @extends {Emitter<{change: string[], mode: "tokens" | "all"}>}
 */
export class Selection extends Emitter {
  /** @param {string | null} [storageKey]  session storage key for this table */
  constructor(storageKey = null) {
    super();
    /** @type {Set<string>} */
    this.ids = new Set();
    this.storageKey = storageKey;
    let saved = null;
    try { saved = storageKey ? sessionStorage.getItem(storageKey) : null; } catch { /* storage can be disabled */ }
    /** @type {"tokens" | "all"} */
    this.mode = saved === "all" ? "all" : "tokens";
  }

  /** @param {"tokens" | "all"} mode */
  setMode(mode) {
    if (mode !== "tokens" && mode !== "all") return;
    if (this.mode === mode) return;
    this.mode = mode;
    try { if (this.storageKey) sessionStorage.setItem(this.storageKey, mode); } catch { /* storage can be disabled */ }
    this.emit("mode", mode);
  }

  /** Alt temporarily selects the other kind while a marquee is dragged. */
  modeFor(alt = false) {
    return alt ? (this.mode === "tokens" ? "all" : "tokens") : this.mode;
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
