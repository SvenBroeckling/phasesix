// @ts-check
import { t } from "./i18n.js";
import { automaticColor, userColor } from "./userColors.js";

/** @typedef {import("./types.js").Person} Person */

/** Most dots in the row; the rest are counted ("+3"). Phones show fewer. */
const MAX_DOTS = 8;
const MAX_DOTS_PHONE = 4;
const PHONE_QUERY = "(max-width: 576px)";
/** Latency bands, like the server's `presence.RTT_BANDS`: good below the first, fair below the second. */
const RTT_BANDS = [150, 400];

/**
 * A person's latency band.
 * @param {number | null} rtt
 * @returns {"good" | "fair" | "poor" | null}
 */
export function quality(rtt) {
  if (rtt === null || rtt === undefined) return null;
  return rtt < RTT_BANDS[0] ? "good" : rtt < RTT_BANDS[1] ? "fair" : "poor";
}

/**
 * Who is at the table, in the HUD bar next to the connection status: one small dot per person
 * in their colour (GM, players, viewers; visitors without an account in grey). Hovering, focusing or tapping it opens a list with name, role and latency.
 * The list comes from the server (`state.presence`, `presence`); it is hidden while there is
 * none (offline, or the connection is lost).
 */
export class PresenceDots {
  /** @param {HTMLElement} root  element the list is positioned in */
  constructor(root) {
    this.root = root;
    /** @type {Person[]} */
    this.people = [];
    /** The local socket's `key`, marked "(you)". */
    this.me = "";
    /** Keys shown last, so only newcomers fade in. */
    /** @type {Set<string>} */
    this._shown = new Set();

    this.button = document.createElement("button");
    this.button.type = "button";
    this.button.className = "table-hud__presence";
    this.button.hidden = true;
    // A disclosure: the button shows and hides the list.
    this.button.setAttribute("aria-expanded", "false");
    this.button.setAttribute("aria-controls", "table-presence");

    this.element = document.createElement("div");
    this.element.className = "table-menu table-presence";
    this.element.id = "table-presence";
    this.element.hidden = true;
    const title = document.createElement("div");
    title.className = "table-presence__title";
    title.textContent = t("presence.title");
    this.list = document.createElement("ul");
    this.list.className = "table-presence__list";
    this.element.append(title, this.list);
    root.append(this.element);

    // Mouse: open on hover, close on leaving (unless it was opened by a click).
    this._pinned = false;
    this.button.addEventListener("click", () => {
      if (this.isOpen && this._pinned) this.close();
      else {
        this._pinned = true;
        this.open();
      }
    });
    this.button.addEventListener("pointerenter", (event) => {
      if (event.pointerType === "mouse") this.open();
    });
    this.button.addEventListener("pointerleave", (event) => {
      if (event.pointerType === "mouse" && !this._pinned) this.close();
    });
    this.button.addEventListener("focus", () => {
      if (this.button.matches(":focus-visible")) this.open();
    });
    this.button.addEventListener("blur", () => {
      if (!this._pinned) this.close();
    });
    this._onOutside = (/** @type {Event} */ event) => {
      const target = /** @type {Node} */ (event.target);
      if (!this.element.contains(target) && !this.button.contains(target)) this.close();
    };
    this._onKey = (/** @type {KeyboardEvent} */ event) => {
      if (event.key !== "Escape") return;
      // The list's Escape: nothing on the table behind it closes too.
      event.preventDefault();
      event.stopPropagation();
      this.close();
      this.button.focus({ preventScroll: true });
    };
    this._onClose = () => this.close();
    this._phone = typeof window.matchMedia === "function" ? window.matchMedia(PHONE_QUERY) : null;
    this._phone?.addEventListener("change", () => this._render());
  }

  /**
   * Show who is at the table.
   * @param {Person[] | null | undefined} people  null: nobody known (offline, disconnected)
   * @param {string} [me]  the local socket's key
   */
  set(people, me = this.me) {
    this.people = Array.isArray(people) ? people : [];
    this.me = me;
    this._render();
  }

  /** Repaint the colours (a member chose a new one). */
  refresh() {
    this._render();
  }

  get isOpen() {
    return !this.element.hidden;
  }

