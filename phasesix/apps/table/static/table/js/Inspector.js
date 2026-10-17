// @ts-check
import { t } from "./i18n.js";
import { NOTE_FONTS, NOTE_SIZES, NOTE_STYLES, readNoteLook } from "./objects/noteStyles.js";
import { BORDER_STYLES, MAX_BORDER_WIDTH, MAX_GLOW, readBorder, readShape, SHAPES } from "./objects/token.js";

/** @typedef {import("./GmActions.js").GmActions} GmActions */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./Selection.js").Selection} Selection */
/** @typedef {import("./types.js").Player} Player */
/** @typedef {import("./types.js").Layer} Layer */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./objects/noteStyles.js").NoteStyle} NoteStyle */
/** @typedef {import("./objects/noteStyles.js").NoteFont} NoteFont */
/** @typedef {import("./objects/noteStyles.js").NoteSize} NoteSize */

const LAYERS = /** @type {const} */ (["map", "objects", "tokens"]);
const BORDER_STYLE_LABELS = /** @type {const} */ ({
  solid: "border.solid",
  double: "border.double",
  dashed: "border.dashed",
  glow: "border.glowStyle",
});

/**
 * GM panel for the selected object(s): name, visibility, lock, layer, stacking, which players
 * control them, for tokens the border and for notes their paper, font and size. With several objects selected, every change applies to
 * all of them; mixed values show as indeterminate / empty.
 */
