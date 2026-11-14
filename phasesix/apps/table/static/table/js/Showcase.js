// @ts-check
import { t } from "./i18n.js";

/** @typedef {import("./types.js").ShowcaseData} ShowcaseData */

/** Must match the transition duration of `.table-showcase__card` in table.css. */
const FADE_MS = 600;

/**
 * The GM's image showcase or a private portrait, large and centred above the table. The same
 * frame and size limits serve both; only shared showcases have a "hide for everyone" action.
 * It fades in; a new one crossfades over the old one. Players close a shared showcase for
 * themselves (button, Escape or a click beside the image) until the GM shows another one; the GM
 * can also hide it for everyone.
 */
export class Showcase {
  /**
   * @param {{root: HTMLElement, mayHideAll: () => boolean, onHideAll: () => void}} options
   *   `mayHideAll`: the user ends the showcase for everyone (who manages the table)
   */
  constructor({ root, mayHideAll, onHideAll }) {
    this.mayHideAll = mayHideAll;
    /** @type {ShowcaseData | null} */
    this.current = null;
    /** @type {ShowcaseData | null} */
    this.privatePortrait = null;
    /** @type {ShowcaseData | null} */
    this.shown = null;
    this.privateNumber = 0;
    /** @type {HTMLElement | null} */
    this.returnFocus = null;
    /** Key of the showcase this viewer closed; the same one stays closed after a reconnect. */
    this.dismissedKey = "";
    this._hideTimer = 0;

    this.element = document.createElement("div");
    this.element.className = "table-showcase";
    this.element.hidden = true;
    this.element.setAttribute("role", "dialog");
    this.element.setAttribute("aria-live", "polite");
    this.element.addEventListener("click", (event) => {
      if (event.target === this.element) this.close();
    });

    this.stage = document.createElement("div");
    this.stage.className = "table-showcase__stage";

    const controls = document.createElement("div");
    controls.className = "table-showcase__controls";
    /** @type {(() => void) | null} shows the open private portrait to everyone (GM only) */
    this._share = null;
    this.shareButton = button(t("showcase.showAll"), () => {
      const share = this._share;
      // The shared showcase the server sends next replaces the private view.
      this.close();
      share?.();
    });
    this.shareButton.hidden = true;
    this.hideAllButton = button(t("showcase.hideAll"), () => onHideAll());
    this.closeButton = button(t("showcase.close"), () => this.close());
    controls.append(this.shareButton, this.hideAllButton, this.closeButton);

    this.element.append(this.stage, controls);
    root.append(this.element);

    // On `document`, so a dialog above (the marker picker, capturing on `window`) handles its
    // keys first and stops them: one Escape closes one layer.
    document.addEventListener("keydown", (event) => {
      if (event.defaultPrevented) return;
      // A key inside another modal dialog (settings, pickers) is that dialog's.
      const target = /** @type {Element | null} */ (event.target);
      const modal = typeof target?.closest === "function" ? target.closest('[aria-modal="true"]') : null;
      if (modal && !this.element.contains(modal)) return;
      if (event.key === "Tab" && this.isModal) {
        event.preventDefault();
        this.closeButton.focus({ preventScroll: true });
      }
      if (event.key === "Escape" && this.isOpen) {
        // Handled: layers below (the character panel) stay open.
        event.preventDefault();
        event.stopPropagation();
        this.close();
      }
    }, true);
  }

  get isOpen() {
    return !this.element.hidden && this.element.classList.contains("is-open");
  }

  /** A private portrait is open: it is modal, the table's keys wait. */
  get isModal() {
    return this.isOpen && !!this.privatePortrait;
  }

  /**
   * Show the server's current showcase, or hide it with null.
   * @param {ShowcaseData | null} showcase
   */
  set(showcase) {
    const previous = this.current;
    this.current = showcase;
    if (!showcase) {
      if (!this.privatePortrait) this._hide();
      return;
    }
    if (showcase.key === this.dismissedKey) return;
    // The same showcase again (a reconnect's state) leaves an open private portrait alone;
    // closing the portrait brings the shared one back.
    if (this.privatePortrait && this.isOpen && previous?.key === showcase.key) return;
    this.privatePortrait = null;
    if (previous && previous.key === showcase.key && this.isOpen && this.shown?.key === showcase.key) return;
    this.dismissedKey = "";
    this.returnFocus = null;
    this._share = null;
    this.shareButton.hidden = true;
    this.hideAllButton.hidden = !this.mayHideAll();
    this.element.removeAttribute("aria-modal");
    this.element.setAttribute("aria-label", showcase.name);
    this._open();
    this._addCard(showcase);
  }

