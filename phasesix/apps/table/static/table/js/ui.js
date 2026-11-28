// @ts-check
/**
 * The DOM builders of the table's panels, bars and dialogs. They build plain elements and know no
 * component; class names that differ between components are parameters.
 */
import { icon } from "./objects/icons.js";

/**
 * @param {string} tag
 * @param {string} [className]
 * @param {string} [text]
 */
export function element(tag, className = "", text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/** @param {string} className */
export function div(className) {
  const node = document.createElement("div");
  node.className = className;
  return node;
}

/**
 * A muted line instead of a list's content ("Loading…", "Nothing found").
 * @param {string} text
 */
export function message(text) {
  return element("div", "table-panel__muted", text);
}

/**
 * @param {string} label
 * @param {(event: MouseEvent) => void} onClick
 * @param {string} [className]
 * @param {string} [title]  tooltip and accessible name, for a button whose label is a sign
 */
export function button(label, onClick, className = "", title = "") {
  const node = document.createElement("button");
  node.type = "button";
  if (className) node.className = className;
  node.textContent = label;
  if (title) {
    node.title = title;
    node.setAttribute("aria-label", title);
  }
  node.addEventListener("click", onClick);
  return node;
}

/**
 * @param {import("./objects/icons.js").IconName} name
 * @param {string} label  tooltip and accessible name
 * @param {(event: MouseEvent) => void} onClick
 * @param {string} className
 */
export function iconButton(name, label, onClick, className) {
  const node = document.createElement("button");
  node.type = "button";
  node.className = className;
  node.title = label;
  node.setAttribute("aria-label", label);
  node.append(icon(name));
  node.addEventListener("click", onClick);
  return node;
}

/**
 * @param {string} type
 * @param {Record<string, string>} [attributes]
 */
export function input(type, attributes = {}) {
  const node = document.createElement("input");
  node.type = type;
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

/**
 * A labelled control of a panel.
 * @param {string} label
 * @param {HTMLElement} control
 * @param {string} [modifier]
 */
export function field(label, control, modifier = "") {
  const node = document.createElement("label");
  node.className = `table-panel__field ${modifier}`.trim();
  const text = document.createElement("span");
  text.textContent = label;
  node.append(text, control);
  return node;
}

/**
 * A group of a panel's controls under a heading.
 * @param {string} legend
 * @param {...(HTMLElement | string)} children
 */
export function group(legend, ...children) {
  const node = document.createElement("fieldset");
  node.className = "table-panel__group";
  const title = document.createElement("legend");
  title.textContent = legend;
  node.append(title, ...children);
  return node;
}

/**
 * Set a control's value unless the user is editing it.
 * @param {HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement} control
 * @param {string | number} value
 * @param {boolean} [selects]  also set a focused select: it holds no half-typed text, and the
 *   focus stays on it after a choice
 */
export function setValue(control, value, selects = false) {
  if (document.activeElement === control && !(selects && control.type === "select-one")) return;
  control.value = String(value);
}

/**
 * The first letters of a name's first two words, for a token or avatar without a picture. A
 * trailing "(…)" is left out (a vehicle's or pet's owner: "Späher (Tilda)" gives "S"), and so is
 * whatever precedes a word's first letter or digit (quotes, brackets, dashes).
 * @param {string | null | undefined} name
 * @param {string} [fallback]  for an empty name
 */
export function initials(name, fallback = "?") {
  const text = (name || "").trim();
  const firsts = (/** @type {string} */ value) =>
    value
      .split(/\s+/)
      .map((word) => word.match(/[\p{L}\p{N}]/u)?.[0])
      .filter(Boolean)
      .slice(0, 2)
      .map((letter) => /** @type {string} */ (letter).toUpperCase())
      .join("");
  return firsts(text.replace(/\s*\([^()]*\)?\s*$/u, "")) || firsts(text) || fallback;
}
