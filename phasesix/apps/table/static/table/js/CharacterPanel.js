// @ts-check
import { t } from "./i18n.js";

/**
 * The character fly-in: a panel sliding in from the right that embeds the compact character
 * sheet (`table:character_panel`) in an iframe. Rolls and edits inside it go through the sheet's
 * own requests and the campaign socket. Who may open which character is decided by the table;
 * the server checks again when the iframe loads.
 */
export class CharacterPanel {
  /**
   * @param {{root: HTMLElement, urlTemplate: string, onClose?: () => void}} options
   *   `urlTemplate` contains `{id}` for the character id
   */
  constructor({ root, urlTemplate, onClose }) {
    this.root = root;
    this.urlTemplate = urlTemplate;
    this.onClose = onClose;
    /** The character shown in the open panel, or null while it is closed. */
    /** @type {number | null} */
    this.characterId = null;
    /** The character whose sheet the iframe holds; it stays loaded while the panel is closed. */
    /** @type {number | null} */
    this._loadedId = null;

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
    return this.characterId !== null;
  }

  /**
   * Show a character; the same character stays loaded, so its scroll position survives.
   * @param {number} characterId
   * @param {string} name
   */
  open(characterId, name) {
    if (characterId !== this._loadedId) {
      this.frame.src = this.urlTemplate.replace("{id}", String(characterId));
      this._loadedId = characterId;
    }
    this.characterId = characterId;
    this.title.textContent = name;
    this.frame.title = t("character.frame", { name });
    this.element.setAttribute("aria-label", name);
    this.element.removeAttribute("aria-hidden");
    this.element.inert = false;
    this.element.classList.add("is-open");
    this.root.classList.add("has-character-panel");
  }

  /** Slide the panel out; the sheet stays loaded until another character is opened. */
  close() {
    if (!this.isOpen) return;
    this.characterId = null;
    this.element.classList.remove("is-open");
    this.element.setAttribute("aria-hidden", "true");
    this.element.inert = true;
    this.root.classList.remove("has-character-panel");
    this.onClose?.();
  }
}
