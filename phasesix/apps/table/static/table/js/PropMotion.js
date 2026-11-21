// @ts-check
import { clamp, fnv1a, mulberry32 } from "./math.js";

/**
 * The motion of tossed dice and 3D objects: when a release is a toss, where the objects land and
 * how long they fly, and where a flight is at a given time. Pure numbers (no DOM, no three.js),
 * so it runs in node (`tests/js/test_prop_motion.mjs`). `PropLayer` draws the flights, the
 * `Transformer` asks it at a release (T60).
 *
 * Units: pointer samples, speeds and the view's edge in screen px (and px/s), boxes, distances
 * and the view in world px, times in ms.
 */

/** @typedef {{x: number, y: number}} Point */
/** @typedef {{x: number, y: number, t: number}} PointerSample  screen px, ms (`event.timeStamp`) */
/** @typedef {{x: number, y: number, width: number, height: number}} Rect */
/**
 * @typedef {Object} Velocity
 * @property {number} x  screen px/s
 * @property {number} y
 * @property {number} speed  its length
 */
/**
 * @typedef {Object} TossObject  one object of a tossed set, where it lies now (the box's top left)
 * @property {string} id
 * @property {string} kind
 * @property {number} x
 * @property {number} y
 * @property {number} width
 * @property {number} height
 */
/**
 * @typedef {Object} Landing
 * @property {string} id
 * @property {number} x  the box's new top left
 * @property {number} y
 * @property {number} distance  world px its centre travels
 * @property {number} ms  how long it flies
 */
/**
 * @typedef {Object} FlightPath
 * @property {number} start  performance.now() at the release
 * @property {number} ms
 * @property {{x: number, y: number, rotation?: number}} from  drawn box centre (and rotation, degrees) at the start
 * @property {{x: number, y: number, rotation?: number}} to  the landing: the stored box centre and rotation
 * @property {number} [turn]  degrees of flat spin on the way (whole turns; signed)
 */
/**
 * @typedef {Object} FlightSample
 * @property {number} s  time 0…1
 * @property {number} p  distance covered 0…1 (`flightProgress(s)`)
 * @property {number} dx  drawn minus landing, world px
 * @property {number} dy
 * @property {number} rotation  drawn minus landing rotation, degrees
 * @property {boolean} done
 */

/**
 * Every number of the motion, in one place for tuning. The plan's starting values
 * (plan-table-toss.md, "Motion").
 */
export const MOTION = Object.freeze({
  /** The release speed is the pointer's average over this long (ms)… */
  SAMPLE_MS: 80,
  /** …up to the release less this (ms): the one frame a browser may deliver the release after
   * the last move does not count as standing still, any longer stop does. */
  RELEASE_FRAME_MS: 17,
  /** A toss needs at least this release speed (screen px/s)… */
  MIN_SPEED: 900,
  /** …a pointer move this recently before the release (ms)… */
  RECENT_MS: 50,
  /** …and this much drag from the press (screen px). */
  MIN_DRAG: 24,
  /** At most this many objects fly together; a bigger set is dropped where it is. */
  MAX_OBJECTS: 12,
  /** A toss whose pressed object (or every object) would travel less than this many cells is a
   * plain drop: no flight, no roll (a die shoved to the view's edge keeps its value). */
  MIN_TRAVEL_CELLS: 0.5,
  /** Reach: the release speed in world px/s times this (s), within MIN_CELLS…MAX_CELLS cells. */
  THROW_S: 0.25,
  MIN_CELLS: 1.5,
  MAX_CELLS: 8,
  /** A cell where no battlemap is (world px). */
  CELL: 64,
  /** Kept free at the edges of the thrower's view, besides half the box (screen px). */
  EDGE: 24,
  /** Flight durations (ms) for the shortest and the longest reach; between them by the root of the distance. */
  PROP_MS: Object.freeze([350, 700]),
  DIE_MS: Object.freeze([700, 1000]),
  /** Objects of a set fly up to this much longer or shorter than each other (fraction). */
  JITTER: 0.15,
  /** The upper limit of `fling.ms` on the wire. */
  WIRE_MS: 1500,
  /** A set fans out over this angle across the throw (rad, all of it), and each reaches up to this much further or shorter (fraction). */
  FAN_ANGLE: 0.5,
  FAN_REACH: 0.12,
  /** A fanned object whose way the view's edge cuts below this share flies at half its fan angle, then straight. */
  FAN_KEEP: 0.8,
  /** Rings of nearby spots tried around a landing that overlaps another one. */
  SEPARATION_RINGS: 4,
  /** A prop turns once flat about its vertical from this many cells of travel; a die that slides without being rolled from this many. */
  PROP_TURN_CELLS: 2.5,
  DIE_TURN_CELLS: 1,
  /** A rolled die tumbles as if it rolled over the table, between these many turns. */
  TUMBLE_MIN_TURNS: 1.25,
  TUMBLE_MAX_TURNS: 4,
  /** It hops twice on the way (model units, a d6's edge), the second hop this much lower. */
  DIE_HOP: 0.55,
  DIE_HOP_SECOND: 0.35,
  /** Until this share of the flight the tumble takes over from the face the die showed. */
  TUMBLE_TAKE_OVER: 0.15,
  /** A value that arrives in flight turns the tumble to it over this long (ms)… */
  RETARGET_MS: 220,
  /** …unless less than this is left: then the die rolls in place once it is there (ms). */
  RETARGET_MIN_MS: 140,
});

