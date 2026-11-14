// @ts-check
/**
 * The element builders of the drawing modules (paths, frames). A leaf module: it imports nothing,
 * so the path modules, which import each other in a circle, can all use it.
 */

export const SVG_NS = "http://www.w3.org/2000/svg";

/**
 * An SVG element with attributes and children.
 * @param {string} tag
 * @param {Record<string, string | number>} [attributes]
 * @param {(Element | null | false)[]} [children]
 * @returns {SVGElement}
 */
export function svgElement(tag, attributes = {}, children = []) {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, String(value));
  for (const child of children) if (child) element.append(child);
  return element;
}

/**
 * Create an SVG element with attributes and append it to `parent`.
 * @param {Element} parent
 * @param {string} tag
 * @param {Record<string, string | number>} [attributes]
 * @returns {SVGElement}
 */
export function appendSvg(parent, tag, attributes = {}) {
  const element = svgElement(tag, attributes);
  parent.append(element);
  return element;
}

/** @param {string} className */
export function div(className) {
  const element = document.createElement("div");
  element.className = className;
  return element;
}
