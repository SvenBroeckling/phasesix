// @ts-check
import { t } from "./i18n.js";
import { battlemapAt, readGridDefaults, toWorld } from "./objects/grid.js";
import { icon } from "./objects/icons.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./Selection.js").Selection} Selection */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").Transform} Transform */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {"up" | "down" | "left" | "right"} Direction */

/** Unit step of each arrow, in cells. */
const DIRECTIONS = /** @type {const} */ ({
  up: { dx: 0, dy: -1 },
  down: { dx: 0, dy: 1 },
  left: { dx: -1, dy: 0 },
  right: { dx: 1, dy: 0 },
});
/** Gap between the token (or its name below it) and an arrow, screen px. */
const GAP = 8;
/** The arrows' size in `table.css`, until they are laid out. */
const ARROW_SIZE = 44;
/** Distance kept from the viewport's edges, screen px. */
const MARGIN = 8;
/** Press and hold: the first repeat after this delay, then one step per interval. */
const REPEAT_DELAY_MS = 400;
const REPEAT_INTERVAL_MS = 150;
/** Matches the `.is-stepping` transition in table.css. */
const STEP_ANIMATION_MS = 160;

/**
 * Four arrow buttons around the one selected token on touch devices: each tap moves it one grid
 * cell, press and hold repeats. Steps are previews while the button is held and one ordinary
 * `object.update` on release, like a drag. Not shown with a mouse; hidden while panning or
 * dragging (`.is-panning`, `body.is-transforming`) and while `suspend(true)` is in effect.
 */
export class StepArrows {
  /**
   * @param {{overlay: HTMLElement, camera: Camera, store: ObjectStore, selection: Selection,
   *   sync: Sync, canEdit: (object: TableObject) => boolean,
   *   snap: (object: TableObject, box: Transform) => {x: number, y: number} | null}} options
   */
  constructor({ overlay, camera, store, selection, sync, canEdit, snap }) {
    this.camera = camera;
    this.store = store;
    this.selection = selection;
    this.sync = sync;
    this.canEdit = canEdit;
    this.snap = snap;
    /** @type {TableObject | null} */
    this.target = null;
    /** The last pointer was a finger or pen; starts with the primary pointer's kind. */
    this.touch = matchMedia("(pointer: coarse)").matches;
    this.suspended = false;
    /** @type {{id: string, pointerId: number, start: {x: number, y: number}, timer: number} | null} */
    this._hold = null;
    this._stepTimer = 0;

    this.element = document.createElement("div");
    this.element.className = "table-step-arrows";
    this.element.setAttribute("role", "group");
    this.element.setAttribute("aria-label", t("step.title"));
    this.element.hidden = true;

    /** @type {Map<Direction, HTMLButtonElement>} */
    this.buttons = new Map();
    for (const direction of /** @type {Direction[]} */ (Object.keys(DIRECTIONS))) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = `table-step-arrows__button table-step-arrows__button--${direction}`;
      button.title = t(`step.${direction}`);
      button.setAttribute("aria-label", button.title);
      button.append(icon("arrowUp"));
      button.addEventListener("pointerdown", (event) => this._press(event, direction));
      // Keyboard activation (a pointer press already stepped).
      button.addEventListener("click", (event) => {
        if (event.detail === 0) this._tap(direction);
      });
      button.addEventListener("contextmenu", (event) => event.preventDefault());
      this.buttons.set(direction, button);
      this.element.append(button);
    }
    // The arrows are part of the table's overlay: keep presses from reaching the table below.
    this.element.addEventListener("pointerdown", (event) => event.stopPropagation());
    overlay.append(this.element);

    const release = (/** @type {PointerEvent} */ event) => {
      if (this._hold && event.pointerId === this._hold.pointerId) this._release(event.type !== "pointercancel");
    };
    window.addEventListener("pointerup", release);
    window.addEventListener("pointercancel", release);
    window.addEventListener(
      "pointerdown",
      (event) => {
        const touch = event.pointerType !== "mouse";
        if (touch === this.touch) return;
        this.touch = touch;
        this.update();
      },
      { capture: true },
    );

