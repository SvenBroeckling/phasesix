// @ts-check
import { DIE_SIDES } from "./diceModels.js";
import { DICE_SKIN_FAMILIES, diceSkinFamily, diceSkinNames } from "./diceSkins.js";
import { FramePicker } from "./FramePicker.js";
import { IMAGE_KINDS } from "./GmActions.js";
import { t, tOr } from "./i18n.js";
import { readImageEffect } from "./ImageEffects.js";
import { icon } from "./objects/icons.js";
import { AudioObject } from "./objects/AudioObject.js";
import { dieLabel, readDie } from "./objects/DieObject.js";
import { IMAGE_FRAME_NAMES, readImageFrame } from "./objects/imageFrames.js";
import { readPlayback } from "./objects/PlaybackSync.js";
import { isLabel, LABEL_SIZES, NOTE_ALIGNS, NOTE_FONTS, NOTE_INKS, NOTE_SIZES, NOTE_STYLES, readNoteLook } from "./objects/noteStyles.js";
import { MAX_BORDER_WIDTH, readBorder, readShape, SHAPES } from "./objects/token.js";
import { readTokenFrame, tokenLooks } from "./objects/tokenFrames.js";
import { readStoredFlag, writeStoredFlag } from "./storedFlag.js";
import { appendEffectOptions, EFFECT_KINDS } from "./TableEffects.js";
import { ARRANGE_ACTIONS, minCount } from "./selectionGeometry.js";
import { LAYERS } from "./types.js";
import { button, field, input, setValue } from "./ui.js";

/** @typedef {import("./selectionGeometry.js").ArrangeAction} ArrangeAction */

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./GmActions.js").GmActions} GmActions */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./Selection.js").Selection} Selection */
/** @typedef {import("./types.js").Player} Player */
/** @typedef {import("./types.js").Layer} Layer */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./objects/noteStyles.js").NoteStyle} NoteStyle */
/** @typedef {import("./objects/noteStyles.js").NoteFont} NoteFont */
/** @typedef {import("./objects/noteStyles.js").NoteSize} NoteSize */
/** @typedef {import("./objects/noteStyles.js").NoteAlign} NoteAlign */
/** @typedef {import("./objects/noteStyles.js").NoteInk} NoteInk */

/** Phones: the panel is a bottom sheet (see table.css), collapsed to its title by default. */
const SHEET_QUERY = "(max-width: 576px)";
const SHEET_STORAGE_KEY = "table.inspectorExpanded";
/**
 * Room in screen px kept around the selection when the camera brings it above the sheet: the
 * step arrows (44 px and an 8 px gap) and a little air; below a token, also its name, which the
 * lower arrow sits under. The top keeps clear of the back link.
 */
const REVEAL_MARGIN = 60;
const REVEAL_BELOW = 92;
const REVEAL_TOP = 56;
/** A die's value field sends once it rests this long (ms). */
const VALUE_PAUSE_MS = 450;
/**
 * GM panel for the selected object(s): name, visibility, lock, layer, stacking, which players
 * control them, for tokens their frame, colour and shape, for notes their paper, font, size and alignment (text labels also their ink) and for images and battlemaps their
 * animated effect and frame, for dice their type, value (set or rolled) and skin. With several
 * objects selected, every change applies to all of them; mixed values show as indeterminate /
 * empty. A player who selects dice gets their part alone, its controls as far as they may use
 * them (access.js `mayRollDie`, `mayChangeDieSkin`).
 *
 * On phones it is a bottom sheet that shows only its title until expanded. When a new selection
 * or expanding it would put the selection (with its step arrows) under the sheet, the camera
 * pans it into view above.
 */
