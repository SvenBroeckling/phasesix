// @ts-check
import { t } from "./i18n.js";

/**
 * What this JavaScript and the table consumer speak (`protocol.PROTOCOL_VERSION`; a test keeps
 * the two equal). The socket URL names it (`SyncClient`), the server answers every connection
 * with its own first and closes one of another version with `CLOSE_PROTOCOL` instead of sending
 * the state. Raise both numbers together, see the table README, "Protocol version".
 */
export const PROTOCOL_VERSION = 1;
/** The server's close code for a client of another version (`protocol.CLOSE_PROTOCOL`). */
export const CLOSE_PROTOCOL = 4426;

/** Where a tab remembers that it reloaded for a new version, and how often. */
const STORAGE_KEY = "table.protocolReload";
/** An older note is from another visit of this tab: the count starts again. */
const RECORD_MAX_AGE_MS = 30 * 60 * 1000;
/**
 * How long the page waits before it reloads again on its own after a reload that did not help
 * (the browser still had the old JavaScript, or the deploy was still running): the pause after
 * the first, second, ... reload; the last one repeats.
 */
const RETRY_PAUSES_MS = [15000, 60000, 5 * 60000, 15 * 60000];
/** A reload waits this long at most for the user to finish typing or dragging. */
const BUSY_GRACE_MS = 5000;
const BUSY_POLL_MS = 250;
/** Input types that hold no text the user is writing. */
const NO_TEXT_INPUTS = new Set(["button", "checkbox", "color", "file", "image", "radio", "range", "reset", "submit"]);

/**
 * The page's sessionStorage, or null where it is switched off (it throws then).
 * @returns {Storage | null}
 */