export class Inspector {
  /**
   * @param {{root: HTMLElement, store: ObjectStore, selection: Selection, actions: GmActions,
   *   players: Player[], onError?: (message: string) => void}} options
   */
  constructor({ root, store, selection, actions, players, onError = () => {} }) {
    this.onError = onError;
    this.store = store;
    this.selection = selection;
    this.actions = actions;
    this.players = players;
    /** @type {TableObject[]} */
    this.objects = [];

    this.element = document.createElement("form");
    this.element.className = "table-panel table-inspector";
    this.element.hidden = true;
    this.element.addEventListener("submit", (event) => event.preventDefault());

    this.title = document.createElement("div");
    this.title.className = "table-panel__title";

    this.nameInput = input("text");
    this.nameInput.maxLength = 200;
    this.nameField = field(t("inspector.name"), this.nameInput, "is-wide");
    this.nameInput.addEventListener("change", () => {
      if (this.objects.length === 1) this.actions.rename(this.objects[0].id, this.nameInput.value.trim());
    });

    this.hiddenInput = input("checkbox");
    this.hiddenInput.addEventListener("change", () => this.actions.setHidden(this._ids(), this.hiddenInput.checked));
    this.lockedInput = input("checkbox");
    this.lockedInput.addEventListener("change", () => this.actions.setLocked(this._ids(), this.lockedInput.checked));

    this.layerSelect = select(LAYERS.map((layer) => [layer, t(`layer.${layer}`)]));
    this.layerField = field(t("inspector.layer"), this.layerSelect);
    this.layerSelect.addEventListener("change", () => {
      const layer = /** @type {Layer} */ (this.layerSelect.value);
      if (LAYERS.includes(layer)) this.actions.setLayer(this._ids(), layer);
    });

    const stack = document.createElement("div");
    stack.className = "table-panel__row";
    stack.append(
      button(t("inspector.front"), () => this.actions.bringToFront(this._ids())),
      button(t("inspector.back"), () => this.actions.sendToBack(this._ids())),
    );

    this.controllers = document.createElement("fieldset");
    this.controllers.className = "table-panel__group";
    const legend = document.createElement("legend");
    legend.textContent = t("inspector.controlledBy");
    this.controllers.append(legend);
    /** @type {Map<number, HTMLInputElement>} */
    this.playerInputs = new Map();
    if (!players.length) {
      const empty = document.createElement("div");
      empty.className = "table-panel__muted";
      empty.textContent = t("inspector.noPlayers");
      this.controllers.append(empty);
    }
    for (const player of players) {
      const box = input("checkbox");
      box.addEventListener("change", () => this.actions.setController(this._ids(), player.user_id, box.checked));
      this.playerInputs.set(player.user_id, box);
      this.controllers.append(field(player.name, box, "is-check"));
    }

    this.borderGroup = document.createElement("fieldset");
    this.borderGroup.className = "table-panel__group";
    const borderLegend = document.createElement("legend");
    borderLegend.textContent = t("border.title");
    this.colorInput = input("color");
    this.widthInput = input("range", { min: "0", max: String(MAX_BORDER_WIDTH), step: "1" });
    this.styleSelect = select(BORDER_STYLES.map((style) => [style, t(BORDER_STYLE_LABELS[style])]));
    this.glowInput = input("range", { min: "0", max: String(MAX_GLOW), step: "1" });
    this.shapeSelect = select(SHAPES.map((shape) => [shape, t(`shape.${shape}`)]));
    this.borderGroup.append(
      borderLegend,
      field(t("border.color"), this.colorInput),
      field(t("border.width"), this.widthInput),
      field(t("border.style"), this.styleSelect),
      field(t("border.glow"), this.glowInput),
      field(t("border.shape"), this.shapeSelect),
    );
    // Live preview while dragging / picking, sent on change.
    this.colorInput.addEventListener("input", () => this._border({ color: this.colorInput.value }, false));
    this.colorInput.addEventListener("change", () => this._border({ color: this.colorInput.value }, true));
    this.widthInput.addEventListener("input", () => this._border({ width: Number(this.widthInput.value) }, false));
    this.widthInput.addEventListener("change", () => this._border({ width: Number(this.widthInput.value) }, true));
    this.glowInput.addEventListener("input", () => this._border({ glow: Number(this.glowInput.value) }, false));
    this.glowInput.addEventListener("change", () => this._border({ glow: Number(this.glowInput.value) }, true));
    this.styleSelect.addEventListener("change", () => {
      const style = /** @type {import("./objects/token.js").BorderStyle} */ (this.styleSelect.value);
      if (BORDER_STYLES.includes(style)) this._border({ style }, true);
    });
    this.shapeSelect.addEventListener("change", () => {
      const shape = /** @type {import("./objects/token.js").TokenShape} */ (this.shapeSelect.value);
      if (SHAPES.includes(shape)) this.actions.setShape(this._tokenIds(), shape);
    });

    this.noteGroup = document.createElement("fieldset");
    this.noteGroup.className = "table-panel__group";
    const noteLegend = document.createElement("legend");
    noteLegend.textContent = t("note.title");
    this.noteStyleSelect = select(Object.entries(NOTE_STYLES).map(([id, style]) => [id, t(style.label)]));
    this.noteFontSelect = select(Object.entries(NOTE_FONTS).map(([id, label]) => [id, t(label)]));
    this.noteSizeSelect = select(Object.entries(NOTE_SIZES).map(([id, size]) => [id, t(size.label)]));
    this.noteGroup.append(
      noteLegend,
      field(t("note.style"), this.noteStyleSelect),
      field(t("note.font"), this.noteFontSelect),
      field(t("note.size"), this.noteSizeSelect),
    );
    this.noteStyleSelect.addEventListener("change", () => {
      const style = /** @type {NoteStyle} */ (this.noteStyleSelect.value);
      // A new paper brings its own font.
      if (Object.hasOwn(NOTE_STYLES, style)) this.actions.setNoteLook(this._noteIds(), { style, font: NOTE_STYLES[style].font });
    });
    this.noteFontSelect.addEventListener("change", () => {
      const font = /** @type {NoteFont} */ (this.noteFontSelect.value);
      if (Object.hasOwn(NOTE_FONTS, font)) this.actions.setNoteLook(this._noteIds(), { font });
    });
    this.noteSizeSelect.addEventListener("change", () => {
      const size = /** @type {NoteSize} */ (this.noteSizeSelect.value);
      if (Object.hasOwn(NOTE_SIZES, size)) this.actions.setNoteLook(this._noteIds(), { size });
    });

    this.element.append(
      this.title,
      this.nameField,
      field(t("inspector.hidden"), this.hiddenInput, "is-check"),
      field(t("inspector.locked"), this.lockedInput, "is-check"),
      this.layerField,
      stack,
      this.controllers,
      this.borderGroup,
      this.noteGroup,
    );
    root.append(this.element);

    const refresh = () => this.update();
    selection.on("change", refresh);
    store.on("changed", (object) => {
      if (this.objects.includes(object)) this.update();
    });
    store.on("removed", refresh);
    store.on("state", refresh);
  }

