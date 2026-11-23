// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { previewToken, setPreview, TOKEN_FRAMES } from "./objects/tokenFrames.js";

/** @typedef {import("./objects/tokenFrames.js").TokenFrame} TokenFrame */
/** @typedef {import("./objects/tokenFrames.js").TokenShape} TokenShape */
/** @typedef {{left: number, top: number, right: number, bottom: number}} Box */

/** The choices in their order: "" (Standard: the token follows its player's or the GM's frame) first. */
export const FRAME_CHOICES = /** @type {readonly ("" | TokenFrame)[]} */ (["", ...TOKEN_FRAMES]);
/** Frames per row of the menu's grid at its full width (fewer where it is narrower: `_columns`). */
export const FRAME_COLUMNS = 4;
/**
 * The menu's width (px): four tiles of about 100 px, each wide enough for its name on one line
 * ("Drachenschuppen" in German), their gaps and the padding.
 */
export const MENU_WIDTH = 444;
/**
 * The narrowest the menu gets beside the panel: three tiles of at least 96 px to a row (the grid's
 * least tile), their gaps, padding and border. Narrower, it opens over the panel's column.
 */
export const MENU_MIN_WIDTH = 320;
/** Room kept between the menu and the screen's edges or the chrome it must not cover (px). */
const MARGIN = 12;
/** Between the menu and the panel or button it belongs to (px). */
const GAP = 10;
/** The least height worth opening on a side (px); below that the side with more room wins. */
const MIN_HEIGHT = 180;

/**
 * Where the arrow keys move the focus in the menu: index 0 is the Standard row, which spans the
 * menu's width, then the frames in a grid of `columns`. Up from the grid's first row and Left from
 * its first frame reach Standard, Down from Standard the first frame; Home and End the ends.
 * Null for a key that moves nothing.
 * @param {number} index  the focused item
 * @param {string} key
 * @param {number} count  items, Standard included
 * @param {number} [columns]
 * @returns {number | null}
 */
export function nextIndex(index, key, count, columns = FRAME_COLUMNS) {
  const last = count - 1;
  if (key === "Home") return 0;
  if (key === "End") return last;
  if (index <= 0) {
    return key === "ArrowDown" || key === "ArrowRight" ? Math.min(1, last) : key === "ArrowUp" || key === "ArrowLeft" ? 0 : null;
  }
  const cell = index - 1;
  switch (key) {
    case "ArrowLeft":
      return index - 1;
    case "ArrowRight":
      return Math.min(last, index + 1);
    case "ArrowUp":
      return cell < columns ? 0 : index - columns;
    case "ArrowDown": {
      if (cell + columns <= last - 1) return index + columns;
      // Above the short last row, past its end: its last frame. In the last row: nowhere.
      return Math.floor(cell / columns) < Math.floor((last - 1) / columns) ? last : index;
    }
    default:
      return null;
  }
}

/**
 * Where the menu opens (coordinates relative to the table root's box):
 *
 * - beside the panel, on its left (the Inspector sits at the right edge), as wide as there is room
 *   for (four frames to a row at least), its top level with the button and moved up as far as
 *   needed to fit above `bottom`, the HUD bar's clearance;
 * - where there is no room beside it (the phone's bottom sheet, narrow windows), over the panel's
 *   column, above the button or below it, wherever there is more room.
 *
 * It never leaves [top, bottom] and the root's width; `maxHeight` is the room it has there (it
 * scrolls beyond). Above the button it keeps clear of the field's label too (`field`).
 * @param {{button: Box, field?: Box, panel: Box, width: number, height: number, top: number,
 *   bottom: number, menuWidth?: number, menuHeight: number}} room
 *   `width`/`height`: the root's size; `field`: the button with its label above it;
 *   `menuHeight`: the menu's natural height
 * @returns {{side: "left" | "above" | "below", left: number, top: number, width: number,
 *   maxHeight: number}}
 */