const FLYING = new Set(["die", "prop"]);

/**
 * Whether objects of this kind can ever fly (be tossed). The one place that says so.
 * @param {string} kind
 */
export function mayFly(kind) {
  return FLYING.has(kind);
}

/**
 * The pointer's average velocity over the `SAMPLE_MS` before the release: its way since the
 * spot where it was then (between two samples) divided by that time. Browsers deliver moves
 * once per frame and may deliver the release a frame later, so the window ends
 * `RELEASE_FRAME_MS` before the release (not before the last move): a pointer that stood still
 * for longer than that frame counts as standing still for the rest.
 * @param {PointerSample[]} samples  oldest first
 * @param {number} [now]  the release time; the last move's by default
 * @returns {Velocity | null}  null without two samples or time between them
 */
export function releaseVelocity(samples, now) {
  if (samples.length < 2) return null;
  const last = /** @type {PointerSample} */ (samples.at(-1));
  const end = now === undefined ? last.t : Math.max(last.t, now - MOTION.RELEASE_FRAME_MS);
  const from = Math.max(end - MOTION.SAMPLE_MS, samples[0].t);
  const elapsed = end - from;
  if (elapsed <= 0) return null;
  // The pointer's position at `from`: on the line between the samples around it.
  let base = samples[0];
  for (let i = 1; i < samples.length; i++) {
    const sample = samples[i];
    if (sample.t < from) continue;
    const before = samples[i - 1];
    const span = sample.t - before.t;
    const k = span > 0 ? clamp((from - before.t) / span, 0, 1) : 1;
    base = { x: before.x + (sample.x - before.x) * k, y: before.y + (sample.y - before.y) * k, t: from };
    break;
  }
  if (last.t < from) base = last;
  const x = ((last.x - base.x) / elapsed) * 1000;
  const y = ((last.y - base.y) / elapsed) * 1000;
  return { x, y, speed: Math.hypot(x, y) };
}

/**
 * The release's velocity if it is a toss, else null: fast enough, still moving at the release
 * and dragged far enough from the press.
 * @param {PointerSample[]} samples  from the press (the first) to the last move, oldest first
 * @param {number} now  the release time
 * @returns {Velocity | null}
 */
export function tossVelocity(samples, now) {
  const last = samples.at(-1);
  if (!last || samples.length < 2) return null;
  if (Math.hypot(last.x - samples[0].x, last.y - samples[0].y) < MOTION.MIN_DRAG) return null;
  if (now - last.t > MOTION.RECENT_MS) return null;
  const velocity = releaseVelocity(samples, now);
  return velocity && velocity.speed >= MOTION.MIN_SPEED ? velocity : null;
}

