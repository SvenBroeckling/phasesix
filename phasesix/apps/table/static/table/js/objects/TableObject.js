// @ts-check
import { motionReduced } from "../effectSettings.js";
import { t } from "../i18n.js";
import { icon } from "./icons.js";

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("../types.js").Transform} Transform */

/**
 * What the local user sees of an object and may do with it; set by the table from its `Access`.
 * @typedef {Object} Viewer
 * @property {boolean} seesHidden  GM content shows (fog of war half transparent, ...)
 * @property {boolean} mayManage  the GM's own controls work (shared playback, ...)
 * @property {boolean} canEdit  may move / resize / rotate
 * @property {boolean} canEditContent  may change `data` (note text, grid, ...)
 */

/** Fallback for the end of the fade-out (`.is-vanishing` in table.css lasts 350 ms). */
const VANISH_MS = 500;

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
    this.viewer = { seesHidden: false, mayManage: false, canEdit: false, canEditContent: false };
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
    this.renderBadges();
    this.applyTransform();
    this.renderContent();
  }

  /**
   * Eye-slash (hidden), fog (in unexplored fog of war; only the GM ever receives hidden or
   * fogged objects) and lock badges.
   */
  renderBadges() {
    const { hidden, locked } = this.data;
    const fogged = !!this.data.fogged;
    /** @type {HTMLElement | null} */
    let badges = this.element.querySelector(":scope > .table-object__badges");
    if (!hidden && !fogged && !locked) {
      badges?.remove();
      return;
    }
    if (!badges) {
      badges = document.createElement("div");
      badges.className = "table-object__badges";
      this.element.append(badges);
    }
    badges.replaceChildren();
    for (const [on, name, label] of /** @type {const} */ ([
      [hidden, "eyeSlash", "badge.hidden"],
      [fogged, "fog", "badge.fogged"],
      [locked, "lock", "badge.locked"],
    ])) {
      if (!on) continue;
      const badge = document.createElement("span");
      badge.className = `table-object__badge table-object__badge--${name}`;
      badge.title = t(label);
      badge.append(icon(name));
      badges.append(badge);
    }
  }

  /** Subclasses draw their content into `this.content`. */
  renderContent() {}

  /** @param {Viewer} viewer */
  setViewer(viewer) {
    const changed =
      viewer.seesHidden !== this.viewer.seesHidden ||
      viewer.mayManage !== this.viewer.mayManage ||
      viewer.canEdit !== this.viewer.canEdit ||
      viewer.canEditContent !== this.viewer.canEditContent;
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

  /** Fade the element in as it is added (an object revealed to a player). */
  fadeIn() {
    const element = this.element;
    element.classList.add("is-appearing");
    element.addEventListener("animationend", () => element.classList.remove("is-appearing"), { once: true });
  }

  /**
   * Called when the element is removed from the table. With `fade` it lingers while fading out,
   * no longer the object's element: it takes no pointer input and is not found by its id.
   * @param {boolean} [fade]
   */
  destroy(fade = false) {
    const element = this.element;
    if (!fade || !element.isConnected || motionReduced()) {
      element.remove();
      return;
    }
    delete element.dataset.objectId;
    element.classList.remove("is-appearing");
    element.classList.add("is-vanishing");
    const timer = window.setTimeout(() => element.remove(), VANISH_MS);
    element.addEventListener(
      "animationend",
      (event) => {
        if (event.target !== element) return;
        window.clearTimeout(timer);
        element.remove();
      },
    );
  }
}
