// @ts-check
import { t } from "./i18n.js";
import { visibleTo } from "./permissions.js";
import { rotatedBounds } from "./selectionGeometry.js";

/** @typedef {import("./Table.js").Table} Table */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** Moving this far (px) turns a press into a drag: a marquee, a move; less is a click. */
export const CLICK_TOLERANCE = 3;

/**
 * @typedef {Object} MarqueeDrag
 * @property {number} pointerId
 * @property {number} startX  client coordinates
 * @property {number} startY
 * @property {boolean} additive  shift was held: add to the selection
 * @property {TableObject | null} clickTarget  object under the press, selected on a click if eligible
 * @property {boolean} dragged
 */

/**
 * The box selection with the mouse: a press on the empty table (or on an object the user can't
 * move) that drags a rectangle selects what it touches, a plain click selects the object under it
 * or clears the selection. The selection mode (tokens or all objects, Alt flips it) shows on the
 * box. Locked objects are never boxed; players box only what they see.
 *
 * It reads the table's camera, store and selection when it needs them, so the table can build it
 * before those exist (the box keeps its place in the overlay).
 */
export class Marquee {
  /** @param {Table} table */
  constructor(table) {
    this.table = table;
    this.element = div("table-marquee");
    this.element.hidden = true;
    this.modeLabel = div("table-marquee__mode");
    this.element.append(this.modeLabel);
    table.overlay.append(this.element);
    /** The running press or drag. @type {MarqueeDrag | null} */
    this.drag = null;
    // Alt flips the selection mode while a box is drawn.
    window.addEventListener("keydown", (event) => {
      if (event.key === "Alt" && this.drag) this.showMode(true);
    });
    window.addEventListener("keyup", (event) => {
      if (event.key === "Alt" && this.drag) this.showMode(false);
    });
  }

  get active() {
    return this.drag !== null;
  }

  /**
   * @param {PointerEvent} event
   * @param {TableObject | null} clickTarget
   */
  start(event, clickTarget) {
    event.preventDefault();
    this.drag = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      additive: event.shiftKey,
      clickTarget,
      dragged: false,
    };
    this.showMode(event.altKey);
  }

  /**
   * Drop the press without selecting anything (a long press fired, a pinch began).
   * @param {number} [pointerId]  only this pointer's press; any when omitted
   */
  drop(pointerId) {
    if (!this.drag || (pointerId !== undefined && this.drag.pointerId !== pointerId)) return;
    this.drag = null;
    this.element.hidden = true;
  }

  /** @param {boolean} alt */
  showMode(alt) {
    const mode = this.table.selection.modeFor(alt);
    // Called on every pointermove: touch the DOM only when the mode changes.
    if (this.element.dataset.mode === mode) return;
    this.element.dataset.mode = mode;
    this.modeLabel.textContent = t(`selection.${mode}`);
  }

  /** @param {PointerEvent} event */
  move(event) {
    const drag = this.drag;
    if (!drag || event.pointerId !== drag.pointerId) return;
    this.showMode(event.altKey);
    const dx = event.clientX - drag.startX;
    const dy = event.clientY - drag.startY;
    if (!drag.dragged && Math.hypot(dx, dy) < CLICK_TOLERANCE) return;
    if (!drag.dragged) this.table.viewport.setPointerCapture(event.pointerId);
    drag.dragged = true;
    const rect = this.table.camera.rect;
    const element = this.element;
    element.hidden = false;
    element.style.transform = `translate(${Math.min(drag.startX, event.clientX) - rect.left}px, ${
      Math.min(drag.startY, event.clientY) - rect.top
    }px)`;
    element.style.width = `${Math.abs(dx)}px`;
    element.style.height = `${Math.abs(dy)}px`;
  }

  /**
   * @param {PointerEvent} event
   * @param {boolean} [cancelled]
   */
  end(event, cancelled = false) {
    const drag = this.drag;
    if (!drag || event.pointerId !== drag.pointerId) return;
    this.drag = null;
    this.element.hidden = true;
    if (cancelled) return;
    const { selection, store, camera } = this.table;
    if (!drag.dragged) {
      const target = drag.clickTarget;
      if (this.table._clickSelectable(target)) {
        if (drag.additive) selection.toggle(target.id);
        else selection.set([target.id]);
      } else if (!drag.additive) {
        selection.clear();
      }
      return;
    }
    const a = camera.screenToWorld(drag.startX, drag.startY);
    const b = camera.screenToWorld(event.clientX, event.clientY);
    const minX = Math.min(a.x, b.x);
    const maxX = Math.max(a.x, b.x);
    const minY = Math.min(a.y, b.y);
    const maxY = Math.max(a.y, b.y);
    let hits = store.all().filter((object) => {
      if (object.data.locked || !visibleTo(object, store.me)) return false;
      const box = rotatedBounds(object.data);
      return box.minX < maxX && box.maxX > minX && box.minY < maxY && box.maxY > minY;
    });
    if (selection.modeFor(event.altKey) === "tokens") hits = hits.filter((object) => object.kind === "token");
    const ids = hits.map((object) => object.id);
    if (drag.additive) selection.add(ids);
    else selection.set(ids);
  }
}

/** @param {string} className */
function div(className) {
  const element = document.createElement("div");
  element.className = className;
  return element;
}
