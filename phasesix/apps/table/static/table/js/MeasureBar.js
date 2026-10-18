// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import {
  boxForShape,
  COLORS,
  coneHeight,
  lineBox,
  MAX_ANGLE,
  MEASURE_KIND,
  measureOrigin,
  readMeasure,
  SHAPES,
} from "./objects/measure.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./Selection.js").Selection} Selection */
/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./objects/measure.js").MeasureShape} MeasureShape */

const SHAPE_ICONS = /** @type {const} */ ({
  line: "measureLine",
  circle: "measureCircle",
  cone: "measureCone",
  rect: "measureRect",
});
/** Gap between the measure and the bar, screen px. */
const GAP = 14;

/**
 * A small bar below a selected measure for whoever controls it: its shape, colour, a cone's
 * opening and delete. Changing the shape keeps the origin and the measured extent.
 */
export class MeasureBar {
  /**
   * @param {{overlay: HTMLElement, camera: Camera, store: ObjectStore, selection: Selection,
   *   canEdit: (object: TableObject) => boolean, may?: (what: string) => boolean,
   *   onPatch: (id: string, patch: ObjectPatch, final: boolean) => void,
   *   onDelete: (id: string) => void}} options  `may`: whether the user may change a property
   *   (shape, color) of measures, see permissions.js
   */
  constructor({ overlay, camera, store, selection, canEdit, may = () => true, onPatch, onDelete }) {
    this.camera = camera;
    this.store = store;
    this.selection = selection;
    this.canEdit = canEdit;
    this.may = may;
    this.onPatch = onPatch;
    this.onDelete = onDelete;
    /** @type {TableObject | null} */
    this.target = null;

    this.element = document.createElement("div");
    this.element.className = "table-measure-bar";
    this.element.setAttribute("role", "toolbar");
    this.element.setAttribute("aria-label", t("measure.title"));
    this.element.hidden = true;
    // The bar is part of the table's overlay: keep presses from reaching the table below.
    this.element.addEventListener("pointerdown", (event) => event.stopPropagation());

    /** @type {Map<MeasureShape, HTMLButtonElement>} */
    this.shapeButtons = new Map();
    const shapes = group();
    this.shapeGroup = shapes;
    for (const shape of SHAPES) {
      const button = iconButton(SHAPE_ICONS[shape], t(`measure.${shape}`), () => this._setShape(shape));
      button.setAttribute("aria-pressed", "false");
      this.shapeButtons.set(shape, button);
      shapes.append(button);
    }

    /** @type {Map<string, HTMLButtonElement>} */
    this.colorButtons = new Map();
    const colors = group();
    this.colorGroup = colors;
    for (const color of COLORS) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "table-measure-bar__swatch";
      button.style.setProperty("--swatch", color);
      button.title = `${t("measure.color")} ${color}`;
      button.setAttribute("aria-label", button.title);
      button.setAttribute("aria-pressed", "false");
      button.addEventListener("click", () => this._patchData({ color }));
      this.colorButtons.set(color, button);
      colors.append(button);
    }

    this.angleGroup = group();
    this.angleInput = document.createElement("input");
    this.angleInput.type = "range";
    this.angleInput.min = "5";
    this.angleInput.max = String(MAX_ANGLE);
    this.angleInput.step = "5";
    this.angleInput.className = "table-measure-bar__angle";
    this.angleInput.setAttribute("aria-label", t("measure.angle"));
    this.angleInput.title = t("measure.angle");
    this.angleValue = document.createElement("span");
    this.angleValue.className = "table-measure-bar__value";
    this.angleInput.addEventListener("input", () => this._setAngle(Number(this.angleInput.value), false));
    this.angleInput.addEventListener("change", () => this._setAngle(Number(this.angleInput.value), true));
    this.angleGroup.append(this.angleInput, this.angleValue);

    const remove = iconButton("trash", t("menu.delete"), () => {
      if (this.target) this.onDelete(this.target.id);
    });
    remove.classList.add("is-danger");
    const removeGroup = group();
    removeGroup.append(remove);

    this.element.append(shapes, colors, this.angleGroup, removeGroup);
    overlay.append(this.element);

