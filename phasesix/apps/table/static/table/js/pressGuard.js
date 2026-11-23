// @ts-check

/**
 * The second press of a double-click (or double-tap) that started on the table. A press on a
 * table object can make chrome appear under the pointer: the Inspector opens on selecting, right
 * where a token near the right edge is. The second press of that double-click then lands on the
 * Inspector instead of the token, and would toggle whatever control is there. A press outside
 * the table at the spot and within the double-click time of the last press on the table is that
 * second press: the table takes it as the double-click on the table, and the control never gets
 * it, nor its release or click. A deliberate click on the Inspector elsewhere, or after the
 * double-click time, is a click.
 */

/** As the browser's double-click (Windows' default 500 ms) and a finger's double-tap (TouchTaps). */
export const DOUBLE_CLICK_MS = 500;
export const DOUBLE_TAP_MS = 300;
/** How far (CSS px) the second press may be from the first: a mouse barely moves, a finger does. */
export const DOUBLE_CLICK_DISTANCE = 6;
export const DOUBLE_TAP_DISTANCE = 30;
/**
 * A mouse press the browser counts as a double click (`detail` >= 2, which follows the system's
 * double-click time) is guarded at the spot this long after the table press, also past
 * DOUBLE_CLICK_MS: a slow double-click setting. Longer than any common system double-click
 * time (Windows allows up to 900 ms), and short enough that a deliberate double click on the
 * Inspector at that spot a moment later (selecting a word of the name) is its own.
 */
export const COUNTED_CLICK_MS = 1000;

/**
 * @template T
 * @typedef {{x: number, y: number, at: number, touch: boolean, value: T, acted: boolean}} Press
 */

/**
 * @typedef {{x: number, y: number, at: number, touch: boolean, count?: number}} PressInput
 *   `count`: the browser's click count of a mouse press (`MouseEvent.detail`), when known
 */

/**
 * What happens to the events of a guarded press: everything of its pointer until it is released,
 * then the click that release makes and the double click after it. A new press ends it, so a
 * release that makes no click (a pointercancel) never leaves events swallowed, and so does a key
 * press: a release that made no click must not take the next click, which a key may make (Enter
 * on a button). A click from the keyboard (`detail` 0) is never swallowed.
 * @typedef {{pointerId: number, stage: "pressed" | "released" | "clicked"}} Swallow
 */

/** @template T  what the table keeps of the first press (the object under it, the target) */
export class PressGuard {
  constructor() {
    /** @type {Press<T> | null} */
    this.last = null;
    /** @type {Swallow | null} */
    this.swallow = null;
  }

  /**
   * A press on the table.
   * @param {PressInput} press
   * @param {T} value
   */
  tablePress(press, value) {
    this.last = { x: press.x, y: press.y, at: press.at, touch: press.touch, value, acted: false };
    this.swallow = null;
  }

  /** The press turned into something that is no click (a drag, a ping, a pinch): no double-click follows. */
  forget() {
    this.last = null;
  }

  /**
   * The pointer moved over the table: further than a double click may (a drag, or the mouse went
   * elsewhere), the next press is no double click of the last one.
   * @param {{x: number, y: number, touch: boolean}} at
   */
  moved(at) {
    const last = this.last;
    if (!last || last.touch !== at.touch) return;
    if (Math.hypot(at.x - last.x, at.y - last.y) > (at.touch ? DOUBLE_TAP_DISTANCE : DOUBLE_CLICK_DISTANCE)) this.last = null;
  }

  /**
   * A press outside the table. When it is a further press of a double-click on the table, the
   * guard re-arms at it (a third click is swallowed too) and the answer says whether this one is
   * the double-click's second press (`act`: run the double-click) or a later one (only swallowed).
   * Null for any other press.
   * @param {PressInput} press
   * @returns {{value: T, act: boolean} | null}
   */
  echo(press) {
    const last = this.last;
    if (!last || last.touch !== press.touch || press.at < last.at) return null;
    const near = Math.hypot(press.x - last.x, press.y - last.y) <= (press.touch ? DOUBLE_TAP_DISTANCE : DOUBLE_CLICK_DISTANCE);
    if (!near) return null;
    const elapsed = press.at - last.at;
    const timely = elapsed <= (press.touch ? DOUBLE_TAP_MS : DOUBLE_CLICK_MS);
    const counted = !press.touch && (press.count ?? 0) >= 2 && elapsed <= COUNTED_CLICK_MS;
    if (!timely && !counted) return null;
    this.last = { ...last, x: press.x, y: press.y, at: press.at, acted: true };
    return { value: last.value, act: !last.acted };
  }

  /** @param {number} pointerId  the guarded press's pointer */
  startSwallow(pointerId) {
    this.swallow = { pointerId, stage: "pressed" };
  }

  /**
   * A key was pressed: a guarded press that is released but made no click yet never will, so its
   * click is no longer waited for. A press still held keeps its stage.
   */
  keyPressed() {
    if (this.swallow && this.swallow.stage !== "pressed") this.swallow = null;
  }

  /**
   * Whether an event belongs to the guarded press and must reach nothing (a trusted event; the
   * table's own replayed double click is not one).
   * @param {string} type  pointerdown, pointerup, pointercancel, mousedown, mouseup, click, dblclick, contextmenu
   * @param {number | null} pointerId  the event's pointer (null for mouse events)
   * @param {number} [at]  when it happened: a guarded press's release re-arms the guard then, so
   *   a click right after a long-held press is swallowed too
   * @param {number} [detail]  a click's `detail`: 0 for one the keyboard made, never swallowed
   * @returns {boolean}
   */
  swallows(type, pointerId, at, detail) {
    const swallow = this.swallow;
    if (!swallow) return false;
    if (type === "click" && detail === 0) return false;
    const own = pointerId === null || pointerId === swallow.pointerId;
    if (type === "pointerdown") {
      // A new press: whatever the guarded one left is over.
      this.swallow = null;
      return false;
    }
    if (swallow.stage === "pressed") {
      if ((type === "pointerup" || type === "pointercancel") && own) {
        swallow.stage = type === "pointerup" ? "released" : "clicked";
        if (this.last?.acted && at !== undefined && at > this.last.at) this.last.at = at;
        return true;
      }
      return own && type !== "click" && type !== "dblclick";
    }
    if (swallow.stage === "released") {
      if (type === "mouseup") return true;
      if (type === "click") {
        swallow.stage = "clicked";
        return true;
      }
      return false;
    }
    // "clicked": only the double click the browser sends right after the click.
    if (type === "dblclick") {
      this.swallow = null;
      return true;
    }
    return false;
  }
}
