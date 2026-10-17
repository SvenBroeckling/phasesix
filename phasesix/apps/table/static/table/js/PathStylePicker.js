// @ts-check
import { t } from "./i18n.js";
import { PATH_STYLE_GROUPS, PATH_STYLES, pathStyle } from "./objects/pathStyles.js";
import { pathStyleSwatch } from "./objects/pathSwatch.js";

/** Columns of the swatch grid, for up and down. */
const COLUMNS = 3;

/**
 * The path bar's style picker: a button showing the current style on a little curve, and a
 * menu of every style as a preview drawn by the same renderer as the table, grouped like the
 * registry. Arrow keys move between the previews, Escape closes the menu.
 */
export class PathStylePicker {
  /** @param {{onPick: (id: string) => void}} options */
  constructor({ onPick }) {
    this.onPick = onPick;
    this.value = "";
    this._shown = "";

    this.element = document.createElement("div");
    this.element.className = "table-path-picker";

    this.button = document.createElement("button");
    this.button.type = "button";
    this.button.className = "table-path-picker__button";
    this.button.setAttribute("aria-haspopup", "true");
    this.button.setAttribute("aria-expanded", "false");
    this.preview = document.createElement("span");
    this.preview.className = "table-path-picker__preview";
    this.name = document.createElement("span");
    this.name.className = "table-path-picker__name";
    this.button.append(this.preview, this.name);
    this.button.addEventListener("click", () => (this.isOpen ? this.close() : this.open()));

    this.menu = document.createElement("div");
    this.menu.className = "table-path-picker__menu";
    this.menu.setAttribute("role", "group");
    this.menu.setAttribute("aria-label", t("path.style"));
    this.menu.hidden = true;
    this.menu.addEventListener("keydown", (event) => this._onKey(event));
    /** @type {HTMLButtonElement[]} */
    this.items = [];

    this.element.append(this.button, this.menu);
    this._onOutside = (/** @type {PointerEvent} */ event) => {
      if (!this.element.contains(/** @type {Node} */ (event.target))) this.close();
    };
  }

  get isOpen() {
    return !this.menu.hidden;
  }

  /**
   * Show a path's style on the button, drawn in its colour.
   * @param {string} id
   * @param {string} color
   */
  set(id, color) {
    this.value = id;
    const key = `${id} ${color}`;
    if (this._shown !== key) {
      this._shown = key;
      this.preview.replaceChildren(pathStyleSwatch(id, { color }));
      this.name.textContent = t(/** @type {any} */ (pathStyle(id).label));
    }
    const label = `${t("path.style")}: ${this.name.textContent}`;
    this.button.title = label;
    this.button.setAttribute("aria-label", label);
    for (const item of this.items) item.setAttribute("aria-pressed", String(item.dataset.style === id));
  }

  open() {
    if (this.isOpen) return;
    if (!this.items.length) this._build();
    for (const item of this.items) item.setAttribute("aria-pressed", String(item.dataset.style === this.value));
    this.menu.hidden = false;
    // Open towards the side with room: above the bar unless it sits near the top.
    const room = this.element.getBoundingClientRect().top;
    this.menu.classList.toggle("is-below", room < this.menu.offsetHeight + 16);
    this.button.setAttribute("aria-expanded", "true");
    document.addEventListener("pointerdown", this._onOutside, true);
    (this.items.find((item) => item.dataset.style === this.value) || this.items[0])?.focus();
  }

  /** @param {boolean} [restoreFocus] */
  close(restoreFocus = false) {
    if (!this.isOpen) return;
    this.menu.hidden = true;
    this.button.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", this._onOutside, true);
    if (restoreFocus) this.button.focus();
  }

  /** The previews are drawn the first time the menu opens. */
  _build() {
    for (const group of PATH_STYLE_GROUPS) {
      const ids = Object.keys(PATH_STYLES).filter((id) => PATH_STYLES[id].group === group);
      if (!ids.length) continue;
      const heading = document.createElement("div");
      heading.className = "table-path-picker__group";
      heading.textContent = t(/** @type {any} */ (`path.group.${group}`));
      const grid = document.createElement("div");
      grid.className = "table-path-picker__grid";
      for (const id of ids) {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "table-path-picker__item";
        item.dataset.style = id;
        const label = document.createElement("span");
        label.textContent = t(/** @type {any} */ (PATH_STYLES[id].label));
        item.append(pathStyleSwatch(id), label);
        item.addEventListener("click", () => {
          this.close(true);
          if (id !== this.value) this.onPick(id);
        });
        grid.append(item);
        this.items.push(item);
      }
      this.menu.append(heading, grid);
    }
  }

  /** @param {KeyboardEvent} event */
  _onKey(event) {
    // Keys typed here are the picker's, not the table's shortcuts.
    event.stopPropagation();
    if (event.key === "Escape") {
      event.preventDefault();
      this.close(true);
      return;
    }
    const index = this.items.indexOf(/** @type {HTMLButtonElement} */ (document.activeElement));
    const moves = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -COLUMNS, ArrowDown: COLUMNS, Home: -Infinity, End: Infinity };
    if (index < 0 || !(event.key in moves)) return;
    event.preventDefault();
    const move = moves[/** @type {keyof typeof moves} */ (event.key)];
    const next = Math.max(0, Math.min(this.items.length - 1, index + move));
    this.items[next].focus();
  }
}
