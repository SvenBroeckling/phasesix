// @ts-check

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("../types.js").Transform} Transform */

/**
 * What the local user may do with an object; set by the table.
 * @typedef {Object} Viewer
 * @property {boolean} isGm
 * @property {boolean} canEdit  may move / resize / rotate / edit content
 */

/** Patch keys that only move the element and never require re-rendering its content. */
const TRANSFORM_KEYS = new Set(["x", "y", "width", "height", "rotation"]);

/**
 * Base class of everything on the table. Owns one DOM element that is positioned in world
 * coordinates via a CSS transform; subclasses fill it in `renderContent()`.
 */
export class TableObject {
  /** @param {ObjectData} data */
  constructor(data) {
    /** @type {ObjectData} */
    this.data = { ...data, data: { ...(data.data || {}) } };
    this.element = document.createElement("div");
    this.element.className = "table-object";
    this.element.dataset.objectId = data.id;
    /** Inner element that subclasses render into; the outer one only carries the transform. */
    this.content = document.createElement("div");
    this.content.className = "table-object__content";
    this.element.append(this.content);
    /** @type {Viewer} */
    this.viewer = { isGm: false, canEdit: false };
    this.render();
  }

  get id() {
    return this.data.id;
  }

  get kind() {
    return this.data.kind;
  }

  /** Re-render state classes, transform and content. */
  render() {
    const { kind, hidden, locked, layer } = this.data;
    const classes = this.element.classList;
    classes.toggle("is-hidden", hidden);
    classes.toggle("is-locked", locked);
    this.element.dataset.kind = kind;
    this.element.dataset.layer = layer;
    this.element.title = this.data.name || "";
    this.applyTransform();
    this.renderContent();
  }

  /** Subclasses draw their content into `this.content`. */
  renderContent() {}

  /** @param {Viewer} viewer */
  setViewer(viewer) {
    const changed = viewer.isGm !== this.viewer.isGm || viewer.canEdit !== this.viewer.canEdit;
    this.viewer = viewer;
    this.element.classList.toggle("is-readonly", !viewer.canEdit);
    if (changed) this.renderContent();
  }

  /**
   * Ask the table to persist a change made inside the object (note text, playback, ...).
   * @param {ObjectPatch} patch
   */
  emitEdit(patch) {
    this.element.dispatchEvent(
      new CustomEvent("table-object-edit", { bubbles: true, detail: { id: this.id, patch } }),
    );
  }

  /** Position, size and rotation; rotation is around the object's centre. */
  applyTransform() {
    const { x, y, width, height, rotation, z } = this.data;
    const style = this.element.style;
    style.width = `${width}px`;
    style.height = `${height}px`;
    style.transform = `translate(${x}px, ${y}px) rotate(${rotation}deg)`;
    style.zIndex = String(z);
  }

  /**
   * Apply a partial change. `data` is merged shallowly, like on the server.
   * @param {ObjectPatch} patch
   */
  applyPatch(patch) {
    const { data, ...rest } = patch;
    Object.assign(this.data, rest);
    if (data) this.data.data = { ...this.data.data, ...data };
    const transformOnly = Object.keys(patch).every((key) => TRANSFORM_KEYS.has(key));
    if (transformOnly) this.applyTransform();
    else this.render();
  }

  /**
   * Replace the whole state, e.g. with the server's version.
   * @param {ObjectData} data
   */
  setData(data) {
    this.data = { ...data, data: { ...(data.data || {}) } };
    this.render();
  }

  /** @returns {Transform} */
  serializeTransform() {
    const { x, y, width, height, rotation } = this.data;
    return { x, y, width, height, rotation };
  }

  /** Smallest allowed size in world px when resizing. */
  get minSize() {
    return 16;
  }

  /** Called when the element is removed from the table. */
  destroy() {
    this.element.remove();
  }
}