  open() {
    if (this.isOpen || !this.people.length) return;
    this.element.hidden = false;
    this.button.setAttribute("aria-expanded", "true");
    this.button.classList.add("is-active");
    this._position();
    window.addEventListener("pointerdown", this._onOutside, true);
    window.addEventListener("keydown", this._onKey, true);
    window.addEventListener("resize", this._onClose);
  }

  close() {
    this._pinned = false;
    if (!this.isOpen) return;
    this.element.hidden = true;
    this.button.setAttribute("aria-expanded", "false");
    this.button.classList.remove("is-active");
    window.removeEventListener("pointerdown", this._onOutside, true);
    window.removeEventListener("keydown", this._onKey, true);
    window.removeEventListener("resize", this._onClose);
  }

  /**
   * A person's colour: the one they chose, else the automatic one; visitors are grey. The GM's and
   * the players' is the one of the table's `looks`, which follow every change (also back to the
   * automatic colour); a viewer is no member of the looks, the server sends theirs with the person.
   * @param {Person} person
   */
  color(person) {
    if (person.user_id === null) return "var(--table-muted)";
    if (person.role !== "viewer") return userColor(person.user_id);
    return person.color || automaticColor(person.user_id);
  }

  _render() {
    const people = this.people;
    this.button.hidden = !people.length;
    if (!people.length) {
      this.close();
      this._shown.clear();
      return;
    }
    const max = this._phone?.matches ? MAX_DOTS_PHONE : MAX_DOTS;
    // With one more than fits, the last dot would only become "+1": show it instead.
    const visible = people.length > max ? people.slice(0, max - 1) : people;
    const dots = visible.map((person) => {
      const dot = document.createElement("span");
      dot.className = "table-presence__dot";
      dot.style.setProperty("--presence-color", this.color(person));
      if (!this._shown.has(person.key)) dot.classList.add("is-new");
      return dot;
    });
    if (visible.length < people.length) {
      const more = document.createElement("span");
      more.className = "table-presence__more";
      more.textContent = `+${people.length - visible.length}`;
      dots.push(more);
    }
    this.button.replaceChildren(...dots);
    const label = t("presence.count", { count: people.length });
    this.button.title = label;
    this.button.setAttribute("aria-label", label);
    this._shown = new Set(people.map((person) => person.key));
    this.list.replaceChildren(...people.map((person) => this._row(person)));
    if (this.isOpen) this._position();
  }

  /** @param {Person} person */
  _row(person) {
    const row = document.createElement("li");
    row.className = "table-presence__row";
    const dot = document.createElement("span");
    dot.className = "table-presence__dot";
    dot.style.setProperty("--presence-color", this.color(person));
    const name = document.createElement("span");
    name.className = "table-presence__name";
    name.textContent = person.name ?? t("presence.visitor");
    if (person.key === this.me) {
      const you = document.createElement("span");
      you.className = "table-presence__you";
      you.textContent = ` ${t("presence.you")}`;
      name.append(you);
    }
    if (person.count > 1) {
      const tabs = document.createElement("span");
      tabs.className = "table-presence__tabs";
      tabs.textContent = ` ×${person.count}`;
      tabs.title = t("presence.tabs", { count: person.count });
      name.append(tabs);
    }
    const role = document.createElement("span");
    role.className = "table-presence__role";
    role.textContent = t(/** @type {import("./i18n.js").LabelKey} */ (`presence.role.${person.role}`));
    const latency = document.createElement("span");
    latency.className = "table-presence__latency";
    const band = quality(person.rtt);
    if (band) {
      latency.dataset.quality = band;
      latency.textContent = t("presence.ms", { ms: person.rtt ?? 0 });
      latency.title = t(/** @type {import("./i18n.js").LabelKey} */ (`presence.quality.${band}`));
    } else {
      latency.textContent = t("presence.measuring");
    }
    row.append(dot, name, role, latency);
    return row;
  }

  /** Above the button, right-aligned with it, kept inside the root element (like the Add menu). */
  _position() {
    const rootRect = this.root.getBoundingClientRect();
    const anchor = this.button.getBoundingClientRect();
    const { width, height } = this.element.getBoundingClientRect();
    const margin = 8;
    let left = anchor.right - rootRect.left - width;
    let top = anchor.top - rootRect.top - height - 6;
    if (top < margin) top = anchor.bottom - rootRect.top + 6;
    left = Math.max(margin, Math.min(left, rootRect.width - width - margin));
    top = Math.max(margin, Math.min(top, rootRect.height - height - margin));
    this.element.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  }
}
