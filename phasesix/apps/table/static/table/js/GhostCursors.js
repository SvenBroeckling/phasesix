// @ts-check
import { effectEnabled, effectsReduced } from "./effectSettings.js";
import { cursorElement, cursorTrail, readCursorStyle } from "./cursorStyles.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./cursorStyles.js").CursorStyle} CursorStyle */

/** The local "share my cursor" switch: off, nothing of the pointer is sent. */
export const SHARE_CURSOR_KEY = "table.shareCursor";
/** The pointer is sent at most this often (ms), about 16/s; the server drops faster ones. */
export const CURSOR_SEND_MS = 60;
/** A cursor that has not moved for this long fades out (ms). */
export const CURSOR_IDLE_MS = 5000;
/** How long the fade takes before the cursor is removed (ms); the CSS transition fits into it. */
const FADE_MS = 400;
/** How fast a cursor catches up with its latest position: the share of the gap left after 1 s. */
const CATCH_UP = 1e-9;
/** Trail points kept per cursor, and the shortest move (screen px) that adds one. */
const TRAIL_POINTS = { sparkle: 7, comet: 9 };
const TRAIL_STEP = 3;
/** The trails show at this opacity over the dots' own, like the ghosts' pointers. */
const TRAIL_OPACITY = 0.6;
/** One way of a sparkle's twinkle (s), and how far each sparkle is ahead of the one before. */
const TWINKLE_S = 0.7;
const TWINKLE_LEAD = 0.13;
/** The glide's keyframes: one per frame of this length (ms), until it rests, at most this many. */
const FRAME_MS = 1000 / 60;
const MAX_FRAMES = 120;

/** The switch as set on this page, for when storage refuses it. @type {boolean | null} */
let shareSetting = null;

/** Whether this device shares the user's pointer (on unless switched off here). */
export function shareCursor() {
  if (shareSetting !== null) return shareSetting;
  try {
    return window.localStorage.getItem(SHARE_CURSOR_KEY) !== "0";
  } catch {
    return true;
  }
}

/** @param {boolean} share */
export function setShareCursor(share) {
  shareSetting = share;
  try {
    if (share) window.localStorage.removeItem(SHARE_CURSOR_KEY);
    else window.localStorage.setItem(SHARE_CURSOR_KEY, "0");
  } catch {
    // Private mode without storage: the switch holds for this page only.
  }
}

/** @typedef {{x: number, y: number}} Point */
/** @typedef {"sparkle" | "comet"} TrailKind */

/**
 * @typedef {Object} Ghost
 * @property {number} by  the user
 * @property {HTMLElement} element
 * @property {string} style
 * @property {string} color
 * @property {string} name
 * @property {number} x  world position it moves towards
 * @property {number} y
 * @property {number} fromX  world position the glide started at
 * @property {number} fromY
 * @property {number} start  performance.now() the glide started
 * @property {number} born  performance.now() it appeared (the sparkles twinkle from then on)
 * @property {number} seen  performance.now() of the last update
 * @property {number} fadeAt  when it started fading, or 0
 * @property {Animation | null} glide
 * @property {TrailKind | null} trail
 * @property {Point[]} points  the trail's screen positions, oldest first
 * @property {number | undefined} idle  timer that fades it out
 * @property {number | undefined} gone  timer that removes it after the fade
 */

/**
 * Everyone else's mouse pointers on the table, as Miro-style ghost cursors: the user's cursor
 * style in their colour with a name chip, gliding between updates, following the camera and
 * fading out when idle or gone.
 *
 * On a busy table any style change re-layerizes the whole page (~30 ms), so nothing about a cursor
 * changes per frame on the main thread: each update (and camera change) hands the glide to the
 * compositor as a Web Animation, keyframes per frame worked out ahead the way a frame loop would.
 * The wand's sparkles and the comet's tail are laid per frame as before, but drawn on one canvas
 * (a canvas redraw needs no layerizing) from sprites that look like the former CSS dots.
 */
