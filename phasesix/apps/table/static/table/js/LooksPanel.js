// @ts-check
import { fetchJson, SessionExpiredError } from "./http.js";
import { t } from "./i18n.js";
import { previewToken, readFrame, setPreview, TOKEN_FRAMES } from "./objects/tokenFrames.js";
import { PING_MS, PING_STYLES, pingElement, readPingStyle } from "./Ping.js";
import { automaticColor, isUserColor, PALETTE, userColor } from "./userColors.js";

/** @typedef {import("./objects/tokenFrames.js").TokenFrame} TokenFrame */
/** @typedef {import("./objects/tokenFrames.js").TokenShape} TokenShape */
/** @typedef {import("./Ping.js").PingStyle} PingStyle */
/** @typedef {import("./types.js").TablePreferences} TablePreferences */

/**
 * The "Appearance" section of the settings dialog: how the user's things look for everyone at
 * the table, saved on the server (`table:prefs`): the token frame, as radio tiles with a live
 * preview token each (round or square, switchable), and the ping style, as radio tiles that play
 * the ping in a small stage (▶, or when chosen). More sections go in with `addSection`. Each
 * change is saved right away; a failed save shows its error and puts the choice back.
 */
export class LooksPanel {
  /**
   * @param {{url: string, csrfToken: string, initial?: TablePreferences | null, previewName?: string,
   *   onFrame: (frame: TokenFrame) => void, onPingStyle?: (style: PingStyle) => void,
   *   onColor?: (color: string) => void,
   *   userId?: () => number | null, notify: (message: string) => void}} options
   */
  constructor({ url, csrfToken, initial, previewName = "", onFrame, onPingStyle = () => {}, onColor = () => {}, userId = () => null, notify }) {
    this.url = url;
    this.csrfToken = csrfToken;
    this.onFrame = onFrame;
    this.onPingStyle = onPingStyle;
    this.onColor = onColor;
    this.userId = userId;
    this.notify = notify;
    this.previewName = previewName;
    /** What the server has stored, as far as we know. */
    /** @type {TablePreferences} */
    this.saved = normalise(initial);
    /** Saves run one after another, in the order of the changes. */
    /** @type {Promise<void>} */
    this._queue = Promise.resolve();
    this._pending = 0;
    /** @type {TokenShape} */
    this._shape = "round";
    /** @type {Map<TokenFrame, HTMLInputElement>} */
    this.frameInputs = new Map();
    /** @type {HTMLElement[]} the preview tokens, re-shaped by the shape switch */
    this._previews = [];
    /** @type {Map<PingStyle, HTMLInputElement>} */
    this.pingInputs = new Map();
    /** What the added sections show of the preferences (see `addSection`). */
    /** @type {((prefs: TablePreferences) => void)[]} */
    this._sectionShows = [];
    this.status = element("p", "table-looks__status");
    this.status.setAttribute("role", "status");

    this.element = element("div", "table-looks");
    this._build();
    this.addSection(this._buildPings());
    this.addSection(this._buildColors());
  }

  /** Called when the section is shown: fresh values. */
  show() {
    this._show(this.saved);
    this._reload();
  }

  /**
   * Add a section (a fieldset) below the token frames, before the status line. `show` puts the
   * stored preferences into its controls, whenever the panel's own controls get them.
   * @param {HTMLElement} section
   * @param {(prefs: TablePreferences) => void} [show]
   */
  addSection(section, show) {
    this.element.insertBefore(section, this.status);
    if (show) this._sectionShows.push(show);
  }

  /**
   * Save a partial change of an added section (see `_save`).
   * @param {Partial<TablePreferences>} patch
   */
  save(patch) {
    return this._save(patch);
  }

  _build() {
    const hint = element("p", "table-looks__hint", t("looks.hint"));

    const frames = element("fieldset", "table-looks__group");
    frames.append(element("legend", "", t("looks.frame")));

    // Round or square previews, like the token's own shape setting.
    const shapes = element("div", "table-looks__shapes");
    shapes.setAttribute("role", "group");
    shapes.setAttribute("aria-label", t("looks.previewShape"));
    /** @type {HTMLButtonElement[]} */
    const shapeButtons = [];
    for (const shape of /** @type {const} */ (["round", "square"])) {
      const shapeButton = /** @type {HTMLButtonElement} */ (element("button", "table-looks__shape", t(`shape.${shape}`)));
      shapeButton.type = "button";
      shapeButton.setAttribute("aria-pressed", String(shape === this._shape));
      shapeButton.addEventListener("click", () => {
        this._shape = shape;
        for (const other of shapeButtons) other.setAttribute("aria-pressed", String(other === shapeButton));
        this._renderPreviews();
      });
      shapeButtons.push(shapeButton);
      shapes.append(shapeButton);
    }

    const tiles = element("div", "table-looks__frames");
    for (const name of TOKEN_FRAMES) {
      const tile = element("label", "table-looks__frame");
      const input = /** @type {HTMLInputElement} */ (element("input", ""));
      input.type = "radio";
      input.name = "table-token-frame";
      input.value = name;
      input.addEventListener("change", () => {
        if (input.checked) this._save({ token_frame: name });
      });
      const preview = element("span", "table-looks__preview");
      preview.append(this._previewToken(name));
      tile.append(input, preview, element("span", "table-looks__name", label(`frame.${name}`, name)));
      tiles.append(tile);
      this.frameInputs.set(name, input);
    }
    frames.append(shapes, tiles);
    this.element.append(hint, frames, this.status);
  }

