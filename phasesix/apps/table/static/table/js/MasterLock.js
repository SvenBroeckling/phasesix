// @ts-check
import { noticePanel } from "./AccessDialog.js";
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";

/** @typedef {import("./access.js").Access} Access */

/**
 * A master plot's table starts locked: staff see everything and change nothing until they unlock
 * it, because every change is written to the master plot that campaigns adopt. Locked, a card in
 * the top right corner says so and offers "Unlock editing"; unlocked, a warning pill stays in its
 * place with "Lock again". The lock is the access object's (`Access.setLocked`, which every gate
 * of the table follows); nothing is stored, so each page load starts locked again.
 *
 * The lock holds from the page load on: the page says so (`config.me.locked`, the `locked`
 * option), before the socket's first state arrives, so nothing can be made in between. That
 * state's `table.master` confirms it (`begin`).
 *
 * On any other table, and for anyone but its GM, it does nothing and shows nothing.
 *
 * Its element is the root's first child: in the tab order the card's or pill's button comes
 * before the table and the HUD, wherever the CSS puts it on screen.
 */
export class MasterLock {
  /**
   * @param {{root: HTMLElement, access: Access, locked?: boolean}} options  `locked`: the page
   *   says this is a master table opened by its GM; the table is locked from now on
   */
  constructor({ root, access, locked = false }) {
    this.access = access;
    /** Whether this is a master table whose GM the user is: by the page, then by the state. */
    this.active = locked;
    if (locked) access.setLocked(true);
    /** Card and pill: whichever shows is announced when it takes the other's place. */
    this.element = document.createElement("div");
    this.element.className = "table-masterlock";
    this.element.hidden = true;
    this.element.setAttribute("aria-live", "polite");

    const { panel, actions } = noticePanel("table-masterlock", {
      panel: "card",
      role: "region",
      title: t("masterlock.title"),
      text: t("masterlock.text"),
    });
    this.card = panel;
    this.unlockButton = button(t("masterlock.unlock"), "table-masterlock__unlock", () => this.setLocked(false));
    actions.append(this.unlockButton);

    this.pill = document.createElement("div");
    this.pill.className = "table-masterlock__pill";
    this.pill.setAttribute("role", "group");
    const label = document.createElement("span");
    label.className = "table-masterlock__label";
    label.id = "table-masterlock-label";
    label.textContent = t("masterlock.editing");
    this.pill.setAttribute("aria-labelledby", label.id);
    this.lockButton = button(t("masterlock.lock"), "table-masterlock__lock", () => this.setLocked(true));
    this.pill.append(icon("unlock"), label, this.lockButton);

    this.element.append(this.card, this.pill);
    root.prepend(this.element);
    access.on("change", () => this.render());
    this.render();
  }

  /**
   * The table's first state arrived and says whether this is a master table and the user its GM.
   * It confirms the lock the page set. Should the two disagree, the state wins: a master table
   * the page did not announce is locked now, and a lock for anything else is lifted. Later states
   * (a reconnect) leave the lock as the user set it.
   * @param {{master?: boolean}} table
   */
  begin(table) {
    const master = !!table.master && this.access.isGm;
    if (master !== this.active) {
      this.active = master;
      this.access.setLocked(master);
    }
    this.render();
  }

  /**
   * Lock or unlock the master table. The keyboard stays where it was: on the button that takes
   * the pressed one's place.
   * @param {boolean} locked
   */
  setLocked(locked) {
    if (!this.active) return;
    const focused = this.element.contains(document.activeElement);
    this.access.setLocked(locked);
    this.render();
    if (focused) (locked ? this.unlockButton : this.lockButton).focus({ preventScroll: true });
  }

  /** Show the card while locked, the pill while unlocked, nothing off a master table. */
  render() {
    const shown = this.active;
    const locked = this.access.locked;
    this.element.hidden = !shown;
    this.card.hidden = !shown || !locked;
    this.pill.hidden = !shown || locked;
    this.element.dataset.state = locked ? "locked" : "unlocked";
  }
}

/**
 * @param {string} label
 * @param {string} className
 * @param {() => void} onClick
 */
function button(label, className, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = `table-panel__button ${className}`;
  element.textContent = label;
  element.addEventListener("click", onClick);
  return element;
}