export class GhostCursors {
  /**
   * @param {{overlay: HTMLElement, camera: Camera}} options
   */
  constructor({ overlay, camera }) {
    this.camera = camera;
    this.element = document.createElement("div");
    this.element.className = "table-ghost-cursors";
    this.element.setAttribute("aria-hidden", "true");
    overlay.append(this.element);
    /** @type {Map<number, Ghost>} */
    this.ghosts = new Map();
    /** Whether the table shares cursors (the GM's switch). */
    this.enabled = true;
    /** The trails' canvas, made with the first trail. @type {HTMLCanvasElement | null} */
    this.canvas = null;
    /** Trail sprites per colour, by kind and twinkle step, at `_spriteRatio`. */
    /** @type {Map<string, Map<string, HTMLCanvasElement>>} */
    this._sprites = new Map();
    this._spriteRatio = 0;
    /** The viewport's size (CSS px), kept by a ResizeObserver once there is a canvas. */
    this._size = { width: 0, height: 0 };
    this._frame = 0;
    this._tick = this._tick.bind(this);
    camera.on("change", () => {
      const now = performance.now();
      for (const ghost of this.ghosts.values()) this._glide(ghost, now);
    });
  }

  /**
   * Show the cursors or hide them all (the GM's switch).
   * @param {boolean} enabled
   */
  setEnabled(enabled) {
    this.enabled = enabled;
    if (!enabled) this.clear();
  }

  clear() {
    for (const ghost of this.ghosts.values()) this._remove(ghost);
    this.ghosts.clear();
    this._sprites.clear();
  }

  /**
   * A cursor update: create the user's ghost or send it on its way.
   * @param {{by: number, x: number, y: number, name: string, style?: unknown, color: string}} cursor
   */
  update({ by, x, y, name, style, color }) {
    if (!this.enabled) return;
    const shape = readCursorStyle(style);
    const now = performance.now();
    let ghost = this.ghosts.get(by);
    if (ghost && (ghost.style !== shape || ghost.color !== color || ghost.name !== name)) {
      this._remove(ghost);
      ghost = undefined;
    }
    if (!ghost) {
      ghost = {
        by,
        element: cursorElement(shape, color, name),
        style: shape,
        color,
        name,
        x,
        y,
        fromX: x,
        fromY: y,
        start: now,
        born: now,
        seen: now,
        fadeAt: 0,
        glide: null,
        trail: cursorTrail(shape),
        points: [],
        idle: undefined,
        gone: undefined,
      };
      this.element.append(ghost.element);
      this.ghosts.set(by, ghost);
    }
    ghost.seen = now;
    if (ghost.fadeAt) {
      ghost.fadeAt = 0;
      window.clearTimeout(ghost.gone);
      ghost.element.classList.remove("is-fading");
    }
    this._glide(ghost, now, x, y);
    window.clearTimeout(ghost.idle);
    const idle = ghost;
    ghost.idle = window.setTimeout(() => this._fade(idle), CURSOR_IDLE_MS);
  }

  /**
   * The user's pointer left the table (or they left): fade their ghost out.
   * @param {number} by
   */
  leave(by) {
    const ghost = this.ghosts.get(by);
    if (ghost && !ghost.fadeAt) this._fade(ghost);
  }

  /** @param {Ghost} ghost */
  _fade(ghost) {
    window.clearTimeout(ghost.idle);
    ghost.fadeAt = performance.now();
    ghost.element.classList.add("is-fading");
    ghost.gone = window.setTimeout(() => {
      this._remove(ghost);
      this.ghosts.delete(ghost.by);
    }, FADE_MS);
  }

  /** @param {Ghost} ghost */
  _remove(ghost) {
    window.clearTimeout(ghost.idle);
    window.clearTimeout(ghost.gone);
    ghost.glide?.cancel();
    ghost.element.remove();
    ghost.points.length = 0;
    // The colour's sprites go with its last ghost.
    if (![...this.ghosts.values()].some((other) => other !== ghost && other.color === ghost.color)) {
      this._sprites.delete(ghost.color);
    }
  }

