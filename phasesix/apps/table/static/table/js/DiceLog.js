// @ts-check
import { logDice } from "./diceResult.js";
import { fetchJson } from "./http.js";
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { userColor } from "./userColors.js";

/** @typedef {import("./types.js").DiceRoll} DiceRoll */
/** @typedef {import("./types.js").DiceLogEntry} DiceLogEntry */
/** @typedef {DiceLogEntry} LogEntry */

/** Pages a reconnect loads at most to close the gap to the rolls it already shows. */
const GAP_PAGES = 5;

/**
 * A private, read-only view of the server-authorized campaign roll history. It starts closed;
 * the HUD bar's dice log button opens it (`onChange` tells the HUD what to show).
 */
export class DiceLog {
  /** @param {{root: HTMLElement, url: string,
   *   onChange?: (state: {available: boolean, open: boolean, unread: number}) => void,
   *   onDismiss?: () => void}} options  `onDismiss`: its close button closed it (focus goes back) */
  constructor({ root, url, onChange, onDismiss }) {
    this.url = url;
    this.onChange = onChange || (() => {});
    this.onDismiss = onDismiss || (() => {});
    /** @type {Map<string, LogEntry>} */
    this.entries = new Map();
    /** @type {Map<string, HTMLElement>} */
    this.rows = new Map();
    /** The entries' keys, newest (highest id) first, in the order of the list's rows. */
    /** @type {string[]} */
    this.order = [];
    /** @type {number | string | null} */
    this.nextBefore = null;
    this.loaded = false;
    this.enabled = false;
    this.open = false;
    /** Live rolls that arrived while the log was closed. */
    this.unread = 0;
    this.loadingLatest = false;
    this.loadingOlder = false;
    this.refreshPending = false;
    /** @type {"latest" | "older" | null} */
    this.errorAction = null;
    this.generation = 0;

    this.element = document.createElement("section");
    this.element.className = "table-dice-log";
    // The HUD button's `aria-controls`.
    this.element.id = `table-dice-log-${Math.random().toString(36).slice(2)}`;
    this.element.setAttribute("aria-label", t("diceLog.title"));
    this.element.hidden = true;
    const header = document.createElement("div");
    header.className = "table-dice-log__header";
    const title = document.createElement("span");
    title.className = "table-dice-log__title";
    title.textContent = t("diceLog.title");
    this.close = document.createElement("button");
    this.close.type = "button";
    this.close.className = "table-dice-log__close";
    this.close.title = t("diceLog.close");
    this.close.setAttribute("aria-label", t("diceLog.close"));
    this.close.append(icon("cross"));
    header.append(title, this.close);
    this.body = document.createElement("div");
    this.body.className = "table-dice-log__body";
    this.status = document.createElement("p");
    this.status.className = "table-dice-log__status";
    this.list = document.createElement("ol");
    this.list.className = "table-dice-log__list";
    this.older = document.createElement("button");
    this.older.type = "button";
    this.older.className = "table-dice-log__older";
    this.older.textContent = t("diceLog.older");
    this.older.hidden = true;
    this.retry = document.createElement("button");
    this.retry.type = "button";
    this.retry.className = "table-dice-log__older";
    this.retry.textContent = t("diceLog.retry");
    this.retry.hidden = true;
    this.body.append(this.status, this.list, this.older, this.retry);
    this.element.append(header, this.body);
    // Outside the panel, so new rolls are announced while it is closed too.
    this.announcement = document.createElement("p");
    this.announcement.className = "table-dice-log__announce";
    this.announcement.setAttribute("aria-live", "polite");
    root.append(this.element, this.announcement);
    this.close.addEventListener("click", () => {
      this.setOpen(false);
      this.onDismiss();
    });
    this.older.addEventListener("click", () => this.loadOlder());
    this.retry.addEventListener("click", () => {
      if (this.errorAction === "older") void this.loadOlder();
      else void this.loadLatest();
    });
  }

  /** @param {boolean} open */
  setOpen(open) {
    this.open = open;
    if (open) this.unread = 0;
    this.element.hidden = !(this.enabled && open);
    this._changed();
  }

  toggle() {
    this.setOpen(!this.open);
  }

