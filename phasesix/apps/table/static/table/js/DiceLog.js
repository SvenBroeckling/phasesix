// @ts-check
import { fetchJson } from "./http.js";
import { t } from "./i18n.js";
import { isUserColor, userColor } from "./userColors.js";

/** @typedef {import("./types.js").DiceRoll} DiceRoll */
/** @typedef {import("./types.js").Player} Player */
/** @typedef {import("./types.js").OwnCharacter} OwnCharacter */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */

/** @typedef {{roll_id: number | string, roller: string, character: {id: number, name: string} | null,
 *   pet: {id: string, name: string} | null, label: string, description: string, roll_string: string,
 *   modifier: number, minimum_roll: number, dice: {value: number, chain: number[]}[], total: number,
 *   at: number, color?: string}} LogEntry */

/** A private, read-only view of the server-authorized campaign roll history. */
export class DiceLog {
  /** @param {{root: HTMLElement, url: string, players: Player[], store: ObjectStore,
   *   myCharacters: OwnCharacter[]}} options */
  constructor({ root, url, players, store, myCharacters }) {
    this.url = url;
    this.players = new Map(players.map((player) => [player.user_id, player.name]));
    this.store = store;
    this.myCharacters = myCharacters;
    /** @type {Map<string, LogEntry>} */
    this.entries = new Map();
    /** @type {number | string | null} */
    this.nextBefore = null;
    this.loaded = false;
    this.enabled = false;
    this.loadingLatest = false;
    this.loadingOlder = false;
    this.refreshPending = false;
    /** @type {"latest" | "older" | null} */
    this.errorAction = null;
    this.generation = 0;

    this.element = document.createElement("section");
    this.element.className = "table-dice-log";
    this.element.setAttribute("aria-label", t("diceLog.title"));
    this.element.hidden = true;
    this.toggle = document.createElement("button");
    this.toggle.type = "button";
    this.toggle.className = "table-dice-log__toggle";
    this.toggle.textContent = t("diceLog.title");
    this.toggle.setAttribute("aria-expanded", "false");
    this.body = document.createElement("div");
    this.body.className = "table-dice-log__body";
    this.body.id = `table-dice-log-${Math.random().toString(36).slice(2)}`;
    this.body.hidden = true;
    this.toggle.setAttribute("aria-controls", this.body.id);
    this.status = document.createElement("p");
    this.status.className = "table-dice-log__status";
    this.list = document.createElement("ol");
    this.list.className = "table-dice-log__list";
    this.announcement = document.createElement("p");
    this.announcement.className = "table-dice-log__announce";
    this.announcement.setAttribute("aria-live", "polite");
    this.older = document.createElement("button");
    this.older.type = "button";
    this.older.className = "table-dice-log__older";
    this.older.textContent = t("diceLog.older");
    this.older.hidden = true;
    this.retry = document.createElement("button");
    this.retry.type = "button";
    this.retry.className = "table-dice-log__older";
    this.retry.textContent = t("diceLog.retry");
    this.retry.hidden = true;
    this.body.append(this.status, this.list, this.older, this.retry, this.announcement);
    this.element.append(this.toggle, this.body);
    root.append(this.element);
    this.toggle.addEventListener("click", () => this.setOpen(this.body.hidden));
    this.older.addEventListener("click", () => this.loadOlder());
    this.retry.addEventListener("click", () => {
      if (this.errorAction === "older") void this.loadOlder();
      else void this.loadLatest();
    });
    // A phone starts with just a narrow handle; opening it makes a short bottom sheet.
    this.setOpen(!globalThis.matchMedia?.("(max-width: 576px)").matches);
  }

  /** @param {boolean} open */
  setOpen(open) {
    this.body.hidden = !open;
    this.element.classList.toggle("is-open", open);
    this.toggle.setAttribute("aria-expanded", String(open));
  }

  /** Called on each socket state. A reconnect fills gaps without discarding older pages. */
  setEnabled(enabled) {
    if (!enabled) {
      this.enabled = false;
      this.element.hidden = true;
      this.generation++;
      this.entries.clear();
      this.nextBefore = null;
      this.loaded = false;
      this.errorAction = null;
      this.announcement.textContent = "";
      this._render();
      return;
    }
    this.enabled = true;
    this.element.hidden = false;
    void this.loadLatest();
  }

  /** @param {DiceRoll} roll */
  addLive(roll) {
    const key = this._key(roll.roll_id);
    if (!this.enabled || !key) return;
    const newRoll = !this.entries.has(key);
    const character = this._visibleCharacter(roll.character_id);
    const pet = this._visiblePet(roll.character_foe_id);
    const roller = character?.name || this.players.get(roll.by_user_id) || t("diceLog.gm");
    this._merge([{ roll_id: roll.roll_id, roller, character, pet, label: roll.header,
      description: roll.description, roll_string: roll.roll_string, modifier: roll.modifier,
      minimum_roll: roll.minimum_roll, dice: roll.dice, total: roll.total, at: roll.at,
      color: isUserColor(roll.player_color) ? roll.player_color : userColor(roll.by_user_id) }]);
    if (newRoll) this.announcement.textContent = `${roller}: ${roll.header} ${roll.total}`;
    // The history endpoint has the persisted roller/pet names and may correct the provisional row.
    void this.loadLatest();
  }