export class Inspector {
  /**
   * @param {{root: HTMLElement, store: ObjectStore, selection: Selection, actions: GmActions,
   *   players: Player[], camera?: Camera, onError?: (message: string) => void,
   *   mayKeep?: (object: TableObject) => boolean,
   *   onKeep?: (object: TableObject, kind: "handout" | "location") => void}} options
   *   `mayKeep`/`onKeep`: whether a picture can be kept as a handout or location, and keeping it
   *   What shows follows the store's `access`: the whole panel for who manages the table; for a
   *   player the look controls the GM allows for the notes they control, or, while players edit
   *   everything, the whole panel for objects they may move, but for the GM's fields
   */
  constructor({
    root,
    store,
    selection,
    actions,
    players,
    camera,
    onError = () => {},
    mayKeep = () => false,
    onKeep = () => {},
  }) {
    this.onError = onError;
    this.mayKeep = mayKeep;
    this.onKeep = onKeep;
    this.camera = camera || null;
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
    // The sheet's handle on phones; hidden on wider screens, where the panel is always open.
    this.toggle = document.createElement("button");
    this.toggle.type = "button";
    this.toggle.className = "table-inspector__toggle";
    this.toggle.append(icon("arrowUp"));
    this.toggle.addEventListener("click", () => this._setExpanded(!this.expanded));
    const head = document.createElement("div");
    head.className = "table-inspector__head";
    head.append(this.title, this.toggle);
    this._sheet = typeof window.matchMedia === "function" ? window.matchMedia(SHEET_QUERY) : null;
    /** Ids of the selection last brought into view, so store updates don't pan again. */
    this._revealed = "";
    this._revealFrame = 0;
    this._setExpanded(readStoredFlag(SHEET_STORAGE_KEY, false), false);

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
    /**
     * Character tokens: whether players see their status effect icons and civic stars (the GM's
     * switches `hide_status` / `hide_civic`; checked while players see them).
     * @type {Record<"hide_status" | "hide_civic", HTMLInputElement>}
     */
    this.playerViewInputs = { hide_status: input("checkbox"), hide_civic: input("checkbox") };
    for (const [key, box] of /** @type {["hide_status" | "hide_civic", HTMLInputElement][]} */ (Object.entries(this.playerViewInputs))) {
      box.addEventListener("change", () => this.actions.setTokenHide(this._playerViewIds(key), key, !box.checked));
    }
    /** Markers: listed in the saved views menu (`data.navigation`). */
    this.navigationInput = input("checkbox");
    this.navigationInput.addEventListener("change", () => {
      const navigation = this.navigationInput.checked;
      this.actions.apply(this._markerIds(), (object) =>
        object.data.data?.navigation === navigation ? null : { data: { navigation } });
    });

    this.layerSelect = select(LAYERS.map((layer) => [layer, t(`layer.${layer}`)]));
    this.layerField = field(t("inspector.layer"), this.layerSelect);
    this.layerSelect.addEventListener("change", () => {
      const layer = /** @type {Layer} */ (this.layerSelect.value);
      if (LAYERS.includes(layer)) this.actions.setLayer(this._ids(), layer);
    });

    const stack = document.createElement("div");
    stack.className = "table-panel__row";
    stack.append(
      button(t("inspector.front"), () => this.actions.bringToFront(this._ids()), "table-panel__button"),
      button(t("inspector.back"), () => this.actions.sendToBack(this._ids()), "table-panel__button"),
    );

    this.arrangeGroup = document.createElement("div");
    this.arrangeGroup.className = "table-panel__row table-inspector__arrange table-inspector__gm";
    this.arrangeSelect = select(ARRANGE_ACTIONS.map((action) => [action, t(`arrange.${action}`)]));
    this.arrangeSelect.value = "left";
    this.arrangeGroup.append(
      field(t("arrange.title"), this.arrangeSelect, "is-wide"),
      button(t("arrange.apply"), () => this.actions.arrange(this._ids(),
        /** @type {Parameters<GmActions["arrange"]>[1]} */ (this.arrangeSelect.value)), "table-panel__button"),
    );

    this.controllers = document.createElement("fieldset");
    this.controllers.className = "table-panel__group table-inspector__gm";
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
    // The width is the classic frame's line; other frames draw their own.
    this.widthField = field(t("border.width"), this.widthInput);
    this.shapeSelect = select(SHAPES.map((shape) => [shape, t(`shape.${shape}`)]));
    // The frame is a button with the current one; its menu of every frame opens beside the panel.
    this.framePicker = new FramePicker({
      root,
      panel: this.element,
      onPick: (frame) => this.actions.setFrame(this._tokenIds(), frame),
    });
    this.borderGroup.append(
      borderLegend,
      this.framePicker.element,
      field(t("border.color"), this.colorInput),
      this.widthField,
      field(t("border.shape"), this.shapeSelect),
    );
    // Live preview while dragging / picking, sent on change.
    this.colorInput.addEventListener("input", () => this._border({ color: this.colorInput.value }, false));
    this.colorInput.addEventListener("change", () => this._border({ color: this.colorInput.value }, true));
    this.widthInput.addEventListener("input", () => this._border({ width: Number(this.widthInput.value) }, false));
    this.widthInput.addEventListener("change", () => this._border({ width: Number(this.widthInput.value) }, true));
    this.shapeSelect.addEventListener("change", () => {
      const shape = /** @type {import("./objects/token.js").TokenShape} */ (this.shapeSelect.value);
      if (SHAPES.includes(shape)) this.actions.setShape(this._tokenIds(), shape);
    });

    this.noteGroup = document.createElement("fieldset");
    this.noteGroup.className = "table-panel__group table-inspector__notes";
    const noteLegend = document.createElement("legend");
    this.noteLegend = noteLegend;
    this.noteStyleSelect = select(Object.entries(NOTE_STYLES).map(([id, style]) => [id, t(style.label)]));
    this.noteFontSelect = select(Object.entries(NOTE_FONTS).map(([id, label]) => [id, t(label)]));
    this.noteSizeSelect = select(Object.entries(NOTE_SIZES).map(([id, size]) => [id, t(size.label)]));
    this.noteAlignSelect = select(Object.entries(NOTE_ALIGNS).map(([id, label]) => [id, t(label)]));
    this.noteGroup.append(
      noteLegend,
      field(t("note.style"), this.noteStyleSelect),
      field(t("note.font"), this.noteFontSelect),
      field(t("note.size"), this.noteSizeSelect),
      field(t("note.align"), this.noteAlignSelect),
    );
    const inks = this._buildInks();
    this.inkField = inks.group;
    this.inkInputs = inks.inputs;
    this.inkName = inks.name;
    this.noteGroup.append(inks.group);
    /** The note look controls (their rows) by the permission (permissions.js) that guards them. */
    this.noteControls = {
      style: this.noteStyleSelect.closest("label") || this.noteStyleSelect,
      font: this.noteFontSelect.closest("label") || this.noteFontSelect,
      size: this.noteSizeSelect.closest("label") || this.noteSizeSelect,
      align: this.noteAlignSelect.closest("label") || this.noteAlignSelect,
      color: this.inkField,
    };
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
    this.noteAlignSelect.addEventListener("change", () => {
      const align = /** @type {NoteAlign} */ (this.noteAlignSelect.value);
      if (Object.hasOwn(NOTE_ALIGNS, align)) this.actions.setNoteLook(this._noteIds(), { align });
    });

    this.effectGroup = document.createElement("fieldset");
    this.effectGroup.className = "table-panel__group";
    const effectLegend = document.createElement("legend");
    effectLegend.textContent = t("effect.title");
    this.effectSelect = select([]);
    appendEffectOptions(this.effectSelect, (key) => t(/** @type {any} */ (key)));
    this.effectIntensityInput = input("range", { min: "10", max: "100", step: "5" });
    this.effectIntensityField = field(t("effect.intensity"), this.effectIntensityInput);
    const effectHint = document.createElement("p");
    effectHint.className = "table-panel__muted";
    effectHint.textContent = t("effect.imageHint");
    this.effectGroup.append(effectLegend, field(t("effect.kind"), this.effectSelect), this.effectIntensityField, effectHint);
    this.effectSelect.addEventListener("change", () => {
      const kind = this.effectSelect.value;
      if (EFFECT_KINDS.includes(kind)) this.actions.setImageEffect(this._imageIds(), { kind });
    });
    const intensity = () => Number(this.effectIntensityInput.value) / 100;
    this.effectIntensityInput.addEventListener("input", () => this.actions.setImageEffect(this._imageIds(), { intensity: intensity() }, false));
    this.effectIntensityInput.addEventListener("change", () => this.actions.setImageEffect(this._imageIds(), { intensity: intensity() }));

    this.imageFrameGroup = document.createElement("fieldset");
    this.imageFrameGroup.className = "table-panel__group";
    const imageFrameLegend = document.createElement("legend");
    imageFrameLegend.textContent = t("imageFrame.title");
    const imageFrameHint = document.createElement("p");
    imageFrameHint.className = "table-panel__muted";
    imageFrameHint.textContent = t("imageFrame.hint");
    // "none" stands for no frame: "" is the select's blank for differing frames.
    this.imageFrameSelect = select([
      ["none", t("imageFrame.none")],
      ...IMAGE_FRAME_NAMES.map((name) => /** @type {[string, string]} */ ([name, t(/** @type {any} */ (`imageFrame.${name}`))])),
    ]);
    this.imageFrameSelect.addEventListener("change", () => {
      const value = this.imageFrameSelect.value;
      if (value === "none" || IMAGE_FRAME_NAMES.includes(/** @type {any} */ (value))) {
        this.actions.setImageFrame(this._imageIds(), value === "none" ? null : value);
      }
    });
    this.imageFrameGroup.append(imageFrameLegend, field(t("imageFrame.title"), this.imageFrameSelect), imageFrameHint);

    const kept = this._buildKept();
    this.keptGroup = kept.group;
    this.keptLink = kept.link;
    this.keptKind = kept.kind;
    this.keptActions = kept.actions;
    this.keptHint = kept.hint;

    const dice = this._buildDice();
    this.dieGroup = dice.group;
    this.dieSidesSelect = dice.sidesSelect;
    this.dieSidesField = dice.sidesField;
    this.dieValueInput = dice.valueInput;
    this.dieValueField = dice.valueField;
    this.dieRollButton = dice.rollButton;
    this.dieSkinSelect = dice.skinSelect;

    this.audioMixInput = input("range", { min: "0", max: "100", step: "1" });
    this.audioMixField = field(t("inspector.audioMix"), this.audioMixInput);
    this.audioMixField.classList.add("table-inspector__gm");
    const changeAudioMix = (final) => {
      const audio = this.objects.length === 1 ? this.objects[0] : null;
      if (audio instanceof AudioObject && this.store.access.mayManage) {
        audio.setSharedVolume(Number(this.audioMixInput.value) / 100, final);
      }
    };
    this.audioMixInput.addEventListener("input", () => changeAudioMix(false));
    this.audioMixInput.addEventListener("change", () => changeAudioMix(true));

    // Visibility, lock, layer and controllers stay the GM's (`is-editor` hides them).
    const hiddenField = field(t("inspector.hidden"), this.hiddenInput, "is-check");
    const lockedField = field(t("inspector.locked"), this.lockedInput, "is-check");
    this.navigationField = field(t("marker.navigation"), this.navigationInput, "is-check");
    this.playerViewFields = {
      hide_status: field(t("menu.playersSeeStatus"), this.playerViewInputs.hide_status, "is-check"),
      hide_civic: field(t("menu.playersSeeCivic"), this.playerViewInputs.hide_civic, "is-check"),
    };
    for (const gmOnly of [hiddenField, lockedField, this.layerField, ...Object.values(this.playerViewFields)]) {
      gmOnly.classList.add("table-inspector__gm");
    }
    this.element.append(
      head,
      this.nameField,
      hiddenField,
      lockedField,
      this.navigationField,
      this.playerViewFields.hide_status,
      this.playerViewFields.hide_civic,
      this.layerField,
      stack,
      this.arrangeGroup,
      this.controllers,
      this.borderGroup,
      this.noteGroup,
      this.effectGroup,
      this.imageFrameGroup,
      this.keptGroup,
      this.dieGroup,
      this.audioMixField,
    );
    root.append(this.element);

    const refresh = () => this.update();
    selection.on("change", refresh);
    store.on("changed", (object) => {
      if (this.objects.includes(object)) this.update();
    });
    store.on("removed", refresh);
    store.on("state", refresh);
    // "Standard" shows the player's (or the GM's) current choice.
    tokenLooks.on("change", () => {
      if (!this.element.hidden) this.update();
    });
  }