  /** Called on each socket state (connect and reconnect), not on table changes: a reconnect
   * fills the gap without discarding older pages. */
  setEnabled(enabled) {
    if (!enabled) {
      this.enabled = false;
      this.element.hidden = true;
      this.generation++;
      this._clear();
      this.nextBefore = null;
      this.loaded = false;
      this.errorAction = null;
      this.unread = 0;
      this.announcement.textContent = "";
      this._renderStatus();
      this._changed();
      return;
    }
    this.enabled = true;
    this.element.hidden = !this.open;
    this._changed();
    void this.loadLatest();
  }

  /**
   * A live roll: the same entry the history serves, so it needs no refetch.
   * @param {DiceRoll} roll
   */
  addLive(roll) {
    const key = this._key(roll.roll_id);
    if (!this.enabled || !key) return;
    const newRoll = !this.entries.has(key);
    this._merge([{ roll_id: roll.roll_id, at: roll.at, roller: roll.roller, pet: roll.pet,
      color_user_id: roll.color_user_id, header: roll.header, description: roll.description,
      roll_string: roll.roll_string, modifier: roll.modifier, minimum_roll: roll.minimum_roll,
      total: roll.total, dice: roll.dice }]);
    if (!newRoll) return;
    const entry = /** @type {LogEntry} */ (this.entries.get(key));
    this.announcement.textContent = `${this._roller(entry)}: ${this._label(entry)} ${roll.total}`;
    if (!this.open) {
      this.unread++;
      this._changed();
    }
  }

  _changed() {
    this.onChange({ available: this.enabled, open: this.enabled && this.open, unread: this.unread });
  }

  /** @param {number | string} id */
  _key(id) {
    const key = String(id);
    return /^\d+$/.test(key) ? key : "";
  }

  /** @param {LogEntry | undefined} entry */
  _roller(entry) {
    return entry?.roller || t("diceLog.gm");
  }

  /** @param {LogEntry} entry */
  _label(entry) {
    return entry.header || entry.pet || t("diceLog.roll");
  }

  /**
   * Add or update rows; only the rows of these rolls are touched.
   * @param {LogEntry[]} rolls
   */
  _merge(rolls) {
    for (const roll of rolls) {
      const key = this._key(roll.roll_id);
      if (!key) continue;
      const entry = { ...this.entries.get(key), ...roll };
      this.entries.set(key, entry);
      const row = this._row(entry);
      const old = this.rows.get(key);
      this.rows.set(key, row);
      if (old) {
        old.replaceWith(row);
        continue;
      }
      const index = this._position(BigInt(key));
      this.order.splice(index, 0, key);
      const next = this.rows.get(this.order[index + 1]);
      this.list.insertBefore(row, next || null);
    }
    this._renderStatus();
  }

  /**
   * Where a new id goes in the newest-first order (a binary search).
   * @param {bigint} id
   */
  _position(id) {
    let low = 0;
    let high = this.order.length;
    while (low < high) {
      const middle = (low + high) >> 1;
      if (BigInt(this.order[middle]) > id) low = middle + 1;
      else high = middle;
    }
    return low;
  }

  _clear() {
    this.entries.clear();
    this.rows.clear();
    this.order = [];
    this.list.replaceChildren();
  }

  /**
   * Remove the rows up to `id`, keeping the newer (live) ones.
   * @param {bigint} id
   */
  _dropUpTo(id) {
    const index = this._position(id + 1n);
    for (const key of this.order.splice(index)) {
      this.rows.get(key)?.remove();
      this.rows.delete(key);
      this.entries.delete(key);
    }
  }

  /** @param {number | string} before */
  _pageUrl(before) {
    const url = new URL(this.url, globalThis.location?.href || "http://localhost/");
    url.searchParams.set("before", String(before));
    return url.toString();
  }

