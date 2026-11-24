// @ts-check
import { CLICK_TOLERANCE } from "./Marquee.js";
import { PATH_KIND } from "./objects/PathObject.js";
import { isTouch, TOUCH_SLOP, touchTarget } from "./TouchGestures.js";
import { userColor } from "./userColors.js";

/** @typedef {import("./Table.js").Table} Table */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** A left press or touch held this long without moving pings its spot. */
const LONG_PRESS_MS = 500;
/** Two taps at most this far apart in time (ms) and space (CSS px) are a double-tap. */
const DOUBLE_TAP_MS = 300;
const DOUBLE_TAP_DISTANCE = 30;
/** A touch ping or long-press menu buzzes this long (ms) where the device can vibrate. */
const PING_VIBRATE_MS = 15;
/**
 * Moving this far (px) cancels a long press: the drag and marquee threshold, so a press either
 * drags or pings, never both. A finger may move TOUCH_SLOP.
 */
const LONG_PRESS_TOLERANCE = CLICK_TOLERANCE;

/**
 * `shift`: whether Shift is held, from the press on (pointer moves and Shift's keydown/keyup
 * update it); a GM's ping then also pulls the players' view there.
 * @typedef {{pointerId: number, x: number, y: number, tolerance: number, touch: boolean, timer: number,
 *   selection: string[], object: TableObject | null, shift: boolean}} LongPress
 */

/**
 * The single-pointer presses of the table besides dragging (Transformer) and the box selection
 * (Marquee): a held press (a left press pings its spot, a finger opens the context menu), a
 * finger's tap and double-tap, a tap on a read-only table that shows a portrait button, and a finger that pans
 * from where it may not move anything and taps when it barely moved. Pinches are TouchGestures'.
 *
 * The table calls in from its pointer listeners in a fixed order (`Table._bindInput`). It reads
 * the table's camera, store, selection and tools when it needs them.
 */
export class TouchTaps {
  /** @param {Table} table */
  constructor(table) {
    this.table = table;
    /** A press that pings its spot when held, or opens the context menu by touch (see `startLongPress`). */
    /** @type {LongPress | null} */
    this.press = null;
    /**
     * The finger on the table that may become a tap, and the last tap: two of them make a
     * double-tap (see `tapEnd`).
     * @type {{pointerId: number, x: number, y: number, moved: boolean} | null}
     */
    this.tap = null;
    /** @type {{x: number, y: number, at: number} | null} */
    this.lastTap = null;
    /** When the last tap ended: the browser's dblclick that follows two taps is ignored. */
    this.lastTapAt = -Infinity;
    /**
     * A finger that pans the table from empty space or an object it may not move: released
     * within TOUCH_SLOP, it taps (selects that object or clears the selection).
     * @type {{pointerId: number, x: number, y: number, object: TableObject | null, moved: boolean} | null}
     */
    this.pan = null;
    /** The ring under the cursor that fills while a press is held. */
    this.ring = document.createElement("div");
    this.ring.className = "table-press-ring";
    this.ring.hidden = true;
    this.ring.innerHTML =
      '<svg viewBox="0 0 36 36" aria-hidden="true"><circle class="table-press-ring__track" cx="18" cy="18" r="15"/>' +
      '<circle class="table-press-ring__fill" cx="18" cy="18" r="15" pathLength="100"/></svg>';
    table.overlay.append(this.ring);
    /** When the last long press fired: the browser's touch context menu that follows is ignored. */
    this.longPressAt = 0;
    /** Whether the current (or last) press turned into a ping or opened the menu. */
    this.pressFired = false;
  }

  /**
   * A finger may tap (and tap twice): on the table and its objects, not on its controls.
   * @param {PointerEvent} event  a touch press
   * @param {boolean} tappable
   */
  trackTap(event, tappable) {
    this.tap = tappable ? { pointerId: event.pointerId, x: event.clientX, y: event.clientY, moved: false } : null;
  }

  /**
   * The pointer went away (pointercancel): no tap.
   * @param {number} [pointerId]  only this pointer's tap; any tap when omitted
   */
  cancelTap(pointerId) {
    if (pointerId === undefined || this.tap?.pointerId === pointerId) this.tap = null;
  }

