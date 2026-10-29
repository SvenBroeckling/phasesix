// @ts-check
import { t } from "./i18n.js";
import { MIN_CELL, readGridDefaults, UNITS } from "./objects/grid.js";
import { PatternControls } from "./PatternControls.js";
import { PerformancePanel } from "./PerformancePanel.js";
import { PERMISSION_KINDS, PERMISSION_PROPERTIES, readPermissions } from "./permissions.js";
import { creditElement } from "./props/credits.js";
import { propLibrary } from "./props/library.js";
import { appendEffectOptions, readEffect } from "./TableEffects.js";

/** @typedef {import("./DicePanel.js").DicePanel} DicePanel */
/** @typedef {import("./LooksPanel.js").LooksPanel} LooksPanel */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").TableInfo} TableInfo */
/** @typedef {import("./types.js").TablePatch} TablePatch */
/** @typedef {"dice" | "looks" | "table" | "players" | "credits" | "performance"} Section */
/** Kinds only the GM places, listed in the players section so the GM sees they exist. */
const GM_ONLY_KINDS = /** @type {const} */ (["perm.uploads", "perm.maps", "perm.tokens", "perm.props"]);

/**
 * The settings dialog behind the HUD's gear button. Sections as tabs: "Dice" for everyone (the
 * user's dice preferences, when the page has them), "Appearance" for everyone with preferences
 * (the user's token frame, see LooksPanel), "Table" for the GM (the table's name, start
 * view, cloth, animated effect and the defaults for new battlemaps), "Players" for the GM (what
 * players may create and change, see permissions.js), "Credits" for everyone while a 3D prop of
 * the table has one (who made which model, under which licence), and "Performance" for everyone
 * (which effects this device shows, see PerformancePanel). The table section can also
 * remove the start view, which the HUD's camera button saves. Table changes are sent right away
 * (`table.update`, the cloth image over HTTP) and the fields follow `table.updated` from anyone.
 */
