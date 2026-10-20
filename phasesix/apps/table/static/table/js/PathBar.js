// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { PATH_MARKERS } from "./objects/pathExtras.js";
import { PATH_LIMITS } from "./objects/pathData.js";
import { PATH_KIND } from "./objects/PathObject.js";
import { MOTION_GROUPS, MOTION_SPEEDS, motionFits, PATH_MOTIONS } from "./objects/pathMotions.js";
import { PATH_STYLES, pathStyle } from "./objects/pathStyles.js";
import { PathStylePicker } from "./PathStylePicker.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./Selection.js").Selection} Selection */
/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./objects/PathObject.js").PathObject} PathObject */
/** @typedef {import("./PathTool.js").PathTool} PathTool */

/** Gap between the path and the bar, screen px. */
const GAP = 14;

/**
 * A bar below a selected path for whoever may change it: style, colour, width, start and end
 * markers, the label, edit mode with its node tools, and delete (GM). It shares the measure
 * bar's look.
 */
export class PathBar {
  /**
   * @param {{overlay: HTMLElement, camera: Camera, store: ObjectStore, selection: Selection,
   *   tool: PathTool, canEdit: (object: TableObject) => boolean, canDelete: () => boolean,
   *   may?: (what: string) => boolean,
   *   onPatch: (id: string, patch: ObjectPatch, final: boolean) => void,
   *   onDelete: (id: string) => void}} options  `may`: whether the user may change a property
   *   (style, color, markers, ...) of paths, see permissions.js
   */
  constructor({ overlay, camera, store, selection, tool, canEdit, canDelete, may = () => true, onPatch, onDelete }) {
    this.camera = camera;
    this.store = store;
    this.selection = selection;
    this.tool = tool;
    this.canEdit = canEdit;
    this.canDelete = canDelete;
    this.may = may;
    this.onPatch = onPatch;
    this.onDelete = onDelete;
    /** @type {PathObject | null} */
    this.target = null;

    this.element = document.createElement("div");
    this.element.className = "table-measure-bar table-path-bar";
    this.element.setAttribute("role", "toolbar");
    this.element.setAttribute("aria-label", t("path.title"));
    this.element.hidden = true;
    // Part of the table's overlay: keep presses (and keys typed into the fields) from the table.
    this.element.addEventListener("pointerdown", (event) => event.stopPropagation());

    // A new style starts with its own colour; the path keeps its width and spacing.
    this.style = new PathStylePicker({
      onPick: (id) => {
        const style = PATH_STYLES[id];
        if (!style || !this.target) return;
        const { width, spacing } = this.target.pathData;
        this._patchData({ style: id, ...style.defaults, width, spacing });
      },
    });

    this.color = document.createElement("input");
    this.color.type = "color";
    this.color.className = "table-path-bar__color";
    this.color.title = t("path.color");
    this.color.setAttribute("aria-label", t("path.color"));
    this.color.addEventListener("input", () => this._patchData({ color: this.color.value }, false));
    this.color.addEventListener("change", () => this._patchData({ color: this.color.value }));

    this.width = document.createElement("input");
    this.width.type = "range";
    this.width.min = String(PATH_LIMITS.minWidth);
    this.width.max = String(PATH_LIMITS.maxWidth);
    this.width.className = "table-measure-bar__angle";
    this.width.title = t("path.width");
    this.width.setAttribute("aria-label", t("path.width"));
    this.width.addEventListener("input", () => this._patchData({ width: Number(this.width.value) }, false));
    this.width.addEventListener("change", () => this._patchData({ width: Number(this.width.value) }));

    /** Distance between stamps (footprints, leaves, dashes), for styles that have any. */
    this.spacing = document.createElement("input");
    this.spacing.type = "range";
    this.spacing.min = String(PATH_LIMITS.minSpacing);
    this.spacing.max = String(PATH_LIMITS.maxSpacing);
    this.spacing.step = "0.05";
    this.spacing.className = "table-measure-bar__angle table-path-bar__spacing";
    this.spacing.title = t("path.spacing");
    this.spacing.setAttribute("aria-label", t("path.spacing"));
    this.spacing.addEventListener("input", () => this._patchData({ spacing: Number(this.spacing.value) }, false));
    this.spacing.addEventListener("change", () => this._patchData({ spacing: Number(this.spacing.value) }));

    const looks = group();
    this.looksGroup = looks;
    looks.append(this.style.element, this.color, this.width, this.spacing);

    /** The path's motion (only those that fit its style) and how fast it plays. */
    this.motion = document.createElement("select");
    this.motion.className = "table-path-bar__select table-path-bar__motion";
    this.motion.title = t("path.motion");
    this.motion.setAttribute("aria-label", t("path.motion"));
    this.motion.addEventListener("change", () => this._patchData({ motion: this.motion.value }));
    /** The style the motion options were built for. */
    this._motionStyle = "";
    this.speed = document.createElement("select");
    this.speed.className = "table-path-bar__select";
    this.speed.title = t("path.motionSpeed");
    this.speed.setAttribute("aria-label", t("path.motionSpeed"));
    for (const [value, key] of /** @type {const} */ ([
      [MOTION_SPEEDS[0], "path.speed.slow"],
      [MOTION_SPEEDS[1], "path.speed.normal"],
      [MOTION_SPEEDS[2], "path.speed.fast"],
    ])) {
      this.speed.append(new Option(t(key), String(value)));
    }
    this.speed.addEventListener("change", () => this._patchData({ motion_speed: Number(this.speed.value) }));
    const motion = group();
    this.motionGroup = motion;
    motion.append(this.motion, this.speed);

    this.start = markerSelect(t("path.start"));
    this.start.addEventListener("change", () => this._patchData({ start: this.start.value }));
    this.end = markerSelect(t("path.end"));
    this.end.addEventListener("change", () => this._patchData({ end: this.end.value }));
    const markers = group();
    this.markersGroup = markers;
    markers.append(this.start, this.end);

    this.label = document.createElement("input");
    this.label.type = "text";
    this.label.maxLength = PATH_LIMITS.maxLabel;
    this.label.className = "table-path-bar__label";
    this.label.placeholder = t("path.label");
    this.label.setAttribute("aria-label", t("path.label"));
    this.label.addEventListener("change", () => this._patchData({ label: this.label.value }));
    this.label.addEventListener("keydown", (event) => {
      event.stopPropagation();
      if (event.key === "Enter") this.label.blur();
    });
    this.side = document.createElement("button");
    this.side.type = "button";
    this.side.className = "table-measure-bar__button table-path-bar__side";
    this.side.addEventListener("click", () => {
      const below = this.target?.data.data.label_side === "below";
      this._patchData({ label_side: below ? "above" : "below" });
    });
    const labels = group();
    this.labelsGroup = labels;
    labels.append(this.label, this.side);

    // The whole path smooth (automatic handles everywhere) or cornered (straight segments).
    this.smoothButton = iconButton("pathSmooth", t("path.smoothToggle"), () => {
      const target = this.target;
      if (target) this.tool.setSmooth(target.id, this.smoothButton.getAttribute("aria-pressed") !== "true");
    });
    this.editButton = iconButton("pathNodes", t("path.edit"), () => {
      const target = this.target;
      if (!target) return;
      if (this.tool.editing?.id === target.id) this.tool.stopEditing();
      else this.tool.edit(target.id);
    });
    this.nodeType = iconButton("nodeSmooth", t("path.nodeType"), () => this.tool.toggleNodeType());
    this.deleteNode = iconButton("nodeDelete", t("path.deleteNode"), () => this.tool.deleteNode());
    const editing = group();
    this.editingGroup = editing;
    editing.append(this.smoothButton, this.editButton, this.nodeType, this.deleteNode);

    const remove = iconButton("trash", t("menu.delete"), () => {
      if (this.target) this.onDelete(this.target.id);
    });
    remove.classList.add("is-danger");
    this.removeGroup = group();
    this.removeGroup.append(remove);

    this.element.append(looks, motion, markers, labels, editing, this.removeGroup);
    overlay.append(this.element);

    const refresh = () => this.update();
    selection.on("change", refresh);
    store.on("changed", (object) => {
      if (object === this.target) this.update();
    });
    store.on("moved", (object) => {
      if (object === this.target) this._place();
    });
    store.on("removed", refresh);
    store.on("state", refresh);
    camera.on("change", () => this._place());
  }

