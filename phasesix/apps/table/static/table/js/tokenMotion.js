// @ts-check
/** Isolated world-coordinate motion and visual trail events. No DOM or socket writes. */
import { distance } from "./math.js";
import { isTrailPlayerColor } from "./trailColors.js";

/** A remote move glides for MIN_DURATION ms plus MS_PER_PX per world px, at most MAX_DURATION. */
const MIN_DURATION = 300;
const MAX_DURATION = 900;
const MS_PER_PX = 0.9;
/** Farther jumps (another end of the table, a scene change) are shown at once. */
const MAX_DISTANCE = 6000;

/**
 * Per style: the distance between marks in screen px, how long a mark lives, how far it may
 * scatter sideways in screen px. Marks keep their screen size at every zoom (the renderer's
 * `--trail-scale`), so their spacing is in screen px too.
 */
const TRAIL_STYLES = {
  steps: { spacing: 24, lifetime: 1400, scatter: 0 },
  stars: { spacing: 26, lifetime: 1000, scatter: 8 },
  sparks: { spacing: 9, lifetime: 800, scatter: 6 },
  rainbow: { spacing: 7, lifetime: 900, scatter: 0 },
  wake: { spacing: 9, lifetime: 1800, scatter: 0 },
  paws: { spacing: 22, lifetime: 1500, scatter: 0 },
  hooves: { spacing: 26, lifetime: 1500, scatter: 0 },
  hearts: { spacing: 24, lifetime: 1300, scatter: 7 },
  petals: { spacing: 18, lifetime: 1500, scatter: 8 },
  blood: { spacing: 24, lifetime: 2200, scatter: 3 },
  ghosts: { spacing: 26, lifetime: 1600, scatter: 6 },
};
/** Most marks one call may add, whatever the distance covered since the last one. */
const TRAIL_BURST = 24;
/** A pause this long starts a new trail instead of bridging the gap. */
const TRAIL_PAUSE = 400;
/** A step this long in screen px is a jump (a teleport, a snapped reset), not a trail. */
const TRAIL_JUMP = 2500;

/** @typedef {{x: number, y: number}} Point */
/** @typedef {keyof typeof TRAIL_STYLES} TrailStyle */

/** The trail styles that draw marks, in the order the settings offer them (after "none"). */
export const TRAIL_STYLE_NAMES = /** @type {readonly TrailStyle[]} */ (Object.freeze(Object.keys(TRAIL_STYLES)));

/** @param {number} fraction  0..1 */
function easeOut(fraction) {
  return 1 - (1 - fraction) ** 3;
}

/**
 * Remote token updates glide from the shown point to the latest one. Each new update starts
 * from where the token is shown, so a quick series (a drag's previews) is followed smoothly.
 * Local drags replace the visual point immediately, so the owner's pointer never chases itself.
 */
export class TokenMotion {
  /** @param {{minDuration?: number, maxDuration?: number, msPerPx?: number, maxDistance?: number}} [options] */
  constructor(options = {}) {
    this.minDuration = options.minDuration ?? MIN_DURATION;
    this.maxDuration = options.maxDuration ?? MAX_DURATION;
    this.msPerPx = options.msPerPx ?? MS_PER_PX;
    this.maxDistance = options.maxDistance ?? MAX_DISTANCE;
    /** @type {Map<string, {from: Point, to: Point, start: number, duration: number}>} */
    this.states = new Map();
  }

  /** First state or a locally dragged position: display it without delay. */
  /** @param {string} id @param {Point} point @param {number} at */
  setLocal(id, point, at) {
    const copy = { x: point.x, y: point.y };
    this.states.set(id, { from: copy, to: copy, start: at, duration: 0 });
    return { ...copy };
  }

  /**
   * @param {string} id @param {Point} point @param {number} at  monotonic ms
   * @returns {Point} the point to show now
   */
  setRemote(id, point, at) {
    const state = this.states.get(id);
    if (!state) return this.setLocal(id, point, at);
    const from = /** @type {Point} */ (this.sample(id, at));
    const to = { x: point.x, y: point.y };
    // The server confirming the target of a running glide does not restart it.
    if (state.duration && distance(state.to, to) < 0.01) return from;
    const length = distance(from, to);
    if (length > this.maxDistance) return this.setLocal(id, to, at);
    const duration = Math.min(this.maxDuration, this.minDuration + length * this.msPerPx);
    this.states.set(id, { from, to, start: at, duration });
    return { ...from };
  }