  /**
   * A small token with the frame, as on the table (same classes and layers).
   * @param {TokenFrame} name
   */
  _previewToken(name) {
    const token = previewToken(name, this._shape, initials(this.previewName));
    token.classList.add("table-looks__token");
    token.dataset.previewFrame = name;
    this._previews.push(token);
    return token;
  }

  _renderPreviews() {
    for (const token of this._previews) setPreview(token, readFrame(token.dataset.previewFrame), this._shape);
  }

  /** The ping styles: a tile each, with a stage where ▶ (or choosing it) plays the ping. */
  _buildPings() {
    const group = element("fieldset", "table-looks__group");
    group.append(element("legend", "", t("looks.ping")), element("p", "table-looks__hint", t("looks.pingHint")));
    const tiles = element("div", "table-looks__pings");
    for (const style of PING_STYLES) {
      const name = label(`ping.style.${style}`, style);
      const tile = element("div", "table-looks__ping");
      const choice = element("label", "table-looks__ping-choice");
      const input = /** @type {HTMLInputElement} */ (element("input", ""));
      input.type = "radio";
      input.name = "table-ping-style";
      input.value = style;
      const stage = element("span", "table-looks__stage");
      input.addEventListener("change", () => {
        if (!input.checked) return;
        this._save({ ping_style: style });
        this.preview(style, stage);
      });
      choice.append(input, stage, element("span", "table-looks__name", name));
      const play = /** @type {HTMLButtonElement} */ (element("button", "table-looks__play", "▶"));
      play.type = "button";
      play.title = t("looks.previewPing", { style: name });
      play.setAttribute("aria-label", play.title);
      play.addEventListener("click", () => this.preview(style, stage));
      tile.append(choice, play);
      tiles.append(tile);
      this.pingInputs.set(style, input);
    }
    group.append(tiles);
    return group;
  }

  /**
   * Play a ping in the user's colour on a tile's stage; nothing is sent.
   * @param {PingStyle} style
   * @param {HTMLElement} stage
   */
  preview(style, stage) {
    const ping = pingElement(style, userColor(this.userId()));
    stage.replaceChildren(ping);
    window.setTimeout(() => ping.remove(), PING_MS);
  }

  /**
   * The user's colour: "Automatic" (from the user id, as before anyone chose), a palette of
   * swatches and a custom colour, with a preview of a ping dot and a name chip.
   */
  _buildColors() {
    const group = element("fieldset", "table-looks__group");
    group.append(element("legend", "", t("looks.color")), element("p", "table-looks__hint", t("looks.colorHint")));
    const swatches = element("div", "table-looks__colors");
    swatches.setAttribute("role", "radiogroup");
    swatches.setAttribute("aria-label", t("looks.color"));
    /** @type {Map<string, HTMLInputElement>} "" automatic, a palette colour, or "custom" */
    this.colorInputs = new Map();
    /**
     * @param {string} value
     * @param {string} name
     * @param {string} className
     */
    const swatch = (value, name, className) => {
      const tile = element("label", `table-looks__swatch ${className}`.trim());
      tile.title = name;
      const radio = /** @type {HTMLInputElement} */ (element("input", ""));
      radio.type = "radio";
      radio.name = "table-user-color";
      radio.value = value;
      radio.setAttribute("aria-label", name);
      tile.append(radio);
      swatches.append(tile);
      this.colorInputs.set(value, radio);
      return { tile, radio };
    };
    const automatic = swatch("", t("looks.colorAuto"), "is-auto");
    automatic.tile.append(element("span", "table-looks__swatch-text", "A"));
    automatic.radio.addEventListener("change", () => automatic.radio.checked && this._save({ color: "" }));
    for (const color of PALETTE) {
      const { tile, radio } = swatch(color, color, "");
      tile.style.setProperty("--swatch", color);
      radio.addEventListener("change", () => radio.checked && this._save({ color }));
    }
    // A colour of one's own: the tile is the colour picker; choosing the tile by keyboard takes
    // the colour it shows.
    const custom = swatch("custom", t("looks.colorCustom"), "is-custom");
    this.customColor = /** @type {HTMLInputElement} */ (element("input", "table-looks__custom-color"));
    this.customColor.type = "color";
    this.customColor.value = "#ffffff";
    this.customColor.setAttribute("aria-label", t("looks.colorCustom"));
    this.customColor.addEventListener("change", () => {
      custom.radio.checked = true;
      this._save({ color: this.customColor.value.toLowerCase() });
    });
    custom.radio.addEventListener("change", () => custom.radio.checked && this._save({ color: this.customColor.value.toLowerCase() }));
    custom.tile.append(this.customColor);
    this.colorPreview = element("div", "table-looks__color-preview");
    this.colorPreview.setAttribute("aria-hidden", "true");
    this.colorPreview.append(
      element("span", "table-looks__color-dot"),
      element("span", "table-looks__color-chip", this.previewName || t("ping.you")),
    );
    group.append(swatches, this.colorPreview);
    return group;
  }

