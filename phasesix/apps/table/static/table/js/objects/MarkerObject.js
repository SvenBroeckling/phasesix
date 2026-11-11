// @ts-check
import { effectArt } from "./effectArt.js";
import { MARKER_STYLES, markerArt, objectMarkerColor } from "./markerStyles.js";
import { TableObject } from "./TableObject.js";

/** A position marker's fixed size (the server's `protocol.MARKER_SIZE`). */
export const MARKER_SIZE = 64;
/** An effect's size bounds (the server's `protocol.MARKER_EFFECT_MIN`/`_MAX`). */
export const MARKER_EFFECT_MIN = 32;
export const MARKER_EFFECT_MAX = 4000;

/**
 * A server-owned marker in its creator's colour. A position marker is a symbol of fixed size;
 * an effect covers an area: its content fills the object's box and shows `effectArt`. The art
 * changes only when its style does; the colour reaches it as `--marker-color`.
 */
export class MarkerObject extends TableObject {
  get group() {
    return this.data.data?.group === "effect" ? "effect" : "position";
  }

  /** A position marker keeps its size: no resize or rotation handles (Transformer). */
  get fixedSize() {
    return this.group === "position";
  }

  get minSize() {
    return this.group === "effect" ? MARKER_EFFECT_MIN : MARKER_SIZE;
  }

  get maxSize() {
    return this.group === "effect" ? MARKER_EFFECT_MAX : MARKER_SIZE;
  }

  renderContent() {
    const data = this.data.data || {};
    const group = Object.hasOwn(MARKER_STYLES, data.group) ? data.group : "position";
    const style = MARKER_STYLES[group].includes(data.style) ? data.style : MARKER_STYLES[group][0];
    const color = objectMarkerColor(this.data);
    // A colour change only sets `--marker-color`: art tints itself through it, also an effect's.
    const key = `${group}:${style}`;
    this.content.classList.add("table-marker");
    this.content.dataset.group = group;
    this.content.dataset.style = style;
    this.content.style.setProperty("--marker-color", color);
    if (this.renderedStyle !== key) {
      this.content.replaceChildren(group === "effect" ? effectArt(style, color) : markerArt(group, style));
      this.renderedStyle = key;
    }
  }
}
