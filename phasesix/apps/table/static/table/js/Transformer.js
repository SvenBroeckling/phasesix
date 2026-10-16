// @ts-check
import { t } from "./i18n.js";
import { readGrid, scaleGrid } from "./objects/grid.js";
import { SCENE_KIND } from "./objects/scene.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./Selection.js").Selection} Selection */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").Transform} Transform */
/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** Resize handles as [name, x direction, y direction] in the object's local frame. */
const HANDLES = /** @type {const} */ ([
  ["nw", -1, -1],
  ["n", 0, -1],
  ["ne", 1, -1],
  ["e", 1, 0],
  ["se", 1, 1],
  ["s", 0, 1],
  ["sw", -1, 1],
  ["w", -1, 0],
]);
const RESIZE_CURSORS = ["ew-resize", "nwse-resize", "ns-resize", "nesw-resize"];
const ROTATE_SNAP_DEG = 15;
/** Pointer travel in screen px before a press counts as a drag. */
const DRAG_THRESHOLD = 3;

/**
 * @typedef {Object} Gesture
 * @property {number} pointerId
 * @property {number} startX  client coordinates of the press
 * @property {number} startY
 * @property {boolean} started  true once the pointer travelled beyond the threshold
 * @property {Map<string, Transform>} start  transforms at the start, per object id
 * @property {Map<string, Transform>} carried  contents of moved scenes: moved locally only, the
 *   server moves them along with the scene
 * @property {Map<string, string>} startGrids  JSON of each object's grid at the start
 * @property {(event: PointerEvent) => void} move  computes and applies the new transforms
 */

/**
 * Draws the selection frames and the transform handles in screen space (so they keep their size
 * at every zoom level) and runs the move / resize / rotate gestures.
 */
export class Transformer {
  /**
   * @param {{overlay: HTMLElement, camera: Camera, store: ObjectStore, selection: Selection,
   *   sync: Sync, canEdit: (object: TableObject) => boolean,
   *   canEditContent?: (object: TableObject) => boolean,
   *   snap?: (object: TableObject, box: Transform) => {x: number, y: number} | null}} options
   */
  constructor({ overlay, camera, store, selection, sync, canEdit, canEditContent, snap }) {
    this.overlay = overlay;
    this.camera = camera;
    this.store = store;
    this.selection = selection;
    this.sync = sync;
    this.canEdit = canEdit;
    /** Whether `data` may change (the grid is scaled along on resize): GM only. */
    this.canEditContent = canEditContent || (() => false);
    /** Snaps a moved object's position, or returns null; Alt while dragging disables it. */
    this.snap = snap || (() => null);
    /** @type {Map<string, HTMLElement>} */
    this._frames = new Map();
    /** @type {Gesture | null} */
    this._gesture = null;
    this._frame = 0;

    this._onMove = this._onMove.bind(this);
    this._onUp = this._onUp.bind(this);

    const schedule = () => this.scheduleUpdate();
    camera.on("change", schedule);
    selection.on("change", schedule);
    store.on("moved", schedule);
    store.on("changed", schedule);
    store.on("removed", (object) => selection.remove(object.id));
  }

  get isActive() {
    return this._gesture !== null;
  }

  scheduleUpdate() {
    if (!this._frame) this._frame = requestAnimationFrame(() => this.update());
  }

  /** Synchronise the frames with the selection, the objects and the camera. */
  update() {
    this._frame = 0;
    const ids = [...this.selection.ids].filter((id) => this.store.get(id));
    for (const [id, frame] of this._frames) {
      if (!ids.includes(id)) {
        frame.remove();
        this._frames.delete(id);
      }
    }
    const single = ids.length === 1;
    for (const id of ids) {
      const object = /** @type {TableObject} */ (this.store.get(id));
      let frame = this._frames.get(id);
      if (!frame) {
        frame = this._createFrame(id);
        this._frames.set(id, frame);
        this.overlay.append(frame);
      }
      const editable = this.canEdit(object);
      frame.classList.toggle("has-handles", single && editable);
      frame.classList.toggle("is-readonly", !editable);
      this._placeFrame(frame, object);
    }
  }

