// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";

/**
 * The modal shown when the user may not see the table (`me.role === "denied"` in the page
 * config, or the socket closed with 4403): why, a "Log in" button for anonymous users and the way
 * back to the campaign. It cannot be dismissed; nothing behind it works.
 */
export class AccessDialog {
  /**
   * @param {HTMLElement} root
   * @param {{loginUrl?: string | null, backUrl?: string | null}} options  `loginUrl` only for
   *   anonymous users (with `?next=` back here)
   */
  constructor(root, { loginUrl = null, backUrl = null }) {
    this.backdrop = document.createElement("div");
    this.backdrop.className = "table-access";
    this.backdrop.hidden = true;

    const dialog = document.createElement("div");
    dialog.className = "table-panel table-access__dialog";
    dialog.setAttribute("role", "alertdialog");
    dialog.setAttribute("aria-modal", "true");

    const sigil = document.createElement("div");
    sigil.className = "table-access__sigil";
    sigil.setAttribute("aria-hidden", "true");
    sigil.append(icon("lock"));

    const title = document.createElement("h2");
    title.className = "table-panel__title table-access__title";
    title.id = "table-access-title";
    title.textContent = t("access.title");
    dialog.setAttribute("aria-labelledby", title.id);

    const text = document.createElement("p");
    text.className = "table-access__text";
    text.id = "table-access-text";
    text.textContent = t(loginUrl ? "access.anonymous" : "access.member");
    dialog.setAttribute("aria-describedby", text.id);

    const actions = document.createElement("div");
    actions.className = "table-access__actions";
    if (loginUrl) actions.append(link(t("access.login"), loginUrl, "table-access__login"));
    if (backUrl) actions.append(link(t("access.back"), backUrl, "table-access__back"));

    dialog.append(sigil, title, text, actions);
    this.backdrop.append(dialog);
    root.append(this.backdrop);
    /** The first action, focused on open. */
    this.focusTarget = /** @type {HTMLElement | null} */ (actions.firstElementChild);
    // Keep the keyboard inside the dialog: there is nothing else to use.
    dialog.addEventListener("keydown", (event) => {
      if (event.key !== "Tab") return;
      const links = [...actions.querySelectorAll("a")];
      if (links.length < 2) {
        event.preventDefault();
        return;
      }
      const index = links.indexOf(/** @type {HTMLAnchorElement} */ (document.activeElement));
      const next = links[(index + (event.shiftKey ? -1 : 1) + links.length) % links.length];
      event.preventDefault();
      next.focus();
    });
  }

  get isOpen() {
    return !this.backdrop.hidden;
  }

  open() {
    if (this.isOpen) return;
    this.backdrop.hidden = false;
    this.focusTarget?.focus({ preventScroll: true });
  }
}

/**
 * @param {string} label
 * @param {string} href
 * @param {string} className
 */
function link(label, href, className) {
  const element = document.createElement("a");
  element.className = `table-panel__button ${className}`;
  element.href = href;
  element.textContent = label;
  return element;
}