  /** Open one authorized character portrait locally, without sending a table message.
   * `share`, for the GM, shows it to everyone through the table's showcase ("Show to players").
   * @param {{name: string, image_url: string | null}} portrait
   * @param {(() => void) | null} [share]
   */
  openPrivate(portrait, share = null) {
    this._share = share;
    this.shareButton.hidden = !share;
    this.returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const showcase = {
      key: `private-${++this.privateNumber}`,
      kind: /** @type {const} */ ("character"),
      ...portrait,
    };
    this.privatePortrait = showcase;
    this.hideAllButton.hidden = true;
    this.element.setAttribute("aria-modal", "true");
    this.element.setAttribute("aria-label", t("character.viewPortrait", { name: portrait.name }));
    this._open();
    this._addCard(showcase);
    this.closeButton.focus({ preventScroll: true });
  }

  /** The user's access changed: "Hide for everyone" and "Show to everyone" follow it. */
  applyAccess() {
    const manages = this.mayHideAll();
    if (!manages) {
      this._share = null;
      this.shareButton.hidden = true;
    }
    if (this.isOpen && !this.privatePortrait) this.hideAllButton.hidden = !manages;
  }

  /** Close it for this viewer only. */
  close() {
    this._share = null;
    this.shareButton.hidden = true;
    if (this.privatePortrait) {
      this.privatePortrait = null;
      const shared = this.current;
      if (shared && shared.key !== this.dismissedKey) {
        this.hideAllButton.hidden = !this.mayHideAll();
        this.element.removeAttribute("aria-modal");
        this.element.setAttribute("aria-label", shared.name);
        this._open();
        this._addCard(shared);
      } else {
        this._hide();
      }
      this.returnFocus?.focus({ preventScroll: true });
      this.returnFocus = null;
      return;
    }
    if (this.current) this.dismissedKey = this.current.key;
    this._hide();
  }

  _open() {
    if (this.element.hidden) {
      this.element.hidden = false;
      // Start from the closed state so the backdrop fades in too.
      void this.element.offsetWidth;
    }
    this.element.classList.add("is-open");
  }

  _hide() {
    this.shown = null;
    this.element.classList.remove("is-open");
    for (const card of this.stage.children) card.classList.remove("is-visible");
    window.clearTimeout(this._hideTimer);
    this._hideTimer = window.setTimeout(() => {
      if (this.element.classList.contains("is-open")) return;
      this.element.hidden = true;
      this.stage.replaceChildren();
    }, FADE_MS);
  }

  /**
   * Fade a new card in over the old ones, which fade out and are removed.
   * @param {ShowcaseData} showcase
   */
  async _addCard(showcase) {
    this.shown = showcase;
    const card = document.createElement("figure");
    card.className = "table-showcase__card";
    card.dataset.key = showcase.key;
    if (showcase.image_url) {
      const img = document.createElement("img");
      img.className = "table-showcase__image";
      img.alt = showcase.name;
      img.src = showcase.image_url;
      card.append(img);
    } else {
      const sigil = document.createElement("div");
      sigil.className = "table-showcase__sigil";
      sigil.setAttribute("aria-hidden", "true");
      sigil.textContent = (showcase.name || "?").trim().charAt(0).toUpperCase() || "?";
      card.append(sigil);
    }
    const caption = document.createElement("figcaption");
    caption.className = "table-showcase__name";
    caption.textContent = showcase.name;
    card.append(caption);
    card.dataset.kind = showcase.kind;
    this.stage.append(card);

    // Fade in once the image is decoded, so it never pops in half loaded.
    const img = card.querySelector("img");
    if (img) await img.decode().catch(() => {});
    if (this.shown?.key !== showcase.key || !card.isConnected) return;
    void card.offsetWidth;
    card.classList.add("is-visible");
    for (const old of [...this.stage.children]) {
      if (old === card) continue;
      old.classList.remove("is-visible");
      window.setTimeout(() => old.remove(), FADE_MS);
    }
  }
}

/**
 * @param {string} label
 * @param {() => void} onClick
 */
function button(label, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = "table-showcase__button";
  element.textContent = label;
  element.addEventListener("click", onClick);
  return element;
}
