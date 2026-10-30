// @ts-check
import { t } from "./i18n.js";
import { DEFAULT_FOG_STYLE, FOG_STYLES, MAX_RANGE, readFog, validRange } from "./objects/fog.js";
import { defaultGrid, MIN_CELL, mod, readGrid, toLocal, UNITS } from "./objects/grid.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./Selection.js").Selection} Selection */
/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./objects/grid.js").Grid} Grid */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** Kinds that can carry a battlemap grid. */
const MAP_KINDS = new Set(["image", "map"]);

/** How long "Remove battlemap" waits for the second click once armed. */
const REMOVE_ARMED_MS = 4000;

/**
 * GM panel for the selected image: turn it into a battlemap and adjust its grid, including
 * "fit grid", where the GM drags a rectangle over one cell of the map, and its fog of war (on or
 * off, its look, the reveal range in the grid's unit, and for the GM "Reset fog"), and for the GM
 * "Remove battlemap", which makes it a plain image again: set apart at the end, it takes a second
 * click within a few seconds, and anything else disarms it. While the GM lets players edit
 * everything, they adjust the grid and the fog of a battlemap too; making one and removing it
 * change its layer, and resetting its fog, which stay the GM's.
 */
export class MapPanel {
  /**
   * @param {{root: HTMLElement, viewport: HTMLElement, overlay: HTMLElement, camera: Camera,
   *   store: ObjectStore, selection: Selection,
   *   onPatch: (id: string, patch: ObjectPatch, final: boolean) => void,
   *   onFogReset?: (id: string) => void, onRemoveBattlemap?: (id: string) => void,
   *   canEditContent?: (object: TableObject) => boolean}} options  `canEditContent`: whether the
   *   user may change the object's data (default: the GM only); `onFogReset`: cover the map
   *   with fog again (`fog.reset`, GM only); `onRemoveBattlemap`: make it a plain image again
   *   (`battlemap.remove`, GM only)
   */
  constructor({ root, viewport, overlay, camera, store, selection, onPatch, onFogReset = () => {}, onRemoveBattlemap = () => {}, canEditContent = () => store.me.is_gm }) {
    this.canEditContent = canEditContent;
    this.onFogReset = onFogReset;
    this.onRemoveBattlemap = onRemoveBattlemap;
    this.viewport = viewport;
    this.camera = camera;
    this.store = store;
    this.selection = selection;
    this.onPatch = onPatch;
    /** @type {TableObject | null} */
    this.target = null;
    this.fitting = false;
    /** @type {{pointerId: number, startX: number, startY: number} | null} */
    this._fitDrag = null;

    this.element = document.createElement("form");
    this.element.className = "table-panel table-map-panel";
    this.element.hidden = true;
    this.element.addEventListener("submit", (event) => event.preventDefault());
    root.append(this.element);

    this.fitRect = document.createElement("div");
    this.fitRect.className = "table-fit-rect";
    this.fitRect.hidden = true;
    overlay.append(this.fitRect);

    this.useButton = panelButton(t("map.use"), () => {
      if (!this.target) return;
      // A new grid takes the table's defaults for new battlemaps.
      this._send({ layer: "map", data: { grid: this._newGrid() } }, true);
    });
    this.fields = document.createElement("div");
    this.fields.className = "table-panel__fields";
    this.enabledInput = input("checkbox");
    this.snapInput = input("checkbox");
    this.sizeInput = input("number", { min: String(MIN_CELL), step: "0.5" });
    this.offsetXInput = input("number", { step: "0.5" });
    this.offsetYInput = input("number", { step: "0.5" });
    this.colorInput = input("color");
    this.opacityInput = input("range", { min: "0", max: "100", step: "1" });
    this.amountInput = input("number", { min: "0.01", max: "1000", step: "0.5" });
    this.unitSelect = document.createElement("select");
    for (const unit of UNITS) this.unitSelect.append(new Option(t(`unit.${unit}`), unit));
    this.fogInput = input("checkbox");
    this.fogStyleSelect = document.createElement("select");
    for (const style of FOG_STYLES) this.fogStyleSelect.append(new Option(t(/** @type {any} */ (`fog.style.${style}`)), style));
    this.rangeInput = input("number", { min: "0.5", max: String(MAX_RANGE), step: "0.5" });
    this.rangeUnit = document.createElement("span");
    this.rangeUnit.className = "table-panel__unit";
    this.resetFogButton = panelButton(t("map.fogReset"), () => {
      if (this.target) this.onFogReset(this.target.id);
    });
    this.resetFogButton.title = t("map.fogResetTitle");
    this.fitButton = panelButton(t("map.fit"), () => this.startFit());
    this.fitHint = document.createElement("div");
    this.fitHint.className = "table-panel__hint";
    this.fitHint.hidden = true;
    this.removeButton = panelButton(t("map.remove"), () => this._remove());
    this.removeButton.classList.add("is-danger");
    this.removeButton.title = t("map.removeTitle");
    this.removeRow = document.createElement("div");
    this.removeRow.className = "table-panel__aside";
    // Screen readers announce the armed "Click again to remove" even where a focused button's
    // new name goes unread.
    this.removeRow.setAttribute("aria-live", "polite");
    this.removeRow.append(this.removeButton);
    /** @type {number | null} the timer while "Remove battlemap" waits for the second click */
    this._removeTimer = null;
    this._onArmedInput = this._onArmedInput.bind(this);
    this._build();

    const refresh = () => this.update();
    selection.on("change", refresh);
    store.on("changed", (object) => {
      if (object === this.target) this.update();
    });
    store.on("removed", refresh);
    store.on("state", refresh);

    this._onFitMove = this._onFitMove.bind(this);
    this._onFitEnd = this._onFitEnd.bind(this);
  }

