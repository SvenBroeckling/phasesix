// @ts-check
import { diceEffectNames, effectsReduced, motionReduced, setReduceEffects } from "./DiceEffects.js";
import { diceSkinNames, faceCanvas } from "./diceSkins.js";
import { SessionExpiredError, fetchJson } from "./http.js";
import { t } from "./i18n.js";

/** @typedef {import("./DiceTray.js").DiceTray} DiceTray */
/** @typedef {import("./types.js").DicePreferences} DicePreferences */
/** @typedef {import("./types.js").DiceRoll} DiceRoll */
/** @typedef {import("./DiceEffects.js").DiceEvent} DiceEvent */

/** @type {DiceEvent[]} */
const EVENTS = ["one", "six", "explode", "crit", "megacrit"];
/** Size of a skin preview, CSS px. */
const PREVIEW = { width: 120, height: 72 };
/** Dice of a preview roll that shows the event. */
const PREVIEW_DICE = {
  one: [{ value: 1, chain: [1] }, { value: 3, chain: [3] }],
  six: [{ value: 11, chain: [6, 5] }],
  explode: [{ value: 11, chain: [6, 5] }],
  crit: [{ value: 11, chain: [6, 5] }],
  megacrit: [{ value: 17, chain: [6, 6, 5] }],
};

/**
 * The "Dice" popover in the HUD: the user's dice skin and an effect per dice event, saved on the
 * server (`table:dice_prefs`) and used for everyone's view of the user's rolls, plus the local
 * "reduce effects" switch for this device. Each change is saved right away; a failed save
 * shows its error and puts the control back.
 */
