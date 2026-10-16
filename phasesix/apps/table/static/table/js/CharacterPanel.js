// @ts-check
import { t } from "./i18n.js";

/** @typedef {import("./types.js").DiceRoll} DiceRoll */

/** The panel steps aside for its own rolls when it covers more than this share of the table. */
const COVERS_TABLE = 0.6;
/** Message type the embedded panel pages post for keys meant for the table (panel_embed.js). */
const KEY_MESSAGE = "table-panel-key";

/**
 * The character fly-in: a panel sliding in from the right that embeds the compact character
 * sheet (`table:character_panel`) or the GM's foe panel (`table:foe_panel`) in an iframe. Rolls
 * and edits inside it go through the pages' own requests and the campaign socket. Who may open
 * what is decided by the table; the server checks again when the iframe loads.
 */
export class CharacterPanel {
  /**
   * @param {{root: HTMLElement, urlTemplate: string, foeUrlTemplate?: string, onClose?: () => void}} options
   *   the templates contain `{id}` for the character or CampaignFoe id
   */
  constructor({ root, urlTemplate, foeUrlTemplate, onClose }) {
    this.root = root;
    this.urlTemplate = urlTemplate;
    this.foeUrlTemplate = foeUrlTemplate;
    this.onClose = onClose;
    /** The character shown in the open panel, or null while it is closed or shows a foe. */
    /** @type {number | null} */
    this.characterId = null;
    /** The page shown in the open panel ("character:5", "foe:3"), or "" while it is closed. */
    this._openKey = "";
    /** The page the iframe holds; it stays loaded while the panel is closed. */
    this._loadedKey = "";
    /** Rolls of the shown character or foe the panel currently steps aside for. */
    this._asideFor = 0;

    this.element = document.createElement("aside");
    this.element.className = "table-character-panel";
    this.element.setAttribute("aria-hidden", "true");
    this.element.inert = true;

    const header = document.createElement("div");
    header.className = "table-character-panel__header";
    this.title = document.createElement("span");
    this.title.className = "table-character-panel__title";
    const close = document.createElement("button");
    close.type = "button";
    close.className = "table-character-panel__close";
    close.textContent = "×";
    close.title = t("character.close");
    close.setAttribute("aria-label", t("character.close"));
    close.addEventListener("click", () => this.close());
    header.append(this.title, close);

    this.frame = document.createElement("iframe");
    this.frame.className = "table-character-panel__frame";
    /** While the panel steps aside, the strip left on screen brings it back early. */
    this.handle = document.createElement("button");
    this.handle.type = "button";
    this.handle.className = "table-character-panel__handle";
    this.handle.textContent = "‹";
    this.handle.title = t("character.open");
    this.handle.setAttribute("aria-label", t("character.open"));
    this.handle.addEventListener("click", () => this._comeBack());
    this.element.append(header, this.frame, this.handle);
    root.append(this.element);

    // Keys pressed inside the panel page never reach this window: the page forwards Escape
    // (panel_embed.js), and it is replayed here, so the topmost layer (the showcase, in the
    // capture phase) still closes first.
    window.addEventListener("message", (event) => {
      if (event.origin !== window.location.origin || event.source !== this.frame.contentWindow) return;
      const data = event.data;
      if (!data || data.type !== KEY_MESSAGE || data.key !== "Escape") return;
      // Dispatched on the iframe element, like a real key: window listeners then run capture
      // first (dispatched on window itself, they would run in registration order).
      this.frame.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true, cancelable: true }));
    });

    // Escape closes only the topmost layer: the showcase above the panel handles it first
    // (capture phase) and marks it handled.
    window.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && this.isOpen && !event.defaultPrevented) this.close();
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
  }

  /** Whether foes can be shown (the GM's foe panel URL is known). */
  get hasFoes() {
    return !!this.foeUrlTemplate;
  }

  /**
   * Show the GM's panel of a campaign foe.
   * @param {number} campaignFoeId
   * @param {string} name
   */
  openFoe(campaignFoeId, name) {
    if (!this.foeUrlTemplate) return;
    this._show(`foe:${campaignFoeId}`, this.foeUrlTemplate.replace("{id}", String(campaignFoeId)), name, "foe.frame");
    this.characterId = null;
  }

  /**
   * @param {string} key
   * @param {string} url
   * @param {string} name
   * @param {"character.frame" | "foe.frame"} frameLabel  the iframe's accessible title
   */
  _show(key, url, name, frameLabel) {
    if (key !== this._loadedKey) {
      this.frame.src = url;
      this._loadedKey = key;
    }
    this._openKey = key;
    this.title.textContent = name;
    this.frame.title = t(frameLabel, { name });
    this.element.setAttribute("aria-label", name);
    this.element.removeAttribute("aria-hidden");
    this.element.inert = false;
    this.element.classList.add("is-open");
    this.root.classList.add("has-character-panel");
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
    if (roll.character_id != null) return this._openKey === `character:${roll.character_id}`;
    if (roll.campaign_foe_id != null) return this._openKey === `foe:${roll.campaign_foe_id}`;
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
    this.element.classList.remove("is-open");
    this.element.setAttribute("aria-hidden", "true");
    this.element.inert = true;
    this.root.classList.remove("has-character-panel");
    this.onClose?.();
  }
}
