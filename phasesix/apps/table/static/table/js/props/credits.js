// @ts-check
import { t } from "../i18n.js";
import { hasCredit } from "./library.js";

/** @typedef {import("../types.js").PropDef} PropDef */
/** @typedef {import("../types.js").PropCredit} PropCredit */

/**
 * A link when the URL is a web address, else plain text (the URLs come from the library's
 * editors, still only http(s) becomes a link).
 * @param {string | undefined} text
 * @param {string | undefined} url
 */
function linked(text, url) {
  const label = text || url || "";
  if (url && /^https?:\/\//i.test(url)) {
    const link = document.createElement("a");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = label;
    return link;
  }
  const span = document.createElement("span");
  span.textContent = label;
  return span;
}

/**
 * A credit for something on the table that is no prop: music, a picture.
 * @typedef {{name: string, credit: Partial<PropCredit>}} TableCredit
 */

/**
 * What a page credits besides its props, in the order given (`addCredits`). The settings'
 * Credits tab lists these after the props.
 * @type {TableCredit[]}
 */
const others = [];

/**
 * Credit more than the props: the page's entry module calls this before the table starts
 * (the sandbox, for its music). Entries without an author, source or licence are left out.
 * @param {TableCredit[] | undefined} credits
 */
export function addCredits(credits) {
  for (const entry of credits ?? []) {
    const { author, source, license } = entry?.credit ?? {};
    if (entry?.name && (author || source || license)) others.push(entry);
  }
}

/** The credits added with `addCredits`. @returns {readonly TableCredit[]} */
export function otherCredits() {
  return others;
}

/**
 * One prop's credit: its name, "by" the author, the source and the licence. Nothing (null)
 * for props without a credit.
 * @param {PropDef} def
 * @returns {HTMLElement | null}
 */
export function creditElement(def) {
  if (!hasCredit(def)) return null;
  return creditBlock(def.name, def.credit);
}

/**
 * A credit as a block: the name, "by" the author, then the source and the licence, each only
 * if it is given.
 * @param {string} name
 * @param {Partial<PropCredit>} credit
 * @returns {HTMLElement}
 */
export function creditBlock(name, credit) {
  const block = document.createElement("div");
  block.className = "table-credit";
  const title = document.createElement("div");
  title.className = "table-credit__title";
  title.textContent = name;
  if (credit.author || credit.author_url) {
    const by = document.createElement("span");
    by.className = "table-credit__by";
    by.append(` ${t("props.by")} `, linked(credit.author, credit.author_url));
    title.append(by);
  }
  block.append(title);
  /** @type {[import("../i18n.js").LabelKey, string | undefined, string | undefined][]} */
  const rows = [
    ["props.source", credit.source, credit.source_url],
    ["props.license", credit.license, credit.license_url],
  ];
  for (const [label, text, url] of rows) {
    if (!text && !url) continue;
    const row = document.createElement("div");
    row.className = "table-credit__row";
    const name = document.createElement("span");
    name.className = "table-credit__label";
    name.textContent = t(label);
    row.append(name, linked(text, url));
    block.append(row);
  }
  return block;
}

/** @type {HTMLElement | null} */
let open = null;

/**
 * Show a prop's credit in a small popover at a screen point; a press outside or Escape closes it.
 * @param {HTMLElement} root
 * @param {PropDef} def
 * @param {number} clientX
 * @param {number} clientY
 */
export function showCredits(root, def, clientX, clientY) {
  closeCredits();
  const content = creditElement(def);
  if (!content) return;
  const popover = document.createElement("div");
  popover.className = "table-panel table-credits-popover";
  popover.setAttribute("role", "dialog");
  popover.setAttribute("aria-label", t("props.credits"));
  const heading = document.createElement("div");
  heading.className = "table-panel__title";
  heading.textContent = t("props.credits");
  popover.append(heading, content);
  root.append(popover);
  const box = root.getBoundingClientRect();
  const { width, height } = popover.getBoundingClientRect();
  const left = Math.min(Math.max(8, clientX - box.left), box.width - width - 8);
  const top = Math.min(Math.max(8, clientY - box.top + 8), box.height - height - 8);
  popover.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  open = popover;
  const onOutside = (/** @type {Event} */ event) => {
    if (!popover.contains(/** @type {Node} */ (event.target))) closeCredits();
  };
  const onKey = (/** @type {KeyboardEvent} */ event) => {
    if (event.key !== "Escape") return;
    // The popover's Escape: nothing on the table behind it closes too.
    event.preventDefault();
    event.stopPropagation();
    closeCredits();
  };
  window.addEventListener("pointerdown", onOutside, true);
  window.addEventListener("keydown", onKey, true);
  popover.addEventListener("credits-close", () => {
    window.removeEventListener("pointerdown", onOutside, true);
    window.removeEventListener("keydown", onKey, true);
  });
}

function closeCredits() {
  if (!open) return;
  open.dispatchEvent(new Event("credits-close"));
  open.remove();
  open = null;
}