  /** Show the panel for the current selection when the user is the GM. */
  update() {
    this.objects = [...this.selection.ids]
      .map((id) => this.store.get(id))
      .filter(/** @returns {o is TableObject} */ (o) => !!o);
    const objects = this.objects;
    this.element.hidden = !this.store.me.is_gm || !objects.length;
    if (this.element.hidden) return;

    const single = objects.length === 1;
    this.title.textContent = single ? objects[0].data.name || t("inspector.title") : t("inspector.titleMany", { count: objects.length });
    this.nameField.hidden = !single;
    if (single) setValue(this.nameInput, objects[0].data.name);
    setCheck(this.hiddenInput, objects.map((object) => object.data.hidden));
    setCheck(this.lockedInput, objects.map((object) => object.data.locked));
    const layers = new Set(objects.map((object) => object.data.layer));
    // Measures always lie on the objects layer.
    this.layerField.hidden = objects.some((object) => object.kind === "measure");
    setValue(this.layerSelect, layers.size === 1 ? [...layers][0] : "");
    for (const [userId, box] of this.playerInputs) {
      setCheck(box, objects.map((object) => object.data.controlled_by.includes(userId)));
    }

    const tokens = objects.filter((object) => object.kind === "token");
    this.borderGroup.hidden = !tokens.length;
    if (tokens.length) {
      const border = readBorder(tokens[0].data.data);
      setValue(this.colorInput, border.color);
      setValue(this.widthInput, String(border.width));
      setValue(this.styleSelect, border.style);
      setValue(this.glowInput, String(border.glow));
      setValue(this.shapeSelect, readShape(tokens[0].data.data));
    }

    const notes = objects.filter((object) => object.kind === "note");
    this.noteGroup.hidden = !notes.length;
    if (notes.length) {
      const looks = notes.map((note) => readNoteLook(note.data.data));
      /** @param {"style" | "font" | "size"} key */
      const shared = (key) => (looks.every((look) => look[key] === looks[0][key]) ? looks[0][key] : "");
      setValue(this.noteStyleSelect, shared("style"));
      setValue(this.noteFontSelect, shared("font"));
      setValue(this.noteSizeSelect, shared("size"));
    }

  }

  _ids() {
    return this.objects.map((object) => object.id);
  }

  _noteIds() {
    return this.objects.filter((object) => object.kind === "note").map((object) => object.id);
  }

  _tokenIds() {
    return this.objects.filter((object) => object.kind === "token").map((object) => object.id);
  }

  /**
   * @param {Partial<import("./objects/token.js").Border>} change
   * @param {boolean} final
   */
  _border(change, final) {
    this.actions.setBorder(this._tokenIds(), change, final);
  }
}

/**
 * A checkbox for several objects: checked, unchecked or indeterminate when they differ.
 * @param {HTMLInputElement} box
 * @param {boolean[]} values
 */
function setCheck(box, values) {
  const all = values.every(Boolean);
  const none = !values.some(Boolean);
  box.checked = all;
  box.indeterminate = !all && !none;
}

/**
 * Set a control's value unless the user is editing it.
 * @param {HTMLInputElement | HTMLSelectElement} control
 * @param {string} value
 */
function setValue(control, value) {
  if (document.activeElement === control && control.type !== "select-one") return;
  control.value = value;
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

/** @param {[string, string][]} options */
function select(options) {
  const element = document.createElement("select");
  const blank = document.createElement("option");
  blank.value = "";
  blank.textContent = "–";
  blank.hidden = true;
  element.append(blank);
  for (const [value, label] of options) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    element.append(option);
  }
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
function button(label, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = "table-panel__button";
  element.textContent = label;
  element.addEventListener("click", onClick);
  return element;
}