/**
 * The part of the viewport the table chrome leaves free (screen px): each panel or bar that
 * lies over it pushes the nearest side in, chosen by its shape. One at least as tall as wide
 * (the inspector, a side panel, a player's short inspector) pushes the left or right edge, a
 * wider one (the HUD bar, the dice log or inspector as a sheet on a phone) the top or bottom.
 * Should that leave less than 30 % of the width or height, the viewport counts whole: the toss
 * lands under the panel rather than nowhere.
 * @param {{left: number, top: number, right: number, bottom: number}} viewport
 * @param {{left: number, top: number, right: number, bottom: number}[]} covers
 * @returns {{left: number, top: number, right: number, bottom: number}}
 */
export function uncoveredArea(viewport, covers) {
  const width = viewport.right - viewport.left;
  const height = viewport.bottom - viewport.top;
  let { left, top, right, bottom } = viewport;
  for (const cover of covers) {
    if (!(cover.right > viewport.left && cover.left < viewport.right && cover.bottom > viewport.top && cover.top < viewport.bottom)) continue;
    // Its part over the viewport decides.
    const coverWidth = Math.min(cover.right, viewport.right) - Math.max(cover.left, viewport.left);
    const coverHeight = Math.min(cover.bottom, viewport.bottom) - Math.max(cover.top, viewport.top);
    if (coverHeight >= coverWidth) {
      if (cover.left - viewport.left > viewport.right - cover.right) right = Math.min(right, cover.left);
      else left = Math.max(left, cover.right);
    } else if (cover.top - viewport.top > viewport.bottom - cover.bottom) bottom = Math.min(bottom, cover.top);
    else top = Math.max(top, cover.bottom);
  }
  if (right - left < width * 0.3 || bottom - top < height * 0.3) return { ...viewport };
  return { left, top, right, bottom };
}

/**
 * How far a toss reaches (world px).
 * @param {number} speed  screen px/s
 * @param {number} scale  camera scale: screen px per world px
 * @param {number} [cell]  world px of a cell under the release
 */
export function tossDistance(speed, scale, cell = MOTION.CELL) {
  return clamp((speed / scale) * MOTION.THROW_S, MOTION.MIN_CELLS * cell, MOTION.MAX_CELLS * cell);
}

/**
 * Where a box's centre may land in the view: the view inset by half the box plus `EDGE` screen
 * px. A view too small for that collapses to its middle.
 * @param {Rect} view  the thrower's `camera.viewRect()`, world px
 * @param {{width: number, height: number}} box
 * @param {number} scale
 * @returns {{left: number, top: number, right: number, bottom: number}}
 */
export function landingArea(view, box, scale) {
  const insetX = box.width / 2 + MOTION.EDGE / scale;
  const insetY = box.height / 2 + MOTION.EDGE / scale;
  const middleX = view.x + view.width / 2;
  const middleY = view.y + view.height / 2;
  return {
    left: Math.min(view.x + insetX, middleX),
    right: Math.max(view.x + view.width - insetX, middleX),
    top: Math.min(view.y + insetY, middleY),
    bottom: Math.max(view.y + view.height - insetY, middleY),
  };
}

/**
 * How much of a ray from `from` along the unit vector `direction` stays in `area`: the ray is
 * shortened where it would leave it, never turned. A start outside the area may still travel
 * towards it, never further out.
 * @param {Point} from
 * @param {Point} direction  unit vector
 * @param {number} length
 * @param {{left: number, top: number, right: number, bottom: number}} area
 */
export function clipRay(from, direction, length, area) {
  let reach = length;
  for (const [position, step, low, high] of /** @type {[number, number, number, number][]} */ ([
    [from.x, direction.x, area.left, area.right],
    [from.y, direction.y, area.top, area.bottom],
  ])) {
    if (Math.abs(step) < 1e-9) continue;
    const exit = ((step > 0 ? high : low) - position) / step;
    reach = Math.min(reach, exit);
  }
  return Math.max(0, reach);
}