    const refresh = () => this.update();
    selection.on("change", refresh);
    store.on("changed", (object) => {
      if (object === this.target) this.update();
    });
    store.on("moved", (object) => {
      if (object === this.target) this._place();
    });
    store.on("removed", refresh);
    store.on("state", refresh);
    camera.on("change", () => this._place());
  }

  /** Show the bar for a single selected measure the user may change. */
  update() {
    const ids = [...this.selection.ids];
    const object = ids.length === 1 ? this.store.get(ids[0]) : undefined;
    this.target = object && object.kind === MEASURE_KIND && this.canEdit(object) ? object : null;
    this.element.hidden = !this.target;
    if (!this.target) return;
    const { shape, color, angle } = readMeasure(this.target.data.data);
    for (const [name, button] of this.shapeButtons) button.setAttribute("aria-pressed", String(name === shape));
    for (const [name, button] of this.colorButtons) button.setAttribute("aria-pressed", String(name === color));
    // A player sees only what the GM lets them change (permissions.js).
    this.shapeGroup.hidden = !this.may("shape");
    this.colorGroup.hidden = !this.may("color");
    this.angleGroup.hidden = shape !== "cone" || !this.may("shape");
    if (document.activeElement !== this.angleInput) this.angleInput.value = String(angle);
    this.angleValue.textContent = `${Math.round(angle)}°`;
    this._place();
  }

  /** Centred below the measure's drawn shape (above it when there is no room), inside the viewport. */
  _place() {
    const target = this.target;
    if (!target || this.element.hidden) return;
    const svg = target.element.querySelector(".table-measure__svg");
    const shape = (svg || target.element).getBoundingClientRect();
    const rect = this.camera.rect;
    const width = this.element.offsetWidth;
    const height = this.element.offsetHeight;
    const margin = 8;
    const centre = shape.left + shape.width / 2 - rect.left;
    const left = Math.max(margin, Math.min(centre - width / 2, rect.width - width - margin));
    let top = shape.bottom - rect.top + GAP;
    if (top + height > rect.height - margin) top = shape.top - rect.top - GAP - height;
    top = Math.max(margin, Math.min(top, rect.height - height - margin));
    this.element.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  }

  /** @param {MeasureShape} shape */
  _setShape(shape) {
    const target = this.target;
    if (!target) return;
    const from = readMeasure(target.data.data);
    if (from.shape === shape) return;
    const to = { ...from, shape };
    const box = boxForShape(target.serializeTransform(), from, to);
    /** @type {ObjectPatch} */
    const patch = { ...rounded(box), data: shape === "cone" ? { shape, angle: from.angle } : { shape } };
    this.onPatch(target.id, patch, true);
  }

  /**
   * A cone's opening; its box grows with it, the apex stays.
   * @param {number} angle
   * @param {boolean} final
   */
  _setAngle(angle, final) {
    const target = this.target;
    if (!target || !Number.isFinite(angle)) return;
    const measure = readMeasure(target.data.data);
    const box = target.serializeTransform();
    const origin = measureOrigin(box, measure.shape);
    const next = lineBox(origin, box.width, coneHeight(box.width, angle), box.rotation);
    this.angleValue.textContent = `${Math.round(angle)}°`;
    this.onPatch(target.id, { ...rounded(next), data: { angle } }, final);
  }

  /** @param {{color?: string}} data */
  _patchData(data) {
    if (this.target) this.onPatch(this.target.id, { data }, true);
  }
}

/** @param {import("./types.js").Transform} box */
function rounded(box) {
  const round = (/** @type {number} */ value) => Math.round(value * 100) / 100;
  return { x: round(box.x), y: round(box.y), width: round(box.width), height: round(box.height), rotation: round(box.rotation) };
}

function group() {
  const element = document.createElement("div");
  element.className = "table-measure-bar__group";
  return element;
}

/**
 * @param {import("./objects/icons.js").IconName} name
 * @param {string} label
 * @param {() => void} onClick
 */
function iconButton(name, label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "table-measure-bar__button";
  button.title = label;
  button.setAttribute("aria-label", label);
  button.append(icon(name));
  button.addEventListener("click", onClick);
  return button;
}
