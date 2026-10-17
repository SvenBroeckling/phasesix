// @ts-check
import { Emitter } from "./Emitter.js";
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { readBorder, readShape } from "./objects/token.js";

/** @typedef {import("./types.js").Combat} Combat */
/** @typedef {import("./types.js").Combatant} Combatant */
/** @typedef {import("./types.js").CombatRequest} CombatRequest */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").Me} Me */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */

const ENTER_MS = 480;
const LEAVE_MS = 240;
const FLIP_MS = 420;
/** Cards that join together drop in one after another. */
const ENTER_STAGGER_MS = 60;
const MIN_INITIATIVE = -99;
const MAX_INITIATIVE = 999;

/**
 * An initiative typed by hand, or null when it is not a whole number in the allowed range.
 * @param {string} text
 * @returns {number | null}
 */
export function parseInitiative(text) {
  const value = Number(text);
  if (text.trim() === "" || !Number.isInteger(value) || value < MIN_INITIATIVE || value > MAX_INITIATIVE) return null;
  return value;
}

/**
 * Whether the user may roll for, enter the initiative of or remove a token: the rule for moving
 * it, without the lock (the GM any token, a player the visible ones they control).
 * @param {Me} me
 * @param {ObjectData} token
 */
export function mayControl(me, token) {
  if (me.is_gm) return true;
  if (me.role === "viewer") return false;
  return !token.hidden && me.user_id !== null && token.controlled_by.includes(me.user_id);
}

/**
 * @typedef {Object} Card
 * @property {HTMLElement} element
 * @property {HTMLButtonElement} portrait  activates the token (GM, once the order is fixed)
 * @property {HTMLButtonElement} badge  the initiative; enters it by hand where allowed
 * @property {HTMLButtonElement} roll
 * @property {HTMLButtonElement} enter  manual entry while unrolled (hover / focus only)
 * @property {HTMLButtonElement} remove
 * @property {HTMLElement} name
 */

/**
 * The turn order at the top centre while a combat runs (and nothing at all otherwise): one card
 * per combatant with the token's portrait, its initiative or a dice button, the round and the
 * controls of the GM or of the player whose turn it is. Cards drop in when tokens join, leave
 * upwards, and slide into place (FLIP) when the order changes.
 *
 * Emits `render` after every render (snapshots and token changes) and `manual` when the server
 * asked for initiative by hand, so the player's initiative prompt can follow along.
 * @extends {Emitter<{render: Combat | null, manual: void}>}
 */
export class CombatTracker extends Emitter {
  /**
   * @param {{root: HTMLElement, store: ObjectStore, send: (request: CombatRequest) => void,
   *   onChange: (combat: Combat | null) => void}} options  `onChange`: after every snapshot
   */
  constructor({ root, store, send, onChange }) {
    super();
    this.root = root;
    this.store = store;
    this.send = send;
    this.onChange = onChange;
    /** @type {Combat | null} */
    this.combat = null;
    /** @type {Map<string, Card>} */
    this.cards = new Map();
    /** Tokens of the last roll request, entered by hand when the server answers `combat.manual`. */
    /** @type {string[]} */
    this.pending = [];
    /** The campaign rolls with real dice: dice buttons open the manual entry at once. */
    this.manualMode = false;
    /** @type {string | null} */
    this._lastActive = null;
    this._frame = 0;
    this._reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)");

    this.element = document.createElement("section");
    this.element.className = "table-combat";
    this.element.setAttribute("aria-label", t("combat.initiative"));
    this.element.hidden = true;

    const status = div("table-combat__status");
    this.prev = button("table-combat__step", "◀", t("combat.prev"), () => this.send({ type: "combat.prev" }));
    this.next = button("table-combat__step", "▶", t("combat.next"), () => this.send({ type: "combat.next" }));
    this.round = div("table-combat__round");
    this.round.setAttribute("aria-live", "polite");
    this.roundLabel = document.createElement("span");
    this.roundLabel.className = "table-combat__round-label";
    this.roundNumber = document.createElement("span");
    this.roundNumber.className = "table-combat__round-number";
    this.round.append(this.roundLabel, this.roundNumber);
    status.append(this.prev, this.round, this.next);

