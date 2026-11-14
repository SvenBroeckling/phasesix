// @ts-check
import { activeFog } from "./fog.js";
import { FogOverlay } from "./fogOverlay.js";
import { readGrid } from "./grid.js";
import { createFrameLayer, drawImageFrame, getImageFrame, readImageFrame } from "./imageFrames.js";
import { TableObject } from "./TableObject.js";

/**
 * An uploaded image. With `data.grid` it is a battlemap and draws its grid on top; the grid
 * line width follows the settled camera scale (`--cam-scale`), so lines are 1 screen px at every
 * zoom once the camera stops (during a zoom gesture they scale with the world). A battlemap with
 * fog of war on (`data.fog`) covers its unexplored area above the grid (fogOverlay.js). With
 * `data.imageFrame` a frame lies over or around it (imageFrames.js), above the grid and the fog.
 */
export class ImageObject extends TableObject {
  renderContent() {
    this.renderImage();
    this.renderGrid();
    this.renderFog();
    this.renderFrame();
  }

  applyTransform() {
    super.applyTransform();
    // A resize draws the frame for the new size; moves and turns leave it alone.
    if (this._frameKey) this.renderFrame();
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
      this.content.insertBefore(overlay, this.content.querySelector(":scope > .table-fog, :scope > .table-image-frame"));
    }
    const style = overlay.style;
    style.setProperty("--grid-size", `${grid.size}px`);
    style.setProperty("--grid-x", `${grid.offsetX}px`);
    style.setProperty("--grid-y", `${grid.offsetY}px`);
    style.setProperty("--grid-color", grid.color);
    style.setProperty("--grid-opacity", String(grid.opacity));
  }

  /**
   * The fog of war layer while the map hides with fog: opaque for players and viewers, about
   * half transparent for whoever sees hidden content (`viewer.seesHidden`: the GM, a preview). It is drawn again only when the explored area, the style or
   * the soft edge changed; a resize just stretches it, like the mask.
   */
  renderFog() {
    const active = activeFog(this.data);
    if (!active) {
      this._fog?.element.remove();
      this._fog?.destroy();
      /** @type {FogOverlay | null} */
      this._fog = null;
      return;
    }
    if (!this._fog) this._fog = new FogOverlay();
    const layer = this._fog.element;
    if (layer.parentElement !== this.content) this.content.insertBefore(layer, this.content.querySelector(":scope > .table-image-frame"));
    layer.classList.toggle("is-gm", this.viewer.seesHidden);
    const { width, height } = this.data;
    this._fog.update({ wire: this.data.fog ?? null, style: active.fog.style, width, height, cell: active.grid.size });
  }

  /** @param {boolean} [fade] */
  destroy(fade = false) {
    this._fog?.destroy();
    super.destroy(fade);
  }

  /** The frame layer, drawn again only when the frame or the image's size changed. */
  renderFrame() {
    const frame = getImageFrame(readImageFrame(this.data.data));
    /** @type {HTMLElement | null} */
    let layer = this.content.querySelector(":scope > .table-image-frame");
    if (!frame) {
      layer?.remove();
      /**
       * The frame name, size and URL the layer was last drawn for ("" when there is none).
       * @type {string}
       */
      this._frameKey = "";
      return;
    }
    if (!layer) {
      layer = createFrameLayer();
      this.content.append(layer);
      this._frameKey = "";
    }
    const { width, height } = this.data;
    const url = this.data.url || null;
    const key = `${frame.name} ${width} ${height} ${url}`;
    if (key === this._frameKey) return;
    this._frameKey = key;
    drawImageFrame(layer, frame, width, height, { url });
  }
}
