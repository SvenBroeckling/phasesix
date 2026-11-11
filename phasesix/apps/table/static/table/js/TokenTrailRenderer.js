// @ts-check
import { effectEnabled } from "./effectSettings.js";
import { isTrailPlayerColor } from "./trailColors.js";

/** @typedef {"steps" | "stars" | "sparks" | "rainbow"} TrailStyle */
/** @typedef {{x: number, y: number, style: TrailStyle, color: string, playerColor: string,
 *   createdAt: number, expiresAt: number, angle?: number, side?: number, dx?: number, dy?: number}} TrailEvent */

const STYLES = new Set(["steps", "stars", "sparks", "rainbow"]);
const RAINBOW_COLOR = /^hsl\((?:[0-9]|[1-9][0-9]|[12][0-9][0-9]|3[0-5][0-9]) 90% 65%\)$/;
const FALLBACK = "var(--table-accent)";
const DEFAULT_LIMIT = 160;

/**
 * Short-lived, visual-only marks in the camera-transformed world. No socket or model writes.
 * Each mark is one element with a CSS animation; at most `limit` exist at once. The owner
 * (`TokenMotionController`) clears them when the device settings change.
 */
export class TokenTrailRenderer {
  /** @param {{world: HTMLElement, limit?: number, now?: () => number,
   *   enabled?: () => boolean}} options */
  constructor({ world, limit = DEFAULT_LIMIT, now = () => performance.now(), enabled = () => effectEnabled("token-motion") }) {
    this.world = world;
    this.limit = Number.isFinite(limit) ? Math.max(1, Math.floor(limit)) : DEFAULT_LIMIT;
    this.now = now;
    this.enabled = enabled;
    /** @type {{element: HTMLElement, expiresAt: number}[]} */
    this.active = [];
    /** @type {ReturnType<typeof setTimeout> | null} */
    this.timer = null;
    this.layer = document.createElement("div");
    this.layer.className = "table-token-trail-layer";
    this.layer.setAttribute("aria-hidden", "true");
    world.append(this.layer);
  }

  /** Add events returned by `TokenTrails.emit`; expired or invalid events are ignored.
   * An optional current player colour can override the event's colour. Both are
   * validated before CSS use.
   * @param {TrailEvent[]} events
   * @param {string | null} [colorOverride]
   * @returns {number} number of marks added
   */
  add(events, colorOverride = null) {
    const now = this.now();
    this.prune(now);
    if (!this.enabled()) {
      this.clear();
      return 0;
    }
    let added = 0;
    for (const event of events) {
      if (!STYLES.has(event.style) || !Number.isFinite(event.x) || !Number.isFinite(event.y)
          || !Number.isFinite(event.createdAt) || !Number.isFinite(event.expiresAt)
          || event.expiresAt <= now || event.createdAt > now) continue;
      const mark = document.createElement("span");
      mark.className = `table-token-trail table-token-trail--${event.style}`;
      mark.style.left = `${event.x}px`;
      mark.style.top = `${event.y}px`;
      const playerColor = isTrailPlayerColor(colorOverride) ? colorOverride
        : isTrailPlayerColor(event.playerColor) ? event.playerColor : FALLBACK;
      const color = event.style === "rainbow" && RAINBOW_COLOR.test(event.color)
        ? event.color : playerColor;
      mark.style.setProperty("--trail-color", color);
      mark.style.setProperty("--trail-player-color", playerColor);
      mark.style.setProperty("--trail-angle", `${finite(event.angle)}deg`);
      mark.style.setProperty("--trail-side", String(Math.sign(finite(event.side))));
      mark.style.setProperty("--trail-dx", `${clampScatter(event.dx)}px`);
      mark.style.setProperty("--trail-dy", `${clampScatter(event.dy)}px`);
      mark.style.animationDuration = `${event.expiresAt - event.createdAt}ms`;
      mark.style.animationDelay = `${event.createdAt - now}ms`;
      this.layer.append(mark);
      this.active.push({ element: mark, expiresAt: event.expiresAt });
      added++;
      while (this.active.length > this.limit) this.active.shift()?.element.remove();
    }
    this._schedule(now);
    return added;
  }

  /** Camera changes may call this so marks keep a readable screen size at any zoom. */
  /** @param {number} scale */
  setScale(scale) {
    if (Number.isFinite(scale) && scale > 0) this.layer.style.setProperty("--trail-scale", String(scale));
  }

  /** Remove marks whose lifetime has ended; returns the number removed. */
  /** @param {number} [now] */
  prune(now = this.now()) {
    const before = this.active.length;
    this.active = this.active.filter((item) => {
      if (item.expiresAt > now) return true;
      item.element.remove();
      return false;
    });
    this._schedule(now);
    return before - this.active.length;
  }

  /** Called when the device effect or reduced-motion setting changes. */
  refresh() {
    if (!this.enabled()) this.clear();
  }

  /** Stop pending expiry work and discard all marks. Safe before a new table state. */
  clear() {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
    for (const item of this.active) item.element.remove();
    this.active = [];
  }

  /** Remove the layer when the table closes. */
  destroy() {
    this.clear();
    this.layer.remove();
  }

  /** @param {number} now */
  _schedule(now) {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
    if (!this.active.length) return;
    const next = Math.min(...this.active.map((item) => item.expiresAt));
    this.timer = setTimeout(() => {
      this.timer = null;
      this.prune();
    }, Math.max(1, next - now));
  }
}

/** @param {unknown} value */
function finite(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

/** A mark's sideways scatter in screen px, kept small whatever the event says. */
/** @param {unknown} value */
function clampScatter(value) {
  return Math.max(-24, Math.min(24, finite(value)));
}