export class SettingsDialog {
  /**
   * @param {{root: HTMLElement, button: HTMLButtonElement, sync: Sync, dicePanel: DicePanel | null,
   *   looksPanel?: LooksPanel | null, maxUploadMb?: number, notify: (message: string) => void}} options
   */
  constructor({ root, button: opener, sync, dicePanel, looksPanel = null, maxUploadMb, notify }) {
    this.button = opener;
    this.sync = sync;
    this.dicePanel = dicePanel;
    this.looksPanel = looksPanel;
    this.notify = notify;
    this.maxUploadMb = typeof maxUploadMb === "number" && maxUploadMb > 0 ? maxUploadMb : 50;
    this.isGm = false;
    /** @type {TableInfo | null} */
    this.table = null;
    /** @type {Section} */
    this.section = "dice";
    this._uploading = false;
    /** @type {HTMLElement | null} */
    this._returnFocus = null;

    this.backdrop = element("div", "table-settings");
    this.backdrop.hidden = true;
    this.backdrop.addEventListener("pointerdown", (event) => {
      if (event.target === this.backdrop) this.close();
    });
    this.element = element("div", "table-panel table-settings__dialog");
    this.element.id = "table-settings";
    this.element.setAttribute("role", "dialog");
    this.element.setAttribute("aria-modal", "true");
    this.element.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      this.close();
    });

    const head = element("div", "table-settings__head");
    const title = element("h2", "table-panel__title table-settings__title", t("settings.title"));
    title.id = "table-settings-title";
    this.element.setAttribute("aria-labelledby", title.id);
    this.closeButton = button("×", () => this.close(), "table-settings__close");
    this.closeButton.title = t("settings.close");
    this.closeButton.setAttribute("aria-label", t("settings.close"));
    head.append(title, this.closeButton);

    this.tabs = element("div", "table-settings__tabs");
    this.tabs.setAttribute("role", "tablist");
    this.diceTab = this._tab("dice", t("settings.dice"));
    this.looksTab = this._tab("looks", t("settings.looks"));
    this.tableTab = this._tab("table", t("settings.table"));
    this.playersTab = this._tab("players", t("settings.players"));
    this.creditsTab = this._tab("credits", t("props.credits"));
    this.performanceTab = this._tab("performance", t("perf.title"));
    this.tabs.append(this.diceTab, this.looksTab, this.tableTab, this.playersTab, this.creditsTab, this.performanceTab);
    this.tabs.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      const tabs = this._visibleTabs();
      const next = tabs[(tabs.indexOf(/** @type {HTMLButtonElement} */ (document.activeElement)) + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];
      if (next) {
        event.preventDefault();
        this.select(/** @type {Section} */ (next.dataset.section));
        next.focus();
      }
    });

    this.dicePane = this._pane("dice");
    if (dicePanel) this.dicePane.append(dicePanel.element);
    this.looksPane = this._pane("looks");
    if (looksPanel) this.looksPane.append(looksPanel.element);
    // The table section's controls (wired in `_buildTable`).
    this.nameInput = input("text", { maxlength: "80" });
    this.colorInput = input("color");
    this.fileInput = input("file", { accept: "image/*" });
    this.imageButton = button(t("cloth.image"), () => this.fileInput.click(), "table-panel__button");
    this.clearButton = button(t("cloth.clear"), () => this._cloth(null), "table-panel__button");
    this.clothPreview = element("span", "table-settings__cloth-preview");
    this.clothStatus = element("span", "table-panel__muted");
    this.patternControls = new PatternControls({ update: (pattern) => this._update({ pattern }) });
    this.sizeInput = input("number", { min: String(MIN_CELL), max: "1000", step: "1" });
    this.gridColorInput = input("color");
    this.opacityInput = input("range", { min: "0", max: "100", step: "1" });
    this.amountInput = input("number", { min: "0.01", max: "1000", step: "0.5" });
    this.unitSelect = select(UNITS.map((unit) => [unit, t(`unit.${unit}`)]));
    this.startViewStatus = element("p", "table-panel__muted table-settings__hint");
    this.startViewClear = button(t("startView.clear"), () => this._update({ start_view: null }), "table-panel__button");
    // The animated effect's controls (wired in `_buildEffect`).
    this.effectSelect = select([]);
    appendEffectOptions(this.effectSelect, (key) => t(/** @type {any} */ (key)));
    this.effectLayerSelect = select([
      ["below", t("effect.below")],
      ["above", t("effect.above")],
    ]);
    this.effectIntensityInput = input("range", { min: "10", max: "100", step: "5" });
    this.effectLayerField = field(t("effect.layer"), this.effectLayerSelect);
    /** The GM's switch for everyone's ghost cursors. */
    this.cursorsInput = input("checkbox");
    this.effectIntensityField = field(t("effect.intensity"), this.effectIntensityInput);
    this.tablePane = this._pane("table");
    this._buildTable();
    /** The players section's switches: `kind.what` (or `ping`) -> checkbox. */
    this.permissionInputs = new Map();
    this.playersPane = this._pane("players");
    this.playersPane.classList.add("table-settings__permissions");
    this._buildPermissions();

    this.creditsPane = this._pane("credits");
    this.performance = new PerformancePanel();
    this.performancePane = this._pane("performance");
    this.performancePane.append(this.performance.element);
    this.element.append(head, this.tabs, this.dicePane, this.looksPane, this.tablePane, this.playersPane, this.creditsPane, this.performancePane);
    propLibrary.on("change", () => this._applyRole());
    this.backdrop.append(this.element);
    root.append(this.backdrop);

    opener.setAttribute("aria-haspopup", "dialog");
    opener.setAttribute("aria-controls", this.element.id);
    opener.setAttribute("aria-expanded", "false");
    opener.addEventListener("click", () => (this.isOpen ? this.close() : this.open()));
    this._applyRole();
  }

  get isOpen() {
    return !this.backdrop.hidden;
  }

  open() {
    if (this.isOpen) return;
    this._returnFocus = /** @type {HTMLElement | null} */ (document.activeElement);
    this.backdrop.hidden = false;
    this.button.setAttribute("aria-expanded", "true");
    this.button.classList.add("is-active");
    this.select(this.section);
    this.closeButton.focus({ preventScroll: true });
  }

  close() {
    if (!this.isOpen) return;
    this.backdrop.hidden = true;
    this.button.setAttribute("aria-expanded", "false");
    this.button.classList.remove("is-active");
    (this._returnFocus || this.button).focus({ preventScroll: true });
  }

  /** @param {Section} section  falls back to the first section the user has */
  select(section) {
    const visible = this._visibleTabs();
    if (!visible.some((tab) => tab.dataset.section === section) && visible.length) {
      section = /** @type {Section} */ (visible[0].dataset.section);
    }
    this.section = section;
    for (const [tab, pane, name] of /** @type {const} */ ([
      [this.diceTab, this.dicePane, "dice"],
      [this.looksTab, this.looksPane, "looks"],
      [this.tableTab, this.tablePane, "table"],
      [this.playersTab, this.playersPane, "players"],
      [this.creditsTab, this.creditsPane, "credits"],
      [this.performanceTab, this.performancePane, "performance"],
    ])) {
      tab.setAttribute("aria-selected", String(name === section));
      tab.tabIndex = name === section ? 0 : -1;
      pane.hidden = name !== section;
    }
    if (section === "dice") this.dicePanel?.show();
    else if (section === "looks") this.looksPanel?.show();
    else if (section === "credits") this._showCredits();
    else if (section === "performance") this.performance.show();
    else if (section === "players" && this.table) this._showPermissions(this.table);
    else if (this.table) this._showTable(this.table);
  }

  /**
   * The user's role: only the GM gets the table and players sections.
   * @param {boolean} isGm
   */
  setGm(isGm) {
    this.isGm = isGm;
    this._applyRole();
  }

  /**
   * The table's current settings (state or `table.updated`).
   * @param {TableInfo} table
   */
  setTable(table) {
    this.table = table;
    // A master plot's table has no players to set permissions for.
    if (this.playersTab.hidden !== this._playersHidden()) this._applyRole();
    if (this.isOpen && this.section === "table") this._showTable(table);
    if (this.isOpen && this.section === "players") this._showPermissions(table);
  }

  _applyRole() {
    this.diceTab.hidden = !this.dicePanel;
    this.looksTab.hidden = !this.looksPanel;
    this.tableTab.hidden = !this.isGm;
    this.playersTab.hidden = this._playersHidden();
    this.creditsTab.hidden = !propLibrary.credited().length;
    // A single section needs no tabs.
    this.tabs.hidden = this._visibleTabs().length < 2;
    if (this.isOpen) this.select(this.section);
  }

  _playersHidden() {
    return !this.isGm || !!this.table?.master;
  }

  _visibleTabs() {
    return [this.diceTab, this.looksTab, this.tableTab, this.playersTab, this.creditsTab, this.performanceTab].filter((tab) => !tab.hidden);
  }

  /** Every credited prop the table knows, by name. */
  _showCredits() {
    const list = element("div", "table-settings__credits");
    for (const def of propLibrary.credited()) {
      const credit = creditElement(def);
      if (credit) list.append(credit);
    }
    this.creditsPane.replaceChildren(list);
  }

  /**
   * @param {Section} section
   * @param {string} label
   */
  _tab(section, label) {
    const tab = button(label, () => this.select(section), "table-settings__tab");
    tab.id = `table-settings-tab-${section}`;
    tab.dataset.section = section;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", `table-settings-${section}`);
    return tab;
  }

  /** @param {Section} section */
  _pane(section) {
    const pane = element("div", "table-settings__pane");
    pane.id = `table-settings-${section}`;
    pane.setAttribute("role", "tabpanel");
    pane.setAttribute("aria-labelledby", `table-settings-tab-${section}`);
    pane.hidden = true;
    return pane;
  }

  _buildTable() {
    // Name.
    this.nameInput.addEventListener("change", () => {
      const name = this.nameInput.value.trim();
      if (name) this._update({ name });
      else if (this.table) this.nameInput.value = this.table.name;
    });

    // Cloth: colour, image (a backdrop, unless it is the pattern), pattern.
    this.colorInput.addEventListener("change", () => this._update({ background_color: this.colorInput.value }));
    this.fileInput.hidden = true;
    this.fileInput.addEventListener("change", () => {
      const file = this.fileInput.files?.[0];
      this.fileInput.value = "";
      if (file) this._cloth(file);
    });
    this.clothStatus.setAttribute("role", "status");
    const imageRow = element("div", "table-settings__row");
    imageRow.append(this.clothPreview, this.imageButton, this.clearButton, this.fileInput, this.clothStatus);
    const cloth = group(t("cloth.title"), field(t("cloth.color"), this.colorInput), imageRow);

    // Defaults for new battlemaps.
    const distance = element("div", "table-settings__distance");
    distance.append(this.amountInput, this.unitSelect);
    for (const control of [this.sizeInput, this.gridColorInput, this.opacityInput, this.amountInput, this.unitSelect]) {
      control.addEventListener("change", () => this._defaults());
    }
    const hint = element("p", "table-panel__muted table-settings__hint", t("defaults.hint"));
    const defaults = group(
      t("defaults.title"),
      hint,
      field(t("map.size"), this.sizeInput),
      field(t("map.color"), this.gridColorInput),
      field(t("map.opacity"), this.opacityInput),
      field(t("map.distance"), distance),
    );

    // Ghost cursors: everyone's pointer on everyone's screen, or nobody's.
    this.cursorsInput.addEventListener("change", () => this._update({ cursors: this.cursorsInput.checked }));
    const cursors = group(
      t("cursors.title"),
      field(t("cursors.share"), this.cursorsInput, "is-check"),
      element("p", "table-panel__muted table-settings__hint", t("cursors.hint")),
    );

    // The start view is saved with the HUD's camera button; here it can only be removed.
    const startView = group(t("startView.title"), this.startViewStatus, this.startViewClear);

    // What the table is and where it opens, then its look, then the defaults for new maps.
    this.tablePane.append(
      field(t("settings.name"), this.nameInput, "is-wide"),
      startView,
      cloth,
      this.patternControls.element,
      this._buildEffect(),
      cursors,
      defaults,
    );
  }

  /** @param {TableInfo} table */
  _showTable(table) {
    setValue(this.nameInput, table.name);
    setValue(this.colorInput, table.background_color || "#171b22");
    const url = table.cloth_image_url || null;
    this.clothPreview.style.backgroundImage = url ? `url("${url.replace(/["\\]/g, "\\$&")}")` : "";
    this.clothPreview.hidden = !url;
    this.clearButton.hidden = !url;
    this.imageButton.disabled = this._uploading;
    this.patternControls.show(table);
    const defaults = readGridDefaults(table.grid_defaults);
    setValue(this.sizeInput, defaults.size);
    setValue(this.gridColorInput, defaults.color);
    setValue(this.opacityInput, Math.round(defaults.opacity * 100));
    setValue(this.amountInput, defaults.amount);
    setValue(this.unitSelect, defaults.unit);
    this.startViewStatus.textContent = t(table.start_view ? "startView.set" : "startView.none");
    this.startViewClear.hidden = !table.start_view;
    this._showEffect(table);
    if (document.activeElement !== this.cursorsInput) this.cursorsInput.checked = table.cursors !== false;
  }

  // ---- Animated table effect (TableEffects.js) ----

  /** @returns {HTMLElement} the effect's group */
  _buildEffect() {
    this.effectSelect.addEventListener("change", () => this._update({ effect: { kind: this.effectSelect.value } }));
    this.effectLayerSelect.addEventListener("change", () =>
      this._update({ effect: { layer: this.effectLayerSelect.value === "above" ? "above" : "below" } }),
    );
    this.effectIntensityInput.addEventListener("change", () =>
      this._update({ effect: { intensity: Number(this.effectIntensityInput.value) / 100 } }),
    );
    const hint = element("p", "table-panel__muted table-settings__hint", t("effect.hint"));
    return group(t("effect.title"), field(t("effect.kind"), this.effectSelect), this.effectLayerField, this.effectIntensityField, hint);
  }

  // ---- What players may create and change (permissions.js) ----

  _buildPermissions() {
    /**
     * @param {string} key  `kind.what`, `ping` or `edit_all`
     * @param {string} label
     * @param {(checked: boolean) => TablePatch} patch
     */
    const check = (key, label, patch) => {
      const box = input("checkbox");
      box.addEventListener("change", () => this._update(patch(box.checked)));
      this.permissionInputs.set(key, box);
      return field(label, box, "is-check");
    };
    const intro = element("p", "table-panel__muted table-settings__hint", t("perm.hint"));
    this.playersPane.append(intro);
    // Past every switch below: they are greyed out while it is on.
    const editAll = check("edit_all", t("perm.editAll"), (on) => ({ player_permissions: { edit_all: on } }));
    const editAllHint = element("p", "table-panel__muted table-settings__hint", t("perm.editAllHint"));
    this.playersPane.append(group(t("perm.editAllTitle"), editAll, editAllHint));
    for (const kind of PERMISSION_KINDS) {
      const properties = element("div", "table-settings__checks");
      properties.setAttribute("role", "group");
      properties.setAttribute("aria-label", t("perm.change"));
      for (const what of Object.keys(PERMISSION_PROPERTIES[kind])) {
        properties.append(check(`${kind}.${what}`, t(/** @type {any} */ (`perm.prop.${what}`)), (on) => ({ player_permissions: { [kind]: { [what]: on } } })));
      }
      const create = check(`${kind}.create`, t("perm.create"), (on) => ({ player_permissions: { [kind]: { create: on } } }));
      create.classList.add("table-settings__create");
      const changeTitle = element("p", "table-settings__subtitle", t("perm.change"));
      this.playersPane.append(group(t(/** @type {any} */ (`perm.${kind}`)), create, changeTitle, properties));
    }
    const ping = check("ping", t("perm.ping"), (on) => ({ player_permissions: { ping: on } }));
    this.playersPane.append(group(t("perm.other"), ping));

    // Listed so the GM sees they exist: players never place these.
    const gmOnly = element("ul", "table-settings__gm-only");
    for (const label of GM_ONLY_KINDS) gmOnly.append(element("li", "", t(label)));
    this.playersPane.append(group(t("perm.gmOnly"), element("p", "table-panel__muted table-settings__hint", t("perm.gmOnlyHint")), gmOnly));
  }

  /** @param {TableInfo} table */
  _showPermissions(table) {
    const permissions = readPermissions(table.player_permissions);
    for (const [key, box] of this.permissionInputs) {
      const [kind, what] = key.split(".");
      /** @type {Record<string, any>} */
      const switches = permissions;
      const value = what ? switches[kind][what] : switches[kind];
      if (document.activeElement !== box) box.checked = value === true;
      if (what) box.disabled = permissions.edit_all;
    }
  }

  /** @param {TableInfo} table */
  _showEffect(table) {
    const effect = readEffect(table.effect);
    setValue(this.effectSelect, effect.kind);
    setValue(this.effectLayerSelect, effect.layer);
    setValue(this.effectIntensityInput, Math.round(effect.intensity * 100));
    this.effectLayerField.hidden = this.effectIntensityField.hidden = effect.kind === "none";
  }

  _defaults() {
    const size = Number(this.sizeInput.value);
    const amount = Number(this.amountInput.value);
    if (!Number.isFinite(size) || size < MIN_CELL || size > 1000 || !(amount > 0) || amount > 1000) {
      if (this.table) this._showTable(this.table);
      return;
    }
    this._update({
      grid_defaults: {
        size,
        color: this.gridColorInput.value,
        opacity: Number(this.opacityInput.value) / 100,
        unit: /** @type {import("./objects/grid.js").Unit} */ (this.unitSelect.value),
        amount: Math.round(amount * 100) / 100,
      },
    });
  }

  /** @param {TablePatch} patch */
  _update(patch) {
    if (this.isGm) this.sync.updateTable(patch);
  }

  /** @param {File | null} file */
  async _cloth(file) {
    if (this._uploading || !this.isGm) return;
    if (file && !file.type.startsWith("image/")) {
      this.notify(t("upload.unsupported", { type: file.type || "?" }));
      return;
    }
    if (file && file.size > this.maxUploadMb * 1024 * 1024) {
      this.notify(t("upload.tooLarge", { name: file.name, size: (file.size / 1024 / 1024).toFixed(1), limit: this.maxUploadMb }));
      return;
    }
    this._uploading = true;
    this.imageButton.disabled = true;
    this.clothStatus.textContent = file ? t("cloth.uploading") : "";
    try {
      // The answer is the table; everyone, this client included, also gets `table.updated`.
      this.setTable(await this.sync.setCloth(file));
    } catch (error) {
      this.notify(t("settings.saveError", { message: error instanceof Error ? error.message : String(error) }));
    } finally {
      this._uploading = false;
      this.imageButton.disabled = false;
      this.clothStatus.textContent = "";
    }
  }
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

