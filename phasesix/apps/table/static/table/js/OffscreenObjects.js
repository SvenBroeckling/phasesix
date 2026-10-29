// @ts-check

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** The class that pauses an object's animations (table.css). */
export const OFFSCREEN_CLASS = "table-object--offscreen";
/**
 * Objects count as in view up to this fraction of the viewport (but at least MIN_MARGIN_PX)
 * beyond each edge, so whatever a pan brings in is running before it shows.
 */
const MARGIN = 0.5;
const MIN_MARGIN_PX = 300;
/** While the camera moves, objects that come near are resumed at most this often. */
const MOVING_INTERVAL_MS = 200;

/**
 * Pauses the CSS animations of objects that are well outside the view (path motions, token
 * frames, image frames, ...): every running animation restyles and repaints its element each
 * frame, seen or not. An object outside the view plus a margin gets `OFFSCREEN_CLASS`, which
 * pauses its whole subtree; when it comes back, its animations are moved on by the time they were
 * paused, so they run in the same phase as if they had never stopped (path motions are locked to
 * the server clock, the same on every client).
 *
 * Objects are paused only after the camera settled or an object changed, and resumed as soon as
 * they come near, also while the camera moves. Image effect canvases pause on their own
 * (ImageEffects.js).
 */
export class OffscreenObjects {
  /** @param {{store: ObjectStore, camera: Camera}} options */
  constructor({ store, camera }) {
    this.store = store;
    this.camera = camera;
    /**
     * Paused objects by id, with the time (`performance.now()`) they were paused.
     * @type {Map<string, {object: TableObject, since: number}>}
     */
    this.paused = new Map();
    this._frame = 0;
    this._movingTimer = 0;

    const update = () => this._schedule();
    for (const event of /** @type {const} */ (["added", "changed", "moved", "removed", "state"])) store.on(event, update);
    camera.on("settle", update);
    camera.on("change", () => {
      if (this._movingTimer || this._frame) return;
      this._movingTimer = window.setTimeout(() => {
        this._movingTimer = 0;
        this.update(false);
      }, MOVING_INTERVAL_MS);
    });
  }

  _schedule() {
    if (!this._frame) {
      this._frame = requestAnimationFrame(() => {
        this._frame = 0;
        this.update(true);
      });
    }
  }

  /**
   * Resume the objects in view and, with `pause`, pause the ones outside it.
   * @param {boolean} pause
   */
  update(pause) {
    const view = this._view();
    const now = performance.now();
    /** @type {Set<string>} */
    const seen = new Set();
    for (const object of this.store.all()) {
      seen.add(object.id);
      let entry = this.paused.get(object.id);
      if (entry && entry.object !== object) {
        this.paused.delete(object.id);
        entry = undefined;
      }
      const near = intersects(object, view);
      if (near && entry) {
        object.element.classList.remove(OFFSCREEN_CLASS);
        this.paused.delete(object.id);
      } else if (!near && !entry && pause) {
        object.element.classList.add(OFFSCREEN_CLASS);
        this.paused.set(object.id, { object, since: now });
      }
    }
    for (const [id, entry] of this.paused) {
      if (!seen.has(id)) {
        entry.object.element.classList.remove(OFFSCREEN_CLASS);
        this.paused.delete(id);
      }
    }
  }

  /** @returns {{x: number, y: number, width: number, height: number}} the world rect that counts as in view */
  _view() {
    const camera = this.camera;
    const rect = camera.rect;
    const marginX = Math.max(MIN_MARGIN_PX, rect.width * MARGIN) / camera.scale;
    const marginY = Math.max(MIN_MARGIN_PX, rect.height * MARGIN) / camera.scale;
    const view = camera.viewRect();
    return { x: view.x - marginX, y: view.y - marginY, width: view.width + marginX * 2, height: view.height + marginY * 2 };
  }
}

/**
 * Move the running animations of `element` and its subtree on by `elapsed` ms. Animations that
 * something else holds paused (camera moving, reduced motion, hidden page) are left alone.
 * @param {Element} element
 * @param {number} elapsed
 */
function catchUp(element, elapsed) {
  if (!(elapsed > 0) || typeof element.getAnimations !== "function") return;
  for (const animation of element.getAnimations({ subtree: true })) {
    const current = animation.currentTime;
    if (animation.playState === "running" && typeof current === "number") animation.currentTime = current + elapsed;
  }
}

/**
 * Whether any part of the object (by its rotated bounding box) lies in the world rectangle.
 * @param {TableObject} object
 * @param {{x: number, y: number, width: number, height: number}} view
 */
export function intersects(object, view) {
  const { x, y, width, height, rotation } = object.data;
  const angle = ((rotation || 0) * Math.PI) / 180;
  const cos = Math.abs(Math.cos(angle));
  const sin = Math.abs(Math.sin(angle));
  const halfWidth = (width * cos + height * sin) / 2;
  const halfHeight = (width * sin + height * cos) / 2;
  const cx = x + width / 2;
  const cy = y + height / 2;
  return cx + halfWidth > view.x && cx - halfWidth < view.x + view.width && cy + halfHeight > view.y && cy - halfHeight < view.y + view.height;
}
