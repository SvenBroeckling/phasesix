// @ts-check
import { parseInitiative } from "./CombatTracker.js";
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { readBorder } from "./objects/token.js";

/** @typedef {import("./CombatTracker.js").CombatTracker} CombatTracker */
/** @typedef {import("./types.js").ObjectData} ObjectData */

const LEAVE_MS = 220;
const ROW_LEAVE_MS = 200;
/** A roll the server never answered (e.g. refused) frees its button again after this. */
const ROLL_TIMEOUT_MS = 8000;

/**
 * @typedef {Object} Row
 * @property {HTMLElement} element
 * @property {HTMLElement} portrait
 * @property {HTMLElement} name
 * @property {HTMLButtonElement} roll
 * @property {HTMLFormElement} entry  the manual entry, for campaigns that roll real dice
 * @property {HTMLInputElement} input
 */

/**
 * A player's call to roll initiative: a toast at the bottom left, listing the player's tokens
 * that joined the combat without an initiative, with a dice button each (rolling like the
 * tracker's button) or, when the campaign rolls real dice, a field for the result.
 *
 * It never blocks the table. A token is offered once per combat (also right after loading the
 * page while it still waits); its row leaves once its initiative is in, the token leaves the
 * combat or the combat ends. The close button puts the prompt away for the tokens it shows.
 * The GM uses the tracker and never gets it.
 */
export class InitiativePrompt {
  /** @param {{root: HTMLElement, tracker: CombatTracker}} options */
  constructor({ root, tracker }) {
    this.tracker = tracker;
    this.store = tracker.store;
    /** Tokens offered in the current combat; none is offered twice. */
    /** @type {Set<string>} */
    this.offered = new Set();
    /** Tokens the prompt shows, in the order they joined. */
    /** @type {Map<string, Row>} */
    this.rows = new Map();
    /** Tokens whose roll was sent and not answered yet. */
    /** @type {Set<string>} */
    this.rolling = new Set();
    this._reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)");

    this.element = document.createElement("section");
    this.element.className = "table-initiative";
    this.element.setAttribute("aria-label", t("initiative.title"));
    this.element.hidden = true;

    const head = div("table-initiative__head");
    const die = div("table-initiative__die");
    die.setAttribute("aria-hidden", "true");
    die.innerHTML = D20_SVG;
    const title = document.createElement("h2");
    title.className = "table-initiative__title";
    title.textContent = t("initiative.title");
    const close = button("table-initiative__close", "×", t("initiative.close"), () => this.dismiss());
    head.append(die, title, close);

    this.hint = div("table-initiative__hint");
    this.hint.textContent = t("combat.manual");
    this.list = div("table-initiative__rows");
    this.list.setAttribute("role", "list");
    this.rollAll = button("table-initiative__all", "", t("initiative.rollAll"), () => this._roll([...this.rows.keys()]));
    const allText = document.createElement("span");
    allText.textContent = t("initiative.rollAll");
    this.rollAll.append(icon("dice"), allText);

    // Announced to screen readers when it appears; the rows stay quiet after that.
    this.live = div("table-initiative__live");
    this.live.setAttribute("role", "status");

    this.element.append(head, this.hint, this.list, this.rollAll, this.live);
    root.append(this.element);

