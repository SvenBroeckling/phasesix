// @ts-check
import { motionReduced } from "./effectSettings.js";
import { Emitter } from "./Emitter.js";
import { clamp, mod } from "./math.js";
import { OFFSCREEN_CLASS } from "./OffscreenObjects.js";

const MIN_SCALE = 0.1;
const MAX_SCALE = 6;
/** Fraction of the remaining zoom distance covered per animation frame. */
const ZOOM_EASING = 0.35;
/** Time without camera changes after which the camera counts as settled. */
const SETTLE_MS = 200;
/** Period of the coarse background dots in world px; the fine dots use a quarter of it. */
const DOT_PERIOD = 128;
/**
 * Level of detail of the dots, in screen px between neighbouring dots. Zoomed out, the fine dots
 * fade out between these spacings, and the coarse period doubles whenever it would get closer
 * than `COARSE_MIN`: the dots in between fade out from `COARSE_MIN` down to half of it. All
 * alphas follow the scale continuously, so nothing pops.
 */
const FINE_FULL = 16;
const FINE_GONE = 8;
const COARSE_MIN = 32;
/** The dot layer is re-anchored when the zoom since the last anchor leaves this range. */
const DOT_MIN_FACTOR = 0.5;
const DOT_MAX_FACTOR = 2;
/**
 * The elements that size by the settled camera scale (`var(--cam-scale)` in table.css: grid
 * lines, badges, measures, path hit strokes and handles, selection glows, text labels' outlines). The scale is written
 * into one style rule for just these, which their few descendants inherit: set on the viewport,
 * every node of the table restyled on each settle (100–250 ms on a busy table). A new rule that
 * uses `--cam-scale` adds its element here.
 */
const CAM_SCALE_SELECTOR = [
  ".table-grid",
  ".table-object__badges",
  ".table-measure",
  ".table-path__hit",
  ".table-path__node",
  ".table-path__control",
  ".table-object.is-selected .table-path__drawing",
  ".table-object.is-selected .table-prop",
  ".table-gminfo__row",
  ".table-gminfo-cluster",
  ".table-object.is-label .table-note__text",
].join(", ");
/**
 * Token overlays (name, health bar, civic stars, status discs) stop growing on screen when zoomed
 * in: they scale themselves down by `--token-cam` (table.css), the settled camera scale in a second
 * rule of their own. It is a registered, non-inherited property (`@property` in table.css), so a
 * settle restyles only these overlay roots, not their icons and stars, and no layout follows (they
 * only change a transform).
 */
/**
 * Below this zoom the overlays are never capped (`--token-ui-max` 1.5 over the largest
 * `--token-scale`, 2: TokenObject's LABEL_MAX_SCALE), so `--token-cam` stays at it and zooming out
 * further restyles nothing.
 */
const TOKEN_CAM_MIN = 0.75;
const TOKEN_CAM_SELECTOR = [
  ".table-token__name",
  ".table-token__health",
  ".table-token__civic",
  ".table-token__status",
].join(", ");
/**
 * Elements whose animations pause while the camera moves (`.is-camera-moving` in table.css): image
 * frames and the moving layers of fog of war styles. The class goes on them rather than on the
 * world, so starting and settling restyle only them, and not on those in skipped objects
 * (OffscreenObjects), which are neither styled nor animated.
 */
const PAUSE_WHILE_MOVING = [".table-image-frame", ".table-fog__motion"]
  .map((selector) => `.table-object:not(.${OFFSCREEN_CLASS}) ${selector}`)
  .join(", ");
/** Duration of `flyTo`, the animated move to a world rectangle. */
const FLY_MS = 700;
/** Duration of `panBy`. */
const PAN_MS = 250;
/** Shortest distance in screen px of a keyboard pan, so a tap on an arrow key moves visibly. */
const KEY_PAN_MIN = 60;
/** Longest frame step of a keyboard pan, so a stalled frame does not jump. */
const KEY_PAN_MAX_DT = 100;

