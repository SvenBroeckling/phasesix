// @ts-check
import { t } from "./i18n.js";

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
    this.element.append(header, this.frame);
    root.append(this.element);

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

  /** Slide the panel out; the sheet stays loaded until another character is opened. */
  close() {
    if (!this.isOpen) return;
    this._openKey = "";
    this.characterId = null;
    this.element.classList.remove("is-open");
    this.element.setAttribute("aria-hidden", "true");
    this.element.inert = true;
    this.root.classList.remove("has-character-panel");
    this.onClose?.();
  }
}