  /**
   * Start a resize or rotate gesture from a handle element of a selection frame.
   * @param {PointerEvent} event
   * @param {HTMLElement} handle
   */
  startHandle(event, handle) {
    const frame = /** @type {HTMLElement | null} */ (handle.closest("[data-selection-for]"));
    const id = frame?.dataset.selectionFor;
    if (!id) return;
    if (handle.dataset.handle === "rotate") {
      this._startRotate(event, id);
      return;
    }
    const entry = HANDLES.find(([name]) => name === handle.dataset.handle);
    if (entry) this._startResize(event, id, entry[1], entry[2]);
  }

  /**
   * Start moving all selected, editable objects with the pointer. With snapping, the pressed
   * object snaps and the others keep their distance to it. Moved scenes carry their contents.
   * @param {PointerEvent} event
   * @param {string} [primaryId]  the object under the pointer
   */
  startMove(event, primaryId) {
    let objects = this._editableSelection();
    if (!objects.length) return;
    /** @type {Set<string>} */
    const carriedIds = new Set();
    for (const scene of objects.filter((object) => object.kind === SCENE_KIND)) {
      for (const id of this.store.carriedBy(scene)) carriedIds.add(id);
    }
    // A selected object inside a moved scene is carried, not moved twice.
    objects = objects.filter((object) => !carriedIds.has(object.id));
    const carried = [...carriedIds]
      .map((id) => this.store.get(id))
      .filter(/** @returns {o is TableObject} */ (o) => !!o);
    const primary = objects.find((object) => object.id === primaryId) || objects[0];
    const primaryStart = primary.serializeTransform();
    const origin = this.camera.screenToWorld(event.clientX, event.clientY);
    this._begin(event, objects, (move) => {
      const point = this.camera.screenToWorld(move.clientX, move.clientY);
      let dx = point.x - origin.x;
      let dy = point.y - origin.y;
      if (!move.altKey) {
        const moved = { ...primaryStart, x: primaryStart.x + dx, y: primaryStart.y + dy };
        const snapped = this.snap(primary, moved);
        if (snapped) {
          dx += snapped.x - moved.x;
          dy += snapped.y - moved.y;
        }
      }
      return (start) => ({ x: start.x + dx, y: start.y + dy });
    }, carried);
  }

  /**
   * @param {PointerEvent} event
   * @param {string} id
   * @param {number} hx  -1, 0 or 1
   * @param {number} hy
   */
  _startResize(event, id, hx, hy) {
    const object = this.store.get(id);
    if (!object || !this.canEdit(object)) return;
    const start = object.serializeTransform();
    const angle = (start.rotation * Math.PI) / 180;
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    const cx = start.x + start.width / 2;
    const cy = start.y + start.height / 2;
    // The opposite handle (or edge centre) stays fixed.
    const ax = cx + cos * ((-hx * start.width) / 2) - sin * ((-hy * start.height) / 2);
    const ay = cy + sin * ((-hx * start.width) / 2) + cos * ((-hy * start.height) / 2);
    const minSize = object.minSize;
    const aspect = start.width / start.height;
    // A battlemap grid is scaled along, so it stays aligned with the image.
    const grid = this.canEditContent(object) ? readGrid(object.data.data) : null;

    this._begin(event, [object], (move) => {
      const point = this.camera.screenToWorld(move.clientX, move.clientY);
      // Pointer relative to the anchor, in the object's unrotated frame.
      const vx = cos * (point.x - ax) + sin * (point.y - ay);
      const vy = -sin * (point.x - ax) + cos * (point.y - ay);
      let width = hx ? Math.max(minSize, hx * vx) : start.width;
      let height = hy ? Math.max(minSize, hy * vy) : start.height;
      if (move.shiftKey) {
        if (hx && hy) {
          const scale = Math.max(width / start.width, height / start.height);
          width = start.width * scale;
          height = start.height * scale;
        } else if (hx) {
          height = width / aspect;
        } else {
          width = height * aspect;
        }
        if (width < minSize || height < minSize) {
          const fix = minSize / Math.min(width, height);
          width *= fix;
          height *= fix;
        }
      }
      const lx = (hx * width) / 2;
      const ly = (hy * height) / 2;
      const ncx = ax + cos * lx - sin * ly;
      const ncy = ay + sin * lx + cos * ly;
      /** @type {ObjectPatch} */
      const patch = { x: ncx - width / 2, y: ncy - height / 2, width, height };
      if (grid) patch.data = { grid: scaleGrid(grid, width / start.width, height / start.height) };
      return () => patch;
    });
  }