  /**
   * A text label's inks as tiles: each shows letters in that ink with its outline, the way the
   * label draws them, and is named by the ink. Only for text labels: a paper has no ink.
   */
  _buildInks() {
    const group = document.createElement("div");
    group.className = "table-panel__field is-wide table-inspector__ink-field";
    const title = document.createElement("span");
    title.id = "table-inspector-ink-title";
    title.textContent = t("note.ink");
    const tiles = document.createElement("div");
    tiles.className = "table-inspector__inks";
    tiles.setAttribute("role", "radiogroup");
    tiles.setAttribute("aria-labelledby", title.id);
    /** @type {Map<NoteInk, HTMLInputElement>} */
    const inputs = new Map();
    for (const [ink, { label }] of /** @type {[NoteInk, {label: any}][]} */ (Object.entries(NOTE_INKS))) {
      const name = t(label);
      const tile = document.createElement("label");
      tile.className = "table-inspector__ink";
      tile.dataset.noteInk = ink;
      tile.title = name;
      const radio = input("radio");
      radio.name = "table-inspector-ink";
      radio.value = ink;
      radio.setAttribute("aria-label", name);
      radio.addEventListener("change", () => {
        if (radio.checked) this.actions.setNoteLook(this._labelIds(), { ink });
      });
      const sample = document.createElement("span");
      sample.className = "table-inspector__ink-sample";
      sample.setAttribute("aria-hidden", "true");
      sample.textContent = "Aa";
      tile.append(radio, sample);
      tiles.append(tile);
      inputs.set(ink, radio);
    }
    const name = document.createElement("span");
    name.className = "table-inspector__frame-name";
    group.append(title, tiles, name);
    return { group, inputs, name };
  }

