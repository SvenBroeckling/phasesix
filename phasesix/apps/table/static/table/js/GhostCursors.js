// @ts-check
import { effectsReduced } from "./DiceEffects.js";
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

/**
 * @typedef {Object} Ghost
 * @property {HTMLElement} element
 * @property {string} style
 * @property {string} color
 * @property {string} name
 * @property {number} x  world position it moves towards
 * @property {number} y
 * @property {number} shownX  world position it is drawn at
 * @property {number} shownY
 * @property {number} seen  performance.now() of the last update
 * @property {number} fadeAt  when it started fading, or 0
 * @property {HTMLElement[]} trail  trail dots, oldest first
 * @property {{x: number, y: number}[]} points  their screen positions
 */

/**
 * Everyone else's mouse pointers on the table, as Miro-style ghost cursors: the user's cursor
 * style in their colour with a name chip, gliding between updates, following the camera and
 * fading out when idle or gone. One animation loop runs while any cursor is on screen; per frame
 * only transforms (and the opacity of trail dots) change.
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
    this._frame = 0;
    this._last = 0;
    /** @type {number | undefined} wakes the loop when the next cursor goes idle */
    this._idle = undefined;
    this._tick = this._tick.bind(this);
    camera.on("change", () => this._schedule());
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
  }

  /**
   * A cursor update: create the user's ghost or send it on its way.
   * @param {{by: number, x: number, y: number, name: string, style?: unknown, color: string}} cursor
   */
  update({ by, x, y, name, style, color }) {
    if (!this.enabled) return;
    const shape = readCursorStyle(style);
    let ghost = this.ghosts.get(by);
    if (ghost && (ghost.style !== shape || ghost.color !== color || ghost.name !== name)) {
      this._remove(ghost);
      ghost = undefined;
    }
    if (!ghost) {
      ghost = {
        element: cursorElement(shape, color, name),
        style: shape,
        color,
        name,
        x,
        y,
        shownX: x,
        shownY: y,
        seen: 0,
        fadeAt: 0,
        trail: [],
        points: [],
      };
      const trail = cursorTrail(shape);
      if (trail) {
        for (let index = 0; index < TRAIL_POINTS[trail]; index++) {
          const dot = document.createElement("span");
          dot.className = `table-cursor-trail table-cursor-trail--${trail}`;
          dot.style.setProperty("--cursor-color", color);
          dot.style.setProperty("--i", String(index));
          dot.style.opacity = "0";
          ghost.trail.push(dot);
        }
        this.element.append(...ghost.trail);
      }
      this.element.append(ghost.element);
      this.ghosts.set(by, ghost);
    }
    ghost.x = x;
    ghost.y = y;
    ghost.seen = performance.now();
    if (ghost.fadeAt) {
      ghost.fadeAt = 0;
      ghost.element.classList.remove("is-fading");
    }
    this._schedule();
  }

  /**
   * The user's pointer left the table (or they left): fade their ghost out.
   * @param {number} by
   */
  leave(by) {
    const ghost = this.ghosts.get(by);
    if (ghost && !ghost.fadeAt) this._fade(ghost, performance.now());
  }

  /** @param {Ghost} ghost @param {number} now */
  _fade(ghost, now) {
    ghost.fadeAt = now;
    ghost.element.classList.add("is-fading");
    for (const dot of ghost.trail) dot.style.opacity = "0";
    this._schedule();
  }

  /** @param {Ghost} ghost */
  _remove(ghost) {
    ghost.element.remove();
    for (const dot of ghost.trail) dot.remove();
  }

  _schedule() {
    window.clearTimeout(this._idle);
    if (this._frame || !this.ghosts.size) return;
    this._frame = requestAnimationFrame(this._tick);
  }

  /** @param {number} now */
  _tick(now) {
    this._frame = 0;
    const dt = this._last ? Math.min(0.1, (now - this._last) / 1000) : 0;
    this._last = now;
    // Ease towards the latest position: smooth at ~16 updates/s, but never far behind.
    const follow = 1 - CATCH_UP ** dt;
    const reduced = effectsReduced();
    let moving = false;
    for (const [by, ghost] of this.ghosts) {
      if (ghost.fadeAt && now - ghost.fadeAt > FADE_MS) {
        this._remove(ghost);
        this.ghosts.delete(by);
        continue;
      }
      if (!ghost.fadeAt && now - ghost.seen > CURSOR_IDLE_MS) this._fade(ghost, now);
      const dx = ghost.x - ghost.shownX;
      const dy = ghost.y - ghost.shownY;
      if (Math.abs(dx) + Math.abs(dy) < 0.05 / this.camera.scale) {
        ghost.shownX = ghost.x;
        ghost.shownY = ghost.y;
      } else {
        ghost.shownX += dx * follow;
        ghost.shownY += dy * follow;
        moving = true;
      }
      const screen = this.camera.worldToScreen(ghost.shownX, ghost.shownY);
      ghost.element.style.transform = `translate3d(${screen.x}px, ${screen.y}px, 0)`;
      if (ghost.trail.length) moving = this._trail(ghost, screen, reduced) || moving;
    }
    // Run while anything moves or fades; otherwise wait for the next cursor to go idle.
    if (moving || [...this.ghosts.values()].some((ghost) => ghost.fadeAt)) {
      this._frame = requestAnimationFrame(this._tick);
    } else {
      this._last = 0;
      if (this.ghosts.size) this._idleTimer(now);
    }
  }

  /**
   * Wake up when the next cursor goes idle; nothing else changes until then.
   * @param {number} now
   */
  _idleTimer(now) {
    let next = Infinity;
    for (const ghost of this.ghosts.values()) {
      if (!ghost.fadeAt) next = Math.min(next, ghost.seen + CURSOR_IDLE_MS - now);
    }
    if (next === Infinity) return;
    this._idle = window.setTimeout(() => this._schedule(), Math.max(16, next + 16));
  }

  /**
   * Lay the trail along the cursor's recent screen positions; returns whether it still moves.
   * @param {Ghost} ghost
   * @param {{x: number, y: number}} screen
   * @param {boolean} reduced
   */
  _trail(ghost, screen, reduced) {
    if (reduced || ghost.fadeAt) {
      if (ghost.points.length) {
        ghost.points.length = 0;
        for (const dot of ghost.trail) dot.style.opacity = "0";
      }
      return false;
    }
    const last = ghost.points[ghost.points.length - 1];
    if (!last || Math.hypot(screen.x - last.x, screen.y - last.y) >= TRAIL_STEP) {
      ghost.points.push({ x: screen.x, y: screen.y });
    } else if (ghost.points.length > 1) {
      // Standing still, the trail shrinks back into the cursor.
      ghost.points.shift();
    }
    if (ghost.points.length > ghost.trail.length) ghost.points.shift();
    const count = ghost.points.length;
    ghost.trail.forEach((dot, index) => {
      const point = ghost.points[index - (ghost.trail.length - count)];
      if (!point || count < 2) {
        dot.style.opacity = "0";
        return;
      }
      const age = (ghost.trail.length - 1 - index) / ghost.trail.length;
      dot.style.opacity = String((1 - age) * 0.9);
      dot.style.transform = `translate3d(${point.x}px, ${point.y}px, 0) scale(${1 - age * 0.6})`;
    });
    return count > 1;
  }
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
