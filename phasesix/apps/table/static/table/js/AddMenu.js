// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";

/**
 * One entry of the "Add" menu.
 * @typedef {Object} AddEntry
 * @property {string} id  stable name, also `data-entry` on the item
 * @property {import("./i18n.js").LabelKey} label
 * @property {import("./objects/icons.js").IconName} [icon]
 * @property {string} [group]  entries of one group stay together; groups are set apart by a line and
 *   carry the heading `headings` gives them
 * @property {() => boolean} [when]  shown only while this is true (e.g. GM only); always when missing
 * @property {() => void} run
 */

/** File types the table accepts, as in the paste/drop path. */
const ACCEPT = "image/*,audio/*,video/*";

/**
 * The GM's "Add" menu in the HUD: a button that opens a small menu built from a list of entries
 * (files, a note, something from the adventure, ...). Groups keep the order of their first entry;
 * a group with a heading is a `role="group"` named by it (aria-labelledby), and a group whose
 * entries are all hidden leaves neither heading nor line.
 * It owns the file dialog for images, audio and video (`chooseFiles`). A menu button in the WAI-ARIA sense: Enter,
 * Space and the arrow keys open it, arrows/Home/End move between the entries, Escape and Tab
 * close it, and focus returns to the button. The arrows move over the entries only, past the headings.
 */
export class AddMenu {
  /**
   * @param {HTMLElement} root  element the menu is positioned in
   * @param {HTMLButtonElement} button  opens the menu
   * @param {AddEntry[]} entries
   * @param {{onFiles: (files: File[]) => void, headings?: Record<string, import("./i18n.js").LabelKey>}} options
   *   `onFiles`: files chosen in the file dialog; `headings`: the heading of each group
   */
  constructor(root, button, entries, { onFiles, headings = {} }) {
    this.root = root;
    this.button = button;
    this.onFiles = onFiles;
    this.headings = headings;
    /** @type {AddEntry[]} */
    this.entries = [];

    this.input = document.createElement("input");
    this.input.type = "file";
    this.input.accept = ACCEPT;
    this.input.multiple = true;
    this.input.hidden = true;
    this.input.addEventListener("change", () => {
      const files = [...(this.input.files || [])];
      // Reset so that choosing the same file again fires another change.
      this.input.value = "";
      if (files.length) this.onFiles(files);
    });

    this.element = document.createElement("div");
    this.element.className = "table-menu table-add-menu";
    this.element.id = "table-add-menu";
    this.element.setAttribute("role", "menu");
    this.element.setAttribute("aria-label", t("add.title"));
    this.element.hidden = true;
    this.element.addEventListener("contextmenu", (event) => event.preventDefault());
    this.setEntries(entries);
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

  /**
   * Replace the menu's entries.
   * @param {AddEntry[]} entries
   */
  setEntries(entries) {
    this.entries = entries;
    this._render();
  }

  /** Whether any entry is available to the user right now. */
  get hasEntries() {
    return this.entries.some((entry) => !entry.when || entry.when());
  }

  _render() {
    /** @type {Map<string, AddEntry[]>} */
    const groups = new Map();
    for (const entry of this.entries.filter((candidate) => !candidate.when || candidate.when())) {
      const key = entry.group ?? entry.id;
      groups.set(key, [...(groups.get(key) || []), entry]);
    }
    this.element.replaceChildren();
    for (const [key, group] of groups) {
      if (this.element.childElementCount) {
        const line = document.createElement("div");
        line.className = "table-menu__separator";
        line.setAttribute("role", "separator");
        this.element.append(line);
      }
      const items = group.map((entry) => this._item(entry));
      const heading = Object.hasOwn(this.headings, key) ? this.headings[key] : null;
      if (!heading) {
        this.element.append(...items);
        continue;
      }
      const head = document.createElement("div");
      head.className = "table-menu__heading";
      head.id = `${this.element.id}-${key}`;
      // Hidden from the tree, so it isn't read twice: aria-labelledby still names the group by it.
      head.setAttribute("aria-hidden", "true");
      head.textContent = t(heading);
      const box = document.createElement("div");
      box.className = "table-menu__group";
      box.setAttribute("role", "group");
      box.setAttribute("aria-labelledby", head.id);
      box.append(head, ...items);
      this.element.append(box);
    }
  }

  /** Open the file dialog for images, audio and video. */
  chooseFiles() {
    this.input.click();
  }

  get isOpen() {
    return !this.element.hidden;
  }

  /** @param {number} [focusIndex]  entry to focus, negative counts from the end */
  open(focusIndex = 0) {
    if (this.isOpen) return;
    this._render();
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

  /** @param {AddEntry} entry */
  _item(entry) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "table-menu__item";
    item.dataset.entry = entry.id;
    item.setAttribute("role", "menuitem");
    item.tabIndex = -1;
    if (entry.icon) {
      item.classList.add("has-icon");
      item.append(icon(entry.icon));
    }
    const label = document.createElement("span");
    label.textContent = t(entry.label);
    item.append(label);
    item.addEventListener("click", () => {
      this.close(true);
      entry.run();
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
