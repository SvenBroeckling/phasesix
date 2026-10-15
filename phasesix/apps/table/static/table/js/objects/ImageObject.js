// @ts-check
import { readGrid } from "./grid.js";
import { TableObject } from "./TableObject.js";

/**
 * An uploaded image. With `data.grid` it is a battlemap and draws its grid on top; the grid
 * line width follows the settled camera scale (`--cam-scale`), so lines are 1 screen px at every
 * zoom once the camera stops (during a zoom gesture they scale with the world).
 */
export class ImageObject extends TableObject {
  renderContent() {
    this.renderImage();
    this.renderGrid();
  }

  renderImage() {
    const url = this.data.url;
    /** @type {HTMLImageElement | null} */
    let img = this.content.querySelector("img");
    if (!url) {
      img?.remove();
      this.content.classList.add("is-missing");
      return;
    }
    this.content.classList.remove("is-missing");
    if (!img) {
      img = document.createElement("img");
      img.className = "table-object__image";
      img.draggable = false;
      img.decoding = "async";
      img.alt = "";
      this.content.prepend(img);
    }
    if (img.getAttribute("src") !== url) img.src = url;
    img.alt = this.data.name || "";
  }

  renderGrid() {
    const grid = readGrid(this.data.data);
    /** @type {HTMLElement | null} */
    let overlay = this.content.querySelector(".table-grid");
    if (!grid || !grid.enabled) {
      overlay?.remove();
      return;
    }
    if (!overlay) {
      overlay = document.createElement("div");
      overlay.className = "table-grid";
      this.content.append(overlay);
    }
    const style = overlay.style;
    style.setProperty("--grid-size", `${grid.size}px`);
    style.setProperty("--grid-x", `${grid.offsetX}px`);
    style.setProperty("--grid-y", `${grid.offsetY}px`);
    style.setProperty("--grid-color", grid.color);
    style.setProperty("--grid-opacity", String(grid.opacity));
  }
}