/**
 * Pan and zoom of the table. The camera owns the world element's CSS transform: a world point
 * `w` is shown at screen point `w * scale + (x, y)` relative to the viewport's top left corner.
 *
 * Per frame the camera only changes compositor transforms (world and background dots) and keeps
 * `will-change: transform` on the world while it moves. The `--cam-scale` custom property, which
 * keeps grid lines and badges at a constant screen size, is written only when the camera settles
 * (`CAM_SCALE_SELECTOR`): writing it every frame invalidated the style of every node and
 * re-rasterized the whole world. Nothing per frame reads layout: the viewport's rectangle is
 * cached and refreshed when it resizes.
 *
 * `change` fires on every camera frame, `settle` once the camera stopped moving.
 *
 * @extends {Emitter<{change: Camera, settle: Camera}>}
 */
export class Camera extends Emitter {
  /**
   * @param {HTMLElement} viewport  element that receives the input and clips the world
   * @param {HTMLElement} world  element that holds the objects, transformed by the camera
   * @param {HTMLElement | null} [dots]  background dot layer, moved and scaled with the camera
   */
  constructor(viewport, world, dots = null) {
    super();
    this.viewport = viewport;
    this.world = world;
    this.dots = dots;
    /** The viewport's client rectangle, refreshed on resize (see `rect`). */
    this._rect = viewport.getBoundingClientRect();
    const [scaleRule, tokenRule] = camScaleRules();
    /** The rule that carries `--cam-scale` (CAM_SCALE_SELECTOR). */
    this._scaleRule = scaleRule;
    /** The rule that carries `--token-cam` (TOKEN_CAM_SELECTOR). */
    this._tokenRule = tokenRule;
    /** Elements paused by PAUSE_WHILE_MOVING while the camera moves. */
    /** @type {Element[]} */
    this._paused = [];
    /** Camera scale the dot layer's background size was last computed for. */
    this._dotsScale = 1;
    /** Coarse dot period in world px at that scale (DOT_PERIOD times a power of two). */
    this._dotsPeriod = DOT_PERIOD;
    this.x = 0;
    this.y = 0;
    this.scale = 1;

    /** Zoom target and the screen point that stays fixed while easing towards it. */
    this._targetScale = 1;
    this._anchor = { x: 0, y: 0 };
    this._frame = 0;
    this._settleTimer = 0;
    /** Counts camera changes, so a pending settle sees whether the camera moved again. */
    this._changes = 0;
    /** Animation frame of a running `flyTo`, 0 when none runs. */
    this._fly = 0;

    /** @type {{pointerId: number, startX: number, startY: number, camX: number, camY: number} | null} */
    this._pan = null;
    /** A touch pinch (TouchGestures) moves the camera meanwhile. */
    this._gesture = false;
    /**
     * Keyboard pan (`setKeyPan`): velocity in screen px/s, the distance covered so far and the
     * animation frame, 0 when none runs.
     * @type {{vx: number, vy: number, moved: number, frame: number, last: number} | null}
     */
    this._keyPan = null;

    this._onWheel = this._onWheel.bind(this);
    this._onPanMove = this._onPanMove.bind(this);
    this._onPanEnd = this._onPanEnd.bind(this);
    viewport.addEventListener("wheel", this._onWheel, { passive: false });
    const refreshRect = () => {
      this._rect = viewport.getBoundingClientRect();
      this._placeDots(true);
    };
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(refreshRect).observe(viewport);
    window.addEventListener("resize", refreshRect);
    this.apply();
    this._settle();
  }

