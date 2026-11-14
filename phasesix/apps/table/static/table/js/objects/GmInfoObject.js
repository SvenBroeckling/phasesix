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
 * (a small sigil with its icon and the heading as a label) that keeps its size on screen at every
 * zoom (`scale(1 / --cam-scale)` on its row, see `Camera.CAM_SCALE_SELECTOR`). Players never
 * receive it. It is always hidden, so it shows no closed eye: that would say nothing.
 *
 * A click on the pin bubbles `table-gminfo-open`, a double click `table-gminfo-edit`, a click on
 * a section's count `table-gminfo-unfold`, all with `{id}`; `GmInfos` opens the card or lists the
 * folded entries.
 * The layout (labels, folding, chips) is `GmInfos`'s too: it sets `is-compact`, `is-crowded`,
 * `is-clustered` and `is-open` on the element and the count with `setCount`.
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

  /** It is always hidden and only the GM ever sees it: no hidden badge. */
  renderBadges() {
    this.element.querySelector(":scope > .table-object__badges")?.remove();
  }

  renderContent() {
    if (!this.pin) {
      this.content.classList.add("table-gminfo");
      const row = document.createElement("div");
      row.className = "table-gminfo__row";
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
      this.count = this._countButton();
      row.append(this.pin, this.count);
      this.content.append(row);
    }
    const name = gmInfoIcon(this.data.data);
    if (this.sigil && this.sigil.dataset.icon !== name) {
      this.sigil.dataset.icon = name;
      this.sigil.replaceChildren(icon(name));
    }
    if (this.label) this.label.textContent = this.heading;
    this.pin.setAttribute("aria-label", t("gminfo.pin", { name: this.heading }));
    this.element.classList.toggle("is-section", this.isSection);
    this.element.dataset.icon = typeof this.data.data?.icon === "string" ? this.data.data.icon : "info";
  }

  /** A section's count of the entries folded into it; a click lists them (`GmInfos._list`). */
  _countButton() {
    const count = document.createElement("div");
    count.className = "table-gminfo__count";
    count.setAttribute("role", "button");
    count.tabIndex = 0;
    count.hidden = true;
    // The press is the count's: no drag, marquee or card (the middle button still pans).
    count.addEventListener("pointerdown", (event) => {
      if (event.button === 0) event.stopPropagation();
    });
    count.addEventListener("click", (event) => {
      event.stopPropagation();
      this._emit("table-gminfo-unfold");
    });
    count.addEventListener("dblclick", (event) => event.stopPropagation());
    count.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      event.stopPropagation();
      this._emit("table-gminfo-unfold");
    });
    return count;
  }

  /**
   * Show how many entries are folded into this section (0 hides the count).
   * @param {number} count
   * @param {string[]} [headings]  theirs, for the tooltip
   */
  setCount(count, headings = []) {
    if (!this.count) return;
    this.count.hidden = count < 1;
    this.element.classList.toggle("is-folded", count > 0);
    if (count < 1) return;
    const label = t("gminfo.cluster", { count });
    this.count.textContent = String(count);
    this.count.setAttribute("aria-label", label);
    this.count.title = `${label}\n${headings.join("\n")}`;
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