    tracker.on("render", () => this.update());
    tracker.on("manual", () => {
      this.rolling.clear();
      this.update();
      this._focusEntry();
    });
  }

  /** Follow the tracker's latest snapshot. */
  update() {
    const combat = this.tracker.combat;
    const access = this.store.access;
    if (!combat) this.offered.clear();
    /** @type {string[]} */
    const waiting = [];
    if (combat && !access.isGm) {
      for (const entry of combat.combatants) {
        const token = this.store.get(entry.token_id);
        if (!entry.rolled && token?.kind === "token" && access.mayControl(token.data)) waiting.push(entry.token_id);
      }
    }
    const still = new Set(waiting);
    for (const id of [...this.rows.keys()]) {
      if (!still.has(id)) this._removeRow(id);
    }
    for (const id of [...this.rolling]) {
      if (!still.has(id)) this.rolling.delete(id);
    }
    let added = false;
    for (const id of waiting) {
      if (this.offered.has(id)) continue;
      this.offered.add(id);
      const row = this._buildRow(id);
      this.rows.set(id, row);
      this.list.append(row.element);
      added = true;
    }
    for (const [id, row] of this.rows) this._updateRow(id, row);

    const manual = this.tracker.manualMode;
    this.hint.hidden = !manual;
    this.rollAll.hidden = manual || this.rows.size < 2;
    this.rollAll.disabled = [...this.rows.keys()].every((id) => this.rolling.has(id));
    this.element.classList.toggle("is-manual", manual);
    if (this.rows.size) this._show(added);
    else this._hide();
  }

  /** Put the prompt away; its tokens are not offered again in this combat. */
  dismiss() {
    for (const id of [...this.rows.keys()]) this._removeRow(id, false);
    this._hide();
  }

  /**
   * Roll for these tokens, as the tracker's dice button does.
   * @param {string[]} tokenIds
   */
  _roll(tokenIds) {
    const ids = tokenIds.filter((id) => this.rows.has(id) && !this.rolling.has(id));
    if (!ids.length) return;
    if (this.tracker.manualMode) {
      this._focusEntry(ids[0]);
      return;
    }
    for (const id of ids) this.rolling.add(id);
    this.tracker.send({ type: "combat.roll", token_ids: ids });
    this.update();
    window.setTimeout(() => {
      if (!ids.some((id) => this.rolling.delete(id))) return;
      this.update();
    }, ROLL_TIMEOUT_MS);
  }

  /** @param {string} [tokenId]  the first row's field when not given */
  _focusEntry(tokenId) {
    const row = tokenId ? this.rows.get(tokenId) : this.rows.values().next().value;
    if (!row || this.element.hidden || row.entry.hidden) return;
    row.input.focus({ preventScroll: true });
  }

  /** @param {boolean} added  a token was just offered */
  _show(added) {
    const element = this.element;
    if (!element.hidden && !element.classList.contains("is-leaving")) {
      if (added) this._announce();
      return;
    }
    element.getAnimations().forEach((animation) => animation.cancel());
    element.classList.remove("is-leaving");
    element.hidden = false;
    // Restart the entrance animation, which CSS plays whenever the prompt appears.
    element.classList.remove("is-entering");
    void element.offsetWidth;
    element.classList.add("is-entering");
    this._announce();
  }

  _announce() {
    const names = [...this.rows.keys()].map((id) => this.store.get(id)?.data.name || "").filter(Boolean);
    this.live.textContent = names.length ? `${t("initiative.title")}: ${names.join(", ")}` : t("initiative.title");
  }

  _hide() {
    const element = this.element;
    if (element.hidden || element.classList.contains("is-leaving")) return;
    this.live.textContent = "";
    if (this._reducedMotion?.matches || !element.isConnected) {
      element.hidden = true;
      return;
    }
    element.classList.add("is-leaving");
    element
      .animate(
        [
          { opacity: 1, transform: "none" },
          { opacity: 0, transform: "translateY(12px) scale(0.96)" },
        ],
        { duration: LEAVE_MS, easing: "cubic-bezier(0.5, 0, 0.8, 0.4)" },
      )
      .finished.then(() => {
        if (!element.classList.contains("is-leaving")) return;
        element.classList.remove("is-leaving");
        element.hidden = true;
      })
      .catch(() => {});
  }

  /** @param {string} tokenId */
  _buildRow(tokenId) {
    const element = div("table-initiative__row");
    element.setAttribute("role", "listitem");
    const portrait = div("table-initiative__portrait");
    portrait.setAttribute("aria-hidden", "true");
    const name = div("table-initiative__name");
    const roll = button("table-initiative__roll", "", t("combat.roll"), () => this._roll([tokenId]));
    const rollText = document.createElement("span");
    rollText.textContent = t("initiative.roll");
    roll.append(icon("dice"), rollText);

    const entry = document.createElement("form");
    entry.className = "table-initiative__entry";
    entry.noValidate = true;
    const input = document.createElement("input");
    input.type = "number";
    input.inputMode = "numeric";
    input.step = "1";
    input.required = true;
    input.setAttribute("aria-label", t("combat.initiative"));
    input.addEventListener("input", () => input.classList.remove("is-invalid"));
    const submit = document.createElement("button");
    submit.type = "submit";
    submit.className = "table-initiative__submit";
    submit.textContent = "✓";
    submit.title = t("combat.enterInitiative");
    submit.setAttribute("aria-label", t("combat.enterInitiative"));
    entry.append(input, submit);
    entry.addEventListener("submit", (event) => {
      event.preventDefault();
      const value = parseInitiative(input.value);
      if (value === null) {
        input.classList.add("is-invalid");
        input.focus();
        return;
      }
      this.tracker.send({ type: "combat.set_initiative", token_id: tokenId, value });
      this.rolling.add(tokenId);
      this.update();
      const next = [...this.rows.keys()].find((id) => !this.rolling.has(id));
      if (next) this._focusEntry(next);
    });

    element.append(portrait, name, roll, entry);
    return { element, portrait, name, roll, entry, input };
  }

  /**
   * @param {string} tokenId
   * @param {Row} row
   */
  _updateRow(tokenId, row) {
    const token = /** @type {ObjectData} */ (this.store.get(tokenId)?.data);
    const name = token.name || "";
    row.name.textContent = name;
    row.element.style.setProperty("--token-color", readBorder(token.data).color);
    const url = token.url;
    let img = row.portrait.querySelector("img");
    if (url) {
      row.portrait.textContent = "";
      if (!img) {
        img = document.createElement("img");
        img.alt = "";
        img.draggable = false;
        img.decoding = "async";
      }
      if (img.getAttribute("src") !== url) img.src = url;
      row.portrait.append(img);
    } else {
      img?.remove();
      row.portrait.textContent = initials(name);
    }
    const manual = this.tracker.manualMode;
    const busy = this.rolling.has(tokenId);
    row.element.classList.toggle("is-rolling", busy);
    row.roll.hidden = manual;
    row.roll.disabled = busy;
    row.roll.setAttribute("aria-label", `${t("combat.roll")}: ${name}`);
    row.entry.hidden = !manual;
    row.input.disabled = busy;
  }

  /**
   * @param {string} tokenId
   * @param {boolean} [animate]
   */
  _removeRow(tokenId, animate = true) {
    const row = this.rows.get(tokenId);
    if (!row) return;
    this.rows.delete(tokenId);
    this.rolling.delete(tokenId);
    const element = row.element;
    // The last row leaves with the whole prompt.
    if (!animate || !this.rows.size || this._reducedMotion?.matches || this.element.hidden) {
      element.remove();
      return;
    }
    element.style.height = `${element.offsetHeight}px`;
    element
      .animate(
        [
          { opacity: 1, transform: "none", height: `${element.offsetHeight}px` },
          { opacity: 0, transform: "translateX(-16px)", height: "0px", marginTop: "-6px" },
        ],
        { duration: ROW_LEAVE_MS, easing: "ease-in" },
      )
      .finished.catch(() => {})
      .finally(() => element.remove());
  }
}

