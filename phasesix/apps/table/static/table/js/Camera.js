// @ts-check
import { Emitter } from "./Emitter.js";

const MIN_SCALE = 0.1;
const MAX_SCALE = 6;
/** Fraction of the remaining zoom distance covered per animation frame. */
const ZOOM_EASING = 0.35;

/**
 * Pan and zoom of the table. The camera owns the world element's CSS transform: a world point
 * `w` is shown at screen point `w * scale + (x, y)` relative to the viewport's top left corner.
 *
 * @extends {Emitter<{change: Camera}>}
 */
export class Camera extends Emitter {
  /**
   * @param {HTMLElement} viewport  element that receives the input and clips the world
   * @param {HTMLElement} world  element that holds the objects, transformed by the camera
   */
  constructor(viewport, world) {
    super();
    this.viewport = viewport;
    this.world = world;
    this.x = 0;
    this.y = 0;
    this.scale = 1;

    /** Zoom target and the screen point that stays fixed while easing towards it. */
    this._targetScale = 1;
    this._anchor = { x: 0, y: 0 };
    this._frame = 0;
    this._settleTimer = 0;

    /** @type {{pointerId: number, startX: number, startY: number, camX: number, camY: number} | null} */
    this._pan = null;

    this._onWheel = this._onWheel.bind(this);
    this._onPanMove = this._onPanMove.bind(this);
    this._onPanEnd = this._onPanEnd.bind(this);
    viewport.addEventListener("wheel", this._onWheel, { passive: false });
    this.apply();
  }

  /** @returns {DOMRect} */
  get rect() {
    return this.viewport.getBoundingClientRect();
  }

  /**
   * @param {number} clientX
   * @param {number} clientY
   * @returns {{x: number, y: number}} world coordinates
   */
  screenToWorld(clientX, clientY) {
    const rect = this.rect;
    return {
      x: (clientX - rect.left - this.x) / this.scale,
      y: (clientY - rect.top - this.y) / this.scale,
    };
  }

  /**
   * @param {number} worldX
   * @param {number} worldY
   * @returns {{x: number, y: number}} coordinates relative to the viewport's top left corner
   */
  worldToScreen(worldX, worldY) {
    return { x: worldX * this.scale + this.x, y: worldY * this.scale + this.y };
  }

  /** @returns {{x: number, y: number}} world coordinates of the viewport centre */
  center() {
    const rect = this.rect;
    return this.screenToWorld(rect.left + rect.width / 2, rect.top + rect.height / 2);
  }

  /**
   * Zoom by `factor` keeping the given viewport-relative point fixed.
   * @param {number} factor
   * @param {number} screenX
   * @param {number} screenY
   * @param {boolean} [animate]
   */
  zoomAt(factor, screenX, screenY, animate = true) {
    this._targetScale = clamp(this._targetScale * factor, MIN_SCALE, MAX_SCALE);
    this._anchor = { x: screenX, y: screenY };
    if (!animate) {
      this._setScale(this._targetScale);
      return;
    }
    if (!this._frame) this._frame = requestAnimationFrame(() => this._animateZoom());
  }

  /**
   * Show the given world rectangle, centred, with some margin.
   * @param {{x: number, y: number, width: number, height: number}} bounds
   */
  fitTo(bounds) {
    const rect = this.rect;
    if (!rect.width || !rect.height) return;
    const margin = 80;
    const scale = clamp(
      Math.min(
        (rect.width - margin * 2) / Math.max(bounds.width, 1),
        (rect.height - margin * 2) / Math.max(bounds.height, 1),
      ),
      MIN_SCALE,
      1.5,
    );
    this.scale = this._targetScale = scale;
    this.x = rect.width / 2 - (bounds.x + bounds.width / 2) * scale;
    this.y = rect.height / 2 - (bounds.y + bounds.height / 2) * scale;
    this.apply();
  }

  /**
   * Start panning with the given pointer; ends on pointerup.
   * @param {PointerEvent} event
   */
  startPan(event) {
    this._pan = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      camX: this.x,
      camY: this.y,
    };
    this.viewport.setPointerCapture(event.pointerId);
    this.viewport.classList.add("is-panning");
    this.viewport.addEventListener("pointermove", this._onPanMove);
    this.viewport.addEventListener("pointerup", this._onPanEnd);
    this.viewport.addEventListener("pointercancel", this._onPanEnd);
  }

  get isPanning() {
    return this._pan !== null;
  }

  /** Write the transform to the DOM and notify listeners. */
  apply() {
    this.world.style.transform = `translate(${this.x}px, ${this.y}px) scale(${this.scale})`;
    const style = this.viewport.style;
    style.setProperty("--cam-x", `${this.x}px`);
    style.setProperty("--cam-y", `${this.y}px`);
    style.setProperty("--cam-scale", String(this.scale));
    this._markMoving();
    this.emit("change", this);
  }

  /**
   * `will-change: transform` keeps panning and zooming smooth, but freezes the rasterization
   * scale, so it is only set while the camera moves and dropped once it settles to re-render
   * the content sharply at the new zoom.
   */
  _markMoving() {
    this.world.classList.add("is-moving");
    window.clearTimeout(this._settleTimer);
    this._settleTimer = window.setTimeout(() => {
      if (!this._pan) this.world.classList.remove("is-moving");
    }, 200);
  }

  /** @param {number} scale */
  _setScale(scale) {
    const anchor = this._anchor;
    const worldX = (anchor.x - this.x) / this.scale;
    const worldY = (anchor.y - this.y) / this.scale;
    this.scale = scale;
    this.x = anchor.x - worldX * scale;
    this.y = anchor.y - worldY * scale;
    this.apply();
  }

  _animateZoom() {
    this._frame = 0;
    const diff = Math.log(this._targetScale / this.scale);
    if (Math.abs(diff) < 0.002) {
      this._setScale(this._targetScale);
      return;
    }
    this._setScale(this.scale * Math.exp(diff * ZOOM_EASING));
    this._frame = requestAnimationFrame(() => this._animateZoom());
  }

  /** @param {WheelEvent} event */
  _onWheel(event) {
    event.preventDefault();
    const rect = this.rect;
    // Normalize line/page scrolling to pixels; pinch gestures arrive as ctrl+wheel with small deltas.
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? rect.height : 1;
    const delta = clamp(event.deltaY * unit, -200, 200);
    const speed = event.ctrlKey ? 0.01 : 0.0018;
    this.zoomAt(Math.exp(-delta * speed), event.clientX - rect.left, event.clientY - rect.top);
  }

  /** @param {PointerEvent} event */
  _onPanMove(event) {
    const pan = this._pan;
    if (!pan || event.pointerId !== pan.pointerId) return;
    this.x = pan.camX + event.clientX - pan.startX;
    this.y = pan.camY + event.clientY - pan.startY;
    this.apply();
  }

  /** @param {PointerEvent} event */
  _onPanEnd(event) {
    if (!this._pan || event.pointerId !== this._pan.pointerId) return;
    this._pan = null;
    this._markMoving();
    this.viewport.classList.remove("is-panning");
    this.viewport.removeEventListener("pointermove", this._onPanMove);
    this.viewport.removeEventListener("pointerup", this._onPanEnd);
    this.viewport.removeEventListener("pointercancel", this._onPanEnd);
  }
}

/**
 * @param {number} value
 * @param {number} min
 * @param {number} max
 */
function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}