export function placeMenu({ button, field = button, panel, width, top, bottom, menuWidth = MENU_WIDTH, menuHeight }) {
  const roomBeside = panel.left - GAP - MARGIN;
  if (roomBeside >= MENU_MIN_WIDTH) {
    const beside = Math.min(menuWidth, roomBeside);
    // Fewer frames to a row make it taller: about a third more for three instead of four.
    const tall = beside < menuWidth ? Math.round(menuHeight * 1.33) : menuHeight;
    const height = Math.min(tall, Math.max(0, bottom - top));
    const at = Math.max(top, Math.min(button.top - 8, bottom - height));
    return { side: "left", left: panel.left - GAP - beside, top: at, width: beside, maxHeight: Math.max(0, bottom - at) };
  }
  const menu = Math.min(menuWidth, width - 2 * MARGIN);
  const left = Math.max(MARGIN, Math.min(panel.left, width - MARGIN - menu));
  const above = field.top - GAP - top;
  const below = bottom - button.bottom - GAP;
  const upwards = above >= Math.min(menuHeight, MIN_HEIGHT) ? above >= menuHeight || above >= below : above > below;
  const maxHeight = Math.max(0, upwards ? above : below);
  const height = Math.min(menuHeight, maxHeight);
  const at = upwards ? field.top - GAP - height : button.bottom + GAP;
  return { side: upwards ? "above" : "below", left, top: at, width: menu, maxHeight };
}

/**
 * The Inspector's frame control: a button that shows the tokens' frame as a small token with its
 * name, and a menu of every frame as a preview with its name, "Standard" first. The button's
 * accessible name is "Frame: <the frame>". The menu opens beside the panel (or over it on a
 * phone), never past the screen or onto the HUD bar; the arrow keys move between the frames,
 * Enter or Space choose one (it applies at once and the menu closes), Escape and Tab close it and
 * return the focus to the button; Escape does not reach the table (which would deselect).
 */
export class FramePicker {
  /**
   * @param {{root: HTMLElement, panel: HTMLElement, onPick: (frame: TokenFrame | null) => void}} options
   *   `root`: where the menu is put (the table root: the panel scrolls and blurs, which would clip it);
   *   `panel`: the Inspector, which the menu opens beside
   */
  constructor({ root, panel, onPick }) {
    this.root = root;
    this.panel = panel;
    this.onPick = onPick;
    /** The tokens' shared choice: "" Standard, a frame, null when they differ. */
    /** @type {"" | TokenFrame | null} */
    this.value = "";
    /** @type {TokenFrame} */
    this.fallback = "classic";
    /** @type {TokenShape} */
    this.shape = "round";
    this.color = "";

    this.element = document.createElement("div");
    this.element.className = "table-panel__field is-wide table-frame-picker";
    const title = document.createElement("span");
    title.textContent = t("frame.title");
    this.button = document.createElement("button");
    this.button.type = "button";
    this.button.className = "table-frame-picker__button";
    this.button.setAttribute("aria-haspopup", "true");
    this.button.setAttribute("aria-expanded", "false");
    this.preview = previewToken("classic", "round", "");
    this.preview.classList.add("table-frame-picker__token");
    const text = document.createElement("span");
    text.className = "table-frame-picker__text";
    this.name = document.createElement("span");
    this.name.className = "table-frame-picker__name";
    this.note = document.createElement("span");
    this.note.className = "table-frame-picker__note";
    text.append(this.name, this.note);
    const chevron = icon("chevron");
    chevron.classList.add("table-frame-picker__chevron");
    chevron.setAttribute("aria-hidden", "true");
    this.button.append(this.preview, text, chevron);
    this.button.addEventListener("click", () => (this.isOpen ? this.close(true) : this.open()));
    this.element.append(title, this.button);

    this.menu = document.createElement("div");
    this.menu.className = "table-frame-picker__menu";
    this.menu.id = `table-frame-picker-${++menus}`;
    this.menu.setAttribute("role", "group");
    this.menu.setAttribute("aria-label", t("frame.title"));
    this.menu.hidden = true;
    this.button.setAttribute("aria-controls", this.menu.id);
    this.menu.addEventListener("keydown", (event) => this._onKey(event));
    // Leaving the menu with Tab (or a click elsewhere that takes the focus) closes it.
    this.menu.addEventListener("focusout", (event) => {
      const to = /** @type {Node | null} */ (event.relatedTarget);
      if (to && !this.menu.contains(to) && to !== this.button) this.close();
    });
    /** @type {HTMLButtonElement[]} Standard, then the frames, in `FRAME_CHOICES` order */
    this.items = [];
    /** @type {Map<HTMLButtonElement, HTMLElement>} each item's small token */
    this.tokens = new Map();
    this.root.append(this.menu);

    this._onOutside = (/** @type {PointerEvent} */ event) => {
      const target = /** @type {Node} */ (event.target);
      if (!this.menu.contains(target) && !this.button.contains(target)) this.close();
    };
    this._onMove = () => this._place();
    // While open: the button losing its box (the Inspector or the sheet hidden by CSS, the
    // character panel taking the room) closes the menu, any other change of its size moves it.
    this._buttonWatch = typeof ResizeObserver === "function" ? new ResizeObserver(this._onMove) : null;
    // The character panel opening or closing moves the Inspector away: the menu closes.
    this._panelWatch = typeof MutationObserver === "function"
      ? new MutationObserver(() => {
        if (this.root.classList.contains("has-character-panel") !== this._panelOpen) this.close();
      })
      : null;
    this._panelOpen = false;
  }