    const refresh = () => this.update();
    selection.on("change", refresh);
    store.on("changed", (object) => {
      if (object === this.target || selection.has(object.id)) this.update();
    });
    store.on("moved", (object) => {
      if (object === this.target) this._place();
    });
    store.on("removed", refresh);
    store.on("state", refresh);
    camera.on("change", () => this._place());
  }

  /**
   * Hide the arrows during a gesture the table cannot see from its classes (a pinch, ...).
   * @param {boolean} suspended
   */
  suspend(suspended) {
    if (suspended === this.suspended) return;
    this.suspended = suspended;
    if (suspended) this._release(true);
    this.update();
  }

  /** The token the arrows are for: one selected token the user may move, on a touch device. */
  _target() {
    const ids = [...this.selection.ids];
    const object = ids.length === 1 ? this.store.get(ids[0]) : undefined;
    return this.touch && !this.suspended && object && object.kind === "token" && !object.data.hidden && this.canEdit(object)
      ? object
      : null;
  }

  /**
   * Half the width of the arrows around this object (0: it has none), so the token's own
   * controls can stay clear of them (`controlSlots`). Read from the selection, not from the last
   * `update`, which may not have run yet.
   * @param {TableObject} object
   */
  crossFor(object) {
    if (this._target()?.id !== object.id) return 0;
    const width = this.buttons.values().next().value?.offsetWidth || ARROW_SIZE;
    return width / 2;
  }

  /** Show the arrows for one selected token the user may move, on a touch device. */
  update() {
    const target = this._target();
    if (this._hold && target?.id !== this._hold.id) this._release(true);
    this.target = target;
    this.element.hidden = !target;
    this._place();
  }

  /** Around the token's box; the lower arrow below its name. All stay inside the viewport. */
  _place() {
    const target = this.target;
    if (!target || this.element.hidden) return;
    // From the data, not the element: a stepping token is still gliding towards it.
    const box = screenBox(this.camera, target.serializeTransform());
    const view = this.camera.rect;
    const label = target.element.querySelector(".table-token__name");
    const below =
      label instanceof HTMLElement && !label.hidden && label.offsetParent instanceof HTMLElement
        ? Math.max(0, label.offsetTop + label.offsetHeight - label.offsetParent.offsetHeight) * this.camera.scale
        : 0;
    // Far off screen, arrows squeezed against an edge would point at nothing.
    const offScreen = box.right < 0 || box.left > view.width || box.bottom < 0 || box.top > view.height;
    this.element.classList.toggle("is-off-screen", offScreen);
    if (offScreen) return;
    const centreX = (box.left + box.right) / 2;
    const centreY = (box.top + box.bottom) / 2;
    const placed = [...this.buttons].map(([direction, button]) => {
      const width = button.offsetWidth;
      const height = button.offsetHeight;
      let left = centreX - width / 2;
      let top = centreY - height / 2;
      if (direction === "up") top = box.top - GAP - height;
      if (direction === "down") top = box.bottom + below + GAP;
      if (direction === "left") left = box.left - GAP - width;
      if (direction === "right") left = box.right + GAP;
      return { button, left, top, width, height };
    });
    // Near an edge the cross shifts as a whole, so no arrow slides onto another; only a cross
    // larger than the view (a big token zoomed in) clamps its arrows one by one.
    const shiftX = groupShift(placed.map(({ left, width }) => [left, left + width]), view.width);
    const shiftY = groupShift(placed.map(({ top, height }) => [top, top + height]), view.height);
    for (const { button, left, top, width, height } of placed) {
      const x = Math.max(MARGIN, Math.min(left + shiftX, view.width - width - MARGIN));
      const y = Math.max(MARGIN, Math.min(top + shiftY, view.height - height - MARGIN));
      button.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    }
  }

  /**
   * A press steps at once and repeats while held; the release sends the move.
   * @param {PointerEvent} event
   * @param {Direction} direction
   */
  _press(event, direction) {
    const target = this.target;
    if (!target || event.button !== 0) return;
    event.preventDefault();
    this._release(true);
    this.store.beginInteraction([target.id]);
    this._hold = {
      id: target.id,
      pointerId: event.pointerId,
      start: { x: target.data.x, y: target.data.y },
      timer: window.setTimeout(() => {
        if (!this._hold) return;
        this._hold.timer = window.setInterval(() => this._step(direction, true), REPEAT_INTERVAL_MS);
      }, REPEAT_DELAY_MS),
    };
    this._step(direction, true);
  }

  /** @param {Direction} direction */
  _tap(direction) {
    const target = this.target;
    if (!target) return;
    const { x, y } = target.data;
    this._step(direction, false);
    if (target.data.x !== x || target.data.y !== y) this.sync.update(target.id, { x: target.data.x, y: target.data.y });
  }

  /**
   * End a press and hold; with `send` the move is sent, otherwise the token goes back.
   * @param {boolean} send
   */
  _release(send) {
    const hold = this._hold;
    if (!hold) return;
    this._hold = null;
    window.clearTimeout(hold.timer);
    window.clearInterval(hold.timer);
    this.store.endInteraction([hold.id]);
    const object = this.store.get(hold.id);
    if (!object) return;
    const { x, y } = object.data;
    if (x === hold.start.x && y === hold.start.y) return;
    if (send) this.sync.update(hold.id, { x, y });
    else this.store.revert(hold.id);
  }

  /**
   * One cell of the battlemap under the token (the table's default cell size off a map), snapped
   * like a drag on a map that snaps.
   * @param {Direction} direction
   * @param {boolean} preview  send the step as a preview (while held)
   */
  _step(direction, preview) {
    const target = this.target;
    if (!target) return;
    const box = target.serializeTransform();
    const centreX = box.x + box.width / 2;
    const centreY = box.y + box.height / 2;
    const objects = this.store.all().map((object) => object.data);
    const found = battlemapAt(objects, centreX, centreY, (other) => other.id === target.id);
    const size = found ? found.grid.size : readGridDefaults(this.store.table?.grid_defaults).size;
    const { dx, dy } = DIRECTIONS[direction];
    const moved = { ...box, x: box.x + dx * size, y: box.y + dy * size };
    const snapped = this.snap(target, moved);
    const x = round(snapped ? snapped.x : moved.x);
    const y = round(snapped ? snapped.y : moved.y);
    if (x === box.x && y === box.y) return;
    this._animate(target);
    this.store.patchLocal(target.id, { x, y });
    if (preview) this.sync.preview(target.id, { x, y });
  }

  /**
   * Glide the token into its next cell instead of jumping.
   * @param {TableObject} target
   */
  _animate(target) {
    const element = target.element;
    element.classList.add("is-stepping");
    window.clearTimeout(this._stepTimer);
    this._stepTimer = window.setTimeout(() => element.classList.remove("is-stepping"), STEP_ANIMATION_MS);
  }
}