/**
 * How long an object flies a distance, without the set's jitter (ms): props `PROP_MS`, dice
 * `DIE_MS`, longer by the root of the distance (constant braking: the time grows with it).
 * @param {string} kind
 * @param {number} distance  world px
 * @param {number} [cell]
 */
export function flightMs(kind, distance, cell = MOTION.CELL) {
  const [shortest, longest] = kind === "die" ? MOTION.DIE_MS : MOTION.PROP_MS;
  const low = Math.sqrt(MOTION.MIN_CELLS);
  const share = clamp((Math.sqrt(Math.max(0, distance) / cell) - low) / (Math.sqrt(MOTION.MAX_CELLS) - low), 0, 1);
  return Math.round(shortest + (longest - shortest) * share);
}

/**
 * Where each object of a tossed set lands and how long it flies. Each one travels in the
 * release's direction as far as `tossDistance` says, shortened to the thrower's view
 * (`landingArea`, `clipRay`). A set fans out across the throw (the leftmost object to the left)
 * and reaches a little further or shorter each; landings that would overlap move to the nearest
 * free spot around them (a cell on a snapping grid, when `snap` is given), and each object flies
 * up to `JITTER` longer or shorter. The same input gives the same result.
 * @param {TossObject[]} objects
 * @param {{velocity: {x: number, y: number}, scale: number, view: Rect, cell?: number,
 *   snap?: (object: TossObject, box: Rect) => {x: number, y: number} | null}} toss
 *   `snap` gives the snapped top left of a box (`Table._snap`), or null where nothing snaps
 * @returns {Landing[]}  in the order of `objects`
 */
export function tossLandings(objects, { velocity, scale, view, cell = MOTION.CELL, snap }) {
  const speed = Math.hypot(velocity.x, velocity.y);
  const finite = (/** @type {number[]} */ ...values) => values.every(Number.isFinite);
  // Nothing sensible to throw with: a plain drop (no time), never NaN.
  if (
    !objects.length ||
    !(speed > 0) ||
    !finite(speed, scale, cell, view.x, view.y, view.width, view.height) ||
    !(scale > 0) ||
    !(cell > 0) ||
    !objects.every((object) => finite(object.x, object.y, object.width, object.height))
  ) {
    return objects.map(({ id, x, y }) => ({ id, x, y, distance: 0, ms: 0 }));
  }
  const along = { x: velocity.x / speed, y: velocity.y / speed };
  const across = { x: -along.y, y: along.x };
  const reach = tossDistance(speed, scale, cell);
  const centre = (/** @type {{x: number, y: number, width: number, height: number}} */ box) => ({ x: box.x + box.width / 2, y: box.y + box.height / 2 });
  const set = objects.length > 1;
  // Fan order: across the throw, ties by id, so the result does not depend on the selection's order.
  const order = objects
    .map((object, index) => ({ object, index, side: dot(centre(object), across) }))
    .sort((a, b) => a.side - b.side || (a.object.id < b.object.id ? -1 : a.object.id > b.object.id ? 1 : 0));
  /** @type {Rect[]} */
  const taken = [];
  /** @type {Landing[]} */
  const landings = new Array(objects.length);
  order.forEach(({ object, index }, rank) => {
    const random = mulberry32(fnv1a(`toss:${object.id}`));
    const angle = set ? MOTION.FAN_ANGLE * (rank / (objects.length - 1) - 0.5) : 0;
    const factor = set ? 1 + MOTION.FAN_REACH * (random() * 2 - 1) : 1;
    const start = centre(object);
    const area = landingArea(view, object, scale);
    // A fanned ray that the view's edge would cut short narrows towards the throw (half the
    // angle, then none), so the objects at the edge of the set still fly.
    let direction = along;
    let length = -1;
    for (const share of [1, 0.5, 0]) {
      const turned = rotate(along, angle * share);
      const reachable = clipRay(start, turned, reach * factor, area);
      if (reachable > length + 1e-9) {
        direction = turned;
        length = reachable;
      }
      if (reachable >= reach * factor * MOTION.FAN_KEEP) break;
    }
    const aim = { x: start.x + direction.x * length, y: start.y + direction.y * length };
    const box = place(object, aim, area, cell, taken, snap);
    taken.push(box);
    const distance = Math.hypot(box.x + object.width / 2 - start.x, box.y + object.height / 2 - start.y);
    const jitter = set ? 1 + MOTION.JITTER * (random() * 2 - 1) : 1;
    const ms = Math.min(MOTION.WIRE_MS, Math.round(flightMs(object.kind, distance, cell) * jitter));
    landings[index] = { id: object.id, x: box.x, y: box.y, distance, ms };
  });
  return landings;
}