  get isOpen() {
    return !this.menu.hidden;
  }

  /**
   * Show the tokens' frame: `value` "" for Standard, null when the tokens differ; `fallback` is
   * what Standard means for the first token, drawn in its `shape` and `color`.
   * @param {{value: "" | TokenFrame | null, fallback: TokenFrame, shape: TokenShape, color: string}} state
   */
  set({ value, fallback, shape, color }) {
    this.value = value;
    this.fallback = fallback;
    this.shape = shape;
    this.color = color;
    const fallbackName = frameName(fallback);
    const shown = value === null ? null : value || fallback;
    // Tokens with different frames: an empty ring (the panel hides `[hidden]` outright).
    this.preview.classList.toggle("is-mixed", shown === null);
    if (shown) setPreview(this.preview, shown, shape);
    this.preview.style.setProperty("--token-color", color);
    // Standard names the frame it stands for below it; a frame of its own is just its name.
    this.name.textContent = value === null ? "–" : value ? frameName(value) : t("frame.default");
    this.note.textContent = value === "" ? fallbackName : "";
    this.note.hidden = value !== "";
    const caption = value === null ? "–" : value ? frameName(value) : t("frame.defaultIs", { frame: fallbackName });
    const label = `${t("frame.title")}: ${caption}`;
    this.button.title = label;
    this.button.setAttribute("aria-label", label);
    if (this.items.length) this._showItems();
  }

  open() {
    if (this.isOpen) return;
    if (!this.items.length) this._build();
    this._showItems();
    this.menu.hidden = false;
    this.button.setAttribute("aria-expanded", "true");
    this._place();
    // A button without a box (the panel hidden meanwhile) closed it again.
    if (!this.isOpen) return;
    this._panelOpen = this.root.classList.contains("has-character-panel");
    this._buttonWatch?.observe(this.button);
    this._panelWatch?.observe(this.root, { attributes: true, attributeFilter: ["class"] });
    document.addEventListener("pointerdown", this._onOutside, true);
    window.addEventListener("resize", this._onMove);
    this.panel.addEventListener("scroll", this._onMove, { passive: true });
    const current = this.items[FRAME_CHOICES.indexOf(/** @type {any} */ (this.value))] || this.items[0];
    current.focus({ preventScroll: true });
    current.scrollIntoView({ block: "nearest" });
  }

  /** @param {boolean} [restoreFocus] */
  close(restoreFocus = false) {
    if (!this.isOpen) return;
    this.menu.hidden = true;
    this.button.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", this._onOutside, true);
    window.removeEventListener("resize", this._onMove);
    this.panel.removeEventListener("scroll", this._onMove);
    this._buttonWatch?.disconnect();
    this._panelWatch?.disconnect();
    if (restoreFocus) this.button.focus({ preventScroll: true });
  }

  /** The previews are drawn the first time the menu opens. */
  _build() {
    const heading = document.createElement("div");
    heading.className = "table-frame-picker__heading";
    heading.textContent = t("frame.title");
    heading.setAttribute("aria-hidden", "true");
    const grid = document.createElement("div");
    grid.className = "table-frame-picker__grid";
    for (const value of FRAME_CHOICES) {
      const item = document.createElement("button");
      item.type = "button";
      item.className = value ? "table-frame-picker__item" : "table-frame-picker__item is-default";
      item.dataset.frame = value;
      const token = previewToken(value || "classic", "round", "");
      const label = document.createElement("span");
      label.className = "table-frame-picker__label";
      if (value) {
        label.textContent = frameName(value);
        item.append(token, label);
      } else {
        // Standard spans the menu: its name and, below, the frame it stands for now.
        const note = document.createElement("span");
        note.className = "table-frame-picker__note";
        label.textContent = t("frame.default");
        const text = document.createElement("span");
        text.className = "table-frame-picker__text";
        text.append(label, note);
        item.append(token, text);
      }
      item.addEventListener("click", () => this._pick(value));
      this.items.push(item);
      this.tokens.set(item, token);
      if (value) grid.append(item);
    }
    this.menu.append(heading, this.items[0], grid);
  }