  /** Show the panel for a single selected image the user may change: the GM any, a player a battlemap. */
  update() {
    const ids = [...this.selection.ids];
    const object = ids.length === 1 ? this.store.get(ids[0]) : undefined;
    const gm = this.store.me.is_gm;
    const editable = !!object && MAP_KINDS.has(object.kind) && this.canEditContent(object);
    const target = object && editable && (gm || readGrid(object.data.data)) ? object : null;
    if (target !== this.target) {
      if (this.fitting) this.cancelFit();
      this.disarmRemove();
    }
    this.target = target;
    this.element.hidden = !target;
    if (!target) return;
    const grid = readGrid(target.data.data);
    this.useButton.hidden = !!grid;
    this.fields.hidden = !grid;
    if (!grid) return;
    this._setValue(this.enabledInput, grid.enabled);
    this._setValue(this.snapInput, grid.snap);
    this._setValue(this.sizeInput, grid.size);
    this._setValue(this.offsetXInput, grid.offsetX);
    this._setValue(this.offsetYInput, grid.offsetY);
    this._setValue(this.colorInput, grid.color);
    this._setValue(this.opacityInput, Math.round(grid.opacity * 100));
    this._setValue(this.amountInput, grid.amount);
    if (document.activeElement !== this.unitSelect) this.unitSelect.value = grid.unit;
    const fog = readFog(target.data.data);
    this._setValue(this.fogInput, !!fog?.enabled);
    if (document.activeElement !== this.fogStyleSelect) this.fogStyleSelect.value = fog?.style ?? DEFAULT_FOG_STYLE;
    this._setValue(this.rangeInput, fog ? fog.range : 6 * grid.amount);
    this.rangeUnit.textContent = t(`unit.${grid.unit}`);
    // Only the GM resets the fog and removes the battlemap, also while players edit everything.
    this.resetFogButton.hidden = !gm;
    this.resetFogButton.disabled = !fog?.enabled;
    this.removeRow.hidden = !gm;
  }

  /** A fresh grid with the table's defaults for new battlemaps. */
  _newGrid() {
    return defaultGrid(this.store.table?.grid_defaults);
  }

  /**
   * Called by the table before its own pointer handling.
   * @param {PointerEvent} event
   * @returns {boolean} true when the event was used for fitting the grid
   */
  handlePointerDown(event) {
    if (!this.fitting || event.button !== 0) return false;
    event.preventDefault();
    this._fitDrag = { pointerId: event.pointerId, startX: event.clientX, startY: event.clientY };
    this.viewport.setPointerCapture(event.pointerId);
    this.viewport.addEventListener("pointermove", this._onFitMove);
    this.viewport.addEventListener("pointerup", this._onFitEnd);
    this.viewport.addEventListener("pointercancel", this._onFitEnd);
    return true;
  }

  startFit() {
    if (!this.target) return;
    this.fitting = true;
    this.viewport.classList.add("is-fitting");
    this.fitHint.hidden = false;
    this.fitButton.hidden = true;
  }

  cancelFit() {
    this.fitting = false;
    this._fitDrag = null;
    this.fitRect.hidden = true;
    this.viewport.classList.remove("is-fitting");
    this.fitHint.hidden = true;
    this.fitButton.hidden = false;
  }

