// @ts-check
import { effectEnabled, EFFECTS_EVENT, onMotionReducedChange } from "./effectSettings.js";
import { TokenObject } from "./objects/TokenObject.js";
import { TokenMotion, TokenTrails } from "./tokenMotion.js";
import { TokenTrailRenderer } from "./TokenTrailRenderer.js";
import { userColor } from "./userColors.js";
import { userTrail } from "./userTrails.js";

/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./types.js").ServerMessage} ServerMessage */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {{x: number, y: number}} Point */
/** @typedef {{rest: Point, local: boolean, timer: ReturnType<typeof setTimeout> | 0}} Ghost */
/** @typedef {{color: string | null, style: string}} MoverLook  a mover's colour (null: the theme accent) and trail */

/** Closer than this (world px) a glide counts as arrived, and a ghost as back on its token. */
const ARRIVED = 0.25;
/** A remote drag that sends nothing for this long is dropped (the mover's connection broke). */
const GHOST_TIMEOUT_MS = 5000;
/** How long the local user's own moves count as theirs when the server echoes them back. */
const OWN_ECHO_MS = 3000;

/** @param {Point} a @param {Point} b */
function near(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y) < ARRIVED;
}

/**
 * How tokens move on this screen.
 *
 * - A token being dragged, here or by someone else, stays where it is; a translucent ghost
 *   (`TokenObject.setGhost`) follows the drag instead. Snapping, guides and the distance label
 *   use the store's position, which is the ghost's.
 * - On the drop, and for every other move by someone else or by the server (gathering tokens),
 *   the token glides from where it is shown to its new place (`TokenMotion`), with the trail
 *   of whoever moved it behind it (`userTrails.js`, `TokenTrails`, `TokenTrailRenderer`): the
 *   same on every screen. A move nobody is known to have made leaves the default trail.
 * - The local user's other changes (steps, arranging) are shown at once and leave their trail.
 *
 * Only the rendered position changes (`TokenObject.setVisualPosition`): the store and every
 * message keep the real one. With the "token-motion" switch off or "reduce effects", tokens are
 * dragged and moved directly as before, without ghosts, glides or trails, whatever the movers
 * chose.
 */
export class TokenMotionController {
  /**
   * @param {{store: ObjectStore, world: HTMLElement, scale?: () => number,
   *   onFrame?: (ids: string[]) => void, renderer?: TokenTrailRenderer}} options
   *   `scale`: the camera scale, for trail spacing; `onFrame`: the tokens whose shown position
   *   or ghost changed (the selection frames follow them)
   */
  constructor({ store, world, scale = () => 1, onFrame = () => {}, renderer }) {
    this.store = store;
    this.scale = scale;
    this.onFrame = onFrame;
    this.motion = new TokenMotion();
    this.trails = new TokenTrails();
    this.renderer = renderer || new TokenTrailRenderer({ world });
    /** Token ids whose shown position still glides. */
    /** @type {Set<string>} */
    this.moving = new Set();
    /** The mover's colour and trail of each gliding token, as they were when the glide began. */
    /** @type {Map<string, MoverLook>} */
    this.looks = new Map();
    /** Who last sent a preview of a token, for the colour and trail of its drop's glide. */
    /** @type {Map<string, number>} */
    this.lastMover = new Map();
    /** Tokens shown with a ghost: where the token itself rests, and whether the drag is ours. */
    /** @type {Map<string, Ghost>} */
    this.ghosts = new Map();
    /** The tokens the local user drags right now (`dragStarted`). */
    /** @type {Set<string>} */
    this.dragging = new Set();
    /** Tokens a battlemap the local user drags carries along: moved directly, without trails. */
    /** @type {Set<string>} */
    this.carried = new Set();
    /** The local user's recent own positions per token (steps, arranging), to know their echoes. */
    /** @type {Map<string, {points: Point[], at: number}>} */
    this.ownMoves = new Map();
    this.frame = 0;
    this.destroyed = false;
    /** While a server message is applied: the object it moves, who moved it, and how. */
    /** @type {{id: string | null, by: number | null, preview: boolean} | null} */
    this.applying = null;
    this.trailScale = 0;
    this.syncScale();
    this.tick = this.tick.bind(this);
    this.refresh = this.refresh.bind(this);
    window.addEventListener(EFFECTS_EVENT, this.refresh);
    window.addEventListener("storage", this.refresh);
    this._unwatchMotion = onMotionReducedChange(this.refresh);
  }