  /** Show the bar for a single selected path the user may change. */
  update() {
    const ids = [...this.selection.ids];
    const object = ids.length === 1 ? this.store.get(ids[0]) : undefined;
    this.target = object && object.kind === PATH_KIND && this.canEdit(object) ? /** @type {PathObject} */ (object) : null;
    this.element.hidden = !this.target;
    if (!this.target) {
      this.style.close();
      return;
    }
    const data = this.target.pathData;
    const style = pathStyle(data.style);
    this.style.set(data.style, data.color);
    if (document.activeElement !== this.spacing) this.spacing.value = String(data.spacing);
    this.spacing.hidden = style.spaced === false;
    this._showMotion(data.style, data);
    if (document.activeElement !== this.color) this.color.value = data.color;
    if (document.activeElement !== this.width) this.width.value = String(Math.round(data.width));
    this.width.title = `${t("path.width")} ${Math.round(data.width)}`;
    this.start.value = data.start;
    this.end.value = data.end;
    if (document.activeElement !== this.label) this.label.value = data.label;
    const below = data.label_side === "below";
    const sideLabel = t(below ? "path.labelBelow" : "path.labelAbove");
    this.side.textContent = below ? "↓" : "↑";
    this.side.title = sideLabel;
    this.side.setAttribute("aria-label", sideLabel);
    const editing = this.tool.editing?.id === this.target.id;
    this.editButton.setAttribute("aria-pressed", String(editing));
    const smooth = data.nodes.every((node) => node.type === "smooth");
    this.smoothButton.setAttribute("aria-pressed", String(smooth));
    this.smoothButton.title = t(smooth ? "path.smooth" : "path.cornered");
    this.smoothButton.replaceChildren(icon(smooth ? "pathSmooth" : "pathCorner"));
    const nodeType = editing ? this.tool.selectedNodeType : null;
    this.nodeType.hidden = !nodeType;
    this.deleteNode.hidden = !nodeType;
    if (nodeType) {
      this.nodeType.replaceChildren(icon(nodeType === "smooth" ? "nodeSmooth" : "nodeCorner"));
      this.deleteNode.disabled = data.nodes.length <= PATH_LIMITS.minNodes;
    }
    this.removeGroup.hidden = !this.canDelete();
    this._applyPermissions(style.spaced === false);
    this._place();
  }

