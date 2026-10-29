// @ts-check
import { derivedPatternColor, PATTERNS, patternImage, readPattern } from "./clothPatterns.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./types.js").TableInfo} TableInfo */

/**
 * Level of detail: a pattern whose features (`detail` in `clothPatterns.js`) shrink on screen
 * from `FADE_START` px to `FADE_END` px fades down to `FADE_MIN` of its opacity, so a zoomed-out
 * table shows a calm cloth instead of a shimmer of tiny boards or hexagons.
 */
const FADE_START = 24;
const FADE_END = 6;
const FADE_MIN = 0.15;
/**
 * While the camera moves, the layer is only scaled by transform, within these factors of the
 * scale it was laid out for; beyond them (and when the camera settles) it is laid out again.
 * Zooming in enlarges the raster, so that range is short: the fine lines stay crisp enough.
 */
const MIN_FACTOR = 0.5;
const MAX_FACTOR = 1.25;
/**
 * Device px of a tile on screen above which the layer stays viewport-sized and its tiles follow the
 * camera instead (`_follow`): Chrome rasterizes a large repeated tile at a lower resolution, which
 * an oversized layer would show as soft edges where a viewport-sized one draws them sharp.
 */
const MAX_TILE_PX = 1800;

/**
 * A bundled pattern on the table cloth: one layer whose background repeats the pattern's tile in
 * the pattern colour (`patternImage`), above the cloth colour and a cover image. (It used to be a
 * layer of the colour masked by the tile, which looks the same, but Firefox's WebRender rasterizes
 * a repeated mask on the CPU, and on this large layer that made every frame slow.) Like a tiled
 * cloth image it is fixed to the table (one tile px per world px times the pattern's scale), so it
 * pans and zooms with the objects. Like the dot grid (`Camera._placeDots`) it follows the camera by
 * transform: it is laid out (size, tile size and position for the camera of that moment) when the
 * camera settles, large enough to cover the viewport while a pan shifts it by less than a tile and
 * a zoom scales it by `MIN_FACTOR`…`MAX_FACTOR`. A pan never repaints it, a zoom only when it
 * leaves that range. At rest its transform is none, so it looks exactly like a viewport-sized
 * layer. Tiles larger than `MAX_TILE_PX` on screen (a large pattern scale, zoomed in far) keep a
 * viewport-sized layer whose tiles follow the camera. Small features on screen fade out (see
 * `FADE_START`), so a zoomed-out table stays calm.
 */