  /**
   * Hold a left press still for LONG_PRESS_MS to ping its spot, as in Foundry; a finger held
   * TOUCH_SLOP still opens the context menu there instead, if there is one for the spot and
   * user. A ring under the cursor fills meanwhile. The normal gesture (select, drag, marquee,
   * pan) starts as usual and takes over once the pointer moves the tolerance. When the press
   * fires, that gesture is dropped: the press drags nothing, and a ping puts the selection back
   * to what it was before the press, so the release neither selects nor deselects. With Shift
   * held when it fires, the GM's ping also brings the players' view there (`Table.ping`).
   * @param {PointerEvent} event
   * @param {TableObject | null} object  the object under the press
   */
  startLongPress(event, object) {
    const table = this.table;
    this.cancelLongPress();
    this.pressFired = false;
    const touch = isTouch(event);
    // A finger without a menu here holds for nothing: no ring.
    if (touch && !table.tableMenu.menuAt(object, event.clientX, event.clientY)) return;
    /** @type {LongPress} */
    const press = {
      pointerId: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      tolerance: touch ? TOUCH_SLOP : LONG_PRESS_TOLERANCE,
      touch,
      selection: [...table.selection.ids],
      object,
      shift: event.shiftKey,
      timer: window.setTimeout(() => this._fire(press), LONG_PRESS_MS),
    };
    this.press = press;
    const rect = table.camera.rect;
    const ring = this.ring;
    ring.style.transform = `translate(${press.x - rect.left}px, ${press.y - rect.top}px)`;
    ring.style.setProperty("--ping-color", userColor(table.store.me.user_id));
    // Restart the fill animation for this press.
    ring.hidden = true;
    void ring.offsetWidth;
    ring.hidden = false;
  }

  /** @param {LongPress} press */
  _fire(press) {
    const table = this.table;
    if (this.press !== press) return;
    this.cancelLongPress();
    this.longPressAt = performance.now();
    this.pressFired = true;
    // A held press is no click: nothing after it is its double click.
    table.pressGuard.forget();
    table.transformer.abandon(press.pointerId);
    if (press.touch) {
      // The finger opens the menu instead of panning: it stops moving the table, and it taps nothing.
      if (this.pan?.pointerId === press.pointerId) {
        this.pan = null;
        table.camera.endPan();
      }
      this.tap = null;
      this.lastTap = null;
      // Its lift must not choose the item that opened under it.
      if (table._openMenu(press.object, press.x, press.y, { pointerId: press.pointerId })) vibrate();
      return;
    }
    table.marquee.drop(press.pointerId);
    table.selection.set(press.selection);
    table.ping(table.camera.screenToWorld(press.x, press.y), { pull: press.shift });
  }

  /**
   * Shift went down or up (the table's key listeners): a held press fires with that state.
   * @param {boolean} held
   */
  setShift(held) {
    if (this.press) this.press.shift = held;
  }

  /** @param {number} [pointerId]  only this pointer's press; any press when omitted */
  cancelLongPress(pointerId) {
    const press = this.press;
    if (!press || (pointerId !== undefined && pointerId !== press.pointerId)) return;
    window.clearTimeout(press.timer);
    this.press = null;
    this.ring.hidden = true;
  }

  /** @param {PointerEvent} event */
  longPressMove(event) {
    const press = this.press;
    if (!press || event.pointerId !== press.pointerId) return;
    press.shift = event.shiftKey;
    if (Math.hypot(event.clientX - press.x, event.clientY - press.y) >= press.tolerance) this.cancelLongPress();
  }

  /** @param {PointerEvent} event */
  tapMove(event) {
    const tap = this.tap;
    if (!tap || tap.moved || event.pointerId !== tap.pointerId) return;
    if (Math.hypot(event.clientX - tap.x, event.clientY - tap.y) >= TOUCH_SLOP) tap.moved = true;
  }

  /**
   * A finger lifted within TOUCH_SLOP is a tap (its selecting happened already); a second tap
   * within DOUBLE_TAP_MS and DOUBLE_TAP_DISTANCE of the first is a double-tap.
   * @param {PointerEvent} event
   */
  tapEnd(event) {
    const tap = this.tap;
    if (!tap || event.pointerId !== tap.pointerId) return;
    this.tap = null;
    if (tap.moved || this.pressFired) {
      this.lastTap = null;
      return;
    }
    if (this.table.access.readOnly) {
      this.viewerTap(tap.x, tap.y);
      return;
    }
    const now = performance.now();
    this.lastTapAt = now;
    const last = this.lastTap;
    if (last && now - last.at <= DOUBLE_TAP_MS && Math.hypot(tap.x - last.x, tap.y - last.y) <= DOUBLE_TAP_DISTANCE) {
      this.lastTap = null;
      this.doubleTap(tap.x, tap.y);
      return;
    }
    this.lastTap = { x: tap.x, y: tap.y, at: now };
  }

