// @ts-check
import { icon } from "../objects/icons.js";
import { TableObject } from "../objects/TableObject.js";

const SVG_NS = "http://www.w3.org/2000/svg";
/** The sigil's share of the box's shorter side, and its limits in world px. */
const SIGIL = { share: 0.4, min: 10, max: 44 };

/**
 * A silhouette (`veil.js`): something the game master hid lies here, and that is all it says. A
 * dashed outline of the object's box with a closed eye in it; GM info is a sealed pin that keeps
 * its size on screen like the real one and opens nothing. It has no name, tooltip or badge and
 * is not in the accessibility tree: a table can hold a hundred of them, so the bar says once how
 * many there are (`SpoilerSwitch`).
 *
 * How a silhouette looks is all in `css/preview.css` ("Silhouettes"); only the sigil's size
 * comes from here, since it follows the box.
 */
export class VeilObject extends TableObject {
  get sealed() {
    return this.data.data?.sealed === true;
  }

  /** No lock or eye badge: the silhouette is the mark. */
  renderBadges() {
    this.element.querySelector(":scope > .table-object__badges")?.remove();
  }

  renderContent() {
    const sealed = this.sealed;
    this.element.removeAttribute("title");
    this.element.setAttribute("aria-hidden", "true");
    this.element.classList.toggle("is-sealed", sealed);
    this.content.className = "table-object__content table-veil";
    if (this.content.dataset.sealed !== String(sealed)) {
      this.content.dataset.sealed = String(sealed);
      this.content.replaceChildren(sealed ? seal() : outline(), ...(sealed ? [] : [sigil()]));
    }
    if (sealed) return;
    const { width, height } = this.data;
    const size = Math.min(SIGIL.max, Math.max(SIGIL.min, Math.min(width, height) * SIGIL.share));
    /** @type {HTMLElement | null} */
    const mark = this.content.querySelector(".table-veil__sigil");
    if (mark) {
      mark.style.width = mark.style.height = `${size}px`;
      // A box too small for the mark shows its outline alone.
      mark.hidden = Math.min(width, height) < SIGIL.min * 1.5;
    }
  }
}

/** The dashed outline: an SVG stroke that keeps its width and dashes on screen at every zoom. */
function outline() {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.classList.add("table-veil__outline");
  svg.setAttribute("aria-hidden", "true");
  const rect = document.createElementNS(SVG_NS, "rect");
  rect.setAttribute("width", "100%");
  rect.setAttribute("height", "100%");
  rect.setAttribute("vector-effect", "non-scaling-stroke");
  svg.append(rect);
  return svg;
}

function sigil() {
  const mark = document.createElement("span");
  mark.className = "table-veil__sigil";
  mark.append(icon("eyeSlash"));
  return mark;
}

/** The sealed pin, on the GM info pin's row (it carries the camera scale, see `Camera`). */
function seal() {
  const row = document.createElement("div");
  row.className = "table-gminfo__row";
  const mark = document.createElement("span");
  mark.className = "table-gminfo__sigil table-veil__seal";
  mark.append(icon("lock"));
  row.append(mark);
  return row;
}
