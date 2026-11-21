// @ts-check
/**
 * The logic behind the dice keys and the client's pace of die messages, apart from the DOM so
 * it can be tested in node: digits typed over a die (`dieDigit`, `DieDigits`) and the server's
 * limit of sets and rolls (`DiePacer`).
 */

/** How long a first digit waits for a second one, ms. */
export const DIGIT_WAIT_MS = 600;
/** The server's limit (`consumers.DIE_LIMIT` per `DIE_WINDOW`): sets and rolls per socket. */
export const DIE_LIMIT = 5;
/** Its window, with a little room for the trip to the server. */
export const DIE_WINDOW_MS = 2150;

/**
 * What a digit typed over a die does, given the digit typed before it (still waiting) or none:
 * - it completes a valid two-digit value ("1" then "7" on a d20 sets 17);
 * - else it starts afresh (the waiting digit is dropped: "1" then "3" on a d12 is no 13, the
 *   "3" sets 3);
 * - a fresh digit that a second one could still turn into a valid value waits ("1" on a d20, a
 *   d12 or a d10, "2" on a d20); one that cannot sets at once ("4" on a d20, "1" on a d6);
 * - a lone "0" sets 10 on a d10 and does nothing on other dice, as does a digit above the sides.
 * @param {number} sides
 * @param {string | null} pending  the digit still waiting, or null
 * @param {string} digit  "0" … "9"
 * @returns {{value: number | null, pending: string | null}}  the value to set now, and the digit
 *   that now waits
 */
export function dieDigit(sides, pending, digit) {
  if (pending !== null) {
    const both = Number(pending + digit);
    if (both >= 1 && both <= sides) return { value: both, pending: null };
  }
  const single = Number(digit);
  if (single === 0) return { value: sides === 10 ? 10 : null, pending: null };
  // Could a second digit still make a valid value of it (10 × single + 0 … 9)?
  if (single * 10 <= sides) return { value: null, pending: digit };
  return { value: single <= sides ? single : null, pending: null };
}

/**
 * Digits typed over dice, one die at a time: a waiting digit is set alone when its window ends,
 * when another key goes to the die (R) or when the mouse leaves for somewhere else (`leave`).
 * Leaving sets it rather than dropping it: the digit was typed over that die, and the window
 * would have set it a moment later anyway.
 */
export class DieDigits {
  /**
   * @param {{set: (id: string, value: number) => void, show: (id: string, digit: string | null) => void,
   *   wait?: number, timers?: {set: (fn: () => void, ms: number) => any, clear: (handle: any) => void}}} options
   *   `set`: set a die; `show`: the waiting digit at a die (null: none any more)
   */
  constructor({ set, show, wait = DIGIT_WAIT_MS, timers = { set: (fn, ms) => setTimeout(fn, ms), clear: (handle) => clearTimeout(handle) } }) {
    this.set = set;
    this.show = show;
    this.wait = wait;
    this.timers = timers;
    /** @type {{id: string, sides: number, digit: string, timer: any} | null} */
    this.pending = null;
  }

  /**
   * A digit typed over a die.
   * @param {string} id
   * @param {number} sides
   * @param {string} digit
   */
  press(id, sides, digit) {
    if (this.pending && this.pending.id !== id) this.commit();
    const before = this.pending?.digit ?? null;
    this._clear();
    const { value, pending } = dieDigit(sides, before, digit);
    if (value !== null) this.set(id, value);
    if (pending !== null) {
      this.pending = { id, sides, digit: pending, timer: this.timers.set(() => this.commit(), this.wait) };
      this.show(id, pending);
    }
  }

  /** Set the waiting digit alone, now. */
  commit() {
    const pending = this.pending;
    if (!pending) return;
    this._clear();
    this.set(pending.id, Number(pending.digit));
  }

  /**
   * The mouse left the die (or went to another one): a waiting digit is set now.
   * @param {string | null} [now]  the die the mouse is over now
   */
  leave(now = null) {
    if (this.pending && this.pending.id !== now) this.commit();
  }

  /** Forget a waiting digit without setting it (the die is gone, the table read-only). */
  drop() {
    this._clear();
  }

  _clear() {
    const pending = this.pending;
    if (!pending) return;
    this.timers.clear(pending.timer);
    this.pending = null;
    this.show(pending.id, null);
  }
}

/** @typedef {{id: string, action: "set" | "roll", value?: number, retry?: boolean}} DieRequest  `retry`: sent again after a refusal */

