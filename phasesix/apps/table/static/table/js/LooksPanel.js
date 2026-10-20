// @ts-check
import { fetchJson, SessionExpiredError } from "./http.js";
import { t } from "./i18n.js";
import { applyFrame, readFrame, TOKEN_FRAMES } from "./objects/tokenFrames.js";

/** @typedef {import("./objects/tokenFrames.js").TokenFrame} TokenFrame */
/** @typedef {import("./objects/tokenFrames.js").TokenShape} TokenShape */
/** @typedef {import("./types.js").TablePreferences} TablePreferences */

/**
 * The "Appearance" section of the settings dialog: how the user's things look for everyone at
 * the table, saved on the server (`table:prefs`). For now the token frame, as radio tiles with a
 * live preview token each (round or square, switchable); more sections (the ping style) go in
 * with `addSection`. Each change is saved right away; a failed save shows its error and puts the
 * choice back.
 */
export class LooksPanel {
  /**
   * @param {{url: string, csrfToken: string, initial?: TablePreferences | null, previewName?: string,
   *   onFrame: (frame: TokenFrame) => void, notify: (message: string) => void}} options
   */
  constructor({ url, csrfToken, initial, previewName = "", onFrame, notify }) {
    this.url = url;
    this.csrfToken = csrfToken;
    this.onFrame = onFrame;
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
    this.status = element("p", "table-looks__status");
    this.status.setAttribute("role", "status");

    this.element = element("div", "table-looks");
    this._build();
  }

  /** Called when the section is shown: fresh values. */
  show() {
    this._show(this.saved);
    this._reload();
  }

  /**
   * Add a section (a fieldset) below the token frames, before the status line.
   * @param {HTMLElement} section
   */
  addSection(section) {
    this.element.insertBefore(section, this.status);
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
    const token = element("div", "table-token table-looks__token");
    const frame = element("div", "table-token__frame");
    frame.append(element("span", "table-token__sigil", initials(this.previewName)));
    token.append(frame);
    token.dataset.shape = this._shape;
    token.dataset.previewFrame = name;
    applyFrame(token, frame, name, this._shape);
    this._previews.push(token);
    return token;
  }

  _renderPreviews() {
    for (const token of this._previews) {
      const frame = /** @type {HTMLElement} */ (token.querySelector(".table-token__frame"));
      token.dataset.shape = this._shape;
      applyFrame(token, frame, readFrame(token.dataset.previewFrame), this._shape);
    }
  }

  /** @param {TablePreferences} prefs */
  _show(prefs) {
    for (const [name, input] of this.frameInputs) input.checked = name === prefs.token_frame;
  }

  /**
   * Save a partial change; on failure, show the error and put the controls back.
   * @param {Partial<TablePreferences>} patch
   */
  _save(patch) {
    this._pending += 1;
    this._setStatus(t("looks.saving"), "busy");
    if (patch.token_frame) this.onFrame(readFrame(patch.token_frame));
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
    ping_style: typeof value?.ping_style === "string" ? value.ping_style : "ripple",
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
