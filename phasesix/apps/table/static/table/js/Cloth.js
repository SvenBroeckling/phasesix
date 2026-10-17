// @ts-check
import { IMAGE_PATTERN, readPattern } from "./clothPatterns.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./types.js").TableInfo} TableInfo */

/** A tile keeps the image's own size in world px, within these bounds. */
const MIN_TILE = 16;
const MAX_TILE = 2048;
/**
 * Level of detail of tiles, by the shorter tile side on screen: from `VEIL_START` px down to
 * `VEIL_FULL` px a veil in the image's average colour covers the tiles, up to `VEIL_MAX`, so a
 * zoomed-out table shows a calm cloth instead of a busy repeat of tiny tiles.
 */
const VEIL_START = 160;
const VEIL_FULL = 32;
const VEIL_MAX = 0.85;

/**
 * The table cloth behind everything: its colour (`--table-bg` on the viewport) and an optional
 * image. `cover` fills the viewport and stays put like a backdrop, whatever the camera does;
 * `tile` repeats the image on the table itself, one image px per world px times the pattern's
 * scale, so it pans and zooms with the objects. The image tiles when it is the table's pattern
 * (`pattern.key` "image", see `clothPatterns.js`); bundled patterns are `ClothPattern`'s.
 *
 * The tiled cloth is one viewport-sized layer whose background size and position follow the
 * camera. Small tiles on screen are veiled in the image's average colour (see `VEIL_START`); the
 * veil is a second background layer, so it costs nothing beyond the repaint following needs. Moving a pre-tiled oversized layer by transform only, as the dot grid does, would need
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
    /** The image as a CSS `url()`. */
    this.image = "";
    this.mode = "cover";
    /** The pattern's scale (tile mode). */
    this.scale = 1;
    /** @type {{width: number, height: number} | null} the image's size, once loaded */
    this.natural = null;
    this._load = 0;
    /** The tile image's average colour as `r, g, b`, once known (tile mode). */
    /** @type {string | null} */
    this.average = null;
    camera.on("change", () => this._follow());
  }

  /** @param {TableInfo} table */
  apply(table) {
    if (table.background_color) this.viewport.style.setProperty("--table-bg", table.background_color);
    else this.viewport.style.removeProperty("--table-bg");
    const url = table.cloth_image_url || null;
    const pattern = readPattern(table.pattern);
    const mode = pattern.enabled && pattern.key === IMAGE_PATTERN ? "tile" : "cover";
    this.element.style.opacity = mode === "tile" ? String(pattern.opacity) : "";
    if (url === this.url && mode === this.mode) {
      if (mode === "tile" && pattern.scale !== this.scale) {
        this.scale = pattern.scale;
        this._sizeTile();
        this._follow();
      }
      return;
    }
    this.scale = pattern.scale;
    this.url = url;
    this.mode = mode;
    this.viewport.classList.toggle("has-cloth-image", !!url);
    this.element.hidden = !url;
    this.element.dataset.mode = mode;
    if (!url) {
      this.element.style.backgroundImage = "";
      return;
    }
    this.image = `url("${url.replace(/["\\]/g, "\\$&")}")`;
    this.element.style.backgroundImage = this.image;
    if (mode === "cover") {
      this.element.style.backgroundSize = "";
      this.element.style.backgroundPosition = "";
      return;
    }
    this.tile = null;
    this.natural = null;
    this.average = null;
    const load = ++this._load;
    const image = new Image();
    image.onload = () => {
      if (load !== this._load) return;
      this.natural = { width: image.naturalWidth, height: image.naturalHeight };
      this._sizeTile();
      this.average = averageColor(image);
      this.element.style.backgroundImage = this.average
        ? `linear-gradient(rgba(${this.average}, var(--cloth-veil, 0)), rgba(${this.average}, var(--cloth-veil, 0))), ${this.image}`
        : this.image;
      this._follow();
    };
    image.src = url;
  }

  /** The tile in world px: the image's size (within bounds) times the pattern's scale. */
  _sizeTile() {
    if (!this.natural) return;
    const { width, height } = this.natural;
    const fit = Math.min(1, MAX_TILE / Math.max(width, height, 1));
    this.tile = {
      width: Math.max(MIN_TILE, width * fit) * this.scale,
      height: Math.max(MIN_TILE, height * fit) * this.scale,
    };
  }

  /** Keep the tiles fixed to the table: world point (0, 0) is a tile corner. */
  _follow() {
    if (this.mode !== "tile" || !this.tile || !this.url) return;
    const { x, y, scale } = this.camera;
    const width = this.tile.width * scale;
    const height = this.tile.height * scale;
    const size = `${width}px ${height}px`;
    const position = `${mod(x, width)}px ${mod(y, height)}px`;
    if (this.average) {
      this.element.style.backgroundSize = `100% 100%, ${size}`;
      this.element.style.backgroundPosition = `0 0, ${position}`;
      this.element.style.setProperty("--cloth-veil", String(veil(Math.min(width, height))));
    } else {
      this.element.style.backgroundSize = size;
      this.element.style.backgroundPosition = position;
    }
  }
}

/**
 * Opacity of the veil over tiles whose shorter side is `side` screen px.
 * @param {number} side
 */
export function veil(side) {
  const t = Math.min(1, Math.max(0, (VEIL_START - side) / (VEIL_START - VEIL_FULL)));
  // Smoothstep, so the veil eases in and out of its range.
  return VEIL_MAX * t * t * (3 - 2 * t);
}

/**
 * The image's average colour as `r, g, b`, or null when it can't be read (a cross-origin image
 * without CORS taints the canvas; the tiles then simply stay unveiled).
 * @param {HTMLImageElement} image
 * @returns {string | null}
 */
function averageColor(image) {
  const side = 16;
  try {
    const canvas = document.createElement("canvas");
    canvas.width = side;
    canvas.height = side;
    const context = canvas.getContext("2d");
    if (!context) return null;
    context.drawImage(image, 0, 0, side, side);
    const pixels = context.getImageData(0, 0, side, side).data;
    let red = 0;
    let green = 0;
    let blue = 0;
    let weight = 0;
    for (let i = 0; i < pixels.length; i += 4) {
      const alpha = pixels[i + 3] / 255;
      red += pixels[i] * alpha;
      green += pixels[i + 1] * alpha;
      blue += pixels[i + 2] * alpha;
      weight += alpha;
    }
    if (!weight) return null;
    return [red, green, blue].map((sum) => Math.round(sum / weight)).join(", ");
  } catch {
    return null;
  }
}

/**
 * @param {number} value
 * @param {number} size
 */
function mod(value, size) {
  return ((value % size) + size) % size;
}
