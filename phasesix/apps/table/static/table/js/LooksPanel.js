// @ts-check
import { dropLegacyTokenTrailStyle, legacyTokenTrailStyle } from "./effectSettings.js";
import { fetchJson, SessionExpiredError } from "./http.js";
import { t, tOr } from "./i18n.js";
import { previewToken, readFrame, TOKEN_FRAMES } from "./objects/tokenFrames.js";
import { PING_MS, PING_STYLES, pingElement, readPingStyle } from "./Ping.js";
import { element, initials } from "./ui.js";
import { automaticColor, isUserColor, PALETTE, userColor } from "./userColors.js";
import { DEFAULT_TOKEN_TRAIL_STYLE, readTrailStyle, TOKEN_TRAIL_STYLES } from "./userTrails.js";

/** @typedef {import("./objects/tokenFrames.js").TokenFrame} TokenFrame */
/** @typedef {import("./Ping.js").PingStyle} PingStyle */
/** @typedef {import("./types.js").TablePreferences} TablePreferences */

/**
 * @typedef {Object} LooksSection
 * @property {HTMLDetailsElement} element  the collapsible section
 * @property {HTMLElement} body  its content, below the hint
 * @property {HTMLElement} current  the summary's note of the current choice
 */

/**
 * The "Appearance" tab of the settings dialog: how the user's things look for everyone at the
 * table, saved on the server (`table:prefs`). Collapsible sections by importance: the colour
 * (open), the token frame, the cursor (added by CursorSection with `addSection`), the ping
 * style and the trail behind the tokens the user moves. Each has a one-line hint and a grid of
 * uniform radio tiles; its summary names the current choice. Each change is saved right away; a
 * failed save shows its error and puts the choice back.
 */
export class LooksPanel {
  /**
   * @param {{url: string, csrfToken: string, initial?: TablePreferences | null, previewName?: string,
   *   onFrame: (frame: TokenFrame) => void, onPingStyle?: (style: PingStyle) => void,
   *   onColor?: (color: string) => void, onTrailStyle?: (style: string) => void,
   *   foreignGmFrame?: () => boolean,
   *   userId?: () => number | null, notify: (message: string) => void}} options
   *   `foreignGmFrame`: the user is a game master here, but the GM's tokens wear the frame of
   *   the table's owner (another game master of a master plot's table)
   */
  constructor({ url, csrfToken, initial, previewName = "", onFrame, onPingStyle = () => {}, onColor = () => {}, onTrailStyle = () => {}, foreignGmFrame = () => false, userId = () => null, notify }) {
    this.url = url;
    this.csrfToken = csrfToken;
    this.onFrame = onFrame;
    this.onPingStyle = onPingStyle;
    this.onColor = onColor;
    this.onTrailStyle = onTrailStyle;
    this.foreignGmFrame = foreignGmFrame;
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
    /** @type {Map<TokenFrame, HTMLInputElement>} */
    this.frameInputs = new Map();
    /** @type {Map<PingStyle, HTMLInputElement>} */
    this.pingInputs = new Map();
    /** @type {Map<string, HTMLInputElement>} */
    this.trailInputs = new Map();
    /** What the added sections show of the preferences (see `addSection`). */
    /** @type {((prefs: TablePreferences) => void)[]} */
    this._sectionShows = [];
    this.status = element("p", "table-looks__status");
    this.status.setAttribute("role", "status");

    this.element = element("div", "table-looks");
    this.colorSection = this._buildColors();
    this.frameSection = this._buildFrames();
    this.pingSection = this._buildPings();
    this.trailSection = this._buildTrails();
    this.element.append(
      this.colorSection.element, this.frameSection.element, this.pingSection.element, this.trailSection.element, this.status,
    );
    this._adoptLegacyTrail();
  }

  /** Called when the section is shown: fresh values. */
  show() {
    this._show(this.saved);
    this._reload();
  }

  /**
   * Add a section (see `section`) after the token frames, before the ping style. `show` puts the
   * stored preferences into its controls, whenever the panel's own controls get them.
   * @param {HTMLElement} section
   * @param {(prefs: TablePreferences) => void} [show]
   */
  addSection(section, show) {
    this.element.insertBefore(section, this.pingSection.element);
    if (show) this._sectionShows.push(show);
  }

