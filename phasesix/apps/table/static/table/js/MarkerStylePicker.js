// @ts-check
import { effectArt } from "./objects/effectArt.js";
import { MARKER_STYLES, markerArt, markerColor } from "./objects/markerStyles.js";

let nextDialogId = 0;
/**
 * @typedef {Object} MarkerPickerLabels
 * @property {string} title
 * @property {string} chooseGroup
 * @property {string} chooseStyle
 * @property {string} back
 * @property {string} cancel
 * @property {{position: string, effect: string}} groups
 * @property {Record<string, Record<string, string>>} styles
 */

/** @param {MarkerPickerLabels} labels */
function checkLabels(labels) {
  const named = (value) => typeof value === "string" && value.trim().length > 0;
  if (![labels?.title, labels?.chooseGroup, labels?.chooseStyle, labels?.back, labels?.cancel].every(named)) {
    throw new TypeError("marker picker needs named controls");
  }
  for (const [group, styles] of Object.entries(MARKER_STYLES)) {
    if (!named(labels.groups?.[group])) throw new TypeError(`missing marker group name: ${group}`);
    for (const style of styles) {
      if (!named(labels.styles?.[group]?.[style])) {
        throw new TypeError(`missing marker style name: ${group}/${style}`);
      }
    }
  }
}

/**
 * Two-stage modal choice of one of the server's position/effect marker IDs.
 * The caller owns localized names and colour; this component never sends a
 * socket message or changes the table. `open()` resolves to a choice or null.
 */
export class MarkerStylePicker {
  /** @param {{root: HTMLElement, labels: MarkerPickerLabels, color?: string}} options */
  constructor({ root, labels, color = "" }) {
    checkLabels(labels);
    this.labels = labels;
    this.color = markerColor(color);
    this.element = document.createElement("div");
    this.element.className = "table-marker-picker";
    this.element.hidden = true;
    this.dialog = document.createElement("div");
    this.dialog.className = "table-marker-picker__dialog";
    this.dialog.setAttribute("role", "dialog");
    this.dialog.setAttribute("aria-modal", "true");
    const title = document.createElement("h2");
    title.className = "table-marker-picker__title";
    title.id = `table-marker-picker-title-${++nextDialogId}`;
    title.textContent = labels.title;
    this.dialog.setAttribute("aria-labelledby", title.id);
    this.prompt = document.createElement("p");
    this.prompt.className = "table-marker-picker__prompt";
    this.prompt.id = `${title.id}-prompt`;
    this.dialog.setAttribute("aria-describedby", this.prompt.id);
    this.grid = document.createElement("div");
    this.grid.className = "table-marker-picker__grid";
    this.actions = document.createElement("div");
    this.actions.className = "table-marker-picker__actions";
    this.dialog.append(title, this.prompt, this.grid, this.actions);
    this.element.append(this.dialog);
    root.append(this.element);
    this.stage = "group";
    this.group = null;
    this.pending = null;
    this.resolve = null;
    this.returnFocus = null;
    this._onKey = (event) => this._key(event);
    this.element.addEventListener("pointerdown", (event) => {
      if (event.target === this.element) this.cancel();
    });
  }

  /** @returns {Promise<{group: string, style: string} | null>} */
  open() {
    if (this.pending) return this.pending;
    this.returnFocus = document.activeElement;
    this.pending = new Promise((resolve) => { this.resolve = resolve; });
    this.element.hidden = false;
    this._showGroups();
    window.addEventListener("keydown", this._onKey, true);
    this._buttons()[0]?.focus({ preventScroll: true });
    return this.pending;
  }

  /** @param {string} group */
  chooseGroup(group) {
    if (!this.pending || !Object.hasOwn(MARKER_STYLES, group)) return false;
    this.group = group;
    this.stage = "style";
    this.prompt.textContent = this.labels.chooseStyle;
    this.grid.replaceChildren();
    for (const style of MARKER_STYLES[group]) {
      this.grid.append(this._choice(this.labels.styles[group][style], group, style, () => this.chooseStyle(group, style)));
    }
    this._actions(true);
    this._buttons()[0]?.focus({ preventScroll: true });
    return true;
  }

  /** @param {string} group @param {string} style */
  chooseStyle(group, style) {
    if (!this.pending || this.stage !== "style" || group !== this.group || !MARKER_STYLES[group]?.includes(style)) return false;
    this._finish({ group, style });
    return true;
  }

  back() {
    if (!this.pending || this.stage !== "style") return;
    this._showGroups();
    this._buttons()[0]?.focus({ preventScroll: true });
  }

  cancel() {
    if (this.pending) this._finish(null);
  }

  destroy() {
    this.cancel();
    this.element.remove();
  }

  _showGroups() {
    this.stage = "group";
    this.group = null;
    this.prompt.textContent = this.labels.chooseGroup;
    this.grid.replaceChildren();
    for (const group of Object.keys(MARKER_STYLES)) {
      this.grid.append(this._choice(this.labels.groups[group], group, MARKER_STYLES[group][0], () => this.chooseGroup(group)));
    }
    this._actions(false);
  }

  _choice(name, group, style, action) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "table-marker-picker__choice";
    button.dataset.group = group;
    button.dataset.style = style;
    const swatch = document.createElement("span");
    swatch.className = "table-marker-picker__swatch";
    swatch.style.setProperty("--marker-color", markerColor(this.color));
    // Effects preview their area art small, on a dark tile; positions their glyph.
    if (group === "effect") {
      swatch.classList.add("table-marker-picker__swatch--effect");
      swatch.append(effectArt(style));
    } else {
      swatch.classList.add("table-marker-picker__swatch--position");
      swatch.append(markerArt(group, style));
    }
    const text = document.createElement("span");
    text.className = "table-marker-picker__name";
    text.textContent = name;
    button.append(swatch, text);
    button.addEventListener("click", action);
    return button;
  }

  _actions(showBack) {
    this.actions.replaceChildren();
    if (showBack) this.actions.append(this._action(this.labels.back, () => this.back()));
    this.actions.append(this._action(this.labels.cancel, () => this.cancel()));
  }

  _action(name, action) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "table-marker-picker__action";
    button.textContent = name;
    button.addEventListener("click", action);
    return button;
  }

  _buttons() {
    return [...this.dialog.querySelectorAll("button")];
  }

  _key(event) {
    if (!this.pending) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopImmediatePropagation();
      this.cancel();
      return;
    }
    if (event.key === "Backspace" && this.stage === "style") {
      event.preventDefault();
      this.back();
      return;
    }
    const buttons = this._buttons();
    const index = buttons.indexOf(document.activeElement);
    if (event.key === "Tab") {
      if (index < 0 || (!event.shiftKey && index === buttons.length - 1) || (event.shiftKey && index === 0)) {
        event.preventDefault();
        buttons[event.shiftKey ? buttons.length - 1 : 0]?.focus();
      }
      return;
    }
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (step || event.key === "Home" || event.key === "End") {
      event.preventDefault();
      const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 : (index + step + buttons.length) % buttons.length;
      buttons[next]?.focus();
    }
  }

  _finish(result) {
    this.element.hidden = true;
    window.removeEventListener("keydown", this._onKey, true);
    const resolve = this.resolve;
    this.resolve = null;
    this.pending = null;
    resolve?.(result);
    this.returnFocus?.focus?.({ preventScroll: true });
    this.returnFocus = null;
  }
}