    this.list = div("table-combat__cards");
    this.list.setAttribute("role", "list");

    const actions = div("table-combat__actions");
    this.gmTurn = div("table-combat__turn table-combat__turn--gm");
    this.gmTurn.textContent = t("combat.gmTurn");
    this.yourTurn = div("table-combat__turn");
    this.yourTurn.textContent = t("combat.yourTurn");
    this.done = button("table-combat__done", t("combat.done"), t("combat.done"), () => this.send({ type: "combat.next" }));
    this.rollNpcs = button("table-combat__action", "", t("combat.rollNpcs"), () => this._rollNpcs());
    const rollNpcsText = document.createElement("span");
    rollNpcsText.textContent = t("combat.rollNpcs");
    this.rollNpcs.append(icon("dice"), rollNpcsText);
    this.begin = button("table-combat__action", t("combat.begin"), t("combat.begin"), () => this.send({ type: "combat.begin" }));
    this.end = button("table-combat__end", "×", t("combat.end"), () => this.send({ type: "combat.end" }));
    actions.append(this.gmTurn, this.yourTurn, this.done, this.rollNpcs, this.begin, this.end);

    this.entryHint = div("table-combat__entry-hint");
    this.entryName = div("table-combat__entry-name");
    this.entryInput = document.createElement("input");
    /** The token the manual entry is open for. */
    /** @type {string | null} */
    this.entryToken = null;
    this.entry = this._buildEntry();
    this.element.append(status, this.list, actions, this.entry);
    root.append(this.element);