  /**
   * Where the ghost is drawn at `now` (world), and whether it still glides.
   * @param {Ghost} ghost
   * @param {number} now
   */
  _at(ghost, now) {
    const left = CATCH_UP ** (Math.max(0, now - ghost.start) / 1000);
    const dx = (ghost.fromX - ghost.x) * left;
    const dy = (ghost.fromY - ghost.y) * left;
    // Close enough (a twentieth of a screen pixel): it rests on the target.
    const moving = Math.abs(dx) + Math.abs(dy) >= 0.05 / this.camera.scale;
    return moving ? { x: ghost.x + dx, y: ghost.y + dy, moving } : { x: ghost.x, y: ghost.y, moving };
  }

  /**
   * Glide from where the ghost is now towards (x, y), or towards the same target through the
   * current camera: the gap shrinks to CATCH_UP per second, as screen keyframes per frame.
   * @param {Ghost} ghost
   * @param {number} now
   * @param {number} [x]
   * @param {number} [y]
   */
  _glide(ghost, now, x = ghost.x, y = ghost.y) {
    const at = this._at(ghost, now);
    Object.assign(ghost, { fromX: at.x, fromY: at.y, x, y, start: now });
    /** @type {Keyframe[]} */
    const keyframes = [];
    for (let frame = 0; frame < MAX_FRAMES; frame++) {
      const point = this._at(ghost, now + frame * FRAME_MS);
      const screen = this.camera.worldToScreen(point.x, point.y);
      keyframes.push({ transform: `translate3d(${screen.x}px, ${screen.y}px, 0)` });
      if (!point.moving) break;
    }
    if (keyframes.length < 2) keyframes.push(keyframes[0]);
    ghost.glide?.cancel();
    ghost.glide = ghost.element.animate(keyframes, { duration: (keyframes.length - 1) * FRAME_MS, fill: "both" });
    // From the update on, not from the next frame (an animation starts late otherwise); until the
    // frame's time catches up with `now`, it holds the first keyframe.
    ghost.glide.startTime = now;
    if (ghost.trail) this._schedule();
  }

  _schedule() {
    if (!this._frame) this._frame = requestAnimationFrame(this._tick);
  }

  /**
   * One frame of the trails: lay each along its cursor's screen positions and draw them.
   * @param {number} now
   */
  _tick(now) {
    this._frame = 0;
    const reduced = effectsReduced() || !effectEnabled("cursors");
    const ratio = window.devicePixelRatio || 1;
    const canvas = this._canvas(ratio);
    const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
    context.clearRect(0, 0, canvas.width, canvas.height);
    let busy = false;
    for (const ghost of this.ghosts.values()) {
      if (!ghost.trail) continue;
      const at = this._at(ghost, now);
      if (reduced || ghost.fadeAt) {
        ghost.points.length = 0;
        busy ||= at.moving;
        continue;
      }
      const screen = this.camera.worldToScreen(at.x, at.y);
      const points = ghost.points;
      const last = points[points.length - 1];
      if (!last || Math.hypot(screen.x - last.x, screen.y - last.y) >= TRAIL_STEP) {
        points.push({ x: screen.x, y: screen.y });
      } else if (points.length > 1) {
        // Standing still, the trail shrinks back into the cursor.
        points.shift();
      }
      const size = TRAIL_POINTS[ghost.trail];
      if (points.length > size) points.shift();
      busy ||= at.moving || points.length > 1;
      if (points.length < 2) continue;
      for (let index = size - points.length; index < size; index++) {
        const point = points[index - (size - points.length)];
        const age = (size - 1 - index) / size;
        const sprite = this._sprite(ghost, index, now, ratio);
        const scale = 1 - age * 0.6;
        const width = sprite.width * scale;
        const height = sprite.height * scale;
        context.globalAlpha = (1 - age) * 0.9 * TRAIL_OPACITY;
        context.drawImage(sprite, point.x * ratio - width / 2, point.y * ratio - height / 2, width, height);
      }
    }
    if (canvas.hidden === busy) canvas.hidden = !busy;
    if (busy) this._schedule();
  }

