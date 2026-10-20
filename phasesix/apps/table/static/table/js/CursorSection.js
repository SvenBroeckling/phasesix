// @ts-check
import { CURSOR_SIZE, CURSOR_STYLES, cursorElement, inkFor, readCursorStyle } from "./cursorStyles.js";
import { setShareCursor, shareCursor } from "./GhostCursors.js";
import { t } from "./i18n.js";
import { userColor } from "./userColors.js";

/** @typedef {import("./LooksPanel.js").LooksPanel} LooksPanel */
/** @typedef {import("./cursorStyles.js").CursorStyle} CursorStyle */

/**
 * The cursor section of the "Appearance" settings: the style of the user's ghost cursor, as radio
 * tiles with a preview of each in the user's colour (saved on the server with the other looks,
 * so everyone sees it), and whether this device shares the pointer at all (a local switch, like
 * "reduce effects").
 */
export class CursorSection {
  /**
   * @param {{looks: LooksPanel, userId: () => number | null, onShare?: (share: boolean) => void}} options
   *   `onShare`: the local switch changed
   */
  constructor({ looks, userId, onShare = () => {} }) {
    this.looks = looks;
    this.userId = userId;
    /** @type {Map<CursorStyle, HTMLInputElement>} */
    this.inputs = new Map();
    /** @type {HTMLElement[]} the preview cursors, recoloured with the user's colour */
    this.previews = [];

    this.element = document.createElement("fieldset");
    this.element.className = "table-looks__group";
    const legend = document.createElement("legend");
    legend.textContent = t("cursor.title");
    const hint = element("p", "table-looks__hint", t("cursor.hint"));

    this.share = document.createElement("input");
    this.share.type = "checkbox";
    this.share.checked = shareCursor();
    this.share.addEventListener("change", () => {
      setShareCursor(this.share.checked);
      onShare(this.share.checked);
    });
    const shareField = element("label", "table-looks__switch");
    shareField.append(this.share, element("span", "", t("cursor.share")));
    // Another tab of the table may switch it.
    window.addEventListener("storage", () => (this.share.checked = shareCursor()));

    const tiles = element("div", "table-looks__cursors");
    tiles.setAttribute("role", "radiogroup");
    tiles.setAttribute("aria-label", t("cursor.style"));
    const color = userColor(userId());
    for (const style of CURSOR_STYLES) {
      const tile = /** @type {HTMLLabelElement} */ (element("label", "table-looks__cursor"));
      const input = /** @type {HTMLInputElement} */ (element("input", ""));
      input.type = "radio";
      input.name = "table-cursor-style";
      input.value = style;
      input.addEventListener("change", () => {
        if (input.checked) this.looks.save({ cursor_style: style });
      });
      const stage = element("span", "table-looks__cursor-stage");
      const preview = cursorElement(style, color);
      // Centred in the stage, whatever the style's hotspot.
      const shape = /** @type {SVGElement | null} */ (preview.querySelector(".table-cursor__shape"));
      if (shape) shape.style.left = shape.style.top = `${-CURSOR_SIZE / 2}px`;
      stage.append(preview);
      this.previews.push(preview);
      tile.append(input, stage, element("span", "table-looks__name", label(`cursor.style.${style}`, style)));
      tiles.append(tile);
      this.inputs.set(style, input);
    }
    this.element.append(legend, hint, shareField, tiles);
  }

  /**
   * The stored preferences, from the looks panel: the chosen style, and the colour the previews show.
   * @param {import("./types.js").TablePreferences} prefs
   */
  show(prefs) {
    const style = readCursorStyle(prefs.cursor_style);
    for (const [name, input] of this.inputs) input.checked = name === style;
    this.share.checked = shareCursor();
    this.recolor();
  }

  /** Paint the previews in the user's current colour. */
  recolor() {
    const color = userColor(this.userId());
    for (const preview of this.previews) {
      preview.style.setProperty("--cursor-color", color);
      preview.style.setProperty("--cursor-ink", inkFor(color));
    }
  }
}

/**
 * A label, or the fallback for names without one.
 * @param {string} key
 * @param {string} fallback
 */
function label(key, fallback) {
  const text = t(/** @type {any} */ (key));
  return text === key ? fallback : text;
}

/**
 * @param {string} tag
 * @param {string} className
 * @param {string} [text]
 */
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