  /** @param {string} color  blank: automatic */
  _showColor(color) {
    const value = !color ? "" : PALETTE.includes(/** @type {any} */ (color)) ? color : "custom";
    for (const [key, radio] of this.colorInputs) radio.checked = key === value;
    if (value === "custom") this.customColor.value = color;
    // The user id is known once the table's state arrived, so the automatic colour shows here.
    this.colorInputs.get("")?.parentElement?.style.setProperty("--swatch", automaticColor(this.userId()));
    this.colorPreview.style.setProperty("--user-color", color || automaticColor(this.userId()));
  }

  /** @param {TablePreferences} prefs */
  _show(prefs) {
    for (const [name, input] of this.frameInputs) input.checked = name === prefs.token_frame;
    for (const [name, input] of this.pingInputs) input.checked = name === prefs.ping_style;
    this._showColor(prefs.color);
    for (const show of this._sectionShows) show(prefs);
  }

  /**
   * Save a partial change; on failure, show the error and put the controls back.
   * @param {Partial<TablePreferences>} patch
   */
  _save(patch) {
    this._pending += 1;
    this._setStatus(t("looks.saving"), "busy");
    if (patch.token_frame) this.onFrame(readFrame(patch.token_frame));
    if (patch.ping_style) this.onPingStyle(readPingStyle(patch.ping_style));
    if (patch.color !== undefined) this.onColor(patch.color);
    this._queue = this._queue.then(async () => {
      try {
        const body = await fetchJson(this.url, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": this.csrfToken },
          body: JSON.stringify(patch),
        });
        this.saved = normalise(body);
        this._pending -= 1;
        if (!this._pending) {
          this._show(this.saved);
          this._setStatus(t("looks.saved"), "ok");
        }
      } catch (error) {
        this._pending -= 1;
        const message =
          error instanceof SessionExpiredError
            ? error.message
            : t("looks.saveError", { message: error instanceof Error ? error.message : String(error) });
        this._show(this.saved);
        this.onFrame(this.saved.token_frame);
        this.onPingStyle(readPingStyle(this.saved.ping_style));
        this.onColor(this.saved.color);
        this._setStatus(message, "error");
        this.notify(message);
      }
    });
    return this._queue;
  }

  /** Fetch the stored preferences (another tab may have changed them). */
  async _reload() {
    try {
      const body = await fetchJson(this.url);
      if (this._pending) return;
      this.saved = normalise(body);
      this._show(this.saved);
    } catch {
      // Offline or logged out: keep what we have (a save will say so).
    }
  }

  /**
   * @param {string} text
   * @param {"busy" | "ok" | "error"} state
   */
  _setStatus(text, state) {
    this.status.textContent = text;
    this.status.dataset.state = state;
  }
}

/**
 * @param {any} value
 * @returns {TablePreferences}
 */
function normalise(value) {
  return {
    token_frame: readFrame(value?.token_frame),
    ping_style: readPingStyle(value?.ping_style),
    color: isUserColor(value?.color) ? value.color.toLowerCase() : "",
    cursor_style: typeof value?.cursor_style === "string" ? value.cursor_style : "arrow",
  };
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

/** @param {string} name */
function initials(name) {
  const parts = (name || "").trim().split(/\s+/).filter(Boolean);
  return parts.slice(0, 2).map((part) => part[0].toUpperCase()).join("") || "★";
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