  /**
   * Save a partial change of an added section (see `_save`).
   * @param {Partial<TablePreferences>} patch
   */
  save(patch) {
    return this._save(patch);
  }

  /**
   * A collapsible section: its title and the current choice in the summary, then a one-line hint.
   * @param {string} key  `data-section`, for the CSS and checks
   * @param {string} title
   * @param {string} hint
   * @param {boolean} [open]
   * @returns {LooksSection}
   */
  section(key, title, hint, open = false) {
    const details = /** @type {HTMLDetailsElement} */ (element("details", "table-looks__section"));
    details.dataset.section = key;
    details.open = open;
    const summary = element("summary", "table-looks__summary");
    const current = element("span", "table-looks__current");
    summary.append(element("span", "table-looks__title", title), current);
    const body = element("div", "table-looks__body");
    body.append(element("p", "table-looks__hint", hint));
    details.append(summary, body);
    return { element: details, body, current };
  }

  /**
   * A radio tile of a section's grid: a small picture over its name.
   * @param {string} group  the radios' name
   * @param {string} value
   * @param {string} name
   * @param {Node} picture
   * @param {() => void} onChoose
   */
  tile(group, value, name, picture, onChoose) {
    const tile = element("label", "table-looks__tile");
    const input = /** @type {HTMLInputElement} */ (element("input", ""));
    input.type = "radio";
    input.name = group;
    input.value = value;
    input.addEventListener("change", () => input.checked && onChoose());
    const pic = element("span", "table-looks__pic");
    pic.append(picture);
    tile.append(input, pic, element("span", "table-looks__name", name));
    return { tile, input, pic };
  }

  /** @param {string} label */
  tiles(label) {
    const grid = element("div", "table-looks__tiles");
    grid.setAttribute("role", "radiogroup");
    grid.setAttribute("aria-label", label);
    return grid;
  }

  /** The token frames, a small round token each. */
  _buildFrames() {
    const section = this.section("frame", t("looks.frame"), t("looks.frameHint"));
    // For a game master whose frame the GM's tokens do not wear here: the choice still counts
    // on their own tables.
    this.frameOwnerHint = element("p", "table-looks__hint table-looks__owner-hint", t("looks.frameOwnerHint"));
    this.frameOwnerHint.hidden = true;
    section.body.append(this.frameOwnerHint);
    const grid = this.tiles(t("looks.frame"));
    for (const frame of TOKEN_FRAMES) {
      const token = previewToken(frame, "round", initials(this.previewName, "★"));
      const { tile, input } = this.tile("table-token-frame", frame, tOr(`frame.${frame}`, frame), token, () =>
        this._save({ token_frame: frame }),
      );
      grid.append(tile);
      this.frameInputs.set(frame, input);
    }
    section.body.append(grid);
    return section;
  }

  /** The ping styles: a still picture each; choosing one plays it in its tile. */
  _buildPings() {
    const section = this.section("ping", t("looks.ping"), t("looks.pingHint"));
    const grid = this.tiles(t("looks.ping"));
    for (const style of PING_STYLES) {
      const { tile, input, pic } = this.tile(
        "table-ping-style",
        style,
        tOr(`ping.style.${style}`, style),
        pingElement(style, userColor(this.userId()), false),
        () => {
          this._save({ ping_style: style });
          this.preview(style, pic);
        },
      );
      grid.append(tile);
      this.pingInputs.set(style, input);
    }
    section.body.append(grid);
    return section;
  }

  /**
   * Play a ping in the user's colour in its tile, then show the still picture again; nothing is sent.
   * @param {PingStyle} style
   * @param {HTMLElement} pic
   */
  preview(style, pic) {
    pic.classList.add("is-playing");
    pic.replaceChildren(pingElement(style, userColor(this.userId())));
    window.clearTimeout(Number(pic.dataset.timer));
    pic.dataset.timer = String(
      window.setTimeout(() => {
        pic.classList.remove("is-playing");
        pic.replaceChildren(pingElement(style, userColor(this.userId()), false));
      }, PING_MS),
    );
  }