  /**
   * The trails' canvas, sized to the viewport in device pixels. The size is watched, not read per
   * frame: reading it would lay out the busy page in the middle of each frame.
   * @param {number} ratio  device pixels per CSS pixel
   */
  _canvas(ratio) {
    if (!this.canvas) {
      this.canvas = document.createElement("canvas");
      this.canvas.className = "table-cursor-trails";
      this.element.prepend(this.canvas);
      this._size = { width: this.element.clientWidth, height: this.element.clientHeight };
      new ResizeObserver(([entry]) => {
        this._size = { width: entry.contentRect.width, height: entry.contentRect.height };
      }).observe(this.element);
    }
    const width = Math.round(this._size.width * ratio);
    const height = Math.round(this._size.height * ratio);
    if (this.canvas.width !== width || this.canvas.height !== height) {
      this.canvas.width = width;
      this.canvas.height = height;
    }
    return this.canvas;
  }

  /**
   * One trail dot at full opacity, centred: the comet's glowing ball, or a sparkle in its twinkle.
   * @param {Ghost} ghost
   * @param {number} index  the dot's place in the trail
   * @param {number} now
   * @param {number} ratio  device pixels per CSS pixel
   */
  _sprite(ghost, index, now, ratio) {
    const kind = /** @type {TrailKind} */ (ghost.trail);
    // The sparkles twinkle (0.7 s each way, each a little ahead of the one before), in 32 steps.
    const step = kind === "sparkle" ? Math.round(twinkle((now - ghost.born) / 1000 + index * TWINKLE_LEAD) * 32) : 0;
    // A new device pixel ratio (browser zoom, another screen) draws them all anew.
    if (ratio !== this._spriteRatio) {
      this._sprites.clear();
      this._spriteRatio = ratio;
    }
    let sprites = this._sprites.get(ghost.color);
    if (!sprites) {
      sprites = new Map();
      this._sprites.set(ghost.color, sprites);
    }
    const key = `${kind} ${step}`;
    let sprite = sprites.get(key);
    if (!sprite) {
      sprite = trailSprite(kind, ghost.color, ratio, step / 32);
      sprites.set(key, sprite);
    }
    return sprite;
  }
}

/**
 * Where a sparkle is in its twinkle at `seconds`: 0 (small) to 1 (large), eased in and out,
 * there and back.
 * @param {number} seconds
 */
export function twinkle(seconds) {
  const run = seconds / TWINKLE_S;
  const turn = Math.floor(run);
  const part = run - turn;
  return easeInOut(turn % 2 ? 1 - part : part);
}

/**
 * CSS `ease-in-out` (cubic-bezier(0.42, 0, 0.58, 1)).
 * @param {number} t
 */
function easeInOut(t) {
  /** @param {number} u @param {number} a @param {number} b */
  const bezier = (u, a, b) => 3 * a * u * (1 - u) ** 2 + 3 * b * u * u * (1 - u) + u ** 3;
  let low = 0;
  let high = 1;
  for (let i = 0; i < 20; i++) {
    const mid = (low + high) / 2;
    if (bezier(mid, 0.42, 0.58) < t) low = mid;
    else high = mid;
  }
  return bezier((low + high) / 2, 0, 1);
}

/** The sparkle's four-pointed star in its 12 px box, as fractions of the box. */
const STAR = [
  [0.5, 0],
  [0.62, 0.38],
  [1, 0.5],
  [0.62, 0.62],
  [0.5, 1],
  [0.38, 0.62],
  [0, 0.5],
  [0.38, 0.38],
];

/**
 * A trail dot drawn the way the CSS dots were: the comet's 10 px ball with its glow
 * (`box-shadow: 0 0 8px 2px`), or the 12 px sparkle star scaled and turned by its twinkle with
 * `drop-shadow(0 0 3px)`; centred on a canvas with room for the glow.
 * @param {TrailKind} kind
 * @param {string} color
 * @param {number} ratio  device pixels per CSS pixel
 * @param {number} twinkled  0 to 1
 */
