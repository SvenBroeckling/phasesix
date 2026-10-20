// @ts-check
import { diceEffectNames, effectsReduced, motionReduced, setReduceEffects } from "./DiceEffects.js";
import { DICE_SKIN_FAMILIES, diceSkinFamily, diceSkinNames, faceCanvas } from "./diceSkins.js";
import { SessionExpiredError, fetchJson } from "./http.js";
import { t } from "./i18n.js";

/** @typedef {import("./DiceTray.js").DiceTray} DiceTray */
/** @typedef {import("./types.js").DicePreferences} DicePreferences */
/** @typedef {import("./types.js").DiceRoll} DiceRoll */
/** @typedef {import("./DiceEffects.js").DiceEvent} DiceEvent */

/** @type {DiceEvent[]} */
const EVENTS = ["one", "six", "explode", "crit", "megacrit"];
/** Size of the 3D picture of the shown skin, CSS px. */
const PREVIEW = { width: 240, height: 144 };
/** Size of a skin swatch (a flat 6), CSS px. */
const SWATCH = 44;
/** How long the pointer rests on a swatch before the big picture shows its skin, ms. */
const HOVER_DELAY = 150;
/** How long the preview renderer (one WebGL context) is kept after its last picture, ms. */
const RENDERER_IDLE = 4000;
/** Dice of a preview roll that shows the event. */
const PREVIEW_DICE = {
  one: [{ value: 1, chain: [1] }, { value: 3, chain: [3] }],
  six: [{ value: 11, chain: [6, 5] }],
  explode: [{ value: 11, chain: [6, 5] }],
  crit: [{ value: 11, chain: [6, 5] }],
  megacrit: [{ value: 17, chain: [6, 6, 5] }],
};

/**
 * The dice section of the settings dialog: the user's dice skin and an effect per dice event,
 * saved on the server (`table:dice_prefs`) and used for everyone's view of the user's rolls,
 * plus the local "reduce effects" switch for this device. Each change is saved right away; a
 * failed save shows its error and puts the control back.
 */
export class DicePanel {
  /**
   * @param {{tray: DiceTray, url: string, csrfToken: string, initial?: DicePreferences | null,
   *   userId: () => number | null, notify: (message: string) => void}} options
   */
  constructor({ tray, url, csrfToken, initial, userId, notify }) {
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
    /** 3D pictures drawn so far, by skin. @type {Map<string, HTMLCanvasElement>} */
    this._previews = new Map();
    /** @type {Map<string, HTMLInputElement>} skin radios */
    this.skinInputs = new Map();
    /** @type {Map<string, HTMLLabelElement>} skin tiles */
    this.skinTiles = new Map();
    /** @type {Map<string, HTMLButtonElement>} family filter buttons */
    this.familyButtons = new Map();
    /** The skin family the swatches are filtered by. */
    this.family = "all";
    /** The skin under the pointer or keyboard focus, which the big picture shows for a moment. */
    /** @type {string | null} */
    this._peek = null;
    /** The skin the big picture shows or is being drawn for. */
    /** @type {string | null} */
    this._staged = null;
    /** @type {ReturnType<typeof setTimeout> | undefined} */
    this._hoverTimer = undefined;
    /** @type {ReturnType<typeof setTimeout> | undefined} */
    this._idleTimer = undefined;
    /** Draws a swatch once it scrolls into view. */
    this._swatches =
      typeof IntersectionObserver === "function"
        ? new IntersectionObserver((entries) => this._drawSwatches(entries), { rootMargin: "120px" })
        : null;
    this.stagePicture = document.createElement("span");
    this.stageName = document.createElement("strong");
    this.stageFamily = document.createElement("span");
    /** @type {Map<DiceEvent, HTMLSelectElement>} */
    this.effectSelects = new Map();
    /** The local "reduce effects" switch. */
    this.reduce = document.createElement("input");
    this.status = document.createElement("p");

    this.element = document.createElement("div");
    this.element.className = "table-dice-prefs";
    this._build();
  }

  /** Called when the section is shown: fresh values, the skin picture, the local switch. */
  show() {
    this._show(this.saved);
    this.reduce.checked = effectsReduced();
    this.reduce.disabled = motionReduced();
    this._reload();
  }

