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
 * On any other table, and for anyone but its GM, it does nothing and shows nothing.
 */
export class MasterLock {
  /** @param {{root: HTMLElement, access: Access}} options */
  constructor({ root, access }) {
    this.access = access;
    /** Whether this is a master table whose GM the user is (`begin`). */
    this.active = false;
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
    root.append(this.element);
    access.on("change", () => this.render());
    this.render();
  }

  /**
   * The table's first state arrived: its GM starts a master table locked. Later states (a
   * reconnect) leave the lock as the user set it.
   * @param {{master?: boolean}} table
   */
  begin(table) {
    this.active = !!table.master && this.access.isGm;
    if (this.active) this.access.setLocked(true);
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
    const shown = this.active && this.access.isGm;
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