  /**
   * @param {PointerEvent} event
   * @param {string} id
   */
  _startRotate(event, id) {
    const object = this.store.get(id);
    if (!object || !this.canEdit(object)) return;
    const start = object.serializeTransform();
    const cx = start.x + start.width / 2;
    const cy = start.y + start.height / 2;
    this._begin(event, [object], (move) => {
      const point = this.camera.screenToWorld(move.clientX, move.clientY);
      let rotation = (Math.atan2(point.y - cy, point.x - cx) * 180) / Math.PI + 90;
      if (move.shiftKey) rotation = Math.round(rotation / ROTATE_SNAP_DEG) * ROTATE_SNAP_DEG;
      rotation = ((rotation % 360) + 360) % 360;
      return () => ({ rotation: Math.round(rotation * 10) / 10 });
    });
  }

  /**
   * @param {PointerEvent} event
   * @param {TableObject[]} objects
   * @param {(move: PointerEvent) => (start: Transform) => ObjectPatch} compute
   * @param {TableObject[]} [carriedObjects]  moved along locally, never sent
   */
  _begin(event, objects, compute, carriedObjects = []) {
    event.preventDefault();
    /** @type {Map<string, Transform>} */
    const start = new Map(objects.map((object) => [object.id, object.serializeTransform()]));
    /** @type {Map<string, Transform>} */
    const carried = new Map(carriedObjects.map((object) => [object.id, object.serializeTransform()]));
    this._gesture = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      started: false,
      start,
      carried,
      startGrids: new Map(objects.map((object) => [object.id, JSON.stringify(object.data.data.grid)])),
      move: (move) => {
        const patchFor = compute(move);
        for (const [id, transform] of start) {
          const patch = patchFor(transform);
          this.store.patchLocal(id, patch);
          // Previews only carry the transform.
          const { data: _data, ...preview } = patch;
          this.sync.preview(id, preview);
        }
        // Other clients carry the contents along with the scene's preview themselves.
        for (const [id, transform] of carried) this.store.patchLocal(id, patchFor(transform));
      },
    };
    this.store.beginInteraction([...start.keys(), ...carried.keys()]);
    this.overlay.ownerDocument.body.classList.add("is-transforming");
    // Pointer capture starts with the drag, so plain clicks and double clicks keep their target.
    const target = this.camera.viewport;
    target.addEventListener("pointermove", this._onMove);
    target.addEventListener("pointerup", this._onUp);
    target.addEventListener("pointercancel", this._onUp);
  }

  /** @param {PointerEvent} event */
  _onMove(event) {
    const gesture = this._gesture;
    if (!gesture || event.pointerId !== gesture.pointerId) return;
    if (!gesture.started) {
      const distance = Math.hypot(event.clientX - gesture.startX, event.clientY - gesture.startY);
      if (distance < DRAG_THRESHOLD) return;
      gesture.started = true;
      this.camera.viewport.setPointerCapture(event.pointerId);
    }
    gesture.move(event);
  }

  /**
   * Drop the gesture of this pointer while it has not moved yet (a long press turned it into a
   * ping): nothing is sent, and its release does nothing.
   * @param {number} pointerId
   * @returns {boolean} whether a gesture was dropped
   */
  abandon(pointerId) {
    const gesture = this._gesture;
    if (!gesture || gesture.pointerId !== pointerId || gesture.started) return false;
    this._teardown(gesture);
    this._dropCarrying(gesture);
    return true;
  }

  /** @param {Gesture} gesture */
  _teardown(gesture) {
    this._gesture = null;
    const target = this.camera.viewport;
    target.removeEventListener("pointermove", this._onMove);
    target.removeEventListener("pointerup", this._onUp);
    target.removeEventListener("pointercancel", this._onUp);
    this.overlay.ownerDocument.body.classList.remove("is-transforming");
    this.store.endInteraction([...gesture.start.keys(), ...gesture.carried.keys()]);
  }

  /** @param {PointerEvent} event */
  _onUp(event) {
    const gesture = this._gesture;
    if (!gesture || event.pointerId !== gesture.pointerId) return;
    this._teardown(gesture);
    if (!gesture.started) {
      this._dropCarrying(gesture);
      return;
    }
    if (event.type === "pointercancel") {
      for (const id of gesture.carried.keys()) this.store.revert(id);
      this._dropCarrying(gesture);
    }
    for (const [id, before] of gesture.start) {
      const object = this.store.get(id);
      if (!object) continue;
      if (event.type === "pointercancel") {
        this.store.revert(id);
        continue;
      }
      const after = object.serializeTransform();
      /** @type {ObjectPatch} */
      const patch = {};
      for (const key of /** @type {(keyof Transform)[]} */ (Object.keys(after))) {
        if (after[key] !== before[key]) patch[key] = round(after[key]);
      }
      const grid = object.data.data.grid;
      if (JSON.stringify(grid) !== gesture.startGrids.get(id)) patch.data = { grid };
      if (Object.keys(patch).length) this.sync.update(id, patch);
      else this.store.carrying.delete(id);
    }
  }

  /**
   * Forget what the gesture's scenes carry when no move is sent: the next drag picks the
   * contents again.
   * @param {Gesture} gesture
   */
  _dropCarrying(gesture) {
    for (const id of gesture.start.keys()) this.store.carrying.delete(id);
  }

  _editableSelection() {
    return [...this.selection.ids]
      .map((id) => this.store.get(id))
      .filter(
        /** @returns {object is TableObject} */
        (object) => !!object && this.canEdit(object),
      );
  }

  /** @param {string} id */
  _createFrame(id) {
    const frame = document.createElement("div");
    frame.className = "table-selection";
    frame.dataset.selectionFor = id;
    for (const [name] of HANDLES) {
      const handle = document.createElement("div");
      handle.className = `table-handle table-handle--${name}`;
      handle.dataset.handle = name;
      frame.append(handle);
    }
    const rotate = document.createElement("div");
    rotate.className = "table-handle table-handle--rotate";
    rotate.dataset.handle = "rotate";
    rotate.title = t("transform.rotate");
    frame.append(rotate);
    return frame;
  }

  /**
   * @param {HTMLElement} frame
   * @param {TableObject} object
   */
  _placeFrame(frame, object) {
    const { x, y, width, height, rotation } = object.serializeTransform();
    const scale = this.camera.scale;
    const center = this.camera.worldToScreen(x + width / 2, y + height / 2);
    const w = width * scale;
    const h = height * scale;
    frame.style.width = `${w}px`;
    frame.style.height = `${h}px`;
    frame.style.transform = `translate(${center.x - w / 2}px, ${center.y - h / 2}px) rotate(${rotation}deg)`;
    // Small frames hide the edge handles so the corners stay usable.
    frame.classList.toggle("is-small", Math.min(w, h) < 48);
    for (const handle of frame.querySelectorAll("[data-handle]")) {
      const name = /** @type {HTMLElement} */ (handle).dataset.handle;
      const entry = HANDLES.find(([handleName]) => handleName === name);
      if (!entry) continue;
      const angle = (Math.atan2(entry[2], entry[1]) * 180) / Math.PI + rotation;
      const index = Math.round((((angle % 180) + 180) % 180) / 45) % 4;
      /** @type {HTMLElement} */ (handle).style.cursor = RESIZE_CURSORS[index];
    }
  }
}

/** @param {number} value */
function round(value) {
  return Math.round(value * 100) / 100;
}
