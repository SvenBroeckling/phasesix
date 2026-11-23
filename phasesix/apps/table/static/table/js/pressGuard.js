// @ts-check

/**
 * The second press of a double-click (or double-tap) that started on the table. A press on a
 * table object can make chrome appear under the pointer: the Inspector opens on selecting, right
 * where a token near the right edge is. The second press of that double-click then lands on the
 * Inspector instead of the token, and would toggle whatever control is there. A press outside
 * the table at the spot and within the double-click time of the last press on the table is that
 * second press: the table takes it as the double-click on the table, and the control never gets
 * it. A deliberate click on the Inspector elsewhere, or after the double-click time, is a click.
 */

/** As the browser's double-click (Windows' default 500 ms) and a finger's double-tap (TouchTaps). */
export const DOUBLE_CLICK_MS = 500;
export const DOUBLE_TAP_MS = 300;
/** How far (CSS px) the second press may be from the first: a mouse barely moves, a finger does. */
export const DOUBLE_CLICK_DISTANCE = 6;
export const DOUBLE_TAP_DISTANCE = 30;

/**
 * @template T
 * @typedef {{x: number, y: number, at: number, touch: boolean, value: T}} Press
 */

/** @template T  what the table keeps of the first press (the object under it, the target) */
export class PressGuard {
  constructor() {
    /** @type {Press<T> | null} */
    this.last = null;
  }

  /**
   * A press on the table.
   * @param {{x: number, y: number, at: number, touch: boolean}} press
   * @param {T} value
   */
  tablePress(press, value) {
    this.last = { ...press, value };
  }

  /** The press ended in a gesture that is no click (a drag, a ping): no double-click follows. */
  forget() {
    this.last = null;
  }

  /**
   * A press outside the table: the first press's value when it is the second press of a
   * double-click on the table (and then forgotten, so a third press is a click again), else null.
   * @param {{x: number, y: number, at: number, touch: boolean}} press
   * @returns {T | null}
   */
  echo(press) {
    const last = this.last;
    if (!last || last.touch !== press.touch) return null;
    const time = press.touch ? DOUBLE_TAP_MS : DOUBLE_CLICK_MS;
    const distance = press.touch ? DOUBLE_TAP_DISTANCE : DOUBLE_CLICK_DISTANCE;
    if (press.at - last.at > time || press.at < last.at) return null;
    if (Math.hypot(press.x - last.x, press.y - last.y) > distance) return null;
    this.last = null;
    return last.value;
  }
}