/**
 * Screen bounds of a (possibly rotated) box, relative to the viewport's top left corner.
 * @param {Camera} camera
 * @param {Transform} box
 */
function screenBox(camera, box) {
  const corners = [
    toWorld(box, 0, 0),
    toWorld(box, box.width, 0),
    toWorld(box, 0, box.height),
    toWorld(box, box.width, box.height),
  ].map((corner) => camera.worldToScreen(corner.x, corner.y));
  const xs = corners.map((corner) => corner.x);
  const ys = corners.map((corner) => corner.y);
  return { left: Math.min(...xs), right: Math.max(...xs), top: Math.min(...ys), bottom: Math.max(...ys) };
}

/**
 * How far to move spans on one axis so they all lie inside `[MARGIN, size - MARGIN]`; 0 when
 * together they do not fit.
 * @param {[number, number][]} spans  start and end of each arrow
 * @param {number} size  the viewport's extent
 */
function groupShift(spans, size) {
  const start = Math.min(...spans.map(([from]) => from));
  const end = Math.max(...spans.map(([, to]) => to));
  if (end - start > size - 2 * MARGIN) return 0;
  if (start < MARGIN) return MARGIN - start;
  if (end > size - MARGIN) return size - MARGIN - end;
  return 0;
}

/** @param {number} value */
function round(value) {
  return Math.round(value * 100) / 100;
}