  /**
   * The viewport's client rectangle. It is cached, so reading it per frame never forces a style
   * and layout pass: the viewport fills the fixed table root and only moves when it resizes.
   * @returns {DOMRect}
   */
  get rect() {
    return this._rect;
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

  /** @returns {{x: number, y: number, width: number, height: number}} the world rectangle in view */
  viewRect() {
    const rect = this.rect;
    return {
      x: -this.x / this.scale,
      y: -this.y / this.scale,
      width: rect.width / this.scale,
      height: rect.height / this.scale,
    };
  }

  /**
   * Move smoothly until the world rectangle fills the viewport: fitted and centred, without a
   * margin, so another viewport's `viewRect()` shows the same area. Zoom and centre are eased
   * together (the zoom in log space) over `duration` ms; with reduced motion, or a duration of
   * 0, the camera jumps. Panning, zooming or a new fit by the user stops the animation.
   * @param {{x: number, y: number, width: number, height: number}} bounds
   * @param {number} [duration]
   */
  flyTo(bounds, duration = FLY_MS) {
    const rect = this.rect;
    if (!rect.width || !rect.height) return;
    this._stopAnimations();
    const scale = clamp(
      Math.min(rect.width / Math.max(bounds.width, 1e-6), rect.height / Math.max(bounds.height, 1e-6)),
      MIN_SCALE,
      MAX_SCALE,
    );
    const to = { x: bounds.x + bounds.width / 2, y: bounds.y + bounds.height / 2 };
    /** @param {number} worldX  @param {number} worldY  @param {number} s */
    const show = (worldX, worldY, s) => {
      this.scale = this._targetScale = s;
      this.x = rect.width / 2 - worldX * s;
      this.y = rect.height / 2 - worldY * s;
      this.apply();
    };
    if (duration <= 0 || motionReduced()) {
      show(to.x, to.y, scale);
      this._settle();
      return;
    }
    const from = { scale: this.scale, ...this.center() };
    let start = 0;
    /** @param {number} now */
    const step = (now) => {
      if (!start) start = now;
      const progress = Math.min(1, (now - start) / duration);
      const eased = easeInOutCubic(progress);
      show(
        from.x + (to.x - from.x) * eased,
        from.y + (to.y - from.y) * eased,
        progress === 1 ? scale : from.scale * (scale / from.scale) ** eased,
      );
      if (progress < 1) {
        this._fly = requestAnimationFrame(step);
      } else {
        this._fly = 0;
        this._settle();
      }
    };
    this._fly = requestAnimationFrame(step);
  }

  /**
   * Move the view by screen px, eased over `duration` ms (a jump with reduced motion). Panning,
   * zooming or a fit by the user stops it, as a `flyTo`.
   * @param {number} dx
   * @param {number} dy
   * @param {number} [duration]
   */
  panBy(dx, dy, duration = PAN_MS) {
    this._stopAnimations();
    const from = { x: this.x, y: this.y };
    if (duration <= 0 || motionReduced()) {
      this.x += dx;
      this.y += dy;
      this.apply();
      this._settle();
      return;
    }
    let start = 0;
    /** @param {number} now */
    const step = (now) => {
      if (!start) start = now;
      const progress = Math.min(1, (now - start) / duration);
      const eased = easeInOutCubic(progress);
      this.x = from.x + dx * eased;
      this.y = from.y + dy * eased;
      this.apply();
      if (progress < 1) {
        this._fly = requestAnimationFrame(step);
      } else {
        this._fly = 0;
        this._settle();
      }
    };
    this._fly = requestAnimationFrame(step);
  }

  get isFlying() {
    return this._fly !== 0;
  }

  /**
   * Stop a running `flyTo`, zoom easing or keyboard pan where it is. A keyboard pan does not
   * resume while its keys stay held, so a fly (Home, a GM's pull) is not fought by it.
   */
  _stopAnimations() {
    if (this._fly) cancelAnimationFrame(this._fly);
    if (this._frame) cancelAnimationFrame(this._frame);
    if (this._keyPan) cancelAnimationFrame(this._keyPan.frame);
    this._fly = this._frame = 0;
    this._keyPan = null;
    this._targetScale = this.scale;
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
    if (this._fly) this._stopAnimations();
    this._targetScale = clamp(this._targetScale * factor, MIN_SCALE, MAX_SCALE);
    this._anchor = { x: screenX, y: screenY };
    if (!animate) {
      this._setScale(this._targetScale);
      this._settle();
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
    this._stopAnimations();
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
    this._settle();
  }

  /**
   * Start panning with the given pointer; ends on pointerup.
   * @param {PointerEvent} event
   */
  startPan(event) {
    if (this._fly) this._stopAnimations();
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
    return this._pan !== null || this._gesture || this._keyPan !== null;
  }

  /**
   * Pan continuously at the given velocity in screen px/s (arrow keys); (0, 0) stops. A pan
   * that stopped before `KEY_PAN_MIN` px glides on to that distance, so a tap moves visibly.
   * @param {number} vx
   * @param {number} vy
   */
  setKeyPan(vx, vy) {
    const pan = this._keyPan;
    if (vx || vy) {
      if (pan) {
        pan.vx = vx;
        pan.vy = vy;
        return;
      }
      this._stopAnimations();
      this._keyPan = { vx, vy, moved: 0, frame: 0, last: 0 };
      this._keyPan.frame = requestAnimationFrame((now) => this._keyPanStep(now));
      return;
    }
    if (!pan) return;
    cancelAnimationFrame(pan.frame);
    this._keyPan = null;
    const speed = Math.hypot(pan.vx, pan.vy);
    const rest = KEY_PAN_MIN - pan.moved;
    if (rest > 0 && speed) this.panBy((pan.vx / speed) * rest, (pan.vy / speed) * rest, PAN_MS / 2);
    else this._markMoving();
  }

  /** @param {number} now */
  _keyPanStep(now) {
    const pan = this._keyPan;
    if (!pan) return;
    const dt = pan.last ? Math.min(now - pan.last, KEY_PAN_MAX_DT) / 1000 : 1 / 60;
    pan.last = now;
    this.x += pan.vx * dt;
    this.y += pan.vy * dt;
    pan.moved += Math.hypot(pan.vx, pan.vy) * dt;
    this.apply();
    pan.frame = requestAnimationFrame((time) => this._keyPanStep(time));
  }

  /** Stop a pan started with `startPan`, wherever its pointer is. */
  endPan() {
    if (!this._pan) return;
    this._pan = null;
    this._markMoving();
    this.viewport.classList.remove("is-panning");
    this.viewport.removeEventListener("pointermove", this._onPanMove);
    this.viewport.removeEventListener("pointerup", this._onPanEnd);
    this.viewport.removeEventListener("pointercancel", this._onPanEnd);
  }

  /**
   * A touch pinch starts (true) or ends (false): the camera counts as panning meanwhile and
   * settles only afterwards.
   * @param {boolean} active
   */
  holdGesture(active) {
    if (active) this._stopAnimations();
    this._gesture = active;
    this.viewport.classList.toggle("is-panning", active);
    if (!active) this._markMoving();
  }

  /**
   * One pinch frame: the world point under the previous midpoint (viewport-relative) moves to
   * the new one, zoomed by `factor`.
   * @param {number} fromX
   * @param {number} fromY
   * @param {number} toX
   * @param {number} toY
   * @param {number} factor
   */
  pinch(fromX, fromY, toX, toY, factor) {
    const worldX = (fromX - this.x) / this.scale;
    const worldY = (fromY - this.y) / this.scale;
    this.scale = this._targetScale = clamp(this.scale * factor, MIN_SCALE, MAX_SCALE);
    this.x = toX - worldX * this.scale;
    this.y = toY - worldY * this.scale;
    this.apply();
  }

  /** Write the transforms to the DOM and notify listeners; called every frame while moving. */
  apply() {
    this.world.style.transform = `translate(${this.x}px, ${this.y}px) scale(${this.scale})`;
    this._placeDots(false);
    this._markMoving();
    this.emit("change", this);
  }

  /**
   * `will-change: transform` keeps panning and zooming smooth, but freezes the rasterization
   * scale, so it is only set while the camera moves and dropped once it settles to re-render
   * the content sharply at the new zoom. Keep it: without it panning drops to 30 fps.
   */
  _markMoving() {
    if (!this.world.classList.contains("is-moving")) {
      this.world.classList.add("is-moving");
      this._paused = [...this.world.querySelectorAll(PAUSE_WHILE_MOVING)];
      for (const element of this._paused) element.classList.add("is-camera-moving");
    }
    this._changes += 1;
    window.clearTimeout(this._settleTimer);
    this._settleTimer = window.setTimeout(() => this._settleWhenStill(), SETTLE_MS);
  }

  /**
   * Settle once the camera stood still for SETTLE_MS and the following frame. A running zoom
   * easing or fly is not still: its last step marks the camera moving again. On a slow machine a
   * frame takes longer than SETTLE_MS, and settling between two frames of one zoom made every
   * step lay out, show and re-raster the table again (and the next step undo it).
   */
  _settleWhenStill() {
    if (this.isPanning || this._frame || this._fly) return;
    const changes = this._changes;
    requestAnimationFrame(() => {
      const still = changes === this._changes && !this.isPanning && !this._frame && !this._fly;
      // Not again when something settled it meanwhile (a fly's end, a fit).
      if (still && this.world.classList.contains("is-moving")) this._settle();
    });
  }

  /** The camera stopped: render sharply again and update the scale-dependent sizes once. */
  _settle() {
    window.clearTimeout(this._settleTimer);
    this.world.classList.remove("is-moving");
    for (const element of this._paused) element.classList.remove("is-camera-moving");
    this._paused = [];
    const scale = String(this.scale);
    const style = this._scaleRule?.style;
    if (style && style.getPropertyValue("--cam-scale") !== scale) style.setProperty("--cam-scale", scale);
    const tokenStyle = this._tokenRule?.style;
    const tokenCam = String(Math.max(this.scale, TOKEN_CAM_MIN));
    if (tokenStyle && tokenStyle.getPropertyValue("--token-cam") !== tokenCam) tokenStyle.setProperty("--token-cam", tokenCam);
    this._placeDots(true);
    this.emit("settle", this);
  }

  /**
   * Move the dot layer like the world, by transform only. The layer's background is sized for
   * `_dotsScale`; in between it is scaled by `scale / _dotsScale` and shifted by less than one
   * period, so it always covers the viewport. Anchoring (on settle, on resize, or when the zoom
   * since the last anchor gets too far off) recomputes the background size and layer size, and
   * the level of detail (`dotLevels`).
   * @param {boolean} anchor
   */
  _placeDots(anchor) {
    const dots = this.dots;
    if (!dots) return;
    let factor = this.scale / this._dotsScale;
    if (anchor || factor < DOT_MIN_FACTOR || factor > DOT_MAX_FACTOR) {
      this._dotsScale = this.scale;
      factor = 1;
      const levels = dotLevels(this.scale);
      this._dotsPeriod = levels.period;
      const period = levels.period * this.scale;
      const fine = (DOT_PERIOD / 4) * this.scale;
      const rect = this.rect;
      // Covers the viewport plus one period even when scaled down to DOT_MIN_FACTOR.
      dots.style.width = `${(rect.width + period) / DOT_MIN_FACTOR}px`;
      dots.style.height = `${(rect.height + period) / DOT_MIN_FACTOR}px`;
      // Layers (see .table-dots): coarse dots, the three offset sets of in-between dots, fine dots.
      const size = `${period}px ${period}px`;
      dots.style.backgroundSize = `${size}, ${size}, ${size}, ${size}, ${fine}px ${fine}px`;
      const half = period / 2;
      dots.style.backgroundPosition = `0 0, ${half}px 0, 0 ${half}px, ${half}px ${half}px, 0 0`;
      dots.style.setProperty("--dots-between", String(levels.between));
      dots.style.setProperty("--dots-fine", String(levels.fine));
    }
    const period = this._dotsPeriod * this.scale;
    const offsetX = mod(this.x, period) - period;
    const offsetY = mod(this.y, period) - period;
    dots.style.transform = `translate(${offsetX}px, ${offsetY}px) scale(${factor})`;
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
    // Menus and panels on the table (the path style picker, …) scroll instead of zooming.
    if (insideScrollable(event.target, this.viewport)) return;
    event.preventDefault();
    const rect = this.rect;
    // Normalize line/page scrolling to pixels; pinch gestures arrive as ctrl+wheel with small deltas.
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? rect.height : 1;
    // Shift+wheel pans (a TrackPoint's middle button scrolling arrives as wheel events). Browsers
    // may move a vertical wheel to deltaX with Shift, so both axes are taken as given.
    if (event.shiftKey && !event.ctrlKey) {
      if (this._fly) this._stopAnimations();
      this.x -= clamp((event.deltaX || 0) * unit, -200, 200);
      this.y -= clamp((event.deltaY || 0) * unit, -200, 200);
      this.apply();
      return;
    }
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
    if (this._pan && event.pointerId === this._pan.pointerId) this.endPan();
  }
}

/**
 * The style rules that carry `--cam-scale` for CAM_SCALE_SELECTOR and `--token-cam` for
 * TOKEN_CAM_SELECTOR, in a style element of their own.
 * @returns {[CSSStyleRule | null, CSSStyleRule | null]}
 */
function camScaleRules() {
  const element = document.createElement("style");
  element.dataset.tableCamScale = "";
  element.textContent = `${CAM_SCALE_SELECTOR} { --cam-scale: 1; }\n${TOKEN_CAM_SELECTOR} { --token-cam: 1; }`;
  document.head.append(element);
  const rules = element.sheet?.cssRules;
  const rule = (/** @type {number} */ index) => {
    const found = rules?.[index];
    return found instanceof CSSStyleRule ? found : null;
  };
  return [rule(0), rule(1)];
}

/** @param {number} t  0…1 */
function easeInOutCubic(t) {
  return t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;
}

/**
 * Level of detail of the background dots at a camera scale: the coarse period in world px, and
 * the alphas (0…1) of the dots halfway between coarse ones and of the fine dots.
 * @param {number} scale
 * @returns {{period: number, between: number, fine: number}}
 */
function dotLevels(scale) {
  const fine = clamp01(((DOT_PERIOD / 4) * scale - FINE_GONE) / (FINE_FULL - FINE_GONE));
  if (DOT_PERIOD * scale >= COARSE_MIN) return { period: DOT_PERIOD, between: 0, fine };
  // The smallest doubled period that is at least COARSE_MIN on screen; its halves fade out.
  const doublings = Math.ceil(Math.log2(COARSE_MIN / (DOT_PERIOD * scale)) - 1e-9);
  const period = DOT_PERIOD * 2 ** doublings;
  const between = clamp01(((period / 2) * scale - COARSE_MIN / 2) / (COARSE_MIN / 2));
  return { period, between, fine };
}

/** @param {number} value */
function clamp01(value) {
  return Math.min(1, Math.max(0, value));
}

/**
 * Whether `target` sits in an element between it and `root` that can scroll vertically.
 * @param {EventTarget | null} target
 * @param {HTMLElement} root
 */
export function insideScrollable(target, root) {
  for (let node = target instanceof Element ? target : null; node && node !== root; node = node.parentElement) {
    if (node.scrollHeight > node.clientHeight + 1) {
      const overflow = getComputedStyle(node).overflowY;
      if (overflow === "auto" || overflow === "scroll") return true;
    }
  }
  return false;
}
