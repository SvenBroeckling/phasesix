// @ts-check
import { DICE_EFFECT_GROUPS, diceEffectNames } from "./DiceEffects.js";
import { effectsReduced, motionReduced, setReduceEffects } from "./effectSettings.js";
import { DICE_SKIN_FAMILIES, diceSkinFamily, diceSkinNames, faceCanvas } from "./diceSkins.js";
import { SessionExpiredError, fetchJson } from "./http.js";
import { t } from "./i18n.js";
import { userColor } from "./userColors.js";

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
    /** The skin family the swatches show; a search looks through all of them. */
    /** @type {string} */
    this.family = diceSkinFamily(this.saved.skin);
    /** The user picked a family or searched since the section was shown. */
    this._browsed = false;
    /** @type {Map<string, HTMLElement>} family headings of the swatch grid */
    this.familyHeadings = new Map();
    /** Finds skins by name. */
    this.search = document.createElement("input");
    /** Shown when no skin matches the search. */
    this.noMatch = document.createElement("p");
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
    /** Effects in the user's player colour instead of the events' colours. */
    this.tint = document.createElement("input");
    /** The user's colour, next to that switch. */
    this.tintDot = document.createElement("span");
    this.status = document.createElement("p");

    this.element = document.createElement("div");
    this.element.className = "table-dice-prefs";
    this._build();
  }

  /** Called when the section is shown: fresh values, the skin picture, the local switch. */
  show() {
    this._show(this.saved);
    // It opens on the family of the current skin, without a search.
    this.search.value = "";
    this._browsed = false;
    this._filter(diceSkinFamily(this.saved.skin));
    this.reduce.checked = effectsReduced();
    this.reduce.disabled = motionReduced();
    this._reload();
  }

  _build() {
    const hint = element("p", "table-dice-prefs__hint", t("dice.prefsHint"));

    // Skins: the shown skin large with a 3D picture, a family filter with a search field, and a
    // radio group of small flat swatches (drawn when they scroll into view) of one family, or of
    // every family under its heading while searching. Only the big picture uses WebGL.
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
    // Skins in the order of their families, so each family is one run under its heading.
    const names = diceSkinNames()
      .map((name, index) => ({ name, index, family: DICE_SKIN_FAMILIES.indexOf(diceSkinFamily(name)) }))
      .sort((a, b) => a.family - b.family || a.index - b.index)
      .map(({ name }) => name);
    for (const family of DICE_SKIN_FAMILIES) {
      const count = names.filter((name) => diceSkinFamily(name) === family).length;
      if (!count) continue;
      const button = /** @type {HTMLButtonElement} */ (
        element("button", "table-dice-prefs__family", label(`dice.family.${family}`, family))
      );
      button.append(element("span", "table-dice-prefs__count", String(count)));
      button.type = "button";
      button.setAttribute("aria-pressed", String(family === this.family));
      button.addEventListener("click", () => {
        this.search.value = "";
        this._browsed = true;
        this._filter(family);
      });
      families.append(button);
      this.familyButtons.set(family, button);
    }

    this.search.type = "search";
    this.search.className = "table-dice-prefs__search";
    this.search.placeholder = t("dice.skinSearch");
    this.search.setAttribute("aria-label", t("dice.skinSearch"));
    this.search.addEventListener("input", () => {
      this._browsed = true;
      this._filter(this.family);
    });
    const filters = element("div", "table-dice-prefs__filters");
    filters.append(families, this.search);

    const tiles = element("div", "table-dice-prefs__skins");
    for (const name of names) {
      const family = diceSkinFamily(name);
      if (!this.familyHeadings.has(family)) {
        const heading = element("h4", "table-dice-prefs__heading", label(`dice.family.${family}`, family));
        tiles.append(heading);
        this.familyHeadings.set(family, heading);
      }
      const tile = /** @type {HTMLLabelElement} */ (element("label", "table-dice-prefs__skin"));
      tile.dataset.skin = name;
      tile.dataset.family = family;
      tile.dataset.search = searchable(`${label(`dice.skin.${name}`, name)} ${name} ${label(`dice.family.${family}`, family)}`);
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
    this.noMatch.className = "table-dice-prefs__empty";
    this.noMatch.textContent = t("dice.skinNone");
    this.noMatch.hidden = true;
    skins.append(stage, filters, tiles, this.noMatch);
    this._filter(this.family);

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
      effectOptions(select);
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
    // Their colour: the events' own, or the user's player colour (it travels with the roll).
    const tint = element("label", "table-dice-prefs__tint");
    this.tint.type = "checkbox";
    this.tint.addEventListener("change", () => this._save({ effect_tint: this.tint.checked ? "player" : "event" }));
    this.tintDot.className = "table-dice-prefs__tint-dot";
    this.tintDot.setAttribute("aria-hidden", "true");
    const tintText = element("span", "table-dice-prefs__tint-text", t("dice.effectTint"));
    tintText.append(element("small", "", t("dice.effectTintHint")));
    tint.append(this.tint, this.tintDot, tintText);
    effects.append(tint);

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
    this.tint.checked = prefs.effect_tint === "player";
    // The colour may have changed in the Appearance settings since.
    this.tintDot.style.background = userColor(this.userId());
  }

  /**
   * Save a partial change; on failure, show the error and put the controls back. Without a url
   * (the sandbox) the change only lasts for this page.
   * @param {{skin?: string, effects?: Record<string, string>, effect_tint?: string}} patch
   */
  _save(patch) {
    if (!this.url) {
      this.saved = normalise({ ...this.saved, ...patch, effects: { ...this.saved.effects, ...patch.effects } });
      this._show(this.saved);
      return this._queue;
    }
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
    if (!this.url) return;
    try {
      const body = await fetchJson(this.url);
      if (this._pending) return;
      this.saved = normalise(body);
      this._show(this.saved);
      // The stored skin may be another one (changed elsewhere): open on its family, unless the
      // user has started looking around already.
      if (!this._browsed) this._filter(diceSkinFamily(this.saved.skin));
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
   * Show the family's swatches; while there is a search, the matches of every family instead,
   * each under its family's heading.
   * @param {string} family
   */
  _filter(family) {
    this.family = family;
    const query = searchable(this.search.value.trim());
    // While searching, no family is picked: the matches come from all of them.
    for (const [name, button] of this.familyButtons) button.setAttribute("aria-pressed", String(!query && name === family));
    /** @type {Set<string>} */
    const shown = new Set();
    for (const tile of this.skinTiles.values()) {
      const hidden = query ? !(tile.dataset.search || "").includes(query) : tile.dataset.family !== family;
      tile.hidden = hidden;
      if (!hidden) shown.add(tile.dataset.family || "");
    }
    // One family needs no heading.
    for (const [name, heading] of this.familyHeadings) heading.hidden = !query || !shown.has(name);
    this.noMatch.hidden = shown.size > 0;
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
      // The roller's colour here is the user's own (their automatic one when none is chosen).
      effect_tint: this.tint.checked ? "player" : "event",
      player_color: null,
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
    effect_tint: value?.effect_tint === "player" ? "player" : "event",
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
 * Fill an effect select: "none", then the effects by group, then any registered later.
 * @param {HTMLSelectElement} select
 */
function effectOptions(select) {
  const names = diceEffectNames();
  /** @param {string} effect */
  const option = (effect) => new Option(label(`dice.effect.${effect}`, effect), effect);
  /** @type {Set<string>} */
  const placed = new Set(["none"]);
  select.append(option("none"));
  for (const [group, effects] of DICE_EFFECT_GROUPS) {
    const known = effects.filter((effect) => names.includes(effect));
    if (!known.length) continue;
    const optgroup = document.createElement("optgroup");
    optgroup.label = label(`dice.effectGroup.${group}`, group);
    for (const effect of known) {
      optgroup.append(option(effect));
      placed.add(effect);
    }
    select.append(optgroup);
  }
  for (const effect of names) if (!placed.has(effect)) select.append(option(effect));
}

/**
 * Text for a search: lower case, without accents (so "cloisonne" finds "Cloisonné").
 * @param {string} text
 */
function searchable(text) {
  return text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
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