  /** Mark the tokens' choice and draw the previews in their shape and colour. */
  _showItems() {
    const fallbackName = frameName(this.fallback);
    for (const [index, item] of this.items.entries()) {
      const value = FRAME_CHOICES[index];
      item.setAttribute("aria-pressed", String(value === this.value));
      const token = /** @type {HTMLElement} */ (this.tokens.get(item));
      setPreview(token, value || this.fallback, this.shape);
      token.style.setProperty("--token-color", this.color);
      if (!value) {
        const note = /** @type {HTMLElement} */ (item.querySelector(".table-frame-picker__note"));
        note.textContent = fallbackName;
        item.setAttribute("aria-label", t("frame.defaultIs", { frame: fallbackName }));
      }
    }
  }

  /** @param {"" | TokenFrame} value */
  _pick(value) {
    this.close(true);
    if (value !== this.value) this.onPick(value || null);
  }

  /** Put the menu beside the panel, or over it where there is no room beside it. */
  _place() {
    if (!this.isOpen) return;
    // The button has no box: the Inspector or the phone sheet was hidden by CSS (a narrower
    // window, the character panel), so the menu would float over the table on its own.
    if (!this.button.getClientRects().length) {
      this.close();
      return;
    }
    const root = this.root.getBoundingClientRect();
    /** @param {DOMRect} rect */
    const local = (rect) => ({ left: rect.left - root.left, top: rect.top - root.top, right: rect.right - root.left, bottom: rect.bottom - root.top });
    const style = getComputedStyle(this.root);
    // As the Inspector: clear of the back link at the top, of the HUD bar at the bottom.
    const hudClear = parseFloat(style.getPropertyValue("--table-hud-clear")) || 64;
    // Its natural height at its full width; on a phone it may get narrower and scroll more.
    this.menu.style.maxHeight = "";
    this.menu.style.width = `${MENU_WIDTH}px`;
    const place = placeMenu({
      button: local(this.button.getBoundingClientRect()),
      field: local(this.element.getBoundingClientRect()),
      panel: local(this.panel.getBoundingClientRect()),
      width: root.width,
      height: root.height,
      top: 64,
      bottom: root.height - hudClear,
      menuHeight: this.menu.scrollHeight,
    });
    this.menu.dataset.side = place.side;
    this.menu.style.left = `${place.left}px`;
    this.menu.style.top = `${place.top}px`;
    this.menu.style.width = `${place.width}px`;
    this.menu.style.maxHeight = `${place.maxHeight}px`;
  }

  /** Frames per row as laid out now (as many as fit: four, three on a phone). */
  _columns() {
    const grid = this.menu.querySelector(".table-frame-picker__grid");
    if (!grid) return FRAME_COLUMNS;
    return Math.max(1, getComputedStyle(grid).gridTemplateColumns.split(" ").filter(Boolean).length);
  }

  /** @param {KeyboardEvent} event */
  _onKey(event) {
    // Keys typed here are the menu's, not the table's: Escape would deselect, arrows pan.
    event.stopPropagation();
    if (event.key === "Escape") {
      event.preventDefault();
      this.close(true);
      return;
    }
    if (event.key === "Tab") {
      // Back to the button, where Tab goes on through the panel.
      event.preventDefault();
      this.close(true);
      return;
    }
    const index = this.items.indexOf(/** @type {HTMLButtonElement} */ (document.activeElement));
    if (index < 0) return;
    const next = nextIndex(index, event.key, this.items.length, this._columns());
    if (next === null) return;
    event.preventDefault();
    this.items[next].focus({ preventScroll: true });
    this.items[next].scrollIntoView({ block: "nearest" });
  }
}

let menus = 0;

/** @param {TokenFrame} frame */
function frameName(frame) {
  return t(/** @type {any} */ (`frame.${frame}`));
}