  get enabled() {
    return !this.destroyed && effectEnabled("token-motion");
  }

  /**
   * Apply a server message to the store. Store events are synchronous, so `moved` knows
   * meanwhile which object the message moves: another user's preview, or any upsert (also the
   * server's own moves, such as gathering the tokens, which name nobody).
   * @param {ServerMessage} message
   */
  applyServerMessage(message) {
    // The server sends no preview back to its sender, so one from the user's own id comes from
    // their other tab: a remote drag like anyone else's.
    const preview = message.type === "object.preview";
    this.applying = {
      id: preview ? message.id : message.type === "object.upserted" ? message.object.id : null,
      by: message.type === "object.preview" || message.type === "object.upserted" ? message.by ?? null : null,
      preview,
    };
    try {
      this.store.apply(message);
    } finally {
      if (message.type === "object.upserted") this.lastMover.delete(message.object.id);
      this.applying = null;
    }
  }

  /**
   * The local user starts dragging these objects (`Transformer.startMove`); its tokens get ghosts.
   * A token someone else was dragging becomes the local user's drag: its ghost is ours now and
   * no longer times out.
   * @param {string[]} ids
   * @param {string[]} [carried]  tokens on a dragged battlemap, which move along directly
   */
  dragStarted(ids, carried = []) {
    this.dragging = new Set(ids.filter((id) => this.store.get(id) instanceof TokenObject));
    this.carried = new Set(carried);
    for (const id of this.dragging) {
      const ghost = this.ghosts.get(id);
      if (!ghost) continue;
      if (ghost.timer) clearTimeout(ghost.timer);
      ghost.timer = 0;
      ghost.local = true;
      this.lastMover.delete(id);
    }
  }

  /**
   * The local drag ended. Dropped tokens glide from where they rest to the drop, for the mover
   * as for everyone else; a cancelled drag only drops the ghosts (the store puts the tokens back).
   * @param {boolean} cancelled
   */
  dragEnded(cancelled) {
    const dragged = this.dragging;
    this.dragging = new Set();
    this.carried = new Set();
    const now = performance.now();
    const me = this.store.me.user_id;
    for (const id of dragged) {
      const object = this.store.get(id);
      const ghost = this.ghosts.get(id);
      if (!(object instanceof TokenObject) || !ghost?.local) continue;
      this._dropGhost(object);
      if (cancelled) continue;
      this.looks.set(id, moverLook(me));
      this._glide(object, now);
    }
  }

  /** @param {TableObject} object  a newly added object */
  added(object) {
    if (object instanceof TokenObject) this.motion.setLocal(object.id, object.data, performance.now());
  }

  /** @param {TableObject} object */
  removed(object) {
    if (!(object instanceof TokenObject)) return;
    this._dropGhost(object);
    this.forget(object.id);
  }

  /**
   * A token got a new position in the store.
   * @param {TableObject} object
   */
  moved(object) {
    if (!(object instanceof TokenObject) || this.destroyed) return;
    const now = performance.now();
    const { id } = object;
    const point = { x: object.data.x, y: object.data.y };
    const remote = this.applying?.id === id;
    if (!this.enabled) {
      this._dropGhost(object);
      this.motion.setLocal(id, point, now);
      this._stop(object);
      return;
    }
    if (remote ? this.applying?.preview : this.dragging.has(id)) {
      this._ghost(object, !remote, now);
      return;
    }
    if (remote && !this.applying?.preview && this._ownEcho(id, point, now)) {
      // The server echoes the local user's own step or arrangement: it is shown already. An
      // older echo arriving after a newer step shows directly too, instead of gliding back.
      this._dropGhost(object);
      this.motion.setLocal(id, point, now);
      this._stop(object);
      return;
    }
    if (remote) {
      // A drop, or a move by the server: the ghost goes, the token glides to the new place.
      const by = this.applying?.by ?? this.lastMover.get(id)
        ?? (object.data.controlled_by?.length === 1 ? object.data.controlled_by[0] : null);
      this._dropGhost(object);
      // The server confirming a running glide's target keeps that glide, its colour and trail.
      const target = this.motion.target(id);
      if (!this.moving.has(id) || !target || !near(target, point)) this.looks.set(id, moverLook(by));
      this._glide(object, now);
      return;
    }
    // The local user's own change (a step, arranging, a revert): shown at once.
    const before = object.visualPoint || this.motion.sample(id, now);
    const hadGhost = this._dropGhost(object);
    this.motion.setLocal(id, point, now);
    this._stop(object);
    // Carried along by a dragged battlemap: no footsteps on every pointer move.
    if (this.carried.has(id)) return;
    if (!this.applying) this._rememberOwn(id, point, now);
    if (!this.applying && !hadGhost && before) this._trail(object, before, point, moverLook(this.store.me.user_id), now);
  }

