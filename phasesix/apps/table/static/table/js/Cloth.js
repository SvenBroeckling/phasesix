// @ts-check

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./types.js").TableInfo} TableInfo */

/** A tile keeps the image's own size in world px, within these bounds. */
const MIN_TILE = 16;
const MAX_TILE = 2048;

/**
 * The table cloth behind everything: its colour (`--table-bg` on the viewport) and an optional
 * image. `cover` fills the viewport and stays put like a backdrop, whatever the camera does;
 * `tile` repeats the image on the table itself, one image px per world px, so it pans and zooms
 * with the objects.
 *
 * The tiled cloth is one viewport-sized layer whose background size and position follow the
 * camera. Moving a pre-tiled oversized layer by transform only, as the dot grid does, would need
 * a layer of twice the viewport plus a tile at the deepest zoom, too big for large tiles.
 */
export class Cloth {
  /**
   * @param {{viewport: HTMLElement, camera: Camera}} options
   */
  constructor({ viewport, camera }) {
    this.viewport = viewport;
    this.camera = camera;
    this.element = document.createElement("div");
    this.element.className = "table-cloth";
    this.element.hidden = true;
    /** Tile size in world px, once the image is loaded (tile mode). */
    /** @type {{width: number, height: number} | null} */
    this.tile = null;
    /** @type {string | null} */
    this.url = null;
    this.mode = "cover";
    this._load = 0;
    camera.on("change", () => this._follow());
  }

  /** @param {TableInfo} table */
  apply(table) {
    if (table.background_color) this.viewport.style.setProperty("--table-bg", table.background_color);
    else this.viewport.style.removeProperty("--table-bg");
    const url = table.cloth_image_url || null;
    const mode = table.cloth_mode === "tile" ? "tile" : "cover";
    if (url === this.url && mode === this.mode) return;
    this.url = url;
    this.mode = mode;
    this.viewport.classList.toggle("has-cloth-image", !!url);
    this.element.hidden = !url;
    this.element.dataset.mode = mode;
    if (!url) {
      this.element.style.backgroundImage = "";
      return;
    }
    this.element.style.backgroundImage = `url("${url.replace(/["\\]/g, "\\$&")}")`;
    if (mode === "cover") {
      this.element.style.backgroundSize = "";
      this.element.style.backgroundPosition = "";
      return;
    }
    this.tile = null;
    const load = ++this._load;
    const image = new Image();
    image.onload = () => {
      if (load !== this._load) return;
      const scale = Math.min(1, MAX_TILE / Math.max(image.naturalWidth, image.naturalHeight, 1));
      this.tile = {
        width: Math.max(MIN_TILE, image.naturalWidth * scale),
        height: Math.max(MIN_TILE, image.naturalHeight * scale),
      };
      this._follow();
    };
    image.src = url;
  }

  /** Keep the tiles fixed to the table: world point (0, 0) is a tile corner. */
  _follow() {
    if (this.mode !== "tile" || !this.tile || !this.url) return;
    const { x, y, scale } = this.camera;
    const width = this.tile.width * scale;
    const height = this.tile.height * scale;
    this.element.style.backgroundSize = `${width}px ${height}px`;
    this.element.style.backgroundPosition = `${mod(x, width)}px ${mod(y, height)}px`;
  }
}

/**
 * @param {number} value
 * @param {number} size
 */
function mod(value, size) {
  return ((value % size) + size) % size;
}