  /** @param {string} id @param {number} at  monotonic ms */
  sample(id, at) {
    const state = this.states.get(id);
    if (!state) return null;
    const fraction = state.duration ? easeOut(Math.max(0, Math.min(1, (at - state.start) / state.duration))) : 1;
    return {
      x: state.from.x + (state.to.x - state.from.x) * fraction,
      y: state.from.y + (state.to.y - state.from.y) * fraction,
    };
  }

  /** Where the glide of `id` ends (its last known real position), or null. */
  /** @param {string} id */
  target(id) {
    const state = this.states.get(id);
    return state ? { ...state.to } : null;
  }

  /** Whether the glide of `id` has reached its target at `at`. */
  /** @param {string} id @param {number} at */
  settled(id, at) {
    const state = this.states.get(id);
    return !state || !state.duration || at - state.start >= state.duration;
  }

  /** @param {string} id */
  clear(id) { this.states.delete(id); }
}

/**
 * Marks along a token's path, a few per call. The caller passes the mover's trail style
 * (`userTrail()`, userTrails.js), the mover's player colour and the camera scale.
 */
export class TokenTrails {
  constructor() {
    /** Per token: the last mark's point, when, how many marks so far and how far it went. */
    /** @type {Map<string, {point: Point, at: number, count: number, travelled: number}>} */
    this.last = new Map();
  }

  /**
   * @param {string} id
   * @param {Point} from  where the token was shown before this step (world px)
   * @param {Point} to  where it is shown now
   * @param {{style: string, color: string | null, at: number, scale?: number}} options
   */
  emit(id, from, to, { style, color, at, scale = 1 }) {
    const config = Object.hasOwn(TRAIL_STYLES, style) ? TRAIL_STYLES[/** @type {TrailStyle} */ (style)] : null;
    if (!config || !(scale > 0)) {
      this.last.delete(id);
      return [];
    }
    let state = this.last.get(id);
    if (!state || at - state.at > TRAIL_PAUSE) {
      state = { point: { x: from.x, y: from.y }, at, count: 0, travelled: 0 };
      this.last.set(id, state);
    }
    const length = distance(state.point, to);
    if (length * scale > TRAIL_JUMP) {
      this.last.set(id, { ...state, point: { x: to.x, y: to.y }, at });
      return [];
    }
    const spacing = config.spacing / scale;
    if (length < spacing) return [];
    const angle = (Math.atan2(to.y - state.point.y, to.x - state.point.x) * 180) / Math.PI;
    const ux = (to.x - state.point.x) / length;
    const uy = (to.y - state.point.y) / length;
    const playerColor = isTrailPlayerColor(color) ? color : "var(--table-accent)";
    const count = Math.min(TRAIL_BURST, Math.floor(length / spacing));
    // A fast glide spreads its burst over the whole step instead of falling behind.
    const step = count === TRAIL_BURST ? length / count : spacing;
    const events = [];
    for (let index = 1; index <= count; index++) {
      const n = state.count + index;
      const travelled = state.travelled + index * step * scale;
      // Two fixed pseudo-random offsets per mark, so the scatter needs no Math.random.
      const jitter = (seed) => Math.sin(n * 12.9898 + seed * 78.233) * 0.5 + Math.sin(n * 4.1 + seed) * 0.5;
      events.push({
        x: state.point.x + ux * step * index,
        y: state.point.y + uy * step * index,
        style,
        color: style === "rainbow" ? `hsl(${Math.floor(travelled * 0.8) % 360} 90% 65%)` : playerColor,
        playerColor,
        angle: Math.round(angle),
        side: n % 2 ? 1 : -1,
        dx: Math.round(jitter(1) * config.scatter * 10) / 10,
        dy: Math.round(jitter(2) * config.scatter * 10) / 10,
        createdAt: at,
        expiresAt: at + config.lifetime,
      });
    }
    this.last.set(id, {
      point: { x: state.point.x + ux * step * count, y: state.point.y + uy * step * count },
      at,
      count: state.count + count,
      travelled: state.travelled + count * step * scale,
    });
    return events;
  }

  /** @param {string} id */
  clear(id) { this.last.delete(id); }

  clearAll() { this.last.clear(); }
}