  /**
   * The object a finger meant at a spot: the one under it, or a small token next to it.
   * @param {number} clientX
   * @param {number} clientY
   */
  objectAt(clientX, clientY) {
    const { store, camera, viewport } = this.table;
    const target = document.elementFromPoint(clientX, clientY) || viewport;
    const element = /** @type {HTMLElement | null} */ (target.closest("[data-object-id]"));
    const hit = element ? store.get(element.dataset.objectId || "") : undefined;
    return { target, object: touchTarget(store.all(), camera, clientX, clientY, hit) };
  }

  /**
   * On a read-only table nothing is selected, and a finger doesn't hover: a tap on a character, foe or pet token they see shows
   * its portrait button (Transformer), a tap elsewhere hides it again.
   * @param {number} clientX
   * @param {number} clientY
   */
  viewerTap(clientX, clientY) {
    const { object } = this.objectAt(clientX, clientY);
    this.table.transformer.pinPortrait(object && this.table._portraitAllowed(object) ? object.id : null);
  }

  /**
   * A double-tap does what a double click does (finish the drawn path, edit a path, open a
   * character); anywhere else it pings.
   * @param {number} clientX
   * @param {number} clientY
   */
  doubleTap(clientX, clientY) {
    const table = this.table;
    if (table.access.readOnly) return;
    if (table.pathTool.drawing) {
      table.pathTool.finishDraw();
      return;
    }
    const { target, object } = this.objectAt(clientX, clientY);
    if (object?.kind === PATH_KIND && table._onPathDoubleClick({ target, clientX, clientY }, object)) return;
    if (table.canOpenCharacter(object)) {
      table.openCharacter(object);
      return;
    }
    vibrate();
    table.ping(table.camera.screenToWorld(clientX, clientY));
  }

  /**
   * One finger on the table: on an object the user may move, it selects it and drags it past
   * TOUCH_SLOP (Transformer); anywhere else it pans, and taps when it barely moved. No marquee.
   * @param {PointerEvent} event
   * @param {TableObject | null} object
   */
  touchDown(event, object) {
    const table = this.table;
    if (object && table.access.mayEdit(object)) {
      if (!table.selection.has(object.id)) table.selection.set([object.id]);
      table.transformer.startMove(event, object.id);
      return;
    }
    event.preventDefault();
    this.pan = { pointerId: event.pointerId, x: event.clientX, y: event.clientY, object, moved: false };
    table.camera.startPan(event);
  }

  /** @param {PointerEvent} event */
  panMove(event) {
    const pan = this.pan;
    if (!pan || pan.moved || event.pointerId !== pan.pointerId) return;
    if (Math.hypot(event.clientX - pan.x, event.clientY - pan.y) >= TOUCH_SLOP) pan.moved = true;
  }

  /**
   * @param {PointerEvent} event
   * @param {boolean} [cancelled]
   */
  panEnd(event, cancelled = false) {
    const pan = this.pan;
    if (!pan || event.pointerId !== pan.pointerId) return;
    this.pan = null;
    if (cancelled || pan.moved || this.pressFired) return;
    const target = pan.object;
    const { selection, access } = this.table;
    // The GM selects locked objects too (for their inspector); the marquee never takes them.
    if (target && access.maySelect(target)) selection.set([target.id]);
    else selection.clear();
  }

  /** A second finger came down: the first one's press, tap and pan end, the pinch takes over. */
  pinchStarted() {
    this.cancelLongPress();
    this.tap = null;
    this.lastTap = null;
    this.pan = null;
  }
}

/**
 * A short buzz for a touch gesture that fired, where the device can vibrate. Not before the
 * user's first tap or key on the page: a finger that is still held is none yet, and Chrome
 * refuses the buzz then with an error in the console.
 */
export function vibrate() {
  if (typeof navigator.vibrate !== "function") return;
  if (navigator.userActivation && !navigator.userActivation.hasBeenActive) return;
  navigator.vibrate(PING_VIBRATE_MS);
}
