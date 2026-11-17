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
/**
 * Each pause is this share shorter or longer, by chance: after a deploy many tabs see the new
 * version in the same second, and they should not all fetch the page again at the same instant.
 */
const RETRY_SPREAD = 0.25;
/** A reload waits this long at most for the user to finish typing or dragging. */
const BUSY_GRACE_MS = 5000;
const BUSY_POLL_MS = 250;
/** How long the page may take to answer the check before a reload. */
const CHECK_TIMEOUT_MS = 10000;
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
 * Whether this page's URL answers with a page right now: asked before every reload, so a tab
 * never trades a table that still shows for the error page of a server that is restarting.
 * Anything but a 2xx answer within `CHECK_TIMEOUT_MS` (an error status, no connection) is a no.
 * @returns {Promise<boolean>}
 */
async function pageAnswers() {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), CHECK_TIMEOUT_MS);
  try {
    const response = await fetch(window.location.href, {
      cache: "no-store",
      credentials: "same-origin",
      signal: controller.signal,
    });
    return response.ok;
  } catch {
    return false;
  } finally {
    window.clearTimeout(timer);
  }
}

/**
 * Reloads the page when the server speaks another protocol version than this JavaScript, so the
 * tab gets the JavaScript that fits: after a deploy, or after a rollback. Only that starts it
 * (`SyncClient` tells): never a lost connection or a server that answers with errors.
 *
 * - The first time, it says so and reloads: at once, or as soon as the user stops typing or
 *   dragging, after `BUSY_GRACE_MS` at the latest. The table is read-only from the mismatch on
 *   (`Access.setOutdated`), so nothing new is made that the reload would drop; what was typed
 *   and not yet saved is lost, and so are changes that waited for the connection (the notice
 *   says so then): the server of another version takes none of them.
 * - Before every reload it asks whether the page answers (`pageAnswers`). While it does not
 *   (the web processes restart: 502, 503, 404, no connection), the page stays as it is, says
 *   so, and asks again after the growing pauses.
 * - It notes each reload in the tab's sessionStorage, when the reload really happens. A page
 *   that still has the wrong version after a reload does not reload again at once: it keeps a
 *   notice with a "Reload now" button and tries again on its own only after growing pauses
 *   (`RETRY_PAUSES_MS`, each `RETRY_SPREAD` shorter or longer by chance, so the tabs of a table
 *   don't all ask at the same instant).
 * - A connection with the matching version clears the note.
 * - Without sessionStorage it cannot tell a second try from the first, so it never reloads on
 *   its own there: the notice and the button stay.
 */