export class DicePanel {
  /**
   * @param {{root: HTMLElement, button: HTMLButtonElement, tray: DiceTray, url: string,
   *   csrfToken: string, initial?: DicePreferences | null, userId: () => number | null,
   *   notify: (message: string) => void}} options
   */
  constructor({ root, button, tray, url, csrfToken, initial, userId, notify }) {
    this.root = root;
    this.button = button;
    this.tray = tray;
    this.url = url;
    this.csrfToken = csrfToken;
    this.userId = userId;
    this.notify = notify;
    /** What the server has stored, as far as we know. */
    /** @type {DicePreferences} */
    this.saved = normalise(initial);
    /** Saves run one after another, in the order of the changes. */
    /** @type {Promise<void>} */
    this._queue = Promise.resolve();
    this._pending = 0;
    this._previewId = 0;
    /** @type {Map<string, HTMLCanvasElement>} */
    this._previews = new Map();
    /** @type {Map<string, HTMLInputElement>} skin radios */
    this.skinInputs = new Map();
    /** @type {Map<string, HTMLElement>} */
    this.skinPictures = new Map();
    /** @type {Map<DiceEvent, HTMLSelectElement>} */
    this.effectSelects = new Map();
    /** The local "reduce effects" switch. */
    this.reduce = document.createElement("input");
    this.status = document.createElement("p");

    this.element = document.createElement("div");
    this.element.className = "table-dice-prefs";
    this.element.id = "table-dice-prefs";
    this.element.setAttribute("role", "dialog");
    this.element.setAttribute("aria-label", t("dice.prefsTitle"));
    this.element.hidden = true;
    this._build();
    root.append(this.element);

    button.setAttribute("aria-haspopup", "dialog");
    button.setAttribute("aria-controls", this.element.id);
    button.setAttribute("aria-expanded", "false");
    button.addEventListener("click", () => (this.isOpen ? this.close() : this.open()));

    this._onOutside = (/** @type {Event} */ event) => {
      const target = /** @type {Node} */ (event.target);
      if (!this.element.contains(target) && !this.button.contains(target)) this.close();
    };
    this._onKey = (/** @type {KeyboardEvent} */ event) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      this.close(true);
    };
    this._onResize = () => this._position();
  }

  get isOpen() {
    return !this.element.hidden;
  }

  open() {
    if (this.isOpen) return;
    this._show(this.saved);
    this.reduce.checked = effectsReduced();
    this.reduce.disabled = motionReduced();
    this.element.hidden = false;
    this.button.setAttribute("aria-expanded", "true");
    this.button.classList.add("is-active");
    this._position();
    this._selectedSkin()?.focus({ preventScroll: true });
    window.addEventListener("pointerdown", this._onOutside, true);
    window.addEventListener("keydown", this._onKey, true);
    window.addEventListener("resize", this._onResize);
    this._renderPreviews();
    this._reload();
  }

  /** @param {boolean} [returnFocus]  move focus back to the HUD button */
  close(returnFocus = false) {
    if (!this.isOpen) return;
    this.element.hidden = true;
    this.button.setAttribute("aria-expanded", "false");
    this.button.classList.remove("is-active");
    window.removeEventListener("pointerdown", this._onOutside, true);
    window.removeEventListener("keydown", this._onKey, true);
    window.removeEventListener("resize", this._onResize);
    if (returnFocus) this.button.focus({ preventScroll: true });
  }

  _build() {
    const head = element("div", "table-dice-prefs__head");
    const title = element("h2", "table-dice-prefs__title", t("dice.prefsTitle"));
    title.id = "table-dice-prefs-title";
    this.element.setAttribute("aria-labelledby", title.id);
    this.element.removeAttribute("aria-label");
    const close = element("button", "table-dice-prefs__close", "×");
    close.setAttribute("type", "button");
    close.setAttribute("aria-label", t("dice.close"));
    close.title = t("dice.close");
    close.addEventListener("click", () => this.close(true));
    head.append(title, close);
    const hint = element("p", "table-dice-prefs__hint", t("dice.prefsHint"));

    // Skins: radio tiles with a 3D picture of the dice.
    const skins = element("fieldset", "table-dice-prefs__group");
    skins.append(element("legend", "", t("dice.skin")));
    const tiles = element("div", "table-dice-prefs__skins");
    for (const name of diceSkinNames()) {
      const tile = /** @type {HTMLLabelElement} */ (element("label", "table-dice-prefs__skin"));
      const input = /** @type {HTMLInputElement} */ (element("input", ""));
      input.type = "radio";
      input.name = "table-dice-skin";
      input.value = name;
      input.addEventListener("change", () => {
        if (input.checked) this._save({ skin: name });
      });
      const picture = element("span", "table-dice-prefs__picture");
      // A flat face until the 3D picture is ready (or when WebGL is missing).
      const face = faceCanvas(name, 6, 64);
      const flat = document.createElement("canvas");
      flat.width = flat.height = 64;
      flat.getContext("2d")?.drawImage(face, 0, 0);
      flat.className = "table-dice-prefs__flat";
      picture.append(flat);
      tile.append(input, picture, element("span", "table-dice-prefs__name", label(`dice.skin.${name}`, name)));
      tiles.append(tile);
      this.skinInputs.set(name, input);
      this.skinPictures.set(name, picture);
    }
    skins.append(tiles);

    // Effects: one select and a preview button per event.
    const effects = element("fieldset", "table-dice-prefs__group");
    effects.append(element("legend", "", t("dice.effects")));
    for (const event of EVENTS) {
      const row = element("div", "table-dice-prefs__effect");
      const id = `table-dice-effect-${event}`;
      const name = element("label", "table-dice-prefs__event", label(`dice.event.${event}`, event));
      name.setAttribute("for", id);
      const select = /** @type {HTMLSelectElement} */ (element("select", ""));
      select.id = id;
      for (const effect of diceEffectNames()) select.append(new Option(label(`dice.effect.${effect}`, effect), effect));
      select.addEventListener("change", () => this._save({ effects: { [event]: select.value } }));
      const preview = element("button", "table-dice-prefs__preview", "▶");
      preview.setAttribute("type", "button");
      const previewLabel = t("dice.previewEvent", { event: label(`dice.event.${event}`, event) });
      preview.title = previewLabel;
      preview.setAttribute("aria-label", previewLabel);
      preview.addEventListener("click", () => this.previewEvent(event));
      row.append(name, select, preview);
      effects.append(row);
      this.effectSelects.set(event, select);
    }

    // Local: reduce effects on this device.
    const local = element("label", "table-dice-prefs__reduce");
    this.reduce.type = "checkbox";
    this.reduce.addEventListener("change", () => setReduceEffects(this.reduce.checked));
    local.append(this.reduce, element("span", "", t("dice.reduce")));

    this.status.className = "table-dice-prefs__status";
    this.status.setAttribute("role", "status");
    this.element.append(head, hint, skins, effects, local, this.status);
  }

  /**
   * Show preferences in the controls.
   * @param {DicePreferences} prefs
   */
  _show(prefs) {
    for (const [name, input] of this.skinInputs) input.checked = name === prefs.skin;
    for (const [event, select] of this.effectSelects) select.value = prefs.effects[event] || "none";
  }

  _selectedSkin() {
    return [...this.skinInputs.values()].find((input) => input.checked) || this.skinInputs.values().next().value;
  }

  /**
   * Save a partial change; on failure, show the error and put the controls back.
   * @param {{skin?: string, effects?: Record<string, string>}} patch
   */
  _save(patch) {
    this._pending += 1;
    this._setStatus(t("dice.saving"), "busy");
    this._queue = this._queue.then(async () => {
      try {
        // An expired session answers with the login page: fetchJson makes that an error, so the
        // controls go back to the last confirmed values instead of reading it as defaults.
        const body = await fetchJson(this.url, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": this.csrfToken },
          body: JSON.stringify(patch),
        });
        this.saved = normalise(body);
        this._pending -= 1;
        if (!this._pending) {
          this._show(this.saved);
          this._setStatus(t("dice.saved"), "ok");
        }
      } catch (error) {
        this._pending -= 1;
        const message =
          error instanceof SessionExpiredError
            ? error.message
            : t("dice.saveError", { message: error instanceof Error ? error.message : String(error) });
        this._show(this.saved);
        this._setStatus(message, "error");
        this.notify(message);
      }
    });
    return this._queue;
  }

  /** Fetch the stored preferences (another tab may have changed them). */
  async _reload() {
    try {
      const body = await fetchJson(this.url);
      if (this._pending) return;
      this.saved = normalise(body);
      this._show(this.saved);
    } catch {
      // Offline or logged out: keep what we have (a save will say so).
    }
  }

  /**
   * @param {string} text
   * @param {"busy" | "ok" | "error"} state
   */
  _setStatus(text, state) {
    this.status.textContent = text;
    this.status.dataset.state = state;
  }

  /** Draw the 3D skin pictures once (the first opening loads the dice libraries). */
  async _renderPreviews() {
    for (const [name, picture] of this.skinPictures) {
      let canvas = this._previews.get(name);
      if (!canvas) {
        const rendered = await this.tray.preview(name, PREVIEW.width, PREVIEW.height);
        if (!rendered) return;
        rendered.className = "table-dice-prefs__render";
        this._previews.set(name, rendered);
        canvas = rendered;
      }
      picture.replaceChildren(canvas);
    }
    this.tray.disposePreviews();
  }

  /**
   * Roll a few local dice that show the event with the effect chosen for it, in the chosen skin.
   * Only this table sees it; nothing is sent.
   * @param {DiceEvent} event
   */
  previewEvent(event) {
    const dice = PREVIEW_DICE[event];
    const skin = [...this.skinInputs].find(([, input]) => input.checked)?.[0] || this.saved.skin;
    const effect = this.effectSelects.get(event)?.value || "none";
    /** @type {DiceRoll} */
    const roll = {
      type: "dice.rolled",
      roll_id: `preview-${++this._previewId}`,
      at: Date.now(),
      by_user_id: this.userId(),
      character_id: null,
      campaign_foe_id: null,
      header: t("dice.previewEvent", { event: label(`dice.event.${event}`, event) }),
      description: "",
      roll_string: `${dice.length}d6`,
      modifier: 0,
      minimum_roll: 5,
      total: dice.reduce((sum, die) => sum + die.value, 0),
      dice,
      skin,
      effects: { [event]: effect },
    };
    return this.tray.roll(roll);
  }

  /** Above the HUD button, right-aligned with it, kept inside the root. */
  _position() {
    const rootRect = this.root.getBoundingClientRect();
    const anchor = this.button.getBoundingClientRect();
    const { width, height } = this.element.getBoundingClientRect();
    const margin = 8;
    const left = Math.max(margin, Math.min(anchor.right - rootRect.left - width, rootRect.width - width - margin));
    const top = Math.max(margin, anchor.top - rootRect.top - height - 6);
    this.element.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  }
}

/**
 * Preferences with every event filled in.
 * @param {any} value
 * @returns {DicePreferences}
 */
function normalise(value) {
  const effects = value && typeof value.effects === "object" && value.effects ? value.effects : {};
  return {
    skin: typeof value?.skin === "string" ? value.skin : "light",
    effects: Object.fromEntries(EVENTS.map((event) => [event, typeof effects[event] === "string" ? effects[event] : "none"])),
  };
}

/**
 * A label, or the fallback for names without one (skins or effects registered later).
 * @param {string} key
 * @param {string} fallback
 */
function label(key, fallback) {
  const text = t(/** @type {any} */ (key));
  return text === key ? fallback : text;
}

/**
 * @param {string} tag
 * @param {string} className
 * @param {string} [text]
 */
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
