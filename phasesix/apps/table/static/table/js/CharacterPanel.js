// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";

/** @typedef {import("./types.js").DiceRoll} DiceRoll */

/** The panel steps aside for its own rolls when it covers more than this share of the table. */
const COVERS_TABLE = 0.6;
/** Message type the embedded panel pages post for keys meant for the table (panel_embed.js). */
const KEY_MESSAGE = "table-panel-key";
const NOTICE_MESSAGE = "table-panel-notice";
const PORTRAIT_MESSAGE = "table-panel-portrait";
/** Message type the table posts into a foe or pet panel to reload its health card. */
const REFRESH_MESSAGE = "table-panel-refresh";

/**
 * `value` if it is an http(s) URL, absolute or relative to this page (the panel sends sorl's URL,
 * absolute where MEDIA_URL is), else null: no `javascript:` or `data:` into an image.
 * @param {unknown} value
 * @returns {string | null}
 */
export function webImageUrl(value) {
  if (typeof value !== "string" || !value) return null;
  try {
    const { protocol } = new URL(value, window.location.href);
    return protocol === "http:" || protocol === "https:" ? value : null;
  } catch {
    return null;
  }
}
/** A page that loads faster than this shows no loading hint at all. */
const HINT_DELAY_MS = 300;
/** Longest wait for the page's fonts after its load event before it is shown anyway. */
const FONTS_TIMEOUT_MS = 1500;

/**
 * The character fly-in: a panel sliding in from the right that embeds the compact character
 * sheet (`table:character_panel`), a companion (`table:pet_panel`), or the GM's foe panel
 * (`table:foe_panel`) in an iframe. Rolls
 * and edits inside it go through the pages' own requests and the campaign socket. Who may open
 * what is decided by the table; the server checks again when the iframe loads.
 *
 * A new page loads in a hidden iframe of its own and is shown once it has loaded with its fonts,
 * so the panel never shows a half-built page: on the first open the panel stays empty (with a
 * quiet hint after `HINT_DELAY_MS`), when switching it keeps the previous page until the new
 * one is ready.
 */
