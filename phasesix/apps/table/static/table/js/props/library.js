// @ts-check
import { Emitter } from "../Emitter.js";

/** @typedef {import("../types.js").PropDef} PropDef */

/**
 * The prop definitions the table knows (`state.props`), by identifier. Prop objects, the 3D
 * layer and the picker read them here; `change` fires after every new set.
 *
 * @extends {Emitter<{change: Map<string, PropDef>}>}
 */
class PropLibrary extends Emitter {
  constructor() {
    super();
    /** @type {Map<string, PropDef>} */
    this.defs = new Map();
  }

  /** @param {Record<string, PropDef> | null | undefined} defs */
  set(defs) {
    this.defs = new Map(Object.entries(defs && typeof defs === "object" ? defs : {}));
    this.emit("change", this.defs);
  }

  /**
   * Add definitions without dropping the others (the picker's list, which may be newer).
   * @param {PropDef[]} defs
   */
  merge(defs) {
    for (const def of defs) this.defs.set(def.identifier, def);
    this.emit("change", this.defs);
  }

  /**
   * @param {unknown} identifier
   * @returns {PropDef | undefined}
   */
  get(identifier) {
    return typeof identifier === "string" ? this.defs.get(identifier) : undefined;
  }

  /** Every definition with a credit, by name (the settings' credits list). */
  credited() {
    return [...this.defs.values()].filter((def) => hasCredit(def)).sort((a, b) => a.name.localeCompare(b.name));
  }
}

/**
 * Whether a prop carries a credit worth showing (the key may be missing on older servers).
 * @param {PropDef | undefined} def
 * @returns {def is PropDef & {credit: import("../types.js").PropCredit}}
 */
export function hasCredit(def) {
  return !!def?.credit && typeof def.credit === "object" && !!def.credit.license;
}

export const propLibrary = new PropLibrary();