  /** @param {string} id @param {Point} point @param {number} now */
  _rememberOwn(id, point, now) {
    const own = this.ownMoves.get(id);
    const points = own && now - own.at < OWN_ECHO_MS ? own.points.slice(-7) : [];
    this.ownMoves.set(id, { points: [...points, point], at: now });
  }

  /**
   * Whether a server position is one the local user just moved this token to themselves.
   * @param {string} id @param {Point} point @param {number} now
   */
  _ownEcho(id, point, now) {
    const own = this.ownMoves.get(id);
    if (!own) return false;
    if (now - own.at >= OWN_ECHO_MS) {
      this.ownMoves.delete(id);
      return false;
    }
    return own.points.some((mine) => near(mine, point));
  }

  /** One animation frame: shown positions and trail marks only, no store patch or message. */
  /** @param {number} at  animation-frame timestamp, monotonic ms */
  tick(at) {
    this.frame = 0;
    if (!this.enabled) {
      this.clear();
      return;
    }
    const scale = this.syncScale();
    const changed = [];
    for (const id of [...this.moving]) {
      const object = this.store.get(id);
      const point = this.motion.sample(id, at);
      if (!(object instanceof TokenObject) || !point) {
        this.forget(id);
        if (object instanceof TokenObject) object.setVisualPosition(null);
        continue;
      }
      const previous = object.visualPoint || point;
      const ghost = this.ghosts.get(id);
      // A token that glides under a new drag's ghost leaves no trail.
      if (!ghost) this._trail(object, previous, point, this.looks.get(id) || UNKNOWN_MOVER, at, scale);
      if (this.motion.settled(id, at)) {
        this.moving.delete(id);
        this.looks.delete(id);
        if (ghost || !near(point, object.data)) object.setVisualPosition(point);
        else object.setVisualPosition(null);
      } else {
        object.setVisualPosition(point);
      }
      changed.push(id);
    }
    if (changed.length) this.onFrame(changed);
    if (this.moving.size) this.frame = requestAnimationFrame(this.tick);
  }

  /** Keep the trail marks' screen size: on zoom, not on every pan frame. */
  syncScale() {
    const scale = this.scale();
    if (scale !== this.trailScale && scale > 0) {
      this.trailScale = scale;
      this.renderer.setScale(scale);
    }
    return this.trailScale || 1;
  }

  /** The device settings changed (this page, another tab or the system's reduced motion). */
  refresh() {
    if (!this.enabled) this.clear();
  }

  /** Show every token at its real position, without ghosts or marks (new state, offline). */
  clear() {
    if (this.frame) cancelAnimationFrame(this.frame);
    this.frame = 0;
    const now = performance.now();
    const shown = new Set([...this.moving, ...this.ghosts.keys()]);
    for (const id of shown) {
      const object = this.store.get(id);
      if (!(object instanceof TokenObject)) continue;
      this._dropGhost(object);
      object.setVisualPosition(null);
    }
    this.ghosts.clear();
    this.moving.clear();
    this.looks.clear();
    this.lastMover.clear();
    // Every token stays known at its real position, so the next remote move glides from there;
    // a token dragged right now rests where the server has it, not at the pointer.
    for (const id of [...this.motion.states.keys()]) {
      const object = this.store.get(id);
      if (object instanceof TokenObject) {
        this.motion.setLocal(id, (this.dragging.has(id) && this._confirmed(object)) || object.data, now);
      } else this.motion.clear(id);
    }
    this.ownMoves.clear();
    this.trails.clearAll();
    this.renderer.clear();
    if (shown.size) this.onFrame([...shown]);
  }

  /** The table closes or access ends: no more glides, ghosts, marks or setting listeners. */
  destroy() {
    if (this.destroyed) return;
    this.clear();
    this.destroyed = true;
    this.renderer.destroy();
    window.removeEventListener(EFFECTS_EVENT, this.refresh);
    window.removeEventListener("storage", this.refresh);
    this._unwatchMotion();
  }