  /**
   * A picture's handout or map in the plot (the GM's): its name, linking to the plot in a new
   * tab, or the buttons that keep it.
   */
  _buildKept() {
    const group = document.createElement("fieldset");
    group.className = "table-panel__group table-inspector__kept table-inspector__gm";
    const legend = document.createElement("legend");
    legend.textContent = t("kept.title");
    const line = document.createElement("p");
    line.className = "table-inspector__kept-line";
    const kind = document.createElement("span");
    kind.className = "table-inspector__kept-kind";
    const link = document.createElement("a");
    link.className = "table-inspector__kept-link";
    link.target = "_blank";
    link.rel = "noopener";
    link.title = t("kept.opens");
    const opens = document.createElement("span");
    opens.className = "table-inspector__kept-opens";
    opens.id = "table-inspector-kept-opens";
    opens.textContent = t("kept.opens");
    opens.hidden = true;
    link.setAttribute("aria-describedby", opens.id);
    const linkText = document.createElement("span");
    link.append(linkText, icon("external"));
    link.lastElementChild?.setAttribute("aria-hidden", "true");
    line.append(kind, link, opens);
    const hint = document.createElement("p");
    hint.className = "table-panel__muted";
    hint.textContent = t("kept.renameHint");
    const actions = document.createElement("div");
    actions.className = "table-panel__row";
    actions.append(
      button(t("keep.asHandout"), () => this._keep("handout"), "table-panel__button"),
      button(t("keep.asMap"), () => this._keep("location"), "table-panel__button"),
    );
    group.append(legend, line, hint, actions);
    return { group, link, kind, actions, hint, line };
  }