    this._onOutside = (/** @type {Event} */ event) => {
      const target = /** @type {Node} */ (event.target);
      if (!this.entry.contains(target) && !(target instanceof Element && target.closest(".table-combat__badge, .table-combat__roll, .table-combat__enter"))) {
        this.closeEntry();
      }
    };
  }

  /**
   * Show a snapshot from the server; null removes the tracker.
   * @param {Combat | null} combat
   */
  set(combat) {
    this.combat = combat;
    // A new combat asks the server again: the GM may have switched dice in between.
    if (!combat) {
      this.pending = [];
      this.manualMode = false;
    }
    this.render();
    this.onChange(combat);
  }

  /** Re-render once per frame, e.g. after a token's name or image changed. */
  refresh() {
    if (this._frame) return;
    this._frame = requestAnimationFrame(() => {
      this._frame = 0;
      this.render();
    });
  }

  /**
   * @param {string} tokenId
   * @returns {Combatant | undefined}
   */
  combatant(tokenId) {
    return this.combat?.combatants.find((entry) => entry.token_id === tokenId);
  }

  /** The token whose turn it is, if the user may see it. */
  get activeToken() {
    const active = this.combat?.active;
    return active && active !== "hidden" ? active : null;
  }

  /**
   * Roll for these tokens (or enter their initiative, when the campaign rolls with real dice).
   * @param {string[]} tokenIds
   */
  roll(tokenIds) {
    const unrolled = tokenIds.filter((id) => this.combatant(id)?.rolled === false);
    if (!unrolled.length) return;
    this.pending = unrolled;
    if (this.manualMode) {
      this.openEntry(unrolled[0]);
      return;
    }
    this.send({ type: "combat.roll", token_ids: unrolled });
  }

  /** The server answered a roll with `combat.manual`: enter the pending rolls by hand. */
  manualNeeded() {
    this.manualMode = true;
    this.emit("manual", undefined);
    const next = this.pending.find((id) => this.combatant(id)?.rolled === false);
    if (next) this.openEntry(next, true);
  }

  /**
   * Open the manual entry under a token's card.
   * @param {string} tokenId
   * @param {boolean} [hint]  explain that the server did not roll
   */
  openEntry(tokenId, hint = this.manualMode) {
    const card = this.cards.get(tokenId);
    const combatant = this.combatant(tokenId);
    if (!card || !combatant) return;
    this.entryToken = tokenId;
    this.entryHint.hidden = !hint;
    this.entryName.textContent = this.store.get(tokenId)?.data.name || "";
    this.entryInput.value = combatant.initiative === null ? "" : String(combatant.initiative);
    this.entry.hidden = false;
    this._placeEntry();
    this.entryInput.focus({ preventScroll: true });
    this.entryInput.select();
    window.addEventListener("pointerdown", this._onOutside, true);
  }

  closeEntry() {
    if (this.entry.hidden) return;
    this.entry.hidden = true;
    this.entryToken = null;
    window.removeEventListener("pointerdown", this._onOutside, true);
  }

  render() {
    this._render();
    this.emit("render", this.combat);
  }

  _render() {
    const combat = this.combat;
    const me = this.store.me;
    this.element.hidden = !combat;
    this.root.classList.toggle("has-combat", !!combat);
    if (!combat) {
      this.closeEntry();
      for (const card of this.cards.values()) card.element.remove();
      this.cards.clear();
      this._lastActive = null;
      return;
    }
    const entries = combat.combatants.filter((entry) => this.store.get(entry.token_id)?.kind === "token");
    const animate = !this._reducedMotion?.matches;
    /** @type {Map<string, number>} */
    const first = new Map();
    for (const [id, card] of this.cards) first.set(id, card.element.getBoundingClientRect().left);

    const keep = new Set(entries.map((entry) => entry.token_id));
    for (const [id, card] of this.cards) {
      if (keep.has(id)) continue;
      this.cards.delete(id);
      this._leave(card.element, animate);
      if (this.entryToken === id) this.closeEntry();
    }

    let entering = 0;
    const ordered = entries.map((entry) => {
      let card = this.cards.get(entry.token_id);
      if (!card) {
        card = this._buildCard(entry.token_id);
        this.cards.set(entry.token_id, card);
        if (animate) {
          card.element.animate(
            [
              { transform: "translateY(-130%)", opacity: 0 },
              { transform: "none", opacity: 1 },
            ],
            { duration: ENTER_MS, delay: entering * ENTER_STAGGER_MS, easing: "cubic-bezier(0.2, 1.25, 0.4, 1)", fill: "backwards" },
          );
        }
        entering += 1;
      }
      this._updateCard(card, entry, combat);
      return card.element;
    });
    const current = [...this.list.children].filter((child) => !child.classList.contains("is-leaving"));
    if (ordered.length !== current.length || ordered.some((element, index) => current[index] !== element)) {
      for (const element of ordered) this.list.append(element);
    }

    // FLIP: cards that stayed slide from where they were to their new place.
    if (animate) {
      for (const [id, left] of first) {
        const card = this.cards.get(id);
        if (!card) continue;
        const dx = left - card.element.getBoundingClientRect().left;
        if (Math.abs(dx) < 1) continue;
        card.element.animate([{ transform: `translateX(${dx}px)` }, { transform: "none" }], {
          duration: FLIP_MS,
          easing: "cubic-bezier(0.3, 0.9, 0.3, 1)",
        });
      }
    }

    this._renderControls(combat, me);

    const active = this.activeToken;
    if (active !== this._lastActive) {
      this._lastActive = active;
      const card = active ? this.cards.get(active) : null;
      if (card) this._scrollTo(card.element, animate);
    }
    if (this.entryToken && !this.entry.hidden) this._placeEntry();
  }

  /**
   * @param {Combat} combat
   * @param {Me} me
   */
  _renderControls(combat, me) {
    const gm = me.is_gm;
    this.roundLabel.textContent = combat.started ? t("combat.round") : t("combat.initiative");
    this.roundNumber.textContent = combat.started ? String(combat.round) : "";
    this.roundNumber.hidden = !combat.started;
    this.prev.hidden = this.next.hidden = !(gm && combat.started);
    const activeToken = this.activeToken ? this.store.get(this.activeToken) : null;
    const mine = !gm && !!activeToken && mayControl(me, activeToken.data);
    this.gmTurn.hidden = gm || combat.active !== "hidden";
    this.yourTurn.hidden = this.done.hidden = !mine;
    this.rollNpcs.hidden = !(gm && this._npcsToRoll().length);
    this.begin.hidden = !(gm && !combat.started && combat.combatants.length > 0);
    this.end.hidden = !gm;
    this.element.classList.toggle("is-started", combat.started);
    this.element.classList.toggle("is-empty", this.cards.size === 0);
  }

  /** Unrolled combatants of tokens no player controls: the GM's NPCs and foes. */
  _npcsToRoll() {
    return (this.combat?.combatants || [])
      .filter((entry) => !entry.rolled && (this.store.get(entry.token_id)?.data.controlled_by.length ?? 1) === 0)
      .map((entry) => entry.token_id);
  }

  _rollNpcs() {
    if (this.manualMode) {
      this.roll(this._npcsToRoll());
      return;
    }
    this.pending = this._npcsToRoll();
    this.send({ type: "combat.roll", who: "npcs" });
  }

  /** @param {string} tokenId */
  _buildCard(tokenId) {
    const element = div("table-combat__card");
    element.setAttribute("role", "listitem");
    element.dataset.tokenId = tokenId;
    const portrait = button("table-combat__portrait", "", "", () => this.send({ type: "combat.activate", token_id: tokenId }));
    const badge = button("table-combat__badge", "", t("combat.enterInitiative"), () => this.openEntry(tokenId));
    const roll = button("table-combat__roll", "", t("combat.roll"), () => this.roll([tokenId]));
    roll.append(icon("dice"));
    const enter = button("table-combat__enter", "#", t("combat.enterInitiative"), () => this.openEntry(tokenId));
    const remove = button("table-combat__remove", "×", t("combat.remove"), () =>
      this.send({ type: "combat.remove", token_ids: [tokenId] }),
    );
    const name = div("table-combat__name");
    element.append(portrait, badge, roll, enter, remove, name);
    return { element, portrait, badge, roll, enter, remove, name };
  }

  /**
   * @param {Card} card
   * @param {Combatant} entry
   * @param {Combat} combat
   */
  _updateCard(card, entry, combat) {
    const token = /** @type {import("./objects/TableObject.js").TableObject} */ (this.store.get(entry.token_id)).data;
    const me = this.store.me;
    const control = mayControl(me, token);
    const active = combat.active === entry.token_id;
    const { element } = card;
    element.classList.toggle("is-active", active);
    element.classList.toggle("is-rolled", entry.rolled);
    element.classList.toggle("is-hidden", token.hidden);
    element.classList.toggle("is-mine", !me.is_gm && control);
    if (active) element.setAttribute("aria-current", "true");
    else element.removeAttribute("aria-current");
    element.dataset.shape = readShape(token.data);
    element.style.setProperty("--card-color", readBorder(token.data).color);

    const name = token.name || "";
    card.name.textContent = name;
    element.title = name;
    const portrait = card.portrait;
    portrait.disabled = !(me.is_gm && combat.started);
    portrait.setAttribute("aria-label", name);
    portrait.title = me.is_gm && combat.started ? name : "";
    let img = portrait.querySelector("img");
    if (token.url) {
      portrait.querySelector(".table-combat__sigil")?.remove();
      if (!img) {
        img = document.createElement("img");
        img.alt = "";
        img.draggable = false;
        img.decoding = "async";
        portrait.append(img);
      }
      if (img.getAttribute("src") !== token.url) img.src = token.url;
    } else {
      img?.remove();
      let sigil = portrait.querySelector(".table-combat__sigil");
      if (!sigil) {
        sigil = document.createElement("span");
        sigil.className = "table-combat__sigil";
        portrait.append(sigil);
      }
      sigil.textContent = initials(name);
    }

    card.badge.hidden = !entry.rolled;
    card.badge.textContent = entry.initiative === null ? "" : String(entry.initiative);
    card.badge.disabled = !control;
    card.badge.setAttribute("aria-label", `${t("combat.initiative")} ${card.badge.textContent}`);
    card.roll.hidden = entry.rolled || !control;
    card.enter.hidden = entry.rolled || !control;
    card.remove.hidden = !control;
    element.classList.toggle("is-waiting", !entry.rolled && !control);
  }

  /**
   * Slide a card up and out; the others close the gap at once (they FLIP into it).
   * @param {HTMLElement} element
   * @param {boolean} animate
   */
  _leave(element, animate) {
    if (!animate || !element.isConnected) {
      element.remove();
      return;
    }
    element.classList.add("is-leaving");
    element.style.left = `${element.offsetLeft}px`;
    element.style.top = `${element.offsetTop}px`;
    element
      .animate([{ transform: "none", opacity: 1 }, { transform: "translateY(-110%)", opacity: 0 }], {
        duration: LEAVE_MS,
        easing: "cubic-bezier(0.5, 0, 0.8, 0.4)",
        fill: "forwards",
      })
      .finished.catch(() => {})
      .finally(() => element.remove());
  }

  /**
   * @param {HTMLElement} element
   * @param {boolean} animate
   */
  _scrollTo(element, animate) {
    const list = this.list;
    if (list.scrollWidth <= list.clientWidth) return;
    const left = element.offsetLeft - (list.clientWidth - element.offsetWidth) / 2;
    list.scrollTo({ left, behavior: animate ? "smooth" : "auto" });
  }

  _buildEntry() {
    const form = document.createElement("form");
    form.className = "table-combat__entry";
    form.hidden = true;
    form.noValidate = true;
    this.entryHint.textContent = t("combat.manual");
    const label = document.createElement("label");
    label.className = "table-combat__entry-row";
    const text = document.createElement("span");
    text.textContent = t("combat.initiative");
    this.entryInput.type = "number";
    this.entryInput.inputMode = "numeric";
    this.entryInput.min = String(MIN_INITIATIVE);
    this.entryInput.max = String(MAX_INITIATIVE);
    this.entryInput.step = "1";
    this.entryInput.required = true;
    label.append(text, this.entryInput);
    const submit = document.createElement("button");
    submit.type = "submit";
    submit.className = "table-combat__entry-submit";
    submit.textContent = t("combat.enterInitiative");
    form.append(this.entryHint, this.entryName, label, submit);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const value = parseInitiative(this.entryInput.value);
      const tokenId = this.entryToken;
      if (!tokenId || value === null) {
        this.entryInput.focus();
        this.entryInput.classList.add("is-invalid");
        return;
      }
      this.entryInput.classList.remove("is-invalid");
      this.send({ type: "combat.set_initiative", token_id: tokenId, value });
      this.pending = this.pending.filter((id) => id !== tokenId);
      const next = this.pending.find((id) => this.combatant(id)?.rolled === false);
      if (next) this.openEntry(next);
      else this.closeEntry();
    });
    form.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      this.pending = [];
      this.closeEntry();
    });
    this.entryInput.addEventListener("input", () => this.entryInput.classList.remove("is-invalid"));
    return form;
  }

  /** Under the card it belongs to, inside the screen. */
  _placeEntry() {
    const card = this.entryToken ? this.cards.get(this.entryToken) : null;
    if (!card) {
      this.closeEntry();
      return;
    }
    const box = this.element.getBoundingClientRect();
    const rect = card.element.getBoundingClientRect();
    const width = this.entry.offsetWidth;
    const centre = rect.left + rect.width / 2;
    const left = Math.min(Math.max(8, centre - width / 2), window.innerWidth - width - 8);
    this.entry.style.left = `${left - box.left}px`;
  }
}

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
  if (label) {
    element.title = label;
    element.setAttribute("aria-label", label);
  }
  element.addEventListener("click", onClick);
  return element;
}

/** @param {string} name */
function initials(name) {
  const parts = (name || "?").trim().split(/\s+/).filter(Boolean);
  return parts.slice(0, 2).map((part) => part[0].toUpperCase()).join("") || "?";
}