  /** @param {string} id */
  forget(id) {
    this.ownMoves.delete(id);
    this.motion.clear(id);
    this.trails.clear(id);
    this.moving.delete(id);
    this.looks.delete(id);
    this.lastMover.delete(id);
  }

  /**
   * Show the dragged position as a ghost; the token stays where it rests (or glides on to it).
   * A remote drag whose preview comes back to the token was cancelled: the ghost goes.
   * @param {TokenObject} object @param {boolean} local @param {number} now
   */
  _ghost(object, local, now) {
    const { id } = object;
    const point = { x: object.data.x, y: object.data.y };
    let ghost = this.ghosts.get(id);
    if (!ghost) {
      const rest = this.motion.target(id) || this._confirmed(object) || point;
      ghost = { rest, local, timer: 0 };
      this.ghosts.set(id, ghost);
    }
    if (!local) {
      if (this.applying?.by != null) this.lastMover.set(id, this.applying.by);
      if (near(point, ghost.rest)) {
        this.lastMover.delete(id);
        this._dropGhost(object);
        this.motion.setLocal(id, point, now);
        this._stop(object);
        return;
      }
      if (ghost.timer) clearTimeout(ghost.timer);
      ghost.timer = setTimeout(() => this._abandon(id), GHOST_TIMEOUT_MS);
    }
    object.setGhost(point);
    object.setVisualPosition(this.motion.sample(id, now) || ghost.rest);
    this.onFrame([id]);
  }

  /** A remote drag went silent: show the token where the server last had it. */
  /** @param {string} id */
  _abandon(id) {
    const object = this.store.get(id);
    const ghost = this.ghosts.get(id);
    if (!(object instanceof TokenObject) || !ghost || ghost.local || this.dragging.has(id)) return;
    ghost.timer = 0;
    this.lastMover.delete(id);
    if (this.store.revert && this._confirmed(object)) this.store.revert(id);
    else {
      this._dropGhost(object);
      this._stop(object);
    }
  }

  /**
   * Remove a token's ghost; returns whether it had one.
   * @param {TokenObject} object
   */
  _dropGhost(object) {
    const ghost = this.ghosts.get(object.id);
    if (!ghost) return false;
    if (ghost.timer) clearTimeout(ghost.timer);
    this.ghosts.delete(object.id);
    object.setGhost(null);
    this.onFrame([object.id]);
    return true;
  }

  /** Glide from where the token is shown to its real position. */
  /** @param {TokenObject} object @param {number} now */
  _glide(object, now) {
    const { id } = object;
    const point = { x: object.data.x, y: object.data.y };
    const shown = this.motion.setRemote(id, point, now);
    if (near(shown, point)) {
      this.motion.setLocal(id, point, now);
      this._stop(object);
      return;
    }
    object.setVisualPosition(shown);
    this.moving.add(id);
    if (!this.frame) this.frame = requestAnimationFrame(this.tick);
  }

  /** The server's last position of a token, if the store keeps it. */
  /** @param {TokenObject} object @returns {Point | null} */
  _confirmed(object) {
    const data = this.store.confirmed?.get(object.id);
    return data ? { x: data.x, y: data.y } : null;
  }

  /** @param {TokenObject} object */
  _stop(object) {
    const was = this.moving.delete(object.id) || object.visualPoint;
    object.setVisualPosition(null);
    this.looks.delete(object.id);
    if (!this.moving.size && this.frame) {
      cancelAnimationFrame(this.frame);
      this.frame = 0;
    }
    if (was) this.onFrame([object.id]);
  }

  /**
   * Lay the mover's trail along a step of a token; a mover who chose "none" leaves nothing.
   * @param {TokenObject} object @param {Point} from @param {Point} to
   * @param {MoverLook} look @param {number} at @param {number} [scale]
   */
  _trail(object, from, to, { color, style }, at, scale = this.syncScale()) {
    const half = { x: object.data.width / 2, y: object.data.height / 2 };
    const events = this.trails.emit(object.id, { x: from.x + half.x, y: from.y + half.y },
      { x: to.x + half.x, y: to.y + half.y }, { style, color, at, scale });
    if (events.length) this.renderer.add(events);
  }
}

/**
 * How a user's moves show for everyone: in their colour, with the trail they chose.
 * @param {number | null | undefined} userId  nobody known: the theme accent and the default trail
 * @returns {MoverLook}
 */
function moverLook(userId) {
  return { color: userId == null ? null : userColor(userId), style: userTrail(userId ?? null) };
}

const UNKNOWN_MOVER = moverLook(null);