export function trailSprite(kind, color, ratio, twinkled) {
  const half = kind === "comet" ? 24 : 18;
  const sprite = document.createElement("canvas");
  sprite.width = sprite.height = Math.ceil(half * 2 * ratio);
  const context = /** @type {CanvasRenderingContext2D} */ (sprite.getContext("2d"));
  context.translate(sprite.width / 2, sprite.height / 2);
  context.scale(ratio, ratio);
  context.fillStyle = color;
  if (kind === "comet") {
    // The shadow: the ball grown by the spread, blurred (a CSS blur radius is two standard deviations).
    context.filter = `blur(${4 * ratio}px)`;
    context.beginPath();
    context.arc(0, 0, 7, 0, Math.PI * 2);
    context.fill();
    context.filter = "none";
    context.beginPath();
    context.arc(0, 0, 5, 0, Math.PI * 2);
    context.fill();
    return sprite;
  }
  context.filter = `drop-shadow(0 0 ${3 * ratio}px ${color})`;
  context.rotate((twinkled * 45 * Math.PI) / 180);
  context.scale(0.6 + twinkled * 0.55, 0.6 + twinkled * 0.55);
  context.beginPath();
  for (const [x, y] of STAR) context.lineTo((x - 0.5) * 12, (y - 0.5) * 12);
  context.closePath();
  context.fill();
  return sprite;
}

/**
 * Sends the user's pointer as a ghost cursor: mouse and pen only (a finger has no hover), at most
 * every CURSOR_SEND_MS and only when the world position changed, with a "leave" when the pointer
 * leaves the table, the window loses focus or the tab is hidden or closed. While the camera moves
 * under a resting pointer, its new world position is sent too.
 */
export class CursorShare {
  /**
   * @param {{viewport: HTMLElement, camera: Camera, send: (x: number, y: number) => void,
   *   leave: () => void, allowed: () => boolean}} options  `allowed`: whether the user may and
   *   wants to share now (not a viewer, the GM's switch and the local one on)
   */
  constructor({ viewport, camera, send, leave, allowed }) {
    this.camera = camera;
    this._send = send;
    this._leave = leave;
    this.allowed = allowed;
    /** The pointer's last client position over the table, or null when it is elsewhere. */
    /** @type {{x: number, y: number} | null} */
    this._client = null;
    /** @type {{x: number, y: number} | null} */
    this._sent = null;
    this._sentAt = -Infinity;
    /** @type {number | undefined} */
    this._timer = undefined;
    /** Whether others may be showing the cursor now. */
    this.shown = false;

    viewport.addEventListener("pointermove", (event) => {
      if (event.pointerType === "touch") return;
      this._client = { x: event.clientX, y: event.clientY };
      this._queue();
    });
    viewport.addEventListener("pointerdown", (event) => {
      // A finger on a hybrid device: the last mouse position no longer means anything.
      if (event.pointerType === "touch") this.stop();
    });
    viewport.addEventListener("pointerleave", (event) => {
      if (event.pointerType !== "touch") this.stop();
    });
    window.addEventListener("blur", () => this.stop());
    window.addEventListener("pagehide", () => this.stop());
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) this.stop();
    });
    camera.on("change", () => {
      if (this._client) this._queue();
    });
  }

  /** Send the latest position now or when the interval is over. */
  _queue() {
    if (this._timer !== undefined) return;
    const wait = this._sentAt + CURSOR_SEND_MS - performance.now();
    if (wait <= 0) this._flush();
    else this._timer = window.setTimeout(() => this._flush(), wait);
  }

  _flush() {
    this._timer = undefined;
    if (!this._client) return;
    if (!this.allowed()) {
      if (this.shown) this.stop();
      return;
    }
    const world = this.camera.screenToWorld(this._client.x, this._client.y);
    const point = { x: Math.round(world.x), y: Math.round(world.y) };
    if (this._sent && this._sent.x === point.x && this._sent.y === point.y) return;
    this._sent = point;
    this._sentAt = performance.now();
    this.shown = true;
    this._send(point.x, point.y);
  }

  /** The pointer is gone: others drop the cursor (when they show it). */
  stop() {
    this._client = null;
    this._sent = null;
    window.clearTimeout(this._timer);
    this._timer = undefined;
    if (!this.shown) return;
    this.shown = false;
    this._leave();
  }
}