  /** "Remove battlemap": the first click arms the button, a second one while armed removes it. */
  _remove() {
    if (!this.target) return;
    if (this._removeTimer === null) {
      this.removeButton.textContent = t("map.removeConfirm");
      this.removeButton.classList.add("is-armed");
      this._removeTimer = window.setTimeout(() => this.disarmRemove(), REMOVE_ARMED_MS);
      document.addEventListener("pointerdown", this._onArmedInput, true);
      document.addEventListener("keydown", this._onArmedInput, true);
      return;
    }
    const id = this.target.id;
    this.disarmRemove();
    this.onRemoveBattlemap(id);
  }

  /** Back to "Remove battlemap", waiting for a first click again. */
  disarmRemove() {
    if (this._removeTimer === null) return;
    window.clearTimeout(this._removeTimer);
    this._removeTimer = null;
    this.removeButton.textContent = t("map.remove");
    this.removeButton.classList.remove("is-armed");
    document.removeEventListener("pointerdown", this._onArmedInput, true);
    document.removeEventListener("keydown", this._onArmedInput, true);
  }

  /**
   * While armed, any press or key but pressing the button again disarms it.
   * @param {PointerEvent | KeyboardEvent} event
   */
  _onArmedInput(event) {
    const onButton = event.target instanceof Node && this.removeButton.contains(event.target);
    if (!onButton) return this.disarmRemove();
    if (!(event instanceof KeyboardEvent)) return;
    // A held key repeats its click: only a new press counts as the second one.
    if (event.repeat) event.preventDefault();
    else if (event.key !== "Enter" && event.key !== " ") this.disarmRemove();
  }

  _build() {
    const title = document.createElement("div");
    title.className = "table-panel__title";
    title.textContent = t("map.title");
    const distance = document.createElement("span");
    distance.className = "table-panel__distance";
    distance.append(this.amountInput, this.unitSelect);
    const range = document.createElement("span");
    range.className = "table-panel__distance";
    range.append(this.rangeInput, this.rangeUnit);

    this.fields.append(
      field(t("map.grid"), this.enabledInput, "is-check"),
      field(t("map.snap"), this.snapInput, "is-check"),
      field(t("map.fog"), this.fogInput, "is-check"),
      field(t("map.fogStyle"), this.fogStyleSelect, "is-wide"),
      field(t("map.fogRange"), range, "is-wide"),
      this.resetFogButton,
      field(t("map.size"), this.sizeInput),
      field(t("map.offsetX"), this.offsetXInput),
      field(t("map.offsetY"), this.offsetYInput),
      field(t("map.color"), this.colorInput),
      field(t("map.opacity"), this.opacityInput),
      field(t("map.distance"), distance, "is-wide"),
    );
    for (const element of [
      this.enabledInput,
      this.snapInput,
      this.sizeInput,
      this.offsetXInput,
      this.offsetYInput,
      this.colorInput,
      this.opacityInput,
      this.amountInput,
      this.unitSelect,
    ]) {
      element.addEventListener("input", () => this._fromInputs(false));
      element.addEventListener("change", () => this._fromInputs(true));
    }
    this.fogInput.addEventListener("change", () => this._sendFog({ enabled: this.fogInput.checked }, true));
    this.fogStyleSelect.addEventListener("change", () => this._sendFog({ style: this.fogStyleSelect.value }, true));
    for (const [type, final] of /** @type {const} */ ([["input", false], ["change", true]])) {
      this.rangeInput.addEventListener(type, () => {
        const value = Math.round(Number(this.rangeInput.value) * 100) / 100;
        if (validRange(value)) this._sendFog({ range: value }, final);
      });
    }

    const hintText = document.createElement("span");
    hintText.textContent = t("map.fitHint");
    this.fitHint.append(hintText, panelButton(t("map.fitCancel"), () => this.cancelFit()));
    this.fields.append(this.fitButton, this.fitHint, this.removeRow);

    this.element.append(title, this.useButton, this.fields);
  }

  /** @param {boolean} final */
  _fromInputs(final) {
    if (!this.target) return;
    const current = readGrid(this.target.data.data) || this._newGrid();
    const size = Number(this.sizeInput.value);
    if (!Number.isFinite(size) || size < MIN_CELL) return;
    const amount = Number(this.amountInput.value);
    /** @type {Grid} */
    const grid = {
      enabled: this.enabledInput.checked,
      size,
      offsetX: mod(Number(this.offsetXInput.value) || 0, size),
      offsetY: mod(Number(this.offsetYInput.value) || 0, size),
      color: this.colorInput.value || current.color,
      opacity: Number(this.opacityInput.value) / 100,
      unit: UNITS.includes(/** @type {any} */ (this.unitSelect.value)) ? /** @type {Grid["unit"]} */ (this.unitSelect.value) : current.unit,
      amount: amount > 0 && amount <= 1000 ? Math.round(amount * 100) / 100 : current.amount,
      snap: this.snapInput.checked,
    };
    this._send({ data: { grid } }, final);
  }