  /** The trail behind the tokens the user moves, for everyone; choosing one plays it in its tile. */
  _buildTrails() {
    const section = this.section("trail", t("trail.title"), t("trail.hint"));
    const grid = this.tiles(t("trail.title"));
    for (const style of TOKEN_TRAIL_STYLES) {
      const { tile, input, pic } = this.tile("table-trail-style", style, tOr(`trail.${style}`, style), trailPreview(style), () => {
        this._save({ trail_style: style });
        playTrail(pic);
      });
      grid.append(tile);
      this.trailInputs.set(style, input);
    }
    section.body.append(grid);
    return section;
  }

  /**
   * The trail used to be a choice of the device, kept in this browser. Hand a choice that is
   * still there to the server, once: only while the server has the default (a trail chosen
   * since, here or elsewhere, wins), and quietly, as nobody asked for a save. The browser's copy
   * goes when the server has it or it no longer counts; a failed upload keeps it for next time.
   */
  _adoptLegacyTrail() {
    const legacy = legacyTokenTrailStyle();
    // Without a url (the sandbox) there is nowhere to send it: it waits for a real table.
    if (legacy === null || !this.url) return;
    if (!TOKEN_TRAIL_STYLES.includes(legacy) || legacy === DEFAULT_TOKEN_TRAIL_STYLE
        || this.saved.trail_style !== DEFAULT_TOKEN_TRAIL_STYLE) {
      dropLegacyTokenTrailStyle();
      return;
    }
    this._queue = this._queue.then(async () => {
      try {
        const body = await fetchJson(this.url, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": this.csrfToken },
          body: JSON.stringify({ trail_style: legacy }),
        });
        dropLegacyTokenTrailStyle();
        this.saved = normalise(body);
        // A choice the user made meanwhile is on its way and wins.
        if (this._pending) return;
        this.onTrailStyle(this.saved.trail_style);
        this._show(this.saved);
      } catch {
        // Offline or logged out: the next visit tries again.
      }
    });
  }

  /**
   * The user's trail, with the previews in the user's current colour.
   * @param {string} style
   */
  _showTrail(style) {
    for (const [name, input] of this.trailInputs) {
      input.checked = name === style;
      input.closest(".table-looks__tile")?.querySelector(".table-looks__trail")?.style.setProperty("--trail-player-color", userColor(this.userId()));
    }
    this.trailSection.current.textContent = tOr(`trail.${style}`, style);
  }

  /** Repaint the still ping pictures in the user's current colour. */
  _recolorPings() {
    const color = userColor(this.userId());
    for (const input of this.pingInputs.values()) {
      const ping = /** @type {HTMLElement | null} */ (input.parentElement?.querySelector(".table-ping") || null);
      ping?.style.setProperty("--ping-color", color);
    }
  }

  /** The user's colour: "Automatic" (from the user id), a palette of swatches and a custom colour. */
  _buildColors() {
    const section = this.section("color", t("looks.color"), t("looks.colorHint"), true);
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
    section.body.append(swatches);
    return section;
  }

  /** @param {string} color  blank: automatic */
  _showColor(color) {
    const value = !color ? "" : PALETTE.includes(/** @type {any} */ (color)) ? color : "custom";
    for (const [key, radio] of this.colorInputs) radio.checked = key === value;
    if (value === "custom") this.customColor.value = color;
    // The user id is known once the table's state arrived, so the automatic colour shows here.
    const automatic = automaticColor(this.userId());
    this.colorInputs.get("")?.parentElement?.style.setProperty("--swatch", automatic);
    // The summary: a dot in the colour, named unless it is one of the palette.
    const current = this.colorSection.current;
    const dot = element("span", "table-looks__dot");
    dot.style.setProperty("--swatch", color || automatic);
    current.replaceChildren(dot);
    if (value !== "" && value !== "custom") return;
    current.append(value ? t("looks.colorCustom") : t("looks.colorAuto"));
  }

  /** @param {TablePreferences} prefs */
  _show(prefs) {
    for (const [name, input] of this.frameInputs) input.checked = name === prefs.token_frame;
    for (const [name, input] of this.pingInputs) input.checked = name === prefs.ping_style;
    this.frameSection.current.textContent = tOr(`frame.${prefs.token_frame}`, prefs.token_frame);
    this.frameOwnerHint.hidden = !this.foreignGmFrame();
    this.pingSection.current.textContent = tOr(`ping.style.${prefs.ping_style}`, prefs.ping_style);
    this._showColor(prefs.color);
    this._recolorPings();
    this._showTrail(prefs.trail_style);
    for (const show of this._sectionShows) show(prefs);
  }

  /**
   * Save a partial change; on failure, show the error and put the controls back. Without a url
   * (the sandbox) the change only lasts for this page.
   * @param {Partial<TablePreferences>} patch
   */
  _save(patch) {
    if (patch.token_frame) this.onFrame(readFrame(patch.token_frame));
    if (patch.ping_style) this.onPingStyle(readPingStyle(patch.ping_style));
    if (patch.color !== undefined) this.onColor(patch.color);
    if (patch.trail_style) this.onTrailStyle(readTrailStyle(patch.trail_style));
    if (!this.url) {
      this.saved = normalise({ ...this.saved, ...patch });
      this._show(this.saved);
      return this._queue;
    }
    this._pending += 1;
    this._setStatus(t("looks.saving"), "busy");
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
        this.onTrailStyle(this.saved.trail_style);
        this._setStatus(message, "error");
        this.notify(message);
      }
    });
    return this._queue;
  }

  /** Fetch the stored preferences (another tab may have changed them). */
  async _reload() {
    if (!this.url) return;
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
    trail_style: readTrailStyle(value?.trail_style),
  };
}

