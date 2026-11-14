// @ts-check

/**
 * @typedef {Object} MenuItem
 * @property {string} label
 * @property {() => void} action
 * @property {boolean} [danger]  destructive action, shown in the danger colour
 * @property {boolean} [separator]  draw a line above the item
 * @property {boolean} [checked]  an option that is on or off (a checkable item showing its state)
 */

/**
 * A small right-click menu, also opened by a long touch press. Closes on a choice, Escape, a
 * press outside, wheel or window blur; arrow keys move between the items. On coarse pointers its
 * items are at least 44 px tall (table.css).
 */
export class ContextMenu {
  /** @param {HTMLElement} root */
  constructor(root) {
    this.element = document.createElement("div");
    this.element.className = "table-menu";
    this.element.setAttribute("role", "menu");
    this.element.hidden = true;
    root.append(this.element);

    this._onOutside = (/** @type {Event} */ event) => {
      if (!this.element.contains(/** @type {Node} */ (event.target))) this.close();
    };
    this._onKey = (/** @type {KeyboardEvent} */ event) => this._key(event);
    this._onClose = () => this.close();
    /** The finger that opened the menu while it is still down: its lift chooses nothing. */
    /** @type {number | null} */
    this._heldPointer = null;
    this._onRelease = (/** @type {PointerEvent} */ event) => {
      if (event.pointerId !== this._heldPointer) return;
      window.removeEventListener("pointerup", this._onRelease, true);
      window.removeEventListener("pointercancel", this._onRelease, true);
      // After the click that may follow this release.
      window.setTimeout(() => (this._heldPointer = null));
    };
    this.element.addEventListener("contextmenu", (event) => event.preventDefault());
  }

  get isOpen() {
    return !this.element.hidden;
  }

  /**
   * @param {number} clientX
   * @param {number} clientY
   * @param {MenuItem[]} items
   * @param {{pointerId?: number, className?: string}} [options]  `pointerId`: the finger that
   *   opened it, still down; `className`: an extra class for this opening's look
   */
  open(clientX, clientY, items, { pointerId, className } = {}) {
    this.close();
    this.element.className = className ? `table-menu ${className}` : "table-menu";
    this.element.replaceChildren();
    for (const item of items) {
      if (item.separator) {
        const line = document.createElement("div");
        line.className = "table-menu__separator";
        line.setAttribute("role", "separator");
        this.element.append(line);
      }
      const button = document.createElement("button");
      button.type = "button";
      button.className = "table-menu__item";
      button.setAttribute("role", item.checked === undefined ? "menuitem" : "menuitemcheckbox");
      if (item.checked !== undefined) button.setAttribute("aria-checked", String(item.checked));
      button.classList.toggle("is-danger", !!item.danger);
      button.textContent = item.label;
      button.addEventListener("click", () => {
        if (this._heldPointer !== null) return;
        this.close();
        item.action();
      });
      this.element.append(button);
    }
    this.element.hidden = false;
    // Keep the menu inside the root element.
    const rootRect = /** @type {HTMLElement} */ (this.element.parentElement).getBoundingClientRect();
    const { width, height } = this.element.getBoundingClientRect();
    const left = Math.min(clientX - rootRect.left, rootRect.width - width - 8);
    const top = Math.min(clientY - rootRect.top, rootRect.height - height - 8);
    this.element.style.transform = `translate(${Math.max(8, left)}px, ${Math.max(8, top)}px)`;
    /** @type {HTMLElement | null} */ (this.element.querySelector("button"))?.focus({ preventScroll: true });

    this._heldPointer = pointerId ?? null;
    if (pointerId !== undefined) {
      window.addEventListener("pointerup", this._onRelease, true);
      window.addEventListener("pointercancel", this._onRelease, true);
    }
    window.addEventListener("pointerdown", this._onOutside, true);
    window.addEventListener("keydown", this._onKey, true);
    window.addEventListener("wheel", this._onClose, true);
    window.addEventListener("blur", this._onClose);
  }

  close() {
    if (this.element.hidden) return;
    this.element.hidden = true;
    window.removeEventListener("pointerdown", this._onOutside, true);
    window.removeEventListener("keydown", this._onKey, true);
    window.removeEventListener("wheel", this._onClose, true);
    window.removeEventListener("blur", this._onClose);
    window.removeEventListener("pointerup", this._onRelease, true);
    window.removeEventListener("pointercancel", this._onRelease, true);
    this._heldPointer = null;
  }

  /** @param {KeyboardEvent} event */
  _key(event) {
    const buttons = /** @type {HTMLButtonElement[]} */ ([...this.element.querySelectorAll("button")]);
    const index = buttons.indexOf(/** @type {HTMLButtonElement} */ (document.activeElement));
    if (event.key === "Escape") {
      this.close();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      const step = event.key === "ArrowDown" ? 1 : -1;
      buttons[(index + step + buttons.length) % buttons.length]?.focus();
    } else {
      return; // Enter / Space activate the focused button natively
    }
    event.preventDefault();
    event.stopPropagation();
  }
}