  /** @param {number | null} id */
  _visibleCharacter(id) {
    if (id == null) return null;
    const own = this.myCharacters.find((character) => character.id === id);
    const token = this.store.all().find((object) => object.kind === "token" && object.data.character_id === id);
    const name = token?.data.name || own?.name;
    return name ? { id, name } : null;
  }

  /** @param {number | null | undefined} id */
  _visiblePet(id) {
    if (id == null) return null;
    const token = this.store.all().find((object) => object.kind === "token" && object.data.character_foe_id === id);
    return token?.data.name ? { id: String(id), name: token.data.name } : null;
  }

  /** @param {number | string} id */
  _key(id) {
    const key = String(id);
    return /^\d+$/.test(key) ? key : "";
  }

  /** @param {LogEntry[]} rolls */
  _merge(rolls) {
    for (const roll of rolls) {
      const key = this._key(roll.roll_id);
      if (!key) continue;
      this.entries.set(key, { ...this.entries.get(key), ...roll });
    }
    this._render();
  }

  async loadLatest() {
    if (!this.enabled) return;
    if (this.loadingLatest) {
      this.refreshPending = true;
      return;
    }
    this.loadingLatest = true;
    const generation = this.generation;
    this._render();
    try {
      const page = await fetchJson(this.url);
      if (generation !== this.generation || !this.enabled) return;
      this._merge(page.rolls);
      if (!this.loaded || this.nextBefore === null) this.nextBefore = page.next_before;
      this.loaded = true;
      this.errorAction = null;
    } catch (_error) {
      if (generation === this.generation) this.errorAction = "latest";
    } finally {
      this.loadingLatest = false;
      if (generation === this.generation) this._render();
      if (this.refreshPending && this.enabled) {
        this.refreshPending = false;
        void this.loadLatest();
      }
    }
  }

  async loadOlder() {
    if (!this.enabled || !this.loaded || this.nextBefore == null || this.loadingOlder) return;
    this.loadingOlder = true;
    const generation = this.generation;
    const before = this.nextBefore;
    this._render();
    try {
      const url = new URL(this.url, globalThis.location?.href || "http://localhost/");
      url.searchParams.set("before", String(before));
      const page = await fetchJson(url.toString());
      if (generation !== this.generation || !this.enabled) return;
      this._merge(page.rolls);
      this.nextBefore = page.next_before;
      this.errorAction = null;
    } catch (_error) {
      if (generation === this.generation) this.errorAction = "older";
    } finally {
      this.loadingOlder = false;
      if (generation === this.generation) this._render();
    }
  }

  _render() {
    this.list.replaceChildren();
    const entries = [...this.entries.values()].sort((a, b) => {
      const left = BigInt(this._key(a.roll_id));
      const right = BigInt(this._key(b.roll_id));
      return left < right ? 1 : left > right ? -1 : 0;
    });
    for (const entry of entries) this.list.append(this._row(entry));
    this.status.textContent = this.errorAction ? t("diceLog.loadError")
      : !entries.length ? (this.loadingLatest ? t("diceLog.loading") : t("diceLog.empty")) : "";
    this.status.hidden = !this.status.textContent;
    this.retry.hidden = !this.errorAction;
    this.older.hidden = this.nextBefore == null;
    this.older.disabled = this.loadingOlder;
    this.older.textContent = this.loadingOlder ? t("diceLog.loading") : t("diceLog.older");
  }

  /** @param {LogEntry} entry */
  _row(entry) {
    const row = document.createElement("li");
    row.className = "table-dice-log__row";
    if (entry.color) row.style.setProperty("--roll-color", entry.color);
    const head = document.createElement("div");
    head.className = "table-dice-log__head";
    const roller = document.createElement("strong");
    roller.textContent = entry.roller;
    const time = document.createElement("time");
    const date = new Date(entry.at);
    if (!Number.isNaN(date.getTime())) {
      time.dateTime = date.toISOString();
      time.textContent = date.toLocaleString(document.documentElement.lang || undefined, {
        day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
      });
    }
    head.append(roller, time);
    const label = document.createElement("div");
    label.className = "table-dice-log__label";
    label.textContent = entry.label || entry.pet?.name || entry.character?.name || t("diceLog.roll");
    const detail = document.createElement("div");
    detail.className = "table-dice-log__detail";
    const dice = entry.dice.map((die) => die.chain?.join(" + ") || String(die.value)).join(", ");
    detail.textContent = [entry.roll_string, dice].filter(Boolean).join(" · ");
    const total = document.createElement("strong");
    total.className = "table-dice-log__total";
    total.textContent = String(entry.total);
    row.append(head, label, detail, total);
    if (entry.description) {
      const description = document.createElement("small");
      description.textContent = entry.description;
      row.append(description);
    }
    return row;
  }
}
