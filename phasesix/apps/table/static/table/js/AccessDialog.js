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

    const { panel: dialog, actions } = noticePanel("table-access", {
      panel: "dialog",
      role: "alertdialog",
      title: t("access.title"),
      text: t(loginUrl ? "access.anonymous" : "access.member"),
    });
    dialog.setAttribute("aria-modal", "true");
    if (loginUrl) actions.append(link(t("access.login"), loginUrl, "table-access__login"));
    if (backUrl) actions.append(link(t("access.back"), backUrl, "table-access__back"));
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
 * A panel that tells the user something about their access: a sigil, a title, a text and room
 * for actions, labelled and described by its own title and text. The access dialog and the
 * master table's lock card (`MasterLock`) share it; `block` is each one's CSS block.
 * @param {string} block  e.g. "table-access": the parts are `<block>__sigil`, `__title`, ...
 * @param {{panel: string, role: string, title: string, text: string,
 *   sigil?: import("./objects/icons.js").IconName}} options  `panel`: the panel's own element
 *   name in the block
 * @returns {{panel: HTMLElement, actions: HTMLElement}}
 */
export function noticePanel(block, { panel: name, role, title: heading, text: body, sigil: sigilIcon = "lock" }) {
  const panel = document.createElement("div");
  panel.className = `table-panel ${block}__${name}`;
  panel.setAttribute("role", role);

  const sigil = document.createElement("div");
  sigil.className = `${block}__sigil`;
  sigil.setAttribute("aria-hidden", "true");
  sigil.append(icon(sigilIcon));

  const title = document.createElement("h2");
  title.className = `table-panel__title ${block}__title`;
  title.id = `${block}-title`;
  title.textContent = heading;
  panel.setAttribute("aria-labelledby", title.id);

  const text = document.createElement("p");
  text.className = `${block}__text`;
  text.id = `${block}-text`;
  text.textContent = body;
  panel.setAttribute("aria-describedby", text.id);

  const actions = document.createElement("div");
  actions.className = `${block}__actions`;

  panel.append(sigil, title, text, actions);
  return { panel, actions };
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