/** A d20 drawn in lines: the outline, the front face and its edges to the rim. */
const D20_SVG = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" stroke-linecap="round">
<path class="table-initiative__die-face" d="M12 7.6 16.4 15H7.6Z"/>
<path d="M12 2.2 20.5 7.1v9.8L12 21.8 3.5 16.9V7.1Z"/>
<path d="M12 2.2v5.4M3.5 7.1 12 7.6l8.5-.5M3.5 7.1l4.1 7.9M20.5 7.1 16.4 15M3.5 16.9 7.6 15M20.5 16.9 16.4 15M7.6 15 12 21.8l4.4-6.8"/>
</svg>`;

/** @param {string} className */
function div(className) {
  const element = document.createElement("div");
  element.className = className;
  return element;
}

/**
 * @param {string} className
 * @param {string} text
 * @param {string} label
 * @param {() => void} onClick
 */
function button(className, text, label, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = className;
  element.textContent = text;
  element.title = label;
  element.setAttribute("aria-label", label);
  element.addEventListener("click", onClick);
  return element;
}

/** @param {string} name */
function initials(name) {
  const parts = (name || "?").trim().split(/\s+/).filter(Boolean);
  return parts.slice(0, 2).map((part) => part[0].toUpperCase()).join("") || "?";
}
