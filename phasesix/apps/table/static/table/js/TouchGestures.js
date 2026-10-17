// @ts-check

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/**
 * Finger travel in CSS px before a touch counts as a drag, and the most a held finger may move
 * and still ping. Mouse and pen keep their 3 px.
 */
export const TOUCH_SLOP = 10;
/** Smallest screen size in CSS px a token can be hit at with a finger. */
export const TOUCH_TARGET = 44;

/** @param {PointerEvent} event */
export function isTouch(event) {
  return event.pointerType === "touch";
}

/**
 * The token a finger meant: a token hit directly, or else the nearest token whose hit area,
 * enlarged to TOUCH_TARGET screen px around its centre, contains the point.
 * @param {TableObject[]} objects
 * @param {Camera} camera
 * @param {number} clientX
 * @param {number} clientY
 * @param {TableObject | undefined} direct  the object under the finger, if any
 * @returns {TableObject | undefined}
 */
export function touchTarget(objects, camera, clientX, clientY, direct) {
  if (direct?.kind === "token") return direct;
  const rect = camera.rect;
  const px = clientX - rect.left;
  const py = clientY - rect.top;
  let best = direct;
  let bestDistance = Infinity;
  for (const object of objects) {
    if (object.kind !== "token") continue;
    const { x, y, width, height } = object.data;
    const center = camera.worldToScreen(x + width / 2, y + height / 2);
    const halfW = Math.max(width * camera.scale, TOUCH_TARGET) / 2;
    const halfH = Math.max(height * camera.scale, TOUCH_TARGET) / 2;
    const dx = px - center.x;
    const dy = py - center.y;
    if (Math.abs(dx) > halfW || Math.abs(dy) > halfH) continue;
    const distance = Math.hypot(dx, dy);
    if (distance < bestDistance) {
      best = object;
      bestDistance = distance;
    }
  }
  return best;
}

/**
 * Two fingers on the table pinch-zoom around their midpoint and pan with it. The second finger
 * takes over from whatever the first one started (`onStart` ends that); a finger left on the
 * table after a pinch keeps panning until it lifts. Safari's own gesture zoom is suppressed on
 * the table page. Mouse and pen input pass through untouched.
 *
 * Its pointerdown listener must be added before the table's, so it can keep the second finger
 * from starting a gesture of its own.
 */
export class TouchGestures {
  /**
   * @param {{viewport: HTMLElement, root?: HTMLElement, camera: Camera, onStart: () => void,
   *   onEnd?: () => void}} options  `root`: the whole table page, where Safari's gesture zoom
   *   is suppressed (panels outside the viewport included); the viewport when omitted
   */
  constructor({ viewport, root, camera, onStart, onEnd }) {
    this.viewport = viewport;
    this.camera = camera;
    this.onStart = onStart;
    /** The last finger of a pinch lifted. */
    this.onEnd = onEnd || (() => {});
    /** Touch pointers down on the table, by id, at their latest client position. */
    /** @type {Map<number, {x: number, y: number}>} */
    this._points = new Map();
    /** Midpoint and finger distance of the previous pinch frame; null while no pinch runs. */
    /** @type {{x: number, y: number, distance: number, count: number} | null} */
    this._pinch = null;

    viewport.addEventListener("pointerdown", (event) => this._onDown(event));
    viewport.addEventListener("pointermove", (event) => this._onMove(event));
    viewport.addEventListener("pointerup", (event) => this._onUp(event));
    viewport.addEventListener("pointercancel", (event) => this._onUp(event));
    for (const type of ["gesturestart", "gesturechange", "gestureend"]) {
      (root || viewport).addEventListener(type, (event) => event.preventDefault());
    }
  }

  /** Whether a finger is on the table (a touch long press opens the context menu meanwhile). */
  get touching() {
    return this._points.size > 0;
  }

  get isPinching() {
    return this._pinch !== null;
  }

  /** @param {PointerEvent} event */
  _onDown(event) {
    if (!isTouch(event)) return;
    this._points.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (!this._pinch && this._points.size < 2) return;
    // The second finger (and any further one) belongs to the pinch, not to the table.
    event.preventDefault();
    event.stopImmediatePropagation();
    if (!this._pinch) {
      this.onStart();
      this.camera.endPan();
      this.camera.holdGesture(true);
      for (const id of this._points.keys()) {
        try {
          this.viewport.setPointerCapture(id);
        } catch {
          // the pointer is already gone
        }
      }
    } else {
      this.viewport.setPointerCapture(event.pointerId);
    }
    this._pinch = this._measure();
  }

  /** @param {PointerEvent} event */
  _onMove(event) {
    const point = this._points.get(event.pointerId);
    if (!point) return;
    point.x = event.clientX;
    point.y = event.clientY;
    const previous = this._pinch;
    if (!previous) return;
    const next = this._measure();
    const factor = next.count === 2 && previous.distance > 0 ? next.distance / previous.distance : 1;
    const rect = this.camera.rect;
    this.camera.pinch(previous.x - rect.left, previous.y - rect.top, next.x - rect.left, next.y - rect.top, factor);
    this._pinch = next;
  }

  /** @param {PointerEvent} event */
  _onUp(event) {
    if (!this._points.delete(event.pointerId) || !this._pinch) return;
    if (this._points.size) {
      // The fingers left go on from where they are: no jump.
      this._pinch = this._measure();
      return;
    }
    this._pinch = null;
    this.camera.holdGesture(false);
    this.onEnd();
  }

  /** Midpoint and distance of the first two fingers (or the position of a single one). */
  _measure() {
    const [a, b] = [...this._points.values()];
    if (!b) return { x: a.x, y: a.y, distance: 0, count: 1 };
    return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y), count: 2 };
  }
}