  /**
   * Change the map's fog settings. The values it has keep their place; a missing range and
   * style stay missing (6 cells, `plain`) until set.
   * @param {{enabled?: boolean, range?: number, style?: string}} change
   * @param {boolean} final
   */
  _sendFog(change, final) {
    if (!this.target) return;
    const raw = this.target.data.data.fog;
    /** @type {{enabled: boolean, range?: number, style?: string}} */
    const fog = { enabled: raw?.enabled === true };
    if (validRange(raw?.range)) fog.range = raw.range;
    if (FOG_STYLES.includes(raw?.style)) fog.style = raw.style;
    this._send({ data: { fog: { ...fog, ...change } } }, final);
  }

  /**
   * @param {ObjectPatch} patch
   * @param {boolean} final  false: local preview only
   */
  _send(patch, final) {
    if (this.target) this.onPatch(this.target.id, patch, final);
  }

  /** @param {PointerEvent} event */
  _onFitMove(event) {
    const drag = this._fitDrag;
    if (!drag || event.pointerId !== drag.pointerId) return;
    const rect = this.camera.rect;
    const left = Math.min(drag.startX, event.clientX) - rect.left;
    const top = Math.min(drag.startY, event.clientY) - rect.top;
    this.fitRect.hidden = false;
    this.fitRect.style.transform = `translate(${left}px, ${top}px)`;
    this.fitRect.style.width = `${Math.abs(event.clientX - drag.startX)}px`;
    this.fitRect.style.height = `${Math.abs(event.clientY - drag.startY)}px`;
  }

  /** @param {PointerEvent} event */
  _onFitEnd(event) {
    const drag = this._fitDrag;
    if (!drag || event.pointerId !== drag.pointerId) return;
    this.viewport.removeEventListener("pointermove", this._onFitMove);
    this.viewport.removeEventListener("pointerup", this._onFitEnd);
    this.viewport.removeEventListener("pointercancel", this._onFitEnd);
    this._fitDrag = null;
    this.fitRect.hidden = true;
    const target = this.target;
    if (event.type === "pointercancel" || !target) return;
    const box = target.serializeTransform();
    const startWorld = this.camera.screenToWorld(drag.startX, drag.startY);
    const endWorld = this.camera.screenToWorld(event.clientX, event.clientY);
    const a = toLocal(box, startWorld.x, startWorld.y);
    const b = toLocal(box, endWorld.x, endWorld.y);
    // Cells are square: average both sides of the dragged rectangle.
    const size = Math.round(((Math.abs(b.x - a.x) + Math.abs(b.y - a.y)) / 2) * 100) / 100;
    if (size < MIN_CELL) return;
    const current = readGrid(target.data.data) || this._newGrid();
    /** @type {Grid} */
    const grid = {
      ...current,
      enabled: true,
      size,
      offsetX: Math.round(mod(Math.min(a.x, b.x), size) * 100) / 100,
      offsetY: Math.round(mod(Math.min(a.y, b.y), size) * 100) / 100,
    };
    this.cancelFit();
    this._send({ data: { grid } }, true);
  }

  /**
   * Set an input's value unless the user is typing in it.
   * @param {HTMLInputElement} element
   * @param {string | number | boolean} value
   */
  _setValue(element, value) {
    if (document.activeElement === element && element.type !== "checkbox") return;
    if (typeof value === "boolean") element.checked = value;
    else element.value = String(value);
  }
}

/**
 * @param {string} type
 * @param {Record<string, string>} [attributes]
 */
function input(type, attributes = {}) {
  const element = document.createElement("input");
  element.type = type;
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
  return element;
}

/**
 * @param {string} label
 * @param {HTMLElement} control
 * @param {string} [modifier]
 */
function field(label, control, modifier = "") {
  const element = document.createElement("label");
  element.className = `table-panel__field ${modifier}`.trim();
  const text = document.createElement("span");
  text.textContent = label;
  element.append(text, control);
  return element;
}

/**
 * @param {string} label
 * @param {() => void} onClick
 */
function panelButton(label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "table-panel__button";
  button.textContent = label;
  button.addEventListener("click", onClick);
  return button;
}
