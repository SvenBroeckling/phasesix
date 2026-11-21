// @ts-check
import { t } from "./i18n.js";
import { dieLabel, readDie } from "./objects/DieObject.js";

/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** Columns of the values per die type: rows of the same length, the d20 in four of five. */
const COLUMNS = { 4: 4, 6: 3, 8: 4, 10: 5, 12: 4, 20: 5 };

/**
 * "Set value…" of a die's context menu (the touch path to the digit keys): a small modal with a
 * button per face, the one it shows marked, built like the marker picker. A press picks the
 * value; Escape, "Cancel" or a press beside the dialog pick nothing. Arrow keys move over the
 * values, digits too (as over the die: "1" then "7" picks 17 on a d20).
 */
export class DieValuePrompt {
  /** @param {{root: HTMLElement}} options */
  constructor({ root }) {
    this.element = document.createElement("div");
    this.element.className = "table-die-prompt";
    this.element.hidden = true;
    this.element.addEventListener("pointerdown", (event) => {
      if (event.target === this.element) this.close(null);
    });
    this.dialog = document.createElement("div");
    this.dialog.className = "table-die-prompt__dialog";
    this.dialog.setAttribute("role", "dialog");
    this.dialog.setAttribute("aria-modal", "true");
    this.dialog.setAttribute("aria-labelledby", "table-die-prompt-title");
    this.dialog.setAttribute("aria-describedby", "table-die-prompt-die");
    const title = document.createElement("h2");
    title.className = "table-die-prompt__title";
    title.id = "table-die-prompt-title";
    title.textContent = t("die.setTitle");
    this.subtitle = document.createElement("p");
    this.subtitle.className = "table-die-prompt__die";
    this.subtitle.id = "table-die-prompt-die";
    this.grid = document.createElement("div");
    this.grid.className = "table-die-prompt__grid";
    this.grid.setAttribute("role", "group");
    this.grid.setAttribute("aria-label", t("die.value"));
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "table-die-prompt__cancel";
    cancel.textContent = t("die.cancel");
    cancel.addEventListener("click", () => this.close(null));
    const actions = document.createElement("div");
    actions.className = "table-die-prompt__actions";
    actions.append(cancel);
    this.dialog.append(title, this.subtitle, this.grid, actions);
    this.element.append(this.dialog);
    root.append(this.element);
    this._onKey = (/** @type {KeyboardEvent} */ event) => this._key(event);
    /** @type {((value: number | null) => void) | null} */
    this._resolve = null;
    /** @type {Element | null} */
    this._returnFocus = null;
    this._columns = 4;
    /** A first digit typed, waiting for a second (see `_key`). */
    this._digit = "";
    this._digitTimer = 0;
  }

  get isOpen() {
    return !this.element.hidden;
  }

  /**
   * Ask for a value of a die; resolves with it, or null when cancelled.
   * @param {TableObject} die
   * @param {HTMLElement | null} [returnTo]  focused when it closes (else what was focused before,
   *   if it is still there to take it)
   * @returns {Promise<number | null>}
   */
  open(die, returnTo = null) {
    this.close(null);
    const { sides, value } = readDie(die.data.data);
    this.subtitle.textContent = dieLabel(die.data);
    this._columns = COLUMNS[/** @type {keyof COLUMNS} */ (sides)] || 4;
    this.grid.style.setProperty("--columns", String(this._columns));
    this.grid.replaceChildren(
      ...Array.from({ length: sides }, (_, index) => {
        const face = index + 1;
        const choice = document.createElement("button");
        choice.type = "button";
        choice.className = "table-die-prompt__value";
        choice.textContent = String(face);
        choice.setAttribute("aria-pressed", String(face === value));
        choice.addEventListener("click", () => this.close(face));
        return choice;
      }),
    );
    this._returnFocus = returnTo || document.activeElement;
    this.element.hidden = false;
    window.addEventListener("keydown", this._onKey, true);
    /** @type {HTMLElement} */ (this.grid.children[value - 1] || this.grid.firstElementChild)?.focus({ preventScroll: true });
    return new Promise((resolve) => {
      this._resolve = resolve;
    });
  }

  /** @param {number | null} value */
  close(value) {
    if (!this.isOpen) return;
    this.element.hidden = true;
    window.removeEventListener("keydown", this._onKey, true);
    window.clearTimeout(this._digitTimer);
    this._digit = "";
    const resolve = this._resolve;
    this._resolve = null;
    const back = this._returnFocus;
    if (back instanceof HTMLElement && back.isConnected && back.getClientRects().length) back.focus({ preventScroll: true });
    resolve?.(value);
  }

  /**
   * Escape cancels; arrows, Home and End move over the values; Tab stays in the dialog; a digit
   * moves to its value (two digits within a moment to a two-digit one). Every key stops here.
   * @param {KeyboardEvent} event
   */
  _key(event) {
    const choices = /** @type {HTMLButtonElement[]} */ ([...this.grid.children]);
    const focusable = [...choices, /** @type {HTMLElement} */ (this.dialog.querySelector(".table-die-prompt__cancel"))];
    const index = choices.indexOf(/** @type {HTMLButtonElement} */ (document.activeElement));
    /** @type {Record<string, number>} */
    const steps = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: this._columns, ArrowUp: -this._columns };
    if (event.key === "Escape") this.close(null);
    else if (event.key in steps) {
      const next = index < 0 ? 0 : index + steps[event.key];
      if (next >= 0 && next < choices.length) choices[next].focus();
    } else if (event.key === "Home" || event.key === "End") choices.at(event.key === "Home" ? 0 : -1)?.focus();
    else if (event.key === "Tab") {
      const at = focusable.indexOf(/** @type {HTMLElement} */ (document.activeElement));
      focusable[(at + (event.shiftKey ? -1 : 1) + focusable.length) % focusable.length]?.focus();
    } else if (/^[0-9]$/.test(event.key) && !event.ctrlKey && !event.metaKey && !event.altKey) {
      const both = Number(this._digit + event.key);
      const value = this._digit && both >= 1 && both <= choices.length ? both : Number(event.key);
      choices[(value === 0 && choices.length === 10 ? 10 : value) - 1]?.focus();
      window.clearTimeout(this._digitTimer);
      this._digit = this._digit ? "" : event.key;
      if (this._digit) this._digitTimer = window.setTimeout(() => (this._digit = ""), 600);
    } else {
      // Enter and Space press the focused button.
      event.stopPropagation();
      return;
    }
    event.preventDefault();
    event.stopPropagation();
  }
}