  /**
   * A player sees only what the GM lets them change (permissions.js).
   * @param {boolean} unspaced  the style has no spacing to set
   */
  _applyPermissions(unspaced) {
    const may = this.may;
    this.style.element.hidden = !may("style");
    this.color.hidden = !may("color");
    this.width.hidden = !may("width");
    this.spacing.hidden = unspaced || !may("spacing");
    this.looksGroup.hidden = !["style", "color", "width", "spacing"].some((what) => may(what));
    this.motionGroup.hidden = !may("motion");
    this.markersGroup.hidden = !may("markers");
    this.labelsGroup.hidden = !may("label");
    this.editingGroup.hidden = !may("shape");
  }

  /**
   * The motion menu offers what fits the style; the speed shows while something moves.
   * @param {string} styleId
   * @param {import("./objects/pathData.js").PathData} data
   */
  _showMotion(styleId, data) {
    const style = pathStyle(styleId);
    if (this._motionStyle !== styleId) {
      this._motionStyle = styleId;
      // "None" and the style's own first, then the motions that fit under their group's heading.
      const fitting = Object.entries(PATH_MOTIONS).filter(([id]) => motionFits(style, id));
      const option = (/** @type {[string, {label: string}]} */ [id, motion]) => new Option(`${t("path.motion")}: ${labelText(motion.label)}`, id);
      this.motion.replaceChildren(
        ...fitting.filter(([, motion]) => !motion.group).map(option),
        ...MOTION_GROUPS.map((group) => {
          const members = fitting.filter(([, motion]) => motion.group === group);
          if (!members.length) return null;
          const optgroup = document.createElement("optgroup");
          optgroup.label = labelText(`path.motionGroup.${group}`);
          optgroup.append(...members.map(option));
          return optgroup;
        }).filter((node) => node !== null),
      );
    }
    const playing = data.motion !== "none" && motionFits(style, data.motion);
    this.motion.value = playing ? data.motion : "none";
    this.speed.hidden = !playing;
    const nearest = MOTION_SPEEDS.reduce((best, speed) =>
      Math.abs(speed - data.motion_speed) < Math.abs(best - data.motion_speed) ? speed : best,
    );
    this.speed.value = String(nearest);
  }

  /** Centred below the path (above it when there is no room), inside the viewport. */
  _place() {
    const target = this.target;
    if (!target || this.element.hidden) return;
    const shape = target.element.getBoundingClientRect();
    const rect = this.camera.rect;
    const width = this.element.offsetWidth;
    const height = this.element.offsetHeight;
    const margin = 8;
    const centre = shape.left + shape.width / 2 - rect.left;
    const left = Math.max(margin, Math.min(centre - width / 2, rect.width - width - margin));
    let top = shape.bottom - rect.top + GAP;
    if (top + height > rect.height - margin) top = shape.top - rect.top - GAP - height;
    top = Math.max(margin, Math.min(top, rect.height - height - margin));
    this.element.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  }

  /**
   * @param {Record<string, any>} data
   * @param {boolean} [final]
   */
  _patchData(data, final = true) {
    if (this.target) this.onPatch(this.target.id, { data }, final);
  }
}

/** @param {string} label */
function markerSelect(label) {
  const select = document.createElement("select");
  select.className = "table-path-bar__select";
  select.title = label;
  select.setAttribute("aria-label", label);
  for (const [id, marker] of Object.entries(PATH_MARKERS)) select.append(new Option(`${label}: ${labelText(marker.label)}`, id));
  return select;
}

/**
 * A registry entry's label; styles and markers name their own keys, so they aren't checked.
 * @param {string} key
 */
function labelText(key) {
  return t(/** @type {any} */ (key));
}

function group() {
  const element = document.createElement("div");
  element.className = "table-measure-bar__group";
  return element;
}

/**
 * @param {import("./objects/icons.js").IconName} name
 * @param {string} label
 * @param {() => void} onClick
 */
function iconButton(name, label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "table-measure-bar__button";
  button.title = label;
  button.setAttribute("aria-label", label);
  button.append(icon(name));
  button.addEventListener("click", onClick);
  return button;
}
