// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { PATH_MARKERS } from "./objects/pathExtras.js";
import { PATH_LIMITS } from "./objects/pathData.js";
import { PATH_KIND } from "./objects/PathObject.js";
import { PATH_STYLE_GROUPS, PATH_STYLES } from "./objects/pathStyles.js";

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
   *   onPatch: (id: string, patch: ObjectPatch, final: boolean) => void,
   *   onDelete: (id: string) => void}} options
   */
  constructor({ overlay, camera, store, selection, tool, canEdit, canDelete, onPatch, onDelete }) {
    this.camera = camera;
    this.store = store;
    this.selection = selection;
    this.tool = tool;
    this.canEdit = canEdit;
    this.canDelete = canDelete;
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

    this.style = document.createElement("select");
    this.style.className = "table-path-bar__select";
    this.style.title = t("path.style");
    this.style.setAttribute("aria-label", t("path.style"));
    for (const group of PATH_STYLE_GROUPS) {
      const ids = Object.keys(PATH_STYLES).filter((id) => PATH_STYLES[id].group === group);
      if (!ids.length) continue;
      const optgroup = document.createElement("optgroup");
      optgroup.label = t(`path.group.${group}`);
      for (const id of ids) optgroup.append(new Option(labelText(PATH_STYLES[id].label), id));
      this.style.append(optgroup);
    }
    // A new style starts with its own colour, width and spacing.
    this.style.addEventListener("change", () => {
      const style = PATH_STYLES[this.style.value];
      if (style) this._patchData({ style: this.style.value, ...style.defaults });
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

    const looks = group();
    looks.append(this.style, this.color, this.width);

    this.start = markerSelect(t("path.start"));
    this.start.addEventListener("change", () => this._patchData({ start: this.start.value }));
    this.end = markerSelect(t("path.end"));
    this.end.addEventListener("change", () => this._patchData({ end: this.end.value }));
    const markers = group();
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
    labels.append(this.label, this.side);

    this.editButton = iconButton("pathNodes", t("path.edit"), () => {
      const target = this.target;
      if (!target) return;
      if (this.tool.editing?.id === target.id) this.tool.stopEditing();
      else this.tool.edit(target.id);
    });
    this.nodeType = iconButton("nodeSmooth", t("path.nodeType"), () => this.tool.toggleNodeType());
    this.deleteNode = iconButton("nodeDelete", t("path.deleteNode"), () => this.tool.deleteNode());
    const editing = group();
    editing.append(this.editButton, this.nodeType, this.deleteNode);

    const remove = iconButton("trash", t("menu.delete"), () => {
      if (this.target) this.onDelete(this.target.id);
    });
    remove.classList.add("is-danger");
    this.removeGroup = group();
    this.removeGroup.append(remove);

    this.element.append(looks, markers, labels, editing, this.removeGroup);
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
    if (!this.target) return;
    const data = this.target.pathData;
    this.style.value = data.style;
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
    const nodeType = editing ? this.tool.selectedNodeType : null;
    this.nodeType.hidden = !nodeType;
    this.deleteNode.hidden = !nodeType;
    if (nodeType) {
      this.nodeType.replaceChildren(icon(nodeType === "smooth" ? "nodeSmooth" : "nodeCorner"));
      this.deleteNode.disabled = data.nodes.length <= PATH_LIMITS.minNodes;
    }
    this.removeGroup.hidden = !this.canDelete();
    this._place();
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
