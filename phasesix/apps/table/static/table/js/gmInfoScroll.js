// @ts-check
/**
 * Where the GM left each GM info card scrolled, for the browser session: reopening a card, also
 * after reloading the table in the same tab, lands there (`GmInfoCard`). One sessionStorage entry
 * holds the positions of all tables, keyed by table and object id (never the heading, which the
 * GM may change), the most recent last and at most `SCROLL_CAP` of them, so old ones drop out.
 * Without storage (it throws where it is switched off) the positions hold for the page.
 */

export const SCROLL_KEY = "table.gminfo.scroll";
/** The most positions kept; the least recently scrolled go first. */
export const SCROLL_CAP = 100;
/** How long a reopened card keeps its remembered position while its text still lays out (images,
 * fonts); a scroll of the user's own ends it at once. */
export const RESTORE_MS = 3000;

/**
 * @typedef {{getItem(key: string): string | null, setItem(key: string, value: string): void,
 *   removeItem(key: string): void}} ScrollStorage
 */

/** The page's sessionStorage, or null where it is switched off. */
function sessionStore() {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export class ScrollMemory {
  /** @param {ScrollStorage | null} [storage]  sessionStorage by default */
  constructor(storage = sessionStore()) {
    this.storage = storage;
    /** @type {Map<string, number>} the positions, the most recent last (the page's copy) */
    this.entries = this._read();
  }

  /**
   * @param {string | number | null | undefined} tableId
   * @param {string} objectId
   */
  static key(tableId, objectId) {
    return `${tableId ?? ""}:${objectId}`;
  }

  /**
   * The remembered position (CSS px from the top), 0 for none.
   * @param {string | number | null | undefined} tableId
   * @param {string} objectId
   */
  get(tableId, objectId) {
    return this.entries.get(ScrollMemory.key(tableId, objectId)) ?? 0;
  }

  /**
   * Remember a position; the top (0) is no entry.
   * @param {string | number | null | undefined} tableId
   * @param {string} objectId
   * @param {number} top
   */
  set(tableId, objectId, top) {
    const key = ScrollMemory.key(tableId, objectId);
    const value = Number.isFinite(top) ? Math.max(0, Math.round(top)) : 0;
    // Unchanged and already the most recent: nothing to write (scrolling calls this often).
    if ((this.entries.get(key) ?? 0) === value && (value === 0 || [...this.entries.keys()].at(-1) === key)) return;
    // sessionStorage is the tab's own, so the page's copy is what is stored.
    this.entries.delete(key);
    if (value > 0) this.entries.set(key, value);
    while (this.entries.size > SCROLL_CAP) this.entries.delete(/** @type {string} */ (this.entries.keys().next().value));
    this._write();
  }

  /** @returns {Map<string, number>} */
  _read() {
    try {
      const raw = this.storage?.getItem(SCROLL_KEY);
      const list = raw ? JSON.parse(raw) : [];
      /** @type {Map<string, number>} */
      const entries = new Map();
      if (!Array.isArray(list)) return entries;
      for (const item of list.slice(-SCROLL_CAP)) {
        if (Array.isArray(item) && typeof item[0] === "string" && Number.isFinite(item[1]) && item[1] > 0) entries.set(item[0], Math.round(item[1]));
      }
      return entries;
    } catch {
      return new Map();
    }
  }

  _write() {
    try {
      if (this.entries.size) this.storage?.setItem(SCROLL_KEY, JSON.stringify([...this.entries]));
      else this.storage?.removeItem(SCROLL_KEY);
    } catch {
      // Switched off or full: the positions hold for this page.
    }
  }
}

/**
 * Putting a reopened text back where it was left. The browser clamps `scrollTop` to the text's
 * length, so a text that got shorter opens at its end; one that still grows (images, fonts) gets
 * the position again with each change of its size (`grew`), for `RESTORE_MS`, unless the user
 * scrolled meanwhile (`user`): their scroll is never undone. While it is `active` the scroll
 * events are its own, not the user's, and nothing is remembered.
 */
export class ScrollRestore {
  /**
   * @param {{scrollTop: number}} text  the scrolling element
   * @param {number} target  the remembered position (0: nothing to restore)
   * @param {number} now  `performance.now()`
   * @param {number} [duration]
   */
  constructor(text, target, now, duration = RESTORE_MS) {
    this.text = text;
    this.target = target;
    this.until = now + duration;
    this.active = target > 0;
    if (this.active) text.scrollTop = target;
  }

  /**
   * The text changed its size: back to the position while restoring.
   * @param {number} now
   */
  grew(now) {
    if (!this.active) return;
    if (now > this.until) this.active = false;
    else this.text.scrollTop = this.target;
  }

  /** The user scrolls (wheel, scrollbar, finger, keys): restoring ends. */
  user() {
    this.active = false;
  }
}