  _build() {
    const hint = element("p", "table-dice-prefs__hint", t("dice.prefsHint"));

    // Skins: the shown skin large with a 3D picture, a family filter, and a radio group of small
    // flat swatches (drawn when they scroll into view). Only the big picture uses WebGL.
    const skins = element("fieldset", "table-dice-prefs__group");
    skins.append(element("legend", "", t("dice.skin")));
    const stage = element("div", "table-dice-prefs__stage");
    this.stagePicture.className = "table-dice-prefs__stage-picture";
    const caption = element("div", "table-dice-prefs__stage-caption");
    this.stageName.className = "table-dice-prefs__stage-name";
    this.stageFamily.className = "table-dice-prefs__stage-family";
    caption.append(this.stageName, this.stageFamily);
    stage.append(this.stagePicture, caption);

    const families = element("div", "table-dice-prefs__families");
    families.setAttribute("role", "group");
    families.setAttribute("aria-label", t("dice.skinFamily"));
    const names = diceSkinNames();
    for (const family of ["all", ...DICE_SKIN_FAMILIES]) {
      if (family !== "all" && !names.some((name) => diceSkinFamily(name) === family)) continue;
      const button = /** @type {HTMLButtonElement} */ (
        element("button", "table-dice-prefs__family", label(`dice.family.${family}`, family))
      );
      button.type = "button";
      button.setAttribute("aria-pressed", String(family === this.family));
      button.addEventListener("click", () => this._filter(family));
      families.append(button);
      this.familyButtons.set(family, button);
    }

    const tiles = element("div", "table-dice-prefs__skins");
    for (const name of names) {
      const tile = /** @type {HTMLLabelElement} */ (element("label", "table-dice-prefs__skin"));
      tile.dataset.skin = name;
      tile.dataset.family = diceSkinFamily(name);
      const input = /** @type {HTMLInputElement} */ (element("input", ""));
      input.type = "radio";
      input.name = "table-dice-skin";
      input.value = name;
      input.addEventListener("change", () => {
        if (!input.checked) return;
        this._peek = null;
        this._stage(name);
        this._save({ skin: name });
      });
      input.addEventListener("focus", () => this._preview(name, 0));
      input.addEventListener("blur", () => this._preview(null, 0));
      tile.addEventListener("pointerenter", (event) => {
        if (event.pointerType === "mouse") this._preview(name, HOVER_DELAY);
      });
      tile.addEventListener("pointerleave", () => this._preview(null, HOVER_DELAY));
      const swatch = element("span", "table-dice-prefs__swatch");
      swatch.setAttribute("aria-hidden", "true");
      tile.append(input, swatch, element("span", "table-dice-prefs__name", label(`dice.skin.${name}`, name)));
      tiles.append(tile);
      this.skinInputs.set(name, input);
      this.skinTiles.set(name, tile);
      if (this._swatches) this._swatches.observe(tile);
      else drawSwatch(tile);
    }
    skins.append(stage, families, tiles);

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
    this.element.append(hint, skins, effects, local, this.status);
  }

  /**
   * Show preferences in the controls.
   * @param {DicePreferences} prefs
   */
  _show(prefs) {
    for (const [name, input] of this.skinInputs) input.checked = name === prefs.skin;
    if (!this._peek) this._stage(prefs.skin);
    for (const [event, select] of this.effectSelects) select.value = prefs.effects[event] || "none";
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

  /** The checked skin, or the stored one. */
  _checked() {
    return [...this.skinInputs].find(([, input]) => input.checked)?.[0] || this.saved.skin;
  }

  /**
   * Show the families' swatches only ("all" shows every skin).
   * @param {string} family
   */
  _filter(family) {
    this.family = family;
    for (const [name, button] of this.familyButtons) button.setAttribute("aria-pressed", String(name === family));
    for (const tile of this.skinTiles.values()) tile.hidden = family !== "all" && tile.dataset.family !== family;
  }

  /**
   * Let the big picture show a skin under the pointer or focus for a moment (null: back to the
   * checked skin).
   * @param {string | null} name
   * @param {number} delay  ms
   */
  _preview(name, delay) {
    clearTimeout(this._hoverTimer);
    const go = () => {
      this._peek = name;
      this._stage(name || this._checked());
    };
    if (delay) this._hoverTimer = setTimeout(go, delay);
    else go();
  }

  /**
   * Show a skin in the big picture: its name and family right away, a flat face until its 3D
   * picture is drawn (or for good, without WebGL).
   * @param {string} name
   */
  async _stage(name) {
    if (name === this._staged) return;
    this._staged = name;
    this.stageName.textContent = label(`dice.skin.${name}`, name);
    const family = diceSkinFamily(name);
    this.stageFamily.textContent = label(`dice.family.${family}`, family);
    this.stagePicture.dataset.skin = name;
    let canvas = this._previews.get(name);
    if (!canvas) {
      const flat = document.createElement("canvas");
      flat.width = flat.height = 128;
      flat.getContext("2d")?.drawImage(faceCanvas(name, 6, 128), 0, 0);
      flat.className = "table-dice-prefs__flat";
      this.stagePicture.replaceChildren(flat);
      const rendered = await this.tray.preview(name, PREVIEW.width, PREVIEW.height);
      if (!rendered) return;
      rendered.className = "table-dice-prefs__render";
      // The stage sets the size; the picture keeps its aspect (see table.css).
      rendered.style.width = rendered.style.height = "";
      this._previews.set(name, rendered);
      canvas = rendered;
      // One renderer serves every picture; it is freed once the pointer has rested a while.
      clearTimeout(this._idleTimer);
      this._idleTimer = setTimeout(() => this.tray.disposePreviews(), RENDERER_IDLE);
    }
    // A later skin may have taken the stage while this one was drawn.
    if (this._staged === name) this.stagePicture.replaceChildren(canvas);
  }

  /** @param {IntersectionObserverEntry[]} entries */
  _drawSwatches(entries) {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      this._swatches?.unobserve(entry.target);
      drawSwatch(/** @type {HTMLElement} */ (entry.target));
    }
  }

  /**
   * Roll a few local dice that show the event with the effect chosen for it, in the chosen skin.
   * Only this table sees it; nothing is sent.
   * @param {DiceEvent} event
   */
  previewEvent(event) {
    const dice = PREVIEW_DICE[event];
    const skin = this._checked();
    const effect = this.effectSelects.get(event)?.value || "none";
    /** @type {DiceRoll} */
    const roll = {
      type: "dice.rolled",
      roll_id: `preview-${++this._previewId}`,
      at: Date.now(),
      by_user_id: this.userId(),
      character_id: null,
      foe_token_id: null,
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
 * Draw a tile's swatch: the skin's 6, flat.
 * @param {HTMLElement} tile
 */
function drawSwatch(tile) {
  const swatch = tile.querySelector(".table-dice-prefs__swatch");
  const name = tile.dataset.skin;
  if (!swatch || !name || swatch.firstChild) return;
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = Math.round(SWATCH * ratio);
  canvas.getContext("2d")?.drawImage(faceCanvas(name, 6, 128), 0, 0, canvas.width, canvas.height);
  swatch.append(canvas);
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
