// @ts-check
import { bakePattern, derivedPatternColor, PATTERNS, patternImage, readPattern } from "./clothPatterns.js";
import { browserEngine, EFFECTS_EVENT, effectSwitchedOn } from "./effectSettings.js";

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
 * Noise tiles in Firefox: up to their `noise` limit (`clothPatterns.js`, device px on screen) the
 * tile stays an SVG; Firefox draws it again at every size, which takes up to 0.9 s for a large
 * tile. Above it a bitmap shows, made when the camera settles at the tile's size rounded up to a
 * step of 2^(1 / `BITMAP_STEPS`) (at most `MAX_BITMAP_PX`): scaled down further, the noise would
 * lose contrast. While the camera moves (or the right one is being made) the nearest one shows,
 * scaled; a first one at the limit's size, made as soon as the look shows (at any zoom), means
 * even the first zoom never falls back to the slow SVG.
 *
 * Every other tile in Firefox too, while the camera moves: a zoom lays the layer out again every
 * few steps (beyond `MAX_FACTOR`), and each new tile size drew the SVG again with its colour filter
 * on the main thread (T26: about 130 ms per second of wheel zoom at a device pixel ratio of 1.4,
 * a third fewer frames). So when the camera settles, bitmaps are made at the tile's size and at
 * twice that (zooming in stays crisp), and a layout while the camera moves shows the nearest one;
 * at rest the SVG shows as before. A look keeps at most `KEEP_BITMAPS` of them.
 */