export class CharacterPanel {
  /**
   * @param {{root: HTMLElement, urlTemplate: string, foeUrlTemplate?: string, petUrlTemplate?: string, vehicleUrlTemplate?: string,
   *   onClose?: () => void,
   *   onPortrait?: (characterId: number, portrait?: {name: string, image_url: string | null}) => void,
   *   onNotice?: (message: string) => void}} options
   *   the templates contain `{id}` for the character id or the foe/pet token uuid
   */
  constructor({ root, urlTemplate, foeUrlTemplate, petUrlTemplate, vehicleUrlTemplate, onClose, onPortrait, onNotice }) {
    this.root = root;
    this.urlTemplate = urlTemplate;
    this.foeUrlTemplate = foeUrlTemplate;
    this.petUrlTemplate = petUrlTemplate;
    this.vehicleUrlTemplate = vehicleUrlTemplate;
    this.onClose = onClose;
    this.onPortrait = onPortrait;
    this.onNotice = onNotice;
    /** The character shown in the open panel, or null while it is closed or shows a foe/pet. */
    /** @type {number | null} */
    this.characterId = null;
    /** The companion shown in the open panel, or null for a character or foe. */
    /** @type {number | null} */
    this.petId = null;
    /** The page shown in the open panel ("character:5", "foe:3", "pet:4"), or "" while closed. */
    this._openKey = "";
    /** The page the shown iframe holds; it stays loaded while the panel is closed. */
    this._loadedKey = "";
    /** The page loading in the hidden iframe (`_pending`), or "" when none loads. */
    this._pendingKey = "";
    /** @type {HTMLIFrameElement | null} */
    this._pending = null;
    /** The title shown with the pending page once it is ready. */
    this._pendingTitle = { name: "", frameLabel: /** @type {"character.frame" | "foe.frame" | "pet.frame"} */ ("character.frame") };
    this._hintTimer = 0;
    /** Rolls of the shown character, foe or pet the panel currently steps aside for. */
    this._asideFor = 0;

    this.element = document.createElement("aside");
    this.element.className = "table-character-panel";
    this.element.setAttribute("aria-hidden", "true");
    this.element.inert = true;

    const header = document.createElement("div");
    header.className = "table-character-panel__header";
    this.title = document.createElement("span");
    this.title.className = "table-character-panel__title";
    this.portraitButton = document.createElement("button");
    this.portraitButton.type = "button";
    this.portraitButton.className = "table-character-panel__portrait-action";
    this.portraitButton.hidden = true;
    this.portraitButton.append(icon("image"));
    this.portraitButton.addEventListener("click", () => {
      if (this.characterId != null) this.onPortrait?.(this.characterId);
    });
    const close = document.createElement("button");
    close.type = "button";
    close.className = "table-character-panel__close";
    close.textContent = "×";
    close.title = t("character.close");
    close.setAttribute("aria-label", t("character.close"));
    close.addEventListener("click", () => this.close());
    header.append(this.title, this.portraitButton, close);

    /** The shown page; empty (no src) until the first one is ready. */
    this.frame = frameElement();
    /** A thin line under the header while a slow page loads. */
    this.hint = document.createElement("div");
    this.hint.className = "table-character-panel__loading";
    this.hint.setAttribute("aria-hidden", "true");
    /** Holds the shown iframe and, on top of it, the one that is loading. */
    this.body = document.createElement("div");
    this.body.className = "table-character-panel__body";
    this.body.append(this.frame, this.hint);
    /** While the panel steps aside, the strip left on screen brings it back early. */
    this.handle = document.createElement("button");
    this.handle.type = "button";
    this.handle.className = "table-character-panel__handle";
    this.handle.textContent = "‹";
    this.handle.title = t("character.open");
    this.handle.setAttribute("aria-label", t("character.open"));
    this.handle.addEventListener("click", () => this._comeBack());
    this.element.append(header, this.body, this.handle);
    root.append(this.element);

    // Keys pressed inside the panel page never reach this window: the page forwards Escape
    // (panel_embed.js), and it is replayed here, so the topmost layer (the showcase, in the
    // capture phase) still closes first.
    window.addEventListener("message", (event) => {
      if (event.origin !== window.location.origin || event.source !== this.frame.contentWindow) return;
      const data = event.data;
      if (data?.type === NOTICE_MESSAGE && typeof data.message === "string") {
        this.onNotice?.(data.message.slice(0, 300));
        return;
      }
      // The panel's portrait button (panel_embed.js): the page was served to this user, so its
      // portrait is theirs to see.
      if (data?.type === PORTRAIT_MESSAGE && Number.isInteger(data.characterId)) {
        this.onPortrait?.(data.characterId, { name: String(data.name || "").slice(0, 200), image_url: webImageUrl(data.imageUrl) });
        return;
      }
      if (!data || data.type !== KEY_MESSAGE || data.key !== "Escape") return;
      // Dispatched on the iframe element, like a real key: window listeners then run capture
      // first (dispatched on window itself, they would run in registration order).
      this.frame.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true, cancelable: true }));
    });

    // Escape closes only the topmost layer: the showcase above the panel handles it first
    // (capture phase) and marks it handled. Pressed in the panel (its page, replayed on the
    // iframe, or its header) it closes the panel and nothing behind it; pressed on the table, the
    // table's Escape order closes the panel in its turn (`Table._onEscape`).
    window.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || !this.isOpen || event.defaultPrevented) return;
      if (!(event.target instanceof Node && this.element.contains(event.target))) return;
      event.preventDefault();
      this.close();
    });
  }

  get isOpen() {
    return this._openKey !== "";
  }

  /**
   * Show a character; the same character stays loaded, so its scroll position survives.
   * @param {number} characterId
   * @param {string} name
   */
  open(characterId, name) {
    this._show(`character:${characterId}`, this.urlTemplate.replace("{id}", String(characterId)), name, "character.frame");
    this.characterId = characterId;
    this.petId = null;
    this.portraitButton.hidden = !this.onPortrait;
    this.portraitButton.title = t("character.viewPortrait", { name });
    this.portraitButton.setAttribute("aria-label", this.portraitButton.title);
  }

  /** Whether foes can be shown (the GM's foe panel URL is known). */
  get hasFoes() {
    return !!this.foeUrlTemplate;
  }

  /** Whether a companion panel URL is known. */
  get hasPets() {
    return !!this.petUrlTemplate;
  }

  /** Show the panel of this companion token, including its actions and health.
   * @param {string} tokenId
   * @param {number} petId
   * @param {string} name
   */
  openPet(tokenId, petId, name) {
    if (!this.petUrlTemplate) return;
    this._show(`pet:${tokenId}`, this.petUrlTemplate.replace("{id}", tokenId), name, "pet.frame");
    this.characterId = null;
    this.petId = petId;
    this.portraitButton.hidden = true;
  }

  /** Whether a vehicle panel URL is known. */
  get hasVehicles() {
    return !!this.vehicleUrlTemplate;
  }

  /** Show the panel of a vehicle token (VT1a: its values, read only).
   * @param {string} tokenId
   * @param {string} name
   */
  openVehicle(tokenId, name) {
    if (!this.vehicleUrlTemplate) return;
    this._show(`vehicle:${tokenId}`, this.vehicleUrlTemplate.replace("{id}", tokenId), name, "vehicle.frame");
    this.characterId = null;
    this.petId = null;
    this.portraitButton.hidden = true;
  }

  /**
   * Show the GM's panel of a foe token.
   * @param {string} tokenId
   * @param {string} name
   */
  openFoe(tokenId, name) {
    if (!this.foeUrlTemplate) return;
    this._show(`foe:${tokenId}`, this.foeUrlTemplate.replace("{id}", tokenId), name, "foe.frame");
    this.characterId = null;
    this.petId = null;
    this.portraitButton.hidden = true;
  }

  /**
   * @param {string} key
   * @param {string} url
   * @param {string} name
   * @param {"character.frame" | "foe.frame" | "pet.frame"} frameLabel  the iframe's accessible title
   */
  _show(key, url, name, frameLabel) {
    this._openKey = key;
    if (key === this._loadedKey) {
      this._cancelPending();
      this._setTitle(name, frameLabel);
    } else {
      this._pendingTitle = { name, frameLabel };
      if (key !== this._pendingKey) this._load(key, url);
      // Without a page on show yet the title says what is coming; otherwise it changes with the page.
      if (!this._loadedKey) this._setTitle(name, frameLabel);
    }
    this.element.removeAttribute("aria-hidden");
    this.element.inert = false;
    this.element.classList.add("is-open");
    this.root.classList.add("has-character-panel");
  }

  /**
   * @param {string} name
   * @param {"character.frame" | "foe.frame" | "pet.frame"} frameLabel
   */
  _setTitle(name, frameLabel) {
    this.title.textContent = name;
    this.frame.title = t(frameLabel, { name });
    this.element.setAttribute("aria-label", name);
  }

  /**
   * Load a page in a hidden iframe beside the shown one; it takes the shown one's place when it
   * is ready (`_ready`).
   * @param {string} key
   * @param {string} url
   */
  _load(key, url) {
    this._cancelPending();
    const frame = frameElement();
    // Transparent, not hidden: the page lays out and loads its fonts as if it were shown.
    frame.classList.add("is-pending");
    frame.inert = true;
    this._pending = frame;
    this._pendingKey = key;
    frame.addEventListener("load", () => {
      if (this._pending === frame) void this._ready(frame);
    }, { once: true });
    frame.src = url;
    this.frame.after(frame);
    window.clearTimeout(this._hintTimer);
    this._hintTimer = window.setTimeout(() => this.element.classList.add("is-loading"), HINT_DELAY_MS);
  }

  /**
   * The pending page has loaded: wait for its fonts (icons drawn with them would pop in), then
   * show it in place of the old one.
   * @param {HTMLIFrameElement} frame
   */
  async _ready(frame) {
    let fonts = null;
    try {
      fonts = frame.contentDocument?.fonts?.ready ?? null;
    } catch {
      fonts = null; // another origin (a login redirect elsewhere): show it as it is
    }
    if (fonts) await Promise.race([fonts, new Promise((resolve) => window.setTimeout(resolve, FONTS_TIMEOUT_MS))]);
    if (this._pending !== frame) return;
    const old = this.frame;
    this.frame = frame;
    this._pending = null;
    this._loadedKey = this._pendingKey;
    this._pendingKey = "";
    window.clearTimeout(this._hintTimer);
    this.element.classList.remove("is-loading");
    frame.classList.remove("is-pending");
    frame.inert = false;
    // Focus inside the old page moves to the panel instead of getting lost with it.
    const hadFocus = old.contains(document.activeElement) || document.activeElement === old;
    old.remove();
    const { name, frameLabel } = this._pendingTitle;
    this._setTitle(name, frameLabel);
    if (hadFocus) frame.focus({ preventScroll: true });
  }

  /**
   * Ask a foe or pet token's panel page to reload its health card, after the token's health or
   * protection changed elsewhere (panel_embed.js). The page stays loaded while the panel is
   * closed, so it is asked then too; other pages are left alone.
   * @param {string} tokenId
   */
  refreshToken(tokenId) {
    const keys = [`foe:${tokenId}`, `pet:${tokenId}`];
    const frames = [];
    if (keys.includes(this._loadedKey)) frames.push(this.frame);
    if (this._pending && keys.includes(this._pendingKey)) frames.push(this._pending);
    for (const frame of frames) {
      frame.contentWindow?.postMessage({ type: REFRESH_MESSAGE }, window.location.origin);
    }
  }

  /** Stop loading a page that is no longer wanted. */
  _cancelPending() {
    window.clearTimeout(this._hintTimer);
    this.element.classList.remove("is-loading");
    this._pending?.remove();
    this._pending = null;
    this._pendingKey = "";
  }

  /**
   * When the open panel shows the roller of `roll` and covers most of the table (a phone), slide
   * it aside to a handle at the edge so the roller sees the dice and the result card; the
   * returned function brings it back (once the card has faded), as does the handle.
   * @param {DiceRoll} roll
   * @returns {(() => void) | null}
   */
  stepAsideFor(roll) {
    if (!this.isOpen || !this._shows(roll)) return null;
    const width = this.root.getBoundingClientRect().width;
    if (!width || this.element.getBoundingClientRect().width < width * COVERS_TABLE) return null;
    this._asideFor += 1;
    this.element.classList.add("is-aside");
    let done = false;
    return () => {
      if (done) return;
      done = true;
      this._asideFor = Math.max(0, this._asideFor - 1);
      if (!this._asideFor) this.element.classList.remove("is-aside");
    };
  }

  get isAside() {
    return this.element.classList.contains("is-aside");
  }

  /** @param {DiceRoll} roll */
  _shows(roll) {
    if (roll.character_foe_id != null) {
      return this.petId === roll.character_foe_id &&
        (roll.token_id == null || this._openKey === `pet:${roll.token_id}`);
    }
    if (roll.character_id != null) return this._openKey === `character:${roll.character_id}`;
    if (roll.foe_token_id != null) return this._openKey === `foe:${roll.foe_token_id}`;
    return false;
  }

  _comeBack() {
    this._asideFor = 0;
    this.element.classList.remove("is-aside");
  }

  /** Slide the panel out; the sheet stays loaded until another character is opened. */
  close() {
    if (!this.isOpen) return;
    this._comeBack();
    this._openKey = "";
    this.characterId = null;
    this.petId = null;
    this.element.classList.remove("is-open");
    this.element.setAttribute("aria-hidden", "true");
    this.element.inert = true;
    this.root.classList.remove("has-character-panel");
    this.onClose?.();
  }
}

/** An iframe for a panel page. */
function frameElement() {
  const frame = document.createElement("iframe");
  frame.className = "table-character-panel__frame";
  return frame;
}
