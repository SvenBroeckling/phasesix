// @ts-check
/** Isolated world-coordinate motion and visual trail events. No DOM or socket writes. */
import { isTrailPlayerColor } from "./trailColors.js";

const MIN_DURATION = 45;
const MAX_DURATION = 180;
const MAX_DISTANCE = 320;
const TRAIL_SPACING = 20;
const TRAIL_INTERVAL = 35;
const TRAIL_LIMIT = 4;
const TRAIL_LIFETIME = 650;
const STYLES = new Set(["steps", "stars", "sparks", "rainbow"]);

/** @typedef {{x: number, y: number}} Point */

/** @param {Point} a @param {Point} b */
function distance(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

/**
 * Remote token updates ease only for a bounded window. Local drags replace
 * the visual point immediately, so the owner's pointer never chases itself.
 */
export class TokenMotion {
  /** @param {{minDuration?: number, maxDuration?: number, maxDistance?: number}} [options] */
  constructor(options = {}) {
    this.minDuration = options.minDuration ?? MIN_DURATION;
    this.maxDuration = options.maxDuration ?? MAX_DURATION;
    this.maxDistance = options.maxDistance ?? MAX_DISTANCE;
    /** @type {Map<string, {from: Point, to: Point, start: number, duration: number, lastUpdate: number}>} */
    this.states = new Map();
  }

  /** First state or a locally dragged position: display it without delay. */
  /** @param {string} id @param {Point} point @param {number} at */
  setLocal(id, point, at) {
    const copy = { x: point.x, y: point.y };
    this.states.set(id, { from: copy, to: copy, start: at, duration: 0, lastUpdate: at });
    return { ...copy };
  }

  /** @param {string} id @param {Point} point @param {number} at  monotonic ms */
  setRemote(id, point, at) {
    const previous = this.states.get(id);
    if (!previous) return this.setLocal(id, point, at);
    const from = this.sample(id, at) || previous.to;
    const to = { x: point.x, y: point.y };
    if (distance(from, to) > this.maxDistance) return this.setLocal(id, to, at);
    const interval = Math.max(0, at - previous.lastUpdate);
    const duration = Math.min(this.maxDuration, Math.max(this.minDuration, interval * 1.25));
    this.states.set(id, { from, to, start: at, duration, lastUpdate: at });
    return { ...from };
  }

  /** @param {string} id @param {number} at  monotonic ms */
  sample(id, at) {
    const state = this.states.get(id);
    if (!state) return null;
    const fraction = state.duration ? Math.max(0, Math.min(1, (at - state.start) / state.duration)) : 1;
    return {
      x: state.from.x + (state.to.x - state.from.x) * fraction,
      y: state.from.y + (state.to.y - state.from.y) * fraction,
    };
  }

  /** @param {string} id */
  clear(id) { this.states.delete(id); }

  clearAll() { this.states.clear(); }
}

/**
 * Build a bounded handful of short-lived visual events from movement. The
 * caller supplies activeTokenTrailStyle() and the existing player colour.
 */
export class TokenTrails {
  constructor() {
    /** @type {Map<string, {point: Point, at: number}>} */
    this.last = new Map();
  }

  /**
   * @param {string} id
   * @param {Point} from
   * @param {Point} to
   * @param {{style: string, color: string | null, at: number}} options
   */
  emit(id, from, to, { style, color, at }) {
    if (!STYLES.has(style)) {
      this.last.delete(id);
      return [];
    }
    const previous = this.last.get(id);
    const origin = previous?.point ?? from;
    if (previous && at - previous.at < TRAIL_INTERVAL) return [];
    const length = distance(origin, to);
    if (length > MAX_DISTANCE) {
      this.last.set(id, { point: { x: to.x, y: to.y }, at });
      return [];
    }
    if (length < TRAIL_SPACING) return [];
    const count = Math.min(TRAIL_LIMIT, Math.floor(length / TRAIL_SPACING));
    const playerColor = isTrailPlayerColor(color) ? color : "var(--table-accent)";
    const events = Array.from({ length: count }, (_, index) => {
      const fraction = (index + 1) / count;
      return {
        x: origin.x + (to.x - origin.x) * fraction,
        y: origin.y + (to.y - origin.y) * fraction,
        style,
        color: style === "rainbow" ? `hsl(${(Math.floor(at / 40) + index * 65) % 360} 90% 65%)` : playerColor,
        playerColor,
        createdAt: at,
        expiresAt: at + TRAIL_LIFETIME,
      };
    });
    this.last.set(id, { point: { x: to.x, y: to.y }, at });
    return events;
  }

  /** @param {string} id */
  clear(id) { this.last.delete(id); }

  clearAll() { this.last.clear(); }
}
