// @ts-check
import { t } from "../i18n.js";

/**
 * The preview bar's spoiler switch (`button[data-preview-spoilers]` in `preview.html`). Off, the
 * default on every page load, the game master's content is sealed: silhouettes instead of hidden
 * objects, sealed pins instead of GM info, fog of war opaque. On, the table shows as its game
 * master sees it. Nothing is stored: a preview opens without spoilers every time.
 *
 * The seal has two halves that change together: what the client may show
 * (`Access.setSealed`: fog, GM info, the GM search) and which objects it has
 * (`PreviewSync.setSpoilers`). Revealing opens the seal first, so the real objects arrive on a
 * table that shows them; sealing takes them away first, and then closes what still shows hidden
 * content: a hidden token's open portrait (the GM info card goes with the seal,
 * `GmInfos.applyAccess`). A visible token's portrait stays open.
 *
 * The silhouettes themselves say nothing to a screen reader (`VeilObject`); the hint, which
 * describes the switch while spoilers are off, starts with how many there are. A table without
 * anything hidden has no switch and no hint.
 */
export class SpoilerSwitch {
  /**
   * @param {{button: HTMLElement | null, hint?: HTMLElement | null,
   *   access: {setSealed(sealed: boolean): void},
   *   sync: {setSpoilers(spoilers: boolean): void, secretCount: number, showsSecretPortrait: boolean},
   *   showcase?: {isModal: boolean, close(): void} | null}} options  `button`: the switch, with
   *   its labels in `data-label-show` and `data-label-hide` and its text in
   *   `[data-preview-spoilers-label]`; `showcase`: the table's portrait viewer;
   *   `hint`: the line that says what the silhouettes are, shown while there are any; its
   *   `[data-preview-count]` gets their number
   */
  constructor({ button, hint = null, access, sync, showcase = null }) {
    this.button = button;
    this.hint = hint;
    this.access = access;
    this.sync = sync;
    this.showcase = showcase;
    this.spoilers = false;
    this.available = sync.secretCount > 0;
    access.setSealed(true);
    button?.addEventListener("click", () => this.set(!this.spoilers));
    const count = hint?.querySelector("[data-preview-count]");
    if (count) count.textContent = t("preview.hiddenCount", { count: sync.secretCount });
    this._show();
  }

  /** @param {boolean} spoilers */
  set(spoilers) {
    if (!this.available || spoilers === this.spoilers) return;
    this.spoilers = spoilers;
    if (spoilers) {
      this.access.setSealed(false);
      this.sync.setSpoilers(true);
    } else {
      this.sync.setSpoilers(false);
      this.access.setSealed(true);
      // The portrait asked for last is the one that is open, if one is.
      if (this.showcase?.isModal && this.sync.showsSecretPortrait) this.showcase.close();
    }
    this._show();
  }

  _show() {
    const { button, hint, spoilers } = this;
    if (button) {
      button.hidden = !this.available;
      button.setAttribute("aria-pressed", String(spoilers));
      const label = (spoilers ? button.dataset.labelHide : button.dataset.labelShow) || "";
      const text = button.querySelector("[data-preview-spoilers-label]");
      if (text) text.textContent = label;
    }
    if (hint) hint.hidden = !this.available || spoilers;
    // The hint describes the switch only while it is true.
    if (button && hint?.id) {
      if (hint.hidden) button.removeAttribute("aria-describedby");
      else button.setAttribute("aria-describedby", hint.id);
    }
  }
}
