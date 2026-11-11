// @ts-check
import { MARKER_STYLES, markerArt, markerColor } from "./markerStyles.js";
import { TableObject } from "./TableObject.js";

/** A server-owned coloured marker. The SVG changes only when its style does. */
export class MarkerObject extends TableObject {
  renderContent() {
    const data = this.data.data || {};
    const group = Object.hasOwn(MARKER_STYLES, data.group) ? data.group : "position";
    const style = MARKER_STYLES[group].includes(data.style) ? data.style : MARKER_STYLES[group][0];
    const key = `${group}:${style}`;
    this.content.classList.add("table-marker");
    this.content.dataset.group = group;
    this.content.dataset.style = style;
    this.content.style.setProperty("--marker-color", markerColor(data.color));
    if (this.renderedStyle !== key) {
      this.content.replaceChildren(markerArt(group, style));
      this.renderedStyle = key;
    }
  }
}