/**
 * Keeps the client's sets and rolls under the server's limit, so no `die.throttled` comes back:
 * what fits goes out at once, the rest waits for a free slot. Of what waits, a die keeps only
 * its newest request (a held R or a spinning value field sends one roll or the last value, not a
 * backlog); a roll of a whole selection goes out die by die as the slots free up. Should the
 * server still refuse one (its clock starts on arrival, this one on sending), `refused` sends it
 * once more; what waits when the connection goes (`drop`) is given up, and `onDropped` says so.
 */
export class DiePacer {
  /**
   * @param {{send: (id: string, action: "set" | "roll", value?: number) => boolean,
   *   onDropped?: (count: number) => void, limit?: number, windowMs?: number, now?: () => number,
   *   timers?: {set: (fn: () => void, ms: number) => any, clear: (handle: any) => void}}} options
   *   `send`: puts one message on the socket, false when it could not (offline); `onDropped`:
   *   waiting requests were given up
   */
  constructor({ send, onDropped = () => {}, limit = DIE_LIMIT, windowMs = DIE_WINDOW_MS, now = () => performance.now(),
    timers = { set: (fn, ms) => setTimeout(fn, ms), clear: (handle) => clearTimeout(handle) } }) {
    this.send = send;
    this.onDropped = onDropped;
    this.limit = limit;
    this.windowMs = windowMs;
    this.now = now;
    this.timers = timers;
    /** When the last sends went out. @type {number[]} */
    this.sent = [];
    /** Waiting requests, oldest first, one per die. @type {DieRequest[]} */
    this.queue = [];
    /** The last request sent per die, for `refused`; dropped once sent again. @type {Map<string, DieRequest>} */
    this.last = new Map();
    this._timer = null;
  }

  /**
   * Set or roll a die now, or as soon as the limit allows.
   * @param {string} id
   * @param {"set" | "roll"} action
   * @param {number} [value]
   * @returns {boolean} false when it could not be sent (offline); a waiting request counts as sent
   */
  request(id, action, value) {
    const waiting = this.queue.findIndex((entry) => entry.id === id);
    if (waiting >= 0) {
      this.queue[waiting] = { id, action, value };
      return true;
    }
    if (!this.queue.length && this._free()) return this._send({ id, action, value });
    this.queue.push({ id, action, value });
    this._schedule();
    return true;
  }

  /**
   * The server refused a die's last request as too fast: it waits for the next slot, once. The
   * refused send still counts against the window, from now.
   * @param {string} id
   * @returns {boolean} whether it was sent again (false: nothing to send, or it was a repeat)
   */
  refused(id) {
    const entry = this.last.get(id);
    this.last.delete(id);
    if (!entry || entry.retry) return false;
    this.sent.push(this.now());
    if (!this.queue.some((waiting) => waiting.id === id)) this.queue.unshift({ ...entry, retry: true });
    this._schedule();
    return true;
  }

  /** The connection is gone: what waits is given up (`onDropped` hears how much). */
  drop() {
    const count = this.queue.length;
    this.queue = [];
    this.last.clear();
    if (this._timer !== null) this.timers.clear(this._timer);
    this._timer = null;
    if (count) this.onDropped(count);
  }

  /** Requests still waiting for a slot. */
  get waiting() {
    return this.queue.length;
  }

  /** Whether a slot is free now (old sends drop out of the window). */
  _free() {
    const now = this.now();
    this.sent = this.sent.filter((at) => now - at < this.windowMs);
    return this.sent.length < this.limit;
  }

  /** @param {DieRequest} entry */
  _send(entry) {
    const ok = this.send(entry.id, entry.action, entry.value);
    if (ok) {
      this.sent.push(this.now());
      this.last.set(entry.id, entry);
    }
    return ok;
  }

  _schedule() {
    if (this._timer !== null || !this.queue.length) return;
    this._free();
    const wait = this.sent.length < this.limit ? 0 : Math.max(0, this.sent[0] + this.windowMs - this.now());
    this._timer = this.timers.set(() => {
      this._timer = null;
      while (this.queue.length && this._free()) {
        const entry = /** @type {DieRequest} */ (this.queue.shift());
        // Offline now: what waits is given up, like a set or roll sent offline.
        if (!this._send(entry)) {
          this.queue.unshift(entry);
          this.drop();
          return;
        }
      }
      this._schedule();
    }, wait);
  }
}
