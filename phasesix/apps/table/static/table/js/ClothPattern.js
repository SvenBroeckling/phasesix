// @ts-check
import { derivedPatternColor, PATTERNS, patternUrl, readPattern } from "./clothPatterns.js";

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
 * A bundled pattern on the table cloth: one viewport-sized layer in the pattern colour, masked by
 * the pattern's tile, above the cloth colour and a cover image. Like a tiled cloth image it is
 * fixed to the table (one tile px per world px times the pattern's scale), so it pans and zooms
 * with the objects; mask size and position follow the camera, which only changes while it moves.
 * Small features on screen fade out (see `FADE_START`), so a zoomed-out table stays calm.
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
    camera.on("change", () => this._follow());
  }

  /** @param {TableInfo} table */
  apply(table) {
    const pattern = readPattern(table.pattern);
    const def = pattern.enabled && Object.hasOwn(PATTERNS, pattern.key) ? PATTERNS[pattern.key] : null;
    this.viewport.classList.toggle("has-cloth-pattern", pattern.enabled);
    this.element.hidden = !def;
    if (!def) {
      this.tile = null;
      return;
    }
    const mask = `url("${patternUrl(pattern.key)}")`;
    const style = this.element.style;
    style.setProperty("mask-image", mask);
    style.setProperty("-webkit-mask-image", mask);
    style.backgroundColor = pattern.color || derivedPatternColor(table.background_color);
    this.tile = { width: def.size[0] * pattern.scale, height: def.size[1] * pattern.scale };
    this.detail = def.detail * pattern.scale;
    this.opacity = pattern.opacity;
    this._follow();
  }

  /** Keep the tiles fixed to the table: world point (0, 0) is a tile corner. */
  _follow() {
    if (!this.tile) return;
    const { x, y, scale } = this.camera;
    const width = this.tile.width * scale;
    const height = this.tile.height * scale;
    const style = this.element.style;
    const size = `${width}px ${height}px`;
    const position = `${mod(x, width)}px ${mod(y, height)}px`;
    style.setProperty("mask-size", size);
    style.setProperty("-webkit-mask-size", size);
    style.setProperty("mask-position", position);
    style.setProperty("-webkit-mask-position", position);
    style.opacity = String(this.opacity * fade(this.detail * scale));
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
 * @param {number} value
 * @param {number} size
 */
function mod(value, size) {
  return ((value % size) + size) % size;
}
