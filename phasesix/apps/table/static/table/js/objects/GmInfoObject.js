// @ts-check
import { t } from "../i18n.js";
import { gmInfoIcon, icon } from "./icons.js";
import { TableObject } from "./TableObject.js";

/** The kind of GM info objects (`TableObject.KIND_GMINFO` on the server). */
export const GM_INFO_KIND = "gminfo";
/** Its box: a fixed square around the anchor, its centre (`protocol.GMINFO_SIZE`). */
export const GM_INFO_SIZE = 32;
/** A press that moves farther than this (screen px) is a drag, not a click that opens. */
const CLICK_SLOP = 4;

/**
 * GM info: text for the game master alone, anchored at the centre of its box. It shows as a pin
 * (a sigil with its icon and the heading as a label) that keeps its size on screen at every zoom
 * (`scale(1 / --cam-scale)`, see `Camera.CAM_SCALE_SELECTOR`). Players never receive it.
 *
 * A click on the pin bubbles `table-gminfo-open`, a double click `table-gminfo-edit`, both with
 * `{id}`; `GmInfos` opens the card. The layout (labels, clusters) is `GmInfos`'s too: it sets
 * `is-compact`, `is-crowded`, `is-clustered` and `is-open` on the element.
 */
export class GmInfoObject extends TableObject {
  /** @param {import("../types.js").ObjectData} data */
  constructor(data) {
    super(data);
    /** @type {{x: number, y: number} | null} where the primary button went down */
    this._down = null;
    this.element.addEventListener("pointerdown", (event) => {
      this._down = event.button === 0 ? { x: event.clientX, y: event.clientY } : null;
    });
    this.element.addEventListener("click", (event) => {
      const down = this._down;
      this._down = null;
      if (event.button !== 0 || !down) return;
      if (Math.hypot(event.clientX - down.x, event.clientY - down.y) > CLICK_SLOP) return;
      this._emit("table-gminfo-open");
    });
    this.element.addEventListener("dblclick", (event) => {
      event.stopPropagation();
      this._emit("table-gminfo-edit");
    });
    this.element.addEventListener("keydown", (event) => {
      if (event.target !== this.pin || (event.key !== "Enter" && event.key !== " ")) return;
      // Space would pan the table.
      event.preventDefault();
      event.stopPropagation();
      this._emit("table-gminfo-open");
    });
  }

  /** @param {string} type */
  _emit(type) {
    this.element.dispatchEvent(new CustomEvent(type, { bubbles: true, detail: { id: this.id } }));
  }

  /** Keeps its size and stands upright; the pin itself shows the selection (Transformer). */
  get fixedSize() {
    return true;
  }

  get noFrame() {
    return true;
  }

  get minSize() {
    return GM_INFO_SIZE;
  }

  get maxSize() {
    return GM_INFO_SIZE;
  }

  /** The heading, or "GM info" for one without a name. */
  get heading() {
    return this.data.name || t("gminfo.title");
  }

  get isSection() {
    return this.data.data?.section === true;
  }

  /** It is always hidden: the pin's own mark says so, not the hidden badge. */
  renderBadges() {
    this.element.querySelector(":scope > .table-object__badges")?.remove();
  }

  renderContent() {
    if (!this.pin) {
      this.content.classList.add("table-gminfo");
      /** @type {HTMLElement} */
      this.pin = document.createElement("div");
      this.pin.className = "table-gminfo__pin";
      this.pin.setAttribute("role", "button");
      this.pin.tabIndex = 0;
      this.pin.setAttribute("aria-expanded", "false");
      this.sigil = document.createElement("span");
      this.sigil.className = "table-gminfo__sigil";
      this.label = document.createElement("span");
      this.label.className = "table-gminfo__label";
      this.pin.append(this.sigil, this.label);
      this.content.append(this.pin);
    }
    const name = gmInfoIcon(this.data.data);
    if (this.sigil && this.sigil.dataset.icon !== name) {
      this.sigil.dataset.icon = name;
      const mark = document.createElement("span");
      mark.className = "table-gminfo__mark";
      mark.append(icon("eyeSlash"));
      this.sigil.replaceChildren(icon(name), mark);
    }
    if (this.label) this.label.textContent = this.heading;
    this.pin.setAttribute("aria-label", t("gminfo.pin", { name: this.heading }));
    this.element.classList.toggle("is-section", this.isSection);
    this.element.dataset.icon = typeof this.data.data?.icon === "string" ? this.data.data.icon : "info";
  }

  /** @param {boolean} open */
  setOpen(open) {
    this.element.classList.toggle("is-open", open);
    this.pin?.setAttribute("aria-expanded", String(open));
  }

  /** @param {import("../types.js").ObjectPatch} patch */
  applyPatch(patch) {
    // The server's html belongs to the old text; its upsert brings the new one.
    if (patch.data && "text" in patch.data && !("html" in patch)) delete this.data.html;
    super.applyPatch(patch);
  }
}