  /** @param {"handout" | "location"} kind */
  _keep(kind) {
    const object = this.objects.length === 1 ? this.objects[0] : null;
    if (object && this.mayKeep(object)) this.onKeep(object, kind);
  }

  /**
   * Show the selected picture's handout or map, or the buttons to keep it; hidden for anything
   * else, several objects, players and tables that keep nothing.
   * @param {TableObject[]} objects
   * @param {boolean} gm
   */
  _showKept(objects, gm) {
    const object = objects.length === 1 && gm && IMAGE_KINDS.has(objects[0].kind) ? objects[0] : null;
    const item = object?.data.plot_item;
    const keepable = !!object && this.mayKeep(object);
    this.keptGroup.hidden = !item && !keepable;
    if (this.keptGroup.hidden) return;
    const line = /** @type {HTMLElement} */ (this.keptLink.parentElement);
    line.hidden = !item;
    this.keptHint.hidden = !item;
    this.keptActions.hidden = !!item;
    if (!item) return;
    this.keptKind.textContent = t(item.kind === "location" ? "kept.map" : "kept.handout");
    /** @type {HTMLElement} */ (this.keptLink.firstElementChild).textContent = item.name;
    this.keptLink.href = item.url;
  }

  /**
   * A die's type (the GM's), its value with "Roll" beside it, and its skin, the skins grouped
   * by their families as in the dice settings.
   */
  _buildDice() {
    const group = document.createElement("fieldset");
    group.className = "table-panel__group table-inspector__dice";
    const legend = document.createElement("legend");
    legend.textContent = t("die.title");
    const sidesSelect = select(DIE_SIDES.map((sides) => [String(sides), t("die.type", { sides })]));
    const sidesField = field(t("die.sides"), sidesSelect);
    sidesSelect.addEventListener("change", () => {
      const sides = Number(sidesSelect.value);
      if (DIE_SIDES.includes(sides)) this.actions.setDieSides(this._dieIds(), sides);
    });
    const valueInput = input("number", { min: "1", max: "20", step: "1" });
    const valueField = field(t("die.value"), valueInput);
    // Sent once the value rests (a spinner or arrow keys step through several), at once on
    // Enter or when the field is left.
    let timer = 0;
    /** @type {TableObject | null} */
    let editing = null;
    const send = () => {
      window.clearTimeout(timer);
      const die = editing;
      editing = null;
      if (!die || !this.store.get(die.id)) return;
      const { sides, value } = readDie(die.data.data);
      const wanted = Math.round(Number(valueInput.value));
      if (!Number.isFinite(wanted) || wanted < 1 || wanted > sides) {
        if (this.objects.includes(die)) setValue(valueInput, String(value), true);
        return;
      }
      if (wanted !== value && !this.actions.dice([die.id], "set", wanted)) this.onError(t("die.offline"));
    };
    for (const type of ["input", "change"]) {
      valueInput.addEventListener(type, () => {
        const die = this.objects.length === 1 ? this.objects[0] : null;
        if (!die || die.kind !== "die") return;
        editing = die;
        window.clearTimeout(timer);
        timer = window.setTimeout(send, VALUE_PAUSE_MS);
      });
    }
    valueInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") send();
    });
    valueInput.addEventListener("blur", send);
    const rollButton = button(t("die.roll"), () => this._dice("roll"), "table-panel__button table-inspector__roll");
    rollButton.title = t("die.keysHint");
    const row = document.createElement("div");
    row.className = "table-inspector__die-value";
    row.append(valueField, rollButton);
    const skinSelect = document.createElement("select");
    const names = diceSkinNames();
    for (const family of DICE_SKIN_FAMILIES) {
      const optgroup = document.createElement("optgroup");
      optgroup.label = tOr(`dice.family.${family}`, family);
      for (const name of names.filter((one) => diceSkinFamily(one) === family)) {
        const option = document.createElement("option");
        option.value = name;
        option.textContent = tOr(`dice.skin.${name}`, name);
        optgroup.append(option);
      }
      skinSelect.append(optgroup);
    }
    const skinField = field(t("die.skin"), skinSelect, "is-wide");
    skinSelect.addEventListener("change", () => {
      if (names.includes(skinSelect.value)) this.actions.setDieSkin(this._dieIds(), skinSelect.value);
    });
    group.append(legend, sidesField, row, skinField);
    return { group, sidesSelect, sidesField, valueInput, valueField, rollButton, skinSelect };
  }

  /**
   * Set or roll the selected dice; offline nothing is sent.
   * @param {"set" | "roll"} action
   * @param {number} [value]
   */
  _dice(action, value) {
    if (!this.actions.dice(this._dieIds(), action, value)) this.onError(t("die.offline"));
  }

  /**
   * Show the selected dice: the shared type and skin, the value of a single one; what the user
   * may not change is disabled.
   * @param {TableObject[]} dice
   */
  _showDice(dice) {
    const access = this.store.access;
    const read = dice.map((die) => readDie(die.data.data));
    const sides = new Set(read.map((die) => die.sides));
    const skins = new Set(read.map((die) => die.skin));
    this.dieSidesField.hidden = !access.mayManage;
    setValue(this.dieSidesSelect, sides.size === 1 ? String(read[0].sides) : "", true);
    const single = dice.length === 1;
    this.dieValueField.hidden = !single;
    if (single) {
      this.dieValueInput.max = String(read[0].sides);
      setValue(this.dieValueInput, String(read[0].value), true);
    }
    const mayRoll = dice.every((die) => access.mayRollDie(die));
    this.dieValueInput.disabled = !mayRoll;
    this.dieRollButton.disabled = !mayRoll;
    // A skin outside the list (an older client's) shows blank.
    this.dieSkinSelect.value = skins.size === 1 ? read[0].skin : "";
    this.dieSkinSelect.disabled = !dice.every((die) => access.mayChangeDieSkin(die));
  }

  /**
   * Show the tokens' frame on the picker: their shared choice ("" Standard, null when they
   * differ), Standard as the first token's default frame, in its shape and colour.
   * @param {TableObject[]} tokens
   */
  _showFrames(tokens) {
    const own = tokens.map((token) => readTokenFrame(token.data.data) || "");
    this.framePicker.set({
      value: own.every((frame) => frame === own[0]) ? own[0] : null,
      fallback: tokenLooks.defaultFor(tokens[0].data),
      shape: readShape(tokens[0].data.data),
      color: readBorder(tokens[0].data.data).color,
    });
    // The width only draws the classic frame.
    this.widthField.hidden = !tokens.every((token) => tokenLooks.frameFor(token.data) === "classic");
  }

  /**
   * Show the panel for the current selection when the user is the GM, or a player who edits
   * everything (without the GM's fields) or may restyle the selected notes.
   */
  update() {
    this.objects = [...this.selection.ids]
      .map((id) => this.store.get(id))
      .filter(/** @returns {o is TableObject} */ (o) => !!o);
    const objects = this.objects;
    const access = this.store.access;
    const gm = access.mayManage;
    const movable = objects.length > 0 && objects.every((object) => access.mayEdit(object));
    const editor = access.editsAll && movable;
    /** A note property the user may set (permissions.js). @param {string} what */
    const playerMay = (what) => access.may("note", what);
    // A player gets the note look controls of the notes they control, as far as the GM allows.
    const playerNotes =
      !gm &&
      !editor &&
      movable &&
      objects.every((object) => object.kind === "note") &&
      // The colour switch guards a label's ink; a paper's colour has no control here.
      Object.keys(this.noteControls).some((what) => playerMay(what) && (what !== "color" || objects.every((object) => isLabel(object.data.data))));
    // A player gets the dice part for the dice they select, its controls as far as they may.
    const dice = objects.filter((object) => object.kind === "die");
    const playerDice = !gm && !editor && objects.length > 0 && dice.length === objects.length && !access.readOnly;
    this.element.classList.toggle("is-player", playerNotes || playerDice);
    this.element.classList.toggle("is-editor", editor);
    for (const [what, row] of Object.entries(this.noteControls)) row.hidden = !gm && !editor && !playerMay(what);
    // GM info is edited in its card (GmInfos), which knows its rules (always hidden, no layer).
    this.element.hidden = !(gm || editor || playerNotes || playerDice) || !objects.length || objects.some((object) => object.kind === "gminfo");
    if (this.element.hidden) {
      this._revealed = "";
      this.framePicker.close();
      return;
    }
    const key = this._ids().join(" ");
    if (key !== this._revealed) {
      this._revealed = key;
      // Another selection: a menu opened for the last one closes.
      this.framePicker.close();
      this._scheduleReveal();
    }

    const single = objects.length === 1;
    // A marker without a name of its own is called by its style.
    const style = single && objects[0].kind === "marker" ? objects[0].data.data?.style : null;
    const fallback = style ? t(`marker.style.${style}`) : objects[0].kind === "die" ? dieLabel(objects[0].data) : t("inspector.title");
    this.title.textContent = single ? objects[0].data.name || fallback : t("inspector.titleMany", { count: objects.length });
    this.nameField.hidden = !single;
    if (single) setValue(this.nameInput, objects[0].data.name, true);
    const audio = single && objects[0] instanceof AudioObject ? objects[0] : null;
    this.audioMixField.hidden = !gm || !audio;
    if (audio) setValue(this.audioMixInput, String(Math.round(readPlayback(audio.data.data.playback).volume * 100)), true);
    setCheck(this.hiddenInput, objects.map((object) => object.data.hidden));
    setCheck(this.lockedInput, objects.map((object) => object.data.locked));
    // Only for a selection of markers alone.
    const markers = objects.every((object) => object.kind === "marker");
    this.navigationField.hidden = !markers;
    if (markers) setCheck(this.navigationInput, objects.map((object) => object.data.data?.navigation === true));
    const layers = new Set(objects.map((object) => object.data.layer));
    // Measures always lie on the objects layer.
    this.layerField.hidden = objects.some((object) => object.kind === "measure");
    setValue(this.layerSelect, layers.size === 1 ? [...layers][0] : "", true);
    const arrangeCount = this.actions.arrangementObjects(this._ids()).length;
    this.arrangeGroup.hidden = !gm || arrangeCount < 2;
    for (const option of this.arrangeSelect.options) {
      option.disabled = arrangeCount < minCount(/** @type {ArrangeAction} */ (option.value));
    }
    if (arrangeCount < minCount(/** @type {ArrangeAction} */ (this.arrangeSelect.value))) this.arrangeSelect.value = "left";
    for (const [userId, box] of this.playerInputs) {
      setCheck(box, objects.map((object) => object.data.controlled_by.includes(userId)));
    }

    for (const [key, box] of /** @type {["hide_status" | "hide_civic", HTMLInputElement][]} */ (Object.entries(this.playerViewInputs))) {
      const having = this._playerViewTokens(key);
      this.playerViewFields[key].hidden = !gm || !having.length;
      if (having.length) setCheck(box, having.map((object) => object.data.data?.[key] !== true));
    }

    const tokens = objects.filter((object) => object.kind === "token");
    this.borderGroup.hidden = !tokens.length;
    if (!tokens.length) this.framePicker.close();
    if (tokens.length) {
      const border = readBorder(tokens[0].data.data);
      setValue(this.colorInput, border.color, true);
      setValue(this.widthInput, String(border.width), true);
      setValue(this.shapeSelect, readShape(tokens[0].data.data), true);
      this._showFrames(tokens);
    }

    const notes = objects.filter((object) => object.kind === "note");
    this.noteGroup.hidden = !notes.length;
    if (notes.length) {
      const looks = notes.map((note) => readNoteLook(note.data.data));
      /** @param {"style" | "font" | "size" | "align" | "ink"} key */
      const shared = (key) => (looks.every((look) => look[key] === looks[0][key]) ? looks[0][key] : "");
      setValue(this.noteStyleSelect, shared("style"), true);
      setValue(this.noteFontSelect, shared("font"), true);
      setValue(this.noteSizeSelect, shared("size"), true);
      setValue(this.noteAlignSelect, shared("align"), true);
      // Text labels alone: the group is called "Text" and has the ink; a paper has none.
      const labels = notes.every((note) => isLabel(note.data.data));
      this.noteLegend.textContent = t(labels ? "note.labelTitle" : "note.title");
      // The heading sizes are for labels: a paper shows a word or two of them.
      for (const option of this.noteSizeSelect.options) {
        if (LABEL_SIZES.has(option.value)) option.hidden = !labels && option.value !== shared("size");
      }
      if (!labels) this.inkField.hidden = true;
      else {
        const ink = /** @type {NoteInk | ""} */ (shared("ink"));
        for (const [value, radio] of this.inkInputs) radio.checked = value === ink;
        this.inkName.textContent = ink ? t(NOTE_INKS[ink].label) : "–";
      }
    }

    const images = objects.filter((object) => IMAGE_KINDS.has(object.kind));
    this.effectGroup.hidden = !images.length;
    if (images.length) {
      const effects = images.map((image) => readImageEffect(image.data.data));
      const kinds = new Set(effects.map((effect) => effect.kind));
      setValue(this.effectSelect, kinds.size === 1 ? effects[0].kind : "", true);
      setValue(this.effectIntensityInput, String(Math.round(effects[0].intensity * 100)), true);
      this.effectIntensityField.hidden = kinds.size === 1 && kinds.has("none");
    }
    this.dieGroup.hidden = !dice.length;
    if (dice.length) this._showDice(dice);
    this._showKept(objects, gm);
    this.imageFrameGroup.hidden = !images.length;
    if (images.length) {
      const frames = new Set(images.map((image) => readImageFrame(image.data.data) || "none"));
      setValue(this.imageFrameSelect, frames.size === 1 ? [...frames][0] : "", true);
    }

  }

  /** Whether the sheet is expanded on phones (it is always open on wider screens). */
  get isSheet() {
    return !!this._sheet?.matches;
  }

  /**
   * @param {boolean} expanded
   * @param {boolean} [remember]
   */
  _setExpanded(expanded, remember = true) {
    this.expanded = expanded;
    this.element.classList.toggle("is-collapsed", !expanded);
    this.toggle.setAttribute("aria-expanded", String(expanded));
    const label = t(expanded ? "inspector.collapse" : "inspector.expand");
    this.toggle.title = label;
    this.toggle.setAttribute("aria-label", label);
    if (remember) writeStoredFlag(SHEET_STORAGE_KEY, expanded, false);
    if (!expanded) this.framePicker?.close();
    // Only the opened sheet can cover the selection; collapsing (the default it starts with)
    // uncovers it.
    if (expanded) this._scheduleReveal();
  }

  /**
   * Bring the selection into view above the sheet on the next frame, once no drag or pan holds
   * it: a press that selects a token may go on to drag it.
   */
  _scheduleReveal() {
    if (!this.camera || this._revealFrame) return;
    this._revealFrame = requestAnimationFrame(() => {
      this._revealFrame = 0;
      const camera = this.camera;
      if (!camera || !this.isSheet || this.element.hidden) return;
      if (camera.isPanning || document.body.classList.contains("is-transforming")) {
        window.addEventListener("pointerup", () => this._scheduleReveal(), { once: true });
        return;
      }
      this._reveal(camera);
    });
  }

  /** @param {Camera} camera */
  _reveal(camera) {
    if (!this.objects.length) return;
    const rect = camera.rect;
    const sheetTop = this.element.getBoundingClientRect().top - rect.top;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const object of this.objects) {
      const { x, y, width, height } = object.data;
      const a = camera.worldToScreen(x, y);
      const b = camera.worldToScreen(x + width, y + height);
      minX = Math.min(minX, a.x);
      minY = Math.min(minY, a.y);
      maxX = Math.max(maxX, b.x);
      maxY = Math.max(maxY, b.y);
    }
    const top = REVEAL_TOP;
    const bottom = sheetTop;
    const dy = shiftInto(minY - REVEAL_MARGIN, maxY + REVEAL_BELOW, top, bottom);
    const dx = shiftInto(minX - REVEAL_MARGIN, maxX + REVEAL_MARGIN, 0, rect.width);
    if (dx || dy) camera.panBy(dx, dy);
  }

  _ids() {
    return this.objects.map((object) => object.id);
  }

  /**
   * The selected character tokens that have what `key` hides from players.
   * @param {"hide_status" | "hide_civic"} key
   */
  _playerViewTokens(key) {
    const shown = key === "hide_status" ? "status_effects" : "civic";
    return this.objects.filter((object) => object.kind === "token" && object.data.data?.[shown] != null);
  }

  /** @param {"hide_status" | "hide_civic"} key */
  _playerViewIds(key) {
    return this._playerViewTokens(key).map((object) => object.id);
  }


  _markerIds() {
    return this.objects.filter((object) => object.kind === "marker").map((object) => object.id);
  }

  _noteIds() {
    return this.objects.filter((object) => object.kind === "note").map((object) => object.id);
  }

  _labelIds() {
    return this.objects.filter((object) => object.kind === "note" && isLabel(object.data.data)).map((object) => object.id);
  }

  _imageIds() {
    return this.objects.filter((object) => IMAGE_KINDS.has(object.kind)).map((object) => object.id);
  }

  _dieIds() {
    return this.objects.filter((object) => object.kind === "die").map((object) => object.id);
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
 * How far to move the span [from, to] so it lies within [min, max]; not at all when it is longer
 * than the room (a battlemap): the view stays where the user put it.
 * @param {number} from
 * @param {number} to
 * @param {number} min
 * @param {number} max
 */
function shiftInto(from, to, min, max) {
  if (to - from > max - min) return 0;
  if (from < min) return min - from;
  if (to > max) return max - to;
  return 0;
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