function sessionStore() {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

/** Whether the keyboard focus is in a text the user may be writing (a note, a dice or chat input). */
function writing() {
  const element = /** @type {any} */ (document.activeElement);
  if (!element) return false;
  if (element.isContentEditable) return true;
  if (element.tagName === "TEXTAREA") return true;
  return element.tagName === "INPUT" && !NO_TEXT_INPUTS.has(String(element.type).toLowerCase());
}

/**
 * Reloads the page when the server speaks another protocol version than this JavaScript, so the
 * tab gets the JavaScript that fits: after a deploy, or after a rollback.
 *
 * - The first time, it says so and reloads: at once, or as soon as the user stops typing or
 *   dragging, after `BUSY_GRACE_MS` at the latest. What was typed and not yet saved, and changes
 *   still queued for a connection, are lost with the reload; the server of another version would
 *   not take them.
 * - It notes each reload in the tab's sessionStorage. A page that still has the wrong version
 *   after a reload does not reload again at once: it keeps a notice with a "Reload now" button
 *   and tries again on its own only after growing pauses (`RETRY_PAUSES_MS`).
 * - A connection with the matching version clears the note.
 * - Without sessionStorage it cannot tell a second try from the first, so it never reloads on
 *   its own there: the notice and the button stay.
 */
export class ProtocolReload {
  /**
   * @param {{
   *   root: HTMLElement,
   *   reload?: () => void,
   *   storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null,
   *   now?: () => number,
   * }} options  `reload`, `storage` and `now` are the page's own unless a test passes others
   */
  constructor({ root, reload = () => window.location.reload(), storage = sessionStore(), now = () => Date.now() }) {
    this.root = root;
    this.reload = reload;
    this.storage = storage;
    this.now = now;
    /** @type {HTMLElement | null} */
    this.notice = null;
    /** Pointers held down on the page: a drag in progress. */
    this.pointers = new Set();
    /** Whether a mismatch is being handled; later ones of the same page change nothing. */
    this.handling = false;
    this._timer = 0;
    /** @param {PointerEvent} event */
    const down = (event) => this.pointers.add(event.pointerId);
    /** @param {PointerEvent} event */
    const up = (event) => this.pointers.delete(event.pointerId);
    window.addEventListener("pointerdown", down, true);
    window.addEventListener("pointerup", up, true);
    window.addEventListener("pointercancel", up, true);
  }

  /**
   * Follow a sync's `protocol` events.
   * @param {{on: (event: "protocol", handler: (payload: {matches: boolean}) => void) => unknown}} sync
   */
  watch(sync) {
    sync.on("protocol", ({ matches }) => (matches ? this.matched() : this.mismatched()));
  }

  /** The server speaks this version: nothing to do, and no reload to remember. */
  matched() {
    try {
      this.storage?.removeItem(STORAGE_KEY);
    } catch { /* storage can be disabled */ }
  }

  /** The server speaks another version. */
  mismatched() {
    if (this.handling) return;
    this.handling = true;
    const attempts = this._attempts();
    if (attempts === null) {
      // No memory of earlier reloads: the user decides.
      this._show(t("version.stale"), true);
      return;
    }
    if (attempts === 0) {
      this._show(t("version.reloading"), false);
      this._reloadWhenIdle(attempts);
      return;
    }
    this._show(t("version.stale"), true);
    const pause = RETRY_PAUSES_MS[Math.min(attempts, RETRY_PAUSES_MS.length) - 1];
    this._timer = window.setTimeout(() => this._reloadWhenIdle(attempts), pause);
  }

  /** Whether the user is in the middle of something a reload would cut off. */
  busy() {
    return this.pointers.size > 0 || writing();
  }

  /**
   * How often this tab reloaded for a new version lately; null without a working storage.
   * @returns {number | null}
   */
  _attempts() {
    if (!this.storage) return null;
    try {
      const record = JSON.parse(this.storage.getItem(STORAGE_KEY) || "null");
      const attempts = record && Number.isInteger(record.attempts) && record.attempts > 0 ? record.attempts : 0;
      const age = record ? this.now() - Number(record.at) : 0;
      return attempts && age >= 0 && age < RECORD_MAX_AGE_MS ? attempts : 0;
    } catch {
      return null;
    }
  }

  /**
   * Reload once the user is idle, after `BUSY_GRACE_MS` at the latest.
   * @param {number} attempts  reloads so far
   */
  _reloadWhenIdle(attempts) {
    window.clearTimeout(this._timer);
    const deadline = this.now() + BUSY_GRACE_MS;
    const check = () => {
      if (this.busy() && this.now() < deadline) {
        this._timer = window.setTimeout(check, BUSY_POLL_MS);
        return;
      }
      this._reload(attempts);
    };
    check();
  }

  /**
   * Note the reload, then reload. Without the note the page would reload again at once if it
   * came back with the same JavaScript, so then it stays and leaves the reload to the user.
   * @param {number} attempts  reloads so far
   * @param {boolean} [asked]  the user pressed the button: reload even without the note
   */
  _reload(attempts, asked = false) {
    window.clearTimeout(this._timer);
    let noted = false;
    try {
      this.storage?.setItem(STORAGE_KEY, JSON.stringify({ attempts: attempts + 1, at: this.now() }));
      noted = Boolean(this.storage);
    } catch { /* storage can be full or disabled */ }
    if (!noted && !asked) {
      this._show(t("version.stale"), true);
      return;
    }
    this.reload();
  }

  /**
   * @param {string} text
   * @param {boolean} button  with "Reload now"
   */
  _show(text, button) {
    this.notice?.remove();
    const notice = document.createElement("div");
    notice.className = "table-version";
    const card = document.createElement("div");
    card.className = "table-panel table-version__card";
    card.setAttribute("role", "status");
    card.setAttribute("aria-live", "polite");
    const message = document.createElement("p");
    message.className = "table-version__text";
    message.textContent = text;
    card.append(message);
    if (button) {
      const reload = document.createElement("button");
      reload.type = "button";
      reload.className = "table-panel__button table-version__reload";
      reload.textContent = t("version.reload");
      reload.addEventListener("click", () => this._reload(this._attempts() ?? 0, true));
      card.append(reload);
    }
    notice.append(card);
    this.root.append(notice);
    this.notice = notice;
  }
}