/**
 * @param {string} label
 * @param {() => void} onClick
 * @param {string} className
 */
function button(label, onClick, className) {
  const node = document.createElement("button");
  node.type = "button";
  node.className = className;
  node.textContent = label;
  node.addEventListener("click", onClick);
  return node;
}

/**
 * @param {string} type
 * @param {Record<string, string>} [attributes]
 */
function input(type, attributes = {}) {
  const node = document.createElement("input");
  node.type = type;
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

/** @param {[string, string][]} options */
function select(options) {
  const node = document.createElement("select");
  for (const [value, label] of options) node.append(new Option(label, value));
  return node;
}

/**
 * @param {string} label
 * @param {HTMLElement} control
 * @param {string} [modifier]
 */
function field(label, control, modifier = "") {
  const node = document.createElement("label");
  node.className = `table-panel__field ${modifier}`.trim();
  const text = document.createElement("span");
  text.textContent = label;
  node.append(text, control);
  return node;
}

/**
 * @param {string} legend
 * @param {...HTMLElement} children
 */
function group(legend, ...children) {
  const node = document.createElement("fieldset");
  node.className = "table-panel__group";
  const title = document.createElement("legend");
  title.textContent = legend;
  node.append(title, ...children);
  return node;
}

/**
 * Set a control's value unless the user is editing it.
 * @param {HTMLInputElement | HTMLSelectElement} control
 * @param {string | number} value
 */
function setValue(control, value) {
  if (document.activeElement !== control) control.value = String(value);
}