/** How many marks a trail preview shows, left to right behind its token. */
const TRAIL_PREVIEW_MARKS = 5;
/** Trails of larger pictures show fewer marks, farther apart, so each one stays readable. */
const TRAIL_PREVIEW_SPARSE = new Set(["paws", "hooves", "hearts", "petals", "blood", "ghosts"]);
const TRAIL_PREVIEW_SPARSE_MARKS = 3;

/**
 * A still trail of `style` behind a small token, drawn with the table's own mark classes.
 * @param {string} style
 */
function trailPreview(style) {
  const preview = element("span", "table-looks__trail");
  preview.dataset.style = style;
  if (style !== "none") {
    const sparse = TRAIL_PREVIEW_SPARSE.has(style);
    const count = sparse ? TRAIL_PREVIEW_SPARSE_MARKS : TRAIL_PREVIEW_MARKS;
    for (let index = 0; index < count; index++) {
      const mark = element("span", `table-token-trail table-token-trail--${style}`);
      mark.style.left = sparse ? `${14 + index * 22}%` : `${8 + index * 13}%`;
      // The index sets how faded a mark is and when it plays; the few sparse marks start less faded.
      mark.style.setProperty("--trail-index", String(sparse ? 1 + index * 1.5 : index));
      mark.style.setProperty("--trail-side", index % 2 ? "-1" : "1");
      mark.style.setProperty("--trail-dx", "0px");
      mark.style.setProperty("--trail-dy", `${[0, -3, 2, -2, 3][index]}px`);
      if (style === "rainbow") mark.style.setProperty("--trail-color", `hsl(${index * 55} 90% 65%)`);
      preview.append(mark);
    }
  }
  preview.append(element("span", "table-looks__trail-token"));
  return preview;
}

/** Let a trail preview's token run once over its marks; still pictures stay with reduced motion. */
/** @param {HTMLElement} pic */
function playTrail(pic) {
  const preview = pic.querySelector(".table-looks__trail");
  if (!preview) return;
  preview.classList.remove("is-playing");
  void (/** @type {HTMLElement} */ (preview)).offsetWidth;
  preview.classList.add("is-playing");
  window.clearTimeout(Number(pic.dataset.timer));
  pic.dataset.timer = String(window.setTimeout(() => preview.classList.remove("is-playing"), 2000));
}