/**
 * The landing box of one object of a set: centred on `aim` (snapped), or the nearest spot of the
 * rings around it that overlaps no landing so far and lies in the area. None free: `aim` itself.
 * A snapped box whose centre the grid moved out of the area (it may move it by half a cell)
 * aims one cell further in and snaps again; should that not do, it lies unsnapped where it
 * aimed. Nothing lands further out than `aim` (a start outside the area stays where it is).
 * @param {TossObject} object
 * @param {Point} aim  the centre it aims at
 * @param {{left: number, top: number, right: number, bottom: number}} area  for centres
 * @param {number} cell  world px of a cell: the step back into the area
 * @param {Rect[]} taken
 * @param {((object: TossObject, box: Rect) => {x: number, y: number} | null) | undefined} snap
 * @returns {Rect}
 */
function place(object, aim, area, cell, taken, snap) {
  const { width, height } = object;
  const bounds = {
    left: Math.min(area.left, aim.x),
    right: Math.max(area.right, aim.x),
    top: Math.min(area.top, aim.y),
    bottom: Math.max(area.bottom, aim.y),
  };
  const inside = (/** @type {Point} */ c) => c.x >= bounds.left - 1e-6 && c.x <= bounds.right + 1e-6 && c.y >= bounds.top - 1e-6 && c.y <= bounds.bottom + 1e-6;
  const at = (/** @type {Point} */ point) => {
    const box = { x: point.x - width / 2, y: point.y - height / 2, width, height };
    if (!snap) return box;
    let target = point;
    for (let tries = 0; tries < 3; tries++) {
      const snapped = snap(object, { x: target.x - width / 2, y: target.y - height / 2, width, height });
      if (!snapped) return box;
      const centre = { x: snapped.x + width / 2, y: snapped.y + height / 2 };
      if (inside(centre)) return { ...box, x: snapped.x, y: snapped.y };
      target = {
        x: target.x + (centre.x < bounds.left ? cell : centre.x > bounds.right ? -cell : 0),
        y: target.y + (centre.y < bounds.top ? cell : centre.y > bounds.bottom ? -cell : 0),
      };
    }
    return box;
  };
  const first = at(aim);
  if (!taken.some((other) => overlap(first, other))) return first;
  const step = Math.max(width, height);
  /** @type {Point[]} */
  const spots = [];
  for (let ring = 1; ring <= MOTION.SEPARATION_RINGS; ring++) {
    for (let i = -ring; i <= ring; i++) {
      for (let j = -ring; j <= ring; j++) {
        if (Math.max(Math.abs(i), Math.abs(j)) === ring) spots.push({ x: i, y: j });
      }
    }
  }
  // Nearest first; ties in a fixed order (the loops' own).
  spots.sort((a, b) => a.x * a.x + a.y * a.y - (b.x * b.x + b.y * b.y));
  for (const spot of spots) {
    const point = { x: aim.x + spot.x * step, y: aim.y + spot.y * step };
    if (point.x < area.left || point.x > area.right || point.y < area.top || point.y > area.bottom) continue;
    const box = at(point);
    if (!taken.some((other) => overlap(box, other))) return box;
  }
  return first;
}