export class ProtocolReload {
  /**
   * @param {{
   *   root: HTMLElement,
   *   reload?: () => void,
   *   check?: () => Promise<boolean>,
   *   storage?: Pick<Storage, "getItem" | "setItem" | "removeItem"> | null,
   *   now?: () => number,
   *   random?: () => number,
   * }} options  `reload`, `check`, `storage`, `now` and `random` (0 to 1, spreads the retry pauses)
   *   are the page's own unless a test passes others
   */
  constructor({ root, reload = () => window.location.reload(), check = pageAnswers, storage = sessionStore(), now = () => Date.now(), random = Math.random }) {
    this.root = root;
    this.reload = reload;
    this.check = check;
    this.storage = storage;
    this.now = now;
    this.random = random;
    /** @type {HTMLElement | null} */
    this.notice = null;
    /** Pointers held down on the page: a drag in progress. */
    this.pointers = new Set();
    /** Whether a mismatch is being handled; later ones of the same page change nothing. */
    this.handling = false;
    /** Changes that waited for the connection are lost; the notices say so. */
    this.lost = false;
    /** Checks of this page that found it unreachable: they lengthen the pauses like reloads do. */
    this.failures = 0;
    /** A check is under way; a second press of the button waits for it. */
    this.checking = false;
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
   * @param {{on: (event: "protocol", handler: (payload: {matches: boolean, lost?: boolean}) => void) => unknown}} sync
   */
  watch(sync) {
    sync.on("protocol", ({ matches, lost }) => (matches ? this.matched() : this.mismatched(lost)));
  }

  /** The server speaks this version: nothing to do, and no reload to remember. */
  matched() {
    try {
      this.storage?.removeItem(STORAGE_KEY);
    } catch { /* storage can be disabled */ }
  }

  /**
   * The server speaks another version.
   * @param {boolean} [lost]  changes that waited for the connection are lost
   */
  mismatched(lost = false) {
    if (this.handling) return;
    this.handling = true;
    this.lost = lost;
    const attempts = this._attempts();
    if (attempts === null) {
      // No memory of earlier reloads: the user decides.
      this._show("version.stale", { button: true });
      return;
    }
    if (attempts === 0) {
      this._show("version.reloading");
      this._reloadWhenIdle();
      return;
    }
    this._show("version.stale", { button: true, retry: true });
    this._retryLater(attempts);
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
   * Try again on its own after the pause that follows `tries` tries (reloads and failed checks),
   * `RETRY_SPREAD` shorter or longer by chance.
   * @param {number} tries  at least 1
   */
  _retryLater(tries) {
    window.clearTimeout(this._timer);
    const pause = RETRY_PAUSES_MS[Math.min(tries, RETRY_PAUSES_MS.length) - 1];
    const spread = 1 + RETRY_SPREAD * (2 * this.random() - 1);
    this._timer = window.setTimeout(() => this._reloadWhenIdle(), Math.round(pause * spread));
  }

  /** Reload once the user is idle, after `BUSY_GRACE_MS` at the latest. */
  _reloadWhenIdle() {
    window.clearTimeout(this._timer);
    const deadline = this.now() + BUSY_GRACE_MS;
    const check = () => {
      if (this.busy() && this.now() < deadline) {
        this._timer = window.setTimeout(check, BUSY_POLL_MS);
        return;
      }
      this._reload();
    };
    check();
  }

  /**
   * Reload, if the page answers and the reload can be noted. While the page does not answer,
   * the tab stays as it is and asks again later. Without the note the page would reload again
   * at once if it came back with the same JavaScript, so then it leaves the reload to the user.
   * @param {boolean} [asked]  the user pressed the button: reload even without the note
   * @returns {Promise<void>}
   */
  async _reload(asked = false) {
    if (this.checking) return;
    window.clearTimeout(this._timer);
    this.checking = true;
    let answers = false;
    try {
      answers = await this.check();
    } catch { /* a failed check is a no */ } finally {
      this.checking = false;
    }
    const attempts = this._attempts();
    if (!answers) {
      this.failures += 1;
      // Without a memory of reloads the user stays in charge, as before.
      const retry = attempts !== null;
      this._show("version.unreachable", { button: true, retry });
      if (retry) this._retryLater(attempts + this.failures);
      return;
    }
    let noted = false;
    try {
      this.storage?.setItem(STORAGE_KEY, JSON.stringify({ attempts: (attempts ?? 0) + 1, at: this.now() }));
      noted = Boolean(this.storage);
    } catch { /* storage can be full or disabled */ }
    if (!noted && !asked) {
      this._show("version.stale", { button: true });
      return;
    }
    this.reload();
  }

  /**
   * @param {"version.reloading" | "version.stale" | "version.unreachable"} key  what happened
   * @param {{button?: boolean, retry?: boolean}} [options]  `button`: with "Reload now";
   *   `retry`: it tries again on its own
   */
  _show(key, { button = false, retry = false } = {}) {
    this.notice?.remove();
    const notice = document.createElement("div");
    notice.className = "table-version";
    const card = document.createElement("div");
    card.className = "table-panel table-version__card";
    card.setAttribute("role", "status");
    card.setAttribute("aria-live", "polite");
    const message = document.createElement("p");
    message.className = "table-version__text";
    message.textContent = [t(key), retry ? t("version.retry") : "", this.lost ? t("version.lost") : ""].filter(Boolean).join(" ");
    card.append(message);
    if (button) {
      const reload = document.createElement("button");
      reload.type = "button";
      reload.className = "table-panel__button table-version__reload";
      reload.textContent = t("version.reload");
      reload.addEventListener("click", () => this._reload(true));
      card.append(reload);
    }
    notice.append(card);
    this.root.append(notice);
    this.notice = notice;
  }
}