const MAX_BITMAP_PX = 2048;
const BITMAP_STEPS = 8;
const KEEP_BITMAPS = 4;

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
 * `FADE_START`), so a zoomed-out table stays calm. In Firefox, larger noise tiles show as bitmaps,
 * and so does every tile while the camera moves (see `MAX_BITMAP_PX`); switched off in the
 * Performance tab, none are made.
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
    /**
     * The pattern's key and colour, and its tile's `noise` limit (0: none), while a bundled pattern shows.
     * @type {{key: string, color: string, noise: number} | null}
     */
    this.look = null;
    /** The look's tile as an SVG (CSS image), once loaded. */
    this.vector = "";
    /** Bitmaps of a noise tile for the look, by size (object URLs), least recently used first. @type {Map<number, string>} */
    this.bitmaps = new Map();
    /** Bitmaps of an old look, revoked once nothing shows them. @type {string[]} */
    this.retired = [];
    /** The bitmaps being made (`_bake`), or null. @type {{sizes: string} | null} */
    this._baking = null;
    /** The tile's longer side on screen in device px, at the last layout. */
    this.size = 0;
    /** The last layout was made while the camera moved (not settled). */
    this.moving = false;
    this.gecko = browserEngine() === "gecko";
    camera.on("change", () => this._follow(false));
    camera.on("settle", () => this._follow(true));
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => this._follow(true)).observe(viewport);
    // Switched on again in the Performance tab: make the bitmaps that are missing.
    const switched = () => this._bake();
    window.addEventListener(EFFECTS_EVENT, switched);
    window.addEventListener("storage", switched);
  }

  /** @param {TableInfo} table */
  apply(table) {
    const pattern = readPattern(table.pattern);
    const def = pattern.enabled && Object.hasOwn(PATTERNS, pattern.key) ? PATTERNS[pattern.key] : null;
    this.viewport.classList.toggle("has-cloth-pattern", pattern.enabled);
    this.element.hidden = !def;
    if (!def) {
      this.tile = null;
      this._setLook(null);
      this.element.style.backgroundImage = "";
      this._revoke();
      return;
    }
    const color = pattern.color || derivedPatternColor(table.background_color);
    if (this.look?.key !== pattern.key || this.look.color !== color) {
      const look = { key: pattern.key, color, noise: def.noise ?? 0 };
      this._setLook(look);
      // The image shown stays until the new one has loaded.
      patternImage(pattern.key, color).then(
        (url) => {
          if (this.look !== look) return;
          this.vector = url;
          this._show();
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
      this._layout("100%", "100%", x, y, tileWidth, tileHeight, relayout);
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
      this._layout(`${rect.width / MIN_FACTOR + tileWidth}px`, `${rect.height / MIN_FACTOR + tileHeight}px`, x, y, tileWidth, tileHeight, relayout);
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
   * @param {boolean} settled  the camera rests (or the pattern or viewport changed): bitmaps may be made
   */
  _layout(width, height, x, y, tileWidth, tileHeight, settled) {
    const style = this.element.style;
    style.width = width;
    style.height = height;
    style.backgroundSize = `${tileWidth}px ${tileHeight}px`;
    style.backgroundPosition = `${mod(x, tileWidth)}px ${mod(y, tileHeight)}px`;
    this.size = Math.max(tileWidth, tileHeight) * (window.devicePixelRatio || 1);
    this.moving = !settled;
    this._show();
    if (settled) this._bake();
  }

  /** @param {{key: string, color: string, noise: number} | null} look */
  _setLook(look) {
    this.look = look;
    this.vector = "";
    this.retired.push(...this.bitmaps.values());
    this.bitmaps = new Map();
    this._baking = null;
  }

  /**
   * Show the look's tile image for the current size: the SVG, or in Firefox a bitmap for a large
   * noise tile and for any tile while the camera moves (bitmaps exist only in Firefox).
   */
  _show() {
    let image = this.vector;
    const noise = this.look?.noise;
    if (this.bitmaps.size && ((noise && this.size > noise) || this.moving)) {
      // The bitmap closest in size, preferring one at least as large as the tile.
      const sizes = [...this.bitmaps.keys()].sort((a, b) => a - b);
      const size = sizes.find((size) => size >= this.size) ?? sizes[sizes.length - 1];
      const url = /** @type {string} */ (this.bitmaps.get(size));
      this.bitmaps.delete(size);
      this.bitmaps.set(size, url);
      image = `url("${url}")`;
    }
    if (image && this.element.style.backgroundImage !== image) this.element.style.backgroundImage = image;
    this._revoke();
  }

  /** Revoke the retired bitmaps that nothing shows any more. */
  _revoke() {
    const shown = this.element.style.backgroundImage;
    this.retired = this.retired.filter((url) => {
      if (shown.includes(url)) return true;
      URL.revokeObjectURL(url);
      return false;
    });
  }

  /**
   * Make the bitmaps a tile needs in Firefox, unless the pattern is switched off. A noise tile: a
   * first one at the limit's size as soon as the look shows (so the first zoom already has one),
   * and when the camera settles with the tile above the limit, one for that size. Any other tile:
   * when the camera settles (the look's first layout too), one at the tile's size and one at twice
   * that, for the layouts of the next camera move (see `MAX_BITMAP_PX`). Drawn in small tasks
   * (`bakePattern`); a new look, the switch or a newer settle stops it, and the next settle asks
   * again.
   */
  async _bake() {
    const look = this.look;
    if (!look || !this.gecko || !effectSwitchedOn("cloth-pattern")) return;
    /** @type {number[]} */
    const wanted = [];
    if (look.noise) {
      if (!this.bitmaps.size) wanted.push(look.noise);
      if (this.size > look.noise) wanted.push(bitmapSize(this.size));
    } else if (this.size) {
      wanted.push(bitmapSize(this.size), bitmapSize(this.size * 2));
    }
    const missing = wanted.filter((size, index) => !this.bitmaps.has(size) && wanted.indexOf(size) === index);
    // Already being made: let it finish.
    if (!missing.length || this._baking?.sizes === missing.join()) return;
    const token = (this._baking = { sizes: missing.join() });
    const cancelled = () => this._baking !== token || !effectSwitchedOn("cloth-pattern");
    try {
      for (const size of missing) {
        const url = await bakePattern(look.key, look.color, size, cancelled);
        if (!url) return;
        if (cancelled()) {
          URL.revokeObjectURL(url);
          return;
        }
        this.bitmaps.set(size, url);
        // The least recently shown go first (the one shown is retired, so it stays until replaced).
        while (this.bitmaps.size > KEEP_BITMAPS) {
          const [oldest, oldUrl] = /** @type {[number, string]} */ (this.bitmaps.entries().next().value);
          this.bitmaps.delete(oldest);
          this.retired.push(oldUrl);
        }
        this._show();
      }
    } catch (error) {
      console.warn(error);
    } finally {
      if (this._baking === token) this._baking = null;
    }
  }
}

/**
 * The size of the bitmap made for a tile of `size` device px: rounded up to a step of
 * 2^(1 / `BITMAP_STEPS`), at most `MAX_BITMAP_PX`.
 * @param {number} size
 */
function bitmapSize(size) {
  return Math.min(MAX_BITMAP_PX, Math.ceil(2 ** (Math.ceil(Math.log2(size) * BITMAP_STEPS) / BITMAP_STEPS)));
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
