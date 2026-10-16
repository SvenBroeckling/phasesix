// @ts-check
import { t } from "./i18n.js";

/**
 * @typedef {Object} AddMenuActions
 * @property {(files: File[]) => void} onFiles  files chosen in the file dialog
 * @property {() => void} onNote
 * @property {() => void} onScene
 */

/** File types the table accepts, as in the paste/drop path. */
const ACCEPT = "image/*,audio/*,video/*";

/**
 * The GM's "Add" menu in the HUD: a button that opens a small menu with a file dialog for
 * images, audio and video, a note and a scene. A menu button in the WAI-ARIA sense: Enter,
 * Space and the arrow keys open it, arrows/Home/End move between the entries, Escape and Tab
 * close it, and focus returns to the button.
 */
export class AddMenu {
  /**
   * @param {HTMLElement} root  element the menu is positioned in
   * @param {HTMLButtonElement} button  opens the menu
   * @param {AddMenuActions} actions
   */
  constructor(root, button, actions) {
    this.root = root;
    this.button = button;
    this.actions = actions;

    this.input = document.createElement("input");
    this.input.type = "file";
    this.input.accept = ACCEPT;
    this.input.multiple = true;
    this.input.hidden = true;
    this.input.addEventListener("change", () => {
      const files = [...(this.input.files || [])];
      // Reset so that choosing the same file again fires another change.
      this.input.value = "";
      if (files.length) this.actions.onFiles(files);
    });

    this.element = document.createElement("div");
    this.element.className = "table-menu table-add-menu";
    this.element.id = "table-add-menu";
    this.element.setAttribute("role", "menu");
    this.element.setAttribute("aria-label", t("add.title"));
    this.element.hidden = true;
    this.element.addEventListener("contextmenu", (event) => event.preventDefault());
    this.element.append(
      this._item(t("add.media"), () => this.input.click()),
      this._item(t("add.note"), () => this.actions.onNote()),
      this._item(t("add.scene"), () => this.actions.onScene()),
    );
    root.append(this.element, this.input);

    button.setAttribute("aria-haspopup", "menu");
    button.setAttribute("aria-controls", this.element.id);
    button.setAttribute("aria-expanded", "false");
    button.addEventListener("click", () => (this.isOpen ? this.close() : this.open()));
    button.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
      event.preventDefault();
      this.open(event.key === "ArrowUp" ? -1 : 0);
    });

    this._onOutside = (/** @type {Event} */ event) => {
      const target = /** @type {Node} */ (event.target);
      if (!this.element.contains(target) && !this.button.contains(target)) this.close();
    };
    this._onKey = (/** @type {KeyboardEvent} */ event) => this._key(event);
    this._onClose = () => this.close();
  }

  get isOpen() {
    return !this.element.hidden;
  }

  /** @param {number} [focusIndex]  entry to focus, negative counts from the end */
  open(focusIndex = 0) {
    if (this.isOpen) return;
    this.element.hidden = false;
    this.button.setAttribute("aria-expanded", "true");
    this.button.classList.add("is-active");
    this._position();
    const items = this._items();
    items.at(focusIndex)?.focus({ preventScroll: true });

    window.addEventListener("pointerdown", this._onOutside, true);
    window.addEventListener("keydown", this._onKey, true);
    window.addEventListener("resize", this._onClose);
    window.addEventListener("blur", this._onClose);
  }

  /** @param {boolean} [returnFocus]  move focus back to the button */
  close(returnFocus = false) {
    if (!this.isOpen) return;
    this.element.hidden = true;
    this.button.setAttribute("aria-expanded", "false");
    this.button.classList.remove("is-active");
    window.removeEventListener("pointerdown", this._onOutside, true);
    window.removeEventListener("keydown", this._onKey, true);
    window.removeEventListener("resize", this._onClose);
    window.removeEventListener("blur", this._onClose);
    if (returnFocus) this.button.focus({ preventScroll: true });
  }

  /**
   * @param {string} label
   * @param {() => void} action
   */
  _item(label, action) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "table-menu__item";
    item.setAttribute("role", "menuitem");
    item.tabIndex = -1;
    item.textContent = label;
    item.addEventListener("click", () => {
      this.close(true);
      action();
    });
    return item;
  }

  _items() {
    return /** @type {HTMLButtonElement[]} */ ([...this.element.querySelectorAll("button")]);
  }

  /** Above the button, right-aligned with it, kept inside the root element. */
  _position() {
    const rootRect = this.root.getBoundingClientRect();
    const anchor = this.button.getBoundingClientRect();
    const { width, height } = this.element.getBoundingClientRect();
    const margin = 8;
    let left = anchor.right - rootRect.left - width;
    let top = anchor.top - rootRect.top - height - 6;
    if (top < margin) top = anchor.bottom - rootRect.top + 6;
    left = Math.max(margin, Math.min(left, rootRect.width - width - margin));
    top = Math.max(margin, Math.min(top, rootRect.height - height - margin));
    this.element.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  }

  /** @param {KeyboardEvent} event */
  _key(event) {
    const items = this._items();
    const index = items.indexOf(/** @type {HTMLButtonElement} */ (document.activeElement));
    if (event.key === "Escape") {
      this.close(true);
    } else if (event.key === "Tab") {
      this.close(); // let the browser move focus on from the button's place
      this.button.focus({ preventScroll: true });
      return;
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      const step = event.key === "ArrowDown" ? 1 : -1;
      const from = index < 0 ? (step > 0 ? -1 : 0) : index;
      items[(from + step + items.length) % items.length]?.focus();
    } else if (event.key === "Home" || event.key === "End") {
      items.at(event.key === "Home" ? 0 : -1)?.focus();
    } else {
      return; // Enter / Space activate the focused entry natively
    }
    event.preventDefault();
    event.stopPropagation();
  }
}