/** @param {Rect} a @param {Rect} b  boxes overlapping by more than a hair */
function overlap(a, b) {
  const hair = 0.5;
  return a.x + a.width - hair > b.x && b.x + b.width - hair > a.x && a.y + a.height - hair > b.y && b.y + b.height - hair > a.y;
}

/** @param {Point} a @param {Point} b */
function dot(a, b) {
  return a.x * b.x + a.y * b.y;
}

/** @param {Point} v @param {number} angle  rad, clockwise on screen */
function rotate(v, angle) {
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  return { x: v.x * cos - v.y * sin, y: v.x * sin + v.y * cos };
}

/**
 * The flight curve: constant braking, full speed at the release and none at the landing.
 * @param {number} s  time 0…1
 * @returns {number}  distance covered 0…1
 */
export function flightProgress(s) {
  const t = clamp(s, 0, 1);
  return 1 - (1 - t) ** 2;
}

/**
 * Where a flight is at `now`: the drawn box's offset from its landing and its rotation's, which
 * run down to nothing on the curve.
 * @param {FlightPath} flight
 * @param {number} now
 * @returns {FlightSample}
 */
export function sampleFlight(flight, now) {
  const s = flight.ms > 0 ? clamp((now - flight.start) / flight.ms, 0, 1) : 1;
  const left = 1 - flightProgress(s);
  const turned = angleBetween(flight.to.rotation ?? 0, flight.from.rotation ?? 0) + (flight.turn ?? 0);
  return {
    s,
    p: 1 - left,
    dx: (flight.from.x - flight.to.x) * left,
    dy: (flight.from.y - flight.to.y) * left,
    rotation: turned * left,
    done: s >= 1,
  };
}

/**
 * The flat spin of a flight (degrees, whole turns): one turn from `PROP_TURN_CELLS` of travel
 * for a prop or `DIE_TURN_CELLS` for a die that slides without being rolled, none below. It
 * turns clockwise when the throw goes right, else anticlockwise.
 * @param {string} kind
 * @param {Point} from  centre
 * @param {Point} to  centre
 * @param {number} [cell]
 */
export function flatTurn(kind, from, to, cell = MOTION.CELL) {
  const cells = Math.hypot(to.x - from.x, to.y - from.y) / cell;
  if (cells < (kind === "die" ? MOTION.DIE_TURN_CELLS : MOTION.PROP_TURN_CELLS)) return 0;
  // The offset runs from `turn` to 0, so a negative one turns the box's rotation up: clockwise.
  return to.x >= from.x ? -360 : 360;
}

/**
 * How far a rolled die tumbles on its way (rad): as if it rolled over the table without
 * slipping, within `TUMBLE_MIN_TURNS`…`TUMBLE_MAX_TURNS`.
 * @param {number} distance  world px
 * @param {number} radius  world px from the die's middle to the table
 */
export function tumbleAngle(distance, radius) {
  const turn = Math.PI * 2;
  return clamp(distance / Math.max(radius, 1e-6), MOTION.TUMBLE_MIN_TURNS * turn, MOTION.TUMBLE_MAX_TURNS * turn);
}

/**
 * How high a tumbling die is above the table at time `s` of its flight (model units): two hops,
 * the second lower, then it rolls out.
 * @param {number} s  0…1
 */
export function dieHop(s) {
  if (s <= 0 || s >= 0.72) return 0;
  if (s < 0.42) return MOTION.DIE_HOP * Math.sin((Math.PI * s) / 0.42);
  return MOTION.DIE_HOP * MOTION.DIE_HOP_SECOND * Math.sin((Math.PI * (s - 0.42)) / 0.3);
}

/**
 * The signed difference `to - from` of two angles in degrees, the short way round (-180…180).
 * @param {number} from
 * @param {number} to
 */
export function angleBetween(from, to) {
  const difference = (((to - from) % 360) + 540) % 360 - 180;
  return difference === -180 ? 180 : difference;
}