  /**
   * The newest page. After a reconnect it pages back until it meets the rolls shown before
   * (at most `GAP_PAGES`); a longer gap drops those, so "older" continues without a hole.
   */
  async loadLatest() {
    if (!this.enabled) return;
    if (this.loadingLatest) {
      this.refreshPending = true;
      return;
    }
    this.loadingLatest = true;
    let generation = this.generation;
    // The newest roll shown before this load: the new pages have to reach it.
    const known = this.loaded && this.order.length ? BigInt(this.order[0]) : null;
    const reaches = (/** @type {LogEntry[]} */ rolls) =>
      known === null || rolls.some((roll) => BigInt(this._key(roll.roll_id) || "0") <= known);
    this._renderStatus();
    try {
      let page = await fetchJson(this.url);
      const rolls = [...page.rolls];
      for (let pages = 1; !reaches(rolls) && page.next_before != null && pages < GAP_PAGES; pages++) {
        if (generation !== this.generation || !this.enabled) return;
        page = await fetchJson(this._pageUrl(page.next_before));
        rolls.push(...page.rolls);
      }
      if (generation !== this.generation || !this.enabled) return;
      if (!reaches(rolls) && page.next_before != null) {
        // A loadOlder still in flight pages below the dropped rows: its answer is stale.
        generation = ++this.generation;
        this._dropUpTo(/** @type {bigint} */ (known));
        this.nextBefore = page.next_before;
      } else if (!this.loaded || known === null) {
        // First load, or a log that was empty before: "older" starts below this page.
        this.nextBefore = page.next_before;
      }
      this._merge(rolls);
      this.loaded = true;
      this.errorAction = null;
    } catch (_error) {
      if (generation === this.generation) this.errorAction = "latest";
    } finally {
      this.loadingLatest = false;
      if (generation === this.generation) this._renderStatus();
      if (this.refreshPending && this.enabled) {
        this.refreshPending = false;
        void this.loadLatest();
      }
    }
  }

  async loadOlder() {
    if (!this.enabled || !this.loaded || this.nextBefore == null || this.loadingOlder) return;
    this.loadingOlder = true;
    const generation = this.generation;
    const before = this.nextBefore;
    this._renderStatus();
    try {
      const page = await fetchJson(this._pageUrl(before));
      if (generation !== this.generation || !this.enabled) return;
      this._merge(page.rolls);
      this.nextBefore = page.next_before;
      this.errorAction = null;
    } catch (_error) {
      if (generation === this.generation) this.errorAction = "older";
    } finally {
      this.loadingOlder = false;
      if (generation === this.generation) this._renderStatus();
    }
  }

  _renderStatus() {
    const empty = !this.order.length;
    this.status.textContent = this.errorAction ? t("diceLog.loadError")
      : empty ? (this.loadingLatest ? t("diceLog.loading") : t("diceLog.empty")) : "";
    this.status.hidden = !this.status.textContent;
    this.retry.hidden = !this.errorAction;
    this.older.hidden = this.nextBefore == null;
    this.older.disabled = this.loadingOlder;
    this.older.textContent = this.loadingOlder ? t("diceLog.loading") : t("diceLog.older");
  }

  /** @param {LogEntry} entry */
  _row(entry) {
    const row = document.createElement("li");
    row.className = "table-dice-log__row";
    if (entry.color_user_id != null) row.style.setProperty("--roll-color", userColor(entry.color_user_id));
    const head = document.createElement("div");
    head.className = "table-dice-log__head";
    const roller = document.createElement("strong");
    roller.textContent = this._roller(entry);
    const time = document.createElement("time");
    const date = new Date(entry.at);
    if (!Number.isNaN(date.getTime())) {
      time.dateTime = date.toISOString();
      time.textContent = date.toLocaleString(document.documentElement.lang || undefined, {
        day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
      });
    }
    head.append(roller, time);
    const label = document.createElement("div");
    label.className = "table-dice-log__label";
    label.textContent = this._label(entry);
    const detail = document.createElement("div");
    detail.className = "table-dice-log__detail";
    // One number per die, an exploded one summed as on the character page. Its throws are the
    // tooltip and, for screen readers, hidden text after the number; a d6's sum alone tells them.
    const dice = logDice(entry);
    if (entry.roll_string) detail.append(dice.length ? `${entry.roll_string} · ` : entry.roll_string);
    dice.forEach((die, index) => {
      const value = document.createElement("span");
      value.className = `table-dice-log__die is-${die.kind}`;
      value.textContent = die.text;
      if (die.chain) {
        value.title = die.chain;
        const throws = document.createElement("span");
        throws.className = "table-dice-log__throws";
        throws.textContent = ` (${die.chain})`;
        value.append(throws);
      }
      detail.append(...(index ? [", ", value] : [value]));
    });
    const total = document.createElement("strong");
    total.className = "table-dice-log__total";
    total.textContent = String(entry.total);
    row.append(head, label, detail, total);
    if (entry.description) {
      const description = document.createElement("small");
      description.textContent = entry.description;
      row.append(description);
    }
    return row;
  }
}