export class ClothPattern {
  /**
   * @param {{viewport: HTMLElement, camera: Camera}} options
   */
  constructor({ viewport, camera }) {
    this.viewport = viewport;
    this.camera = camera;
    this.element = document.createElement("div");
    this.element.className = "table-cloth-pattern";
    this.element.hidden = true;
    /** Tile size in world px, while a bundled pattern shows. */
    /** @type {{width: number, height: number} | null} */
    this.tile = null;
    /** The size of the pattern's features in world px. */
    this.detail = 0;
    this.opacity = 0;
    /**
     * The camera the layer was laid out for, and the viewport size then.
     * @type {{x: number, y: number, scale: number, width: number, height: number} | null}
     */
    this.laidOut = null;
    /** The tile image shown or loading (`patternImage` id), so a late load can't override a newer one. */
    this.image = "";
    camera.on("change", () => this._follow(false));
    camera.on("settle", () => this._follow(true));
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => this._follow(true)).observe(viewport);
  }

  /** @param {TableInfo} table */
  apply(table) {
    const pattern = readPattern(table.pattern);
    const def = pattern.enabled && Object.hasOwn(PATTERNS, pattern.key) ? PATTERNS[pattern.key] : null;
    this.viewport.classList.toggle("has-cloth-pattern", pattern.enabled);
    this.element.hidden = !def;
    if (!def) {
      this.tile = null;
      this.image = "";
      return;
    }
    const color = pattern.color || derivedPatternColor(table.background_color);
    const image = `${pattern.key} ${color}`;
    if (image !== this.image) {
      this.image = image;
      this.element.style.backgroundImage = "";
      patternImage(pattern.key, color).then(
        (url) => {
          if (this.image === image) this.element.style.backgroundImage = url;
        },
        (error) => console.warn(error),
      );
    }
    this.tile = { width: def.size[0] * pattern.scale, height: def.size[1] * pattern.scale };
    this.detail = def.detail * pattern.scale;
    this.opacity = pattern.opacity;
    this._follow(true);
  }

  /**
   * Keep the tiles fixed to the table: world point (0, 0) is a tile corner.
   * @param {boolean} relayout  lay the layer out for the current camera
   */
  _follow(relayout) {
    if (!this.tile) return;
    const { x, y, scale } = this.camera;
    const rect = this.camera.rect;
    const tileWidth = this.tile.width * scale;
    const tileHeight = this.tile.height * scale;
    const style = this.element.style;
    style.opacity = String(this.opacity * fade(this.detail * scale));
    if (Math.max(tileWidth, tileHeight) * (window.devicePixelRatio || 1) > MAX_TILE_PX) {
      this.laidOut = null;
      style.transform = "";
      this._layout("100%", "100%", x, y, tileWidth, tileHeight);
      return;
    }
    let laidOut = this.laidOut;
    let factor = laidOut ? scale / laidOut.scale : 1;
    if (
      relayout ||
      !laidOut ||
      factor < MIN_FACTOR ||
      factor > MAX_FACTOR ||
      rect.width !== laidOut.width ||
      rect.height !== laidOut.height
    ) {
      // The layer starts at the viewport's corner and reaches past the other one far enough to
      // cover it however it is shifted below (less than a tile) and scaled (down to MIN_FACTOR).
      this._layout(`${rect.width / MIN_FACTOR + tileWidth}px`, `${rect.height / MIN_FACTOR + tileHeight}px`, x, y, tileWidth, tileHeight);
      laidOut = this.laidOut = { x, y, scale, width: rect.width, height: rect.height };
      factor = 1;
    }
    // The tiles lie at mod(laidOut.x, tile) + k * tile in the layer, so shifting the layer by the
    // camera's move, less whole tiles, keeps them in place; the shift stays within (-tile, 0].
    const translateX = shift(x - factor * laidOut.x, tileWidth);
    const translateY = shift(y - factor * laidOut.y, tileHeight);
    style.transform = translateX || translateY || factor !== 1 ? `translate(${translateX}px, ${translateY}px) scale(${factor})` : "";
  }

  /**
   * Size the layer and lay its tiles out for the camera at (x, y): world point (0, 0) on a tile corner.
   * @param {string} width
   * @param {string} height
   * @param {number} x
   * @param {number} y
   * @param {number} tileWidth  screen px
   * @param {number} tileHeight
   */
  _layout(width, height, x, y, tileWidth, tileHeight) {
    const style = this.element.style;
    style.width = width;
    style.height = height;
    style.backgroundSize = `${tileWidth}px ${tileHeight}px`;
    style.backgroundPosition = `${mod(x, tileWidth)}px ${mod(y, tileHeight)}px`;
  }
}

/**
 * The share of the opacity left for features of `size` screen px.
 * @param {number} size
 */
export function fade(size) {
  const t = Math.min(1, Math.max(0, (FADE_START - size) / (FADE_START - FADE_END)));
  return 1 - (1 - FADE_MIN) * t * t * (3 - 2 * t);
}

/**
 * `value` less whole multiples of `size`, within (-size, 0].
 * @param {number} value
 * @param {number} size
 */
function shift(value, size) {
  const rest = mod(value, size);
  return rest ? rest - size : 0;
}

/**
 * @param {number} value
 * @param {number} size
 */
function mod(value, size) {
  return ((value % size) + size) % size;
}
