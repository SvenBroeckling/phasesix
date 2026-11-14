// @ts-check
import { t } from "../i18n.js";
import { SVG_NS } from "../svg.js";
import { readMeasure } from "./measure.js";
import { TableObject } from "./TableObject.js";

/**
 * A measured area or distance on the table (see measure.js): a thin outline with a soft fill,
 * a small label with its size in the battlemap's units, and two handles for whoever may move it:
 * the origin (drag moves) and the end (drag changes length and direction, a radius or a corner).
 * Only the outline and the handles take pointer input, so the area never covers what lies
 * beneath it.
 */
export class MeasureObject extends TableObject {
  /** @param {import("../types.js").ObjectData} data */
  constructor(data) {
    super(data);
    /** The size text, set by the table (it needs the battlemap under the origin). */
    this.labelText = "";
  }

  /** The shape's elements, made on first use (the base class renders before this constructor). */
  _parts() {
    if (!this.parts) {
      this.content.classList.add("table-measure");
      const svg = document.createElementNS(SVG_NS, "svg");
      svg.classList.add("table-measure__svg");
      svg.setAttribute("aria-hidden", "true");
      const area = document.createElementNS(SVG_NS, "path");
      area.classList.add("table-measure__area");
      const guide = document.createElementNS(SVG_NS, "path");
      guide.classList.add("table-measure__guide");
      svg.append(area, guide);
      const label = document.createElement("span");
      label.className = "table-measure__label";
      const origin = handle("table-measure__handle table-measure__handle--origin", t("measure.move"));
      const end = handle("table-measure__handle table-measure__handle--end", "");
      end.dataset.handle = "measure-end";
      this.content.append(svg, label, origin, end);
      this.parts = { svg, area, guide, label, origin, end };
    }
    return this.parts;
  }

  renderContent() {
    const { label, end } = this._parts();
    const measure = readMeasure(this.data.data);
    this.content.dataset.shape = measure.shape;
    this.content.style.setProperty("--measure-color", measure.color);
    end.title = t(measure.shape === "line" || measure.shape === "cone" ? "measure.end" : "measure.size");
    label.textContent = this.labelText || "";
    label.hidden = !this.labelText;
    this._draw();
  }

  applyTransform() {
    super.applyTransform();
    if (this.parts) this._draw();
  }

  /** @param {string} text */
  setLabel(text) {
    if (text === this.labelText) return;
    this.labelText = text;
    const { label } = this._parts();
    label.textContent = text;
    label.hidden = !text;
  }

  get minSize() {
    return 8;
  }

  /** Outline, guide, and where the label and handles sit, in the box's own pixels. */
  _draw() {
    const { svg, area: areaPath, guide: guidePath, label, origin, end } = this._parts();
    const { width: w, height: h, rotation } = this.data;
    const { shape, angle } = readMeasure(this.data.data);
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    let area = "";
    let guide = "";
    /** @type {[number, number]} */
    let labelAt = [w / 2, h / 2];
    /** @type {[number, number]} */
    let originAt = [0, h / 2];
    /** @type {[number, number]} */
    let endAt = [w, h / 2];
    if (shape === "line") {
      guide = `M0 ${h / 2}H${w}`;
      labelAt = [w / 2, h / 2];
    } else if (shape === "circle") {
      const r = w / 2;
      area = `M0 ${r}a${r} ${r} 0 1 0 ${w} 0a${r} ${r} 0 1 0 ${-w} 0Z`;
      guide = `M${r} ${r}H${w}`;
      originAt = [r, r];
      labelAt = [r + r / 2, r];
    } else if (shape === "cone") {
      const half = (Math.min(angle, 180) * Math.PI) / 360;
      const y1 = h / 2 - w * Math.sin(half);
      const y2 = h / 2 + w * Math.sin(half);
      const x = w * Math.cos(half);
      area = `M0 ${h / 2}L${x} ${y1}A${w} ${w} 0 0 1 ${x} ${y2}Z`;
      guide = `M0 ${h / 2}H${w}`;
      labelAt = [w * 0.62, h / 2];
    } else {
      area = `M0 0H${w}V${h}H0Z`;
      originAt = [0, 0];
      endAt = [w, h];
    }
    areaPath.setAttribute("d", area);
    guidePath.setAttribute("d", guide);
    place(origin, originAt, rotation);
    place(end, endAt, rotation);
    place(label, labelAt, rotation);
  }
}

/**
 * Put an element's centre on a point of the box and keep it upright.
 * @param {HTMLElement} element
 * @param {[number, number]} at
 * @param {number} rotation  the box's rotation, undone so the element stays level
 */
function place(element, [x, y], rotation) {
  element.style.left = `${x}px`;
  element.style.top = `${y}px`;
  element.style.setProperty("--counter-rotation", `${-rotation}deg`);
}

/**
 * @param {string} className
 * @param {string} title
 */
function handle(className, title) {
  const element = document.createElement("span");
  element.className = className;
  if (title) element.title = title;
  return element;
}
