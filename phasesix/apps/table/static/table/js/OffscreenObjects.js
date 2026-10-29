// @ts-check

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** The class that skips an object's content (`content-visibility: hidden` in table.css). */
export const OFFSCREEN_CLASS = "table-object--offscreen";
/**
 * Objects count as in view up to this fraction of the viewport (but at least MIN_MARGIN_PX)
 * beyond each edge, so whatever a pan brings in is rendered before it shows.
 */
const MARGIN = 0.5;
const MIN_MARGIN_PX = 300;
/** Mutations inside an object that may create animations (new nodes, classes, inline styles). */
const OBSERVED = {
  childList: true,
  subtree: true,
  attributes: true,
  attributeOldValue: true,
  attributeFilter: ["class", "style"],
};
/** Classes whose toggling never adds an animation: the camera's pause while it moves. */
const IGNORED_CLASSES = new Set(["is-camera-moving"]);

/**
 * Skips the content of objects that are well outside the view (path motions, token frames, image
 * frames, ...): every running CSS animation restyles and repaints its element each frame, seen or
 * not. An object outside the view plus a margin gets `OFFSCREEN_CLASS`, so the browser neither
 * styles nor paints its content. Its animations stay on the document timeline and show in phase
 * when the class goes again.
 *
 * A CSS animation only starts when its element is styled, though, and path motions lock their
 * phase to the server clock through the `animation-delay` they compute when they render. So an
 * object is skipped only once its content went through a style pass: not in the frame it was
 * added in, and a skipped object whose content changes (a re-render, another user's edit) is
 * shown again for a frame, then skipped once more. This needs nothing from the objects.
 *
 * Objects are skipped only after the camera settled or an object changed, and shown again in the
 * camera frame that brings them near (a few comparisons per object). Image effect canvases pause
 * on their own (ImageEffects.js).
 */
export class OffscreenObjects {
  /** @param {{store: ObjectStore, camera: Camera}} options */
  constructor({ store, camera }) {
    this.store = store;
    this.camera = camera;
    /** @type {Map<string, TableObject>} skipped objects by id */
    this.skipped = new Map();
    /**
     * Objects whose content has not been styled since it was rendered: they are skipped at the
     * earliest in the frame after the next one.
     * @type {Set<string>}
     */
    this.unstyled = new Set();
    this._frame = 0;

    const update = () => this._schedule();
    store.on("added", (object) => {
      this.unstyled.add(object.id);
      update();
    });
    for (const event of /** @type {const} */ (["changed", "moved", "removed", "state"])) store.on(event, update);
    camera.on("settle", update);
    camera.on("change", () => {
      if (this.skipped.size) this.update(false);
    });
    // Mutation records arrive before the next style pass, in time to show the object for it.
    if (typeof MutationObserver !== "undefined") {
      new MutationObserver((records) => this._onMutations(records)).observe(camera.world, OBSERVED);
    }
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
   * Show the objects in view and, with `skip`, skip the ones outside it.
   * @param {boolean} skip
   */
  update(skip) {
    const view = this._view();
    // Content rendered before this frame is styled in it; skip it from the next frame on.
    const unstyled = this.unstyled;
    if (skip) this.unstyled = new Set();
    let waiting = false;
    /** @type {Set<string>} */
    const seen = new Set();
    for (const object of this.store.all()) {
      seen.add(object.id);
      let skipped = this.skipped.get(object.id);
      if (skipped && skipped !== object) {
        this.skipped.delete(object.id);
        skipped = undefined;
      }
      const near = intersects(object, view);
      if (near && skipped) {
        this._show(object);
      } else if (!near && !skipped && skip) {
        if (unstyled.has(object.id)) {
          waiting = true;
          continue;
        }
        object.element.classList.add(OFFSCREEN_CLASS);
        this.skipped.set(object.id, object);
      }
    }
    for (const [id, object] of this.skipped) {
      if (!seen.has(id)) this._show(object);
    }
    if (waiting) this._schedule();
  }

  /** @param {TableObject} object */
  _show(object) {
    object.element.classList.remove(OFFSCREEN_CLASS);
    this.skipped.delete(object.id);
  }

  /**
   * Content changed inside a skipped object: show it, so new animations start now with the
   * phase they were rendered for, and skip it again after it has been styled.
   * @param {MutationRecord[]} records
   */
  _onMutations(records) {
    if (!this.skipped.size) return;
    let changed = false;
    for (const record of records) {
      const target = record.target;
      const element = target instanceof Element ? target.closest(".table-object") : target.parentElement?.closest(".table-object");
      // The object's own classes (selection, this class) and style (its transform) never add animations.
      if (!element || (record.type === "attributes" && (target === element || onlyIgnoredClasses(record)))) continue;
      const id = /** @type {HTMLElement} */ (element).dataset.objectId;
      const object = id ? this.skipped.get(id) : undefined;
      if (!object || object.element !== element) continue;
      this._show(object);
      this.unstyled.add(object.id);
      changed = true;
    }
    if (changed) this._schedule();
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
 * Whether a class mutation only toggled IGNORED_CLASSES.
 * @param {MutationRecord} record
 */
function onlyIgnoredClasses(record) {
  if (record.attributeName !== "class" || !(record.target instanceof Element)) return false;
  const before = new Set((record.oldValue || "").split(/\s+/).filter(Boolean));
  const after = new Set(record.target.classList);
  for (const name of before) if (!after.has(name) && !IGNORED_CLASSES.has(name)) return false;
  for (const name of after) if (!before.has(name) && !IGNORED_CLASSES.has(name)) return false;
  return true;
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
