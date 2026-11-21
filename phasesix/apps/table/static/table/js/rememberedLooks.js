// @ts-check
import { LABEL_STYLE, NOTE_ALIGNS, NOTE_FONTS, NOTE_INKS, NOTE_SIZES, NOTE_STYLES } from "./objects/noteStyles.js";
import { PATH_LIMITS } from "./objects/pathData.js";
import { PATH_MARKERS } from "./objects/pathExtras.js";
import { PATH_MOTIONS } from "./objects/pathMotions.js";
import { PATH_STYLES } from "./objects/pathStyles.js";

/** @typedef {"note" | "label" | "path"} LookKind */

const COLOR = /^#[0-9a-f]{6}$/i;

/**
 * @param {Record<string, unknown>} registry
 * @returns {(value: unknown) => boolean}
 */
const oneOf = (registry) => (value) => typeof value === "string" && Object.hasOwn(registry, value);
/**
 * @param {number} min
 * @param {number} max
 * @returns {(value: unknown) => boolean}
 */
const between = (min, max) => (value) => typeof value === "number" && Number.isFinite(value) && value >= min && value <= max;
/** @param {unknown} value */
const color = (value) => typeof value === "string" && COLOR.test(value);

/**
 * The style keys of each kind's `data` that are remembered, each with its check. Text, name,
 * nodes and geometry never are. Text labels (notes of the style `label`) keep a look of their
 * own: a paper's never names that style, a label's has no paper and no paper colour.
 * @type {Record<LookKind, Record<string, (value: unknown) => boolean>>}
 */
const LOOK_KEYS = {
  note: {
    style: (value) => value !== LABEL_STYLE && oneOf(NOTE_STYLES)(value),
    font: oneOf(NOTE_FONTS),
    size: oneOf(NOTE_SIZES),
    align: oneOf(NOTE_ALIGNS),
    color,
  },
  label: {
    font: oneOf(NOTE_FONTS),
    size: oneOf(NOTE_SIZES),
    align: oneOf(NOTE_ALIGNS),
    ink: oneOf(NOTE_INKS),
  },
  path: {
    style: oneOf(PATH_STYLES),
    color,
    width: between(PATH_LIMITS.minWidth, PATH_LIMITS.maxWidth),
    spacing: between(PATH_LIMITS.minSpacing, PATH_LIMITS.maxSpacing),
    opacity: between(PATH_LIMITS.minOpacity, PATH_LIMITS.maxOpacity),
    start: oneOf(PATH_MARKERS),
    end: oneOf(PATH_MARKERS),
    label_side: (value) => value === "above" || value === "below",
    motion: oneOf(PATH_MOTIONS),
    motion_speed: between(PATH_LIMITS.minMotionSpeed, PATH_LIMITS.maxMotionSpeed),
  },
};

/**
 * The look the user last gave a note, a text label or a path on this table, for the next one
 * they create: a parchment note makes the next note parchment too. Kept in this browser's localStorage per
 * table; without storage it lasts for the page. Values are checked when read, so a stale
 * entry (a style that no longer exists) is dropped instead of making the server refuse the
 * new object.
 */
export class RememberedLooks {
  /** @param {() => string | number | undefined} tableId  the table's id once the state arrived */
  constructor(tableId) {
    this.tableId = tableId;
    /**
     * Looks by table id, read from storage once per table.
     * @type {Map<string, Partial<Record<LookKind, Record<string, unknown>>>>}
     */
    this._tables = new Map();
  }

  /**
   * The looks of the current table, loaded from storage the first time.
   * @returns {Partial<Record<LookKind, Record<string, unknown>>>}
   */
  get looks() {
    const id = String(this.tableId() ?? "");
    const known = this._tables.get(id);
    if (known) return known;
    /** @type {Partial<Record<LookKind, Record<string, unknown>>>} */
    let looks = {};
    try {
      const stored = JSON.parse(localStorage.getItem(this._key(id)) || "{}");
      if (stored && typeof stored === "object") looks = stored;
    } catch {
      // unreadable or unavailable: start without remembered looks
    }
    this._tables.set(id, looks);
    return looks;
  }

  /** @param {string} id */
  _key(id) {
    return `table.looks.${id}`;
  }

  /**
   * Remember the style keys of a change the user made to an object of `kind`.
   * @param {string} kind  the object's kind; other kinds are ignored
   * @param {Record<string, unknown> | undefined} data  the change's `data`
   */
  remember(kind, data) {
    if (!isLookKind(kind) || !data) return;
    const changed = Object.entries(data).filter(([key]) => Object.hasOwn(LOOK_KEYS[kind], key));
    if (!changed.length) return;
    const looks = this.looks;
    looks[kind] = { ...looks[kind], ...Object.fromEntries(changed) };
    try {
      localStorage.setItem(this._key(String(this.tableId() ?? "")), JSON.stringify(looks));
    } catch {
      // storage unavailable: the look lasts for this page only
    }
  }

  /**
   * The remembered, still valid look for a new object of `kind`.
   * @param {LookKind} kind
   * @returns {Record<string, unknown>}
   */
  get(kind) {
    const look = this.looks[kind];
    if (!look || typeof look !== "object") return {};
    const checks = LOOK_KEYS[kind];
    return Object.fromEntries(Object.entries(look).filter(([key, value]) => Object.hasOwn(checks, key) && checks[key](value)));
  }
}

/**
 * @param {string} kind
 * @returns {kind is LookKind}
 */
function isLookKind(kind) {
  return Object.hasOwn(LOOK_KEYS, kind);
}
