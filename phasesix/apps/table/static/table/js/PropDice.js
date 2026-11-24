// @ts-check
import { dieGeometry, dieMaterial, dieOrientation, dieShape } from "./diceModels.js";
import { diceSkin } from "./diceSkins.js";
import { effectsReduced } from "./effectSettings.js";
import { fnv1a, mulberry32 } from "./math.js";
import { readDie } from "./objects/DieObject.js";
import { dieHop, MOTION, tumbleAngle } from "./PropMotion.js";

/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./types.js").DieAction} DieAction */
/** @typedef {import("./PropLayer.js").Flight} Flight */

/**
 * Dice lean back this far from straight up (rad), less than the props: the top face stays the
 * one that reads, and the d4's front face, whose top corner shows the value, turns towards the
 * viewer (straight from above its numerals were 7 px at zoom 1).
 */
export const DIE_LEAN = 0.35;
/** The die's model unit (a d6's edge) of the smaller side of its box. */
export const DIE_UNIT = 0.72;
/** Turn of a set die to its new face, and of a roll, in ms. */
const SET_MS = 320;
const ROLL_MS = 1050;
/** A rolled die hops this high (units) and spins about this many turns before it lands. */
const ROLL_HOP = 0.9;
const ROLL_TURNS = 2.5;
/** Each die lies turned a little on its box, the same on every client (rad, up to either side). */
const TWIST = 0.14;
/** How long an announced action waits for its upsert. */
const PENDING_MS = 2000;
/** A hidden die shows to the GM this faintly, like a prop. */
const HIDDEN_OPACITY = 0.45;
/** Its contact shadow, of the unit: size and offset. */
const SHADOW_SIZE = 1.7;

/**
 * @typedef {Object} Animation
 * @property {"set" | "roll"} kind
 * @property {number} start  performance.now()
 * @property {number} ms
 * @property {any} from  THREE.Quaternion shown when it started
 * @property {any} to  THREE.Quaternion at rest on the new face
 * @property {any} axis  THREE.Vector3 the roll spins about
 * @property {number} turns  rad the roll spins
 *
 * @typedef {Object} Tumble  how a rolled die turns on its flight
 * @property {any} axis  THREE.Vector3 in the spin group's frame, across the way it travels
 * @property {number} angle  rad it rolls over on the way
 * @property {any} from  THREE.Quaternion it showed when it flew off
 * @property {any} to  THREE.Quaternion at rest on the value it lands on
 * @property {{from: any, start: number, ms: number} | null} blend  turning from an earlier
 *   target to `to` (a value that arrived in flight)
 *
 * @typedef {Object} DieEntry
 * @property {TableObject} object
 * @property {any} root  on the box's centre, in world px
 * @property {any} stand  leans the die back, scaled to px per unit
 * @property {any} spin  turns it with its box
 * @property {any} mesh
 * @property {any} shadow
 * @property {string} look  sides and skin the mesh was built for
 * @property {number} sides
 * @property {number} value  shown at rest
 * @property {Animation | null} animation
 * @property {{x: number, y: number, rotation: number} | null} drawn  the box centre and rotation
 *   it is drawn at (a flight's position, not the stored one)
 * @property {{value: number, at: number} | null} retargeted  a value `retarget` already turned
 *   to, so its upsert does not roll the die a second time
 */

/**
 * The dice of `PropLayer`: each `kind: "die"` object's mesh (`diceModels.js`) in the props'
 * three.js scene, following its box like a prop, with its own material (it fades when hidden).
 * A die shows its value at rest; a `die` action that arrives with its upsert (`expect`) turns it
 * to the new face (set) or lets it tumble in place and land on it (roll). A die that flies
 * (`PropLayer`'s flights) is drawn where its flight is; rolled, it tumbles across the way it
 * travels and lands on its value, and a value that arrives in flight turns the tumble to it
 * (`retarget`). The layer's one animation loop moves them (`step`) and draws.
 */
export class PropDice {
  /**
   * @param {{three: any, scene: any, shadowTexture: any, flights: Map<string, Flight>,
   *   schedule: () => void}} layer  `flights` are the layer's, `schedule` asks its loop for a frame
   */
  constructor({ three, scene, shadowTexture, flights, schedule }) {
    this.three = three;
    this.scene = scene;
    this.shadowTexture = shadowTexture;
    this.flights = flights;
    this.schedule = schedule;
    /** @type {Map<string, DieEntry>} */
    this.entries = new Map();
    /**
     * Actions announced for the next upsert of a die, by id, with when (an upsert the store
     * holds back while the user drags the die never comes).
     * @type {Map<string, DieAction & {at: number}>}
     */
    this.pending = new Map();
    /** Frames in which a die animated, for performance checks. */
    this.frames = 0;
    this._spin = new three.Quaternion();
    this._target = new three.Quaternion();
  }

  /**
   * The next upsert of this die comes from a set or a roll: animate it.
   * @param {string} id
   * @param {DieAction} action
   */
  expect(id, action) {
    this.pending.set(id, { ...action, at: performance.now() });
  }

  /**
   * Build or follow the die of an object.
   * @param {TableObject} object
   */
  track(object) {
    const THREE = this.three;
    const { sides, skin } = readDie(object.data.data);
    let { value } = readDie(object.data.data);
    const look = `${sides}:${diceSkin(skin).name}`;
    let entry = this.entries.get(object.id);
    if (!entry) {
      const root = new THREE.Group();
      const stand = new THREE.Group();
      stand.rotation.x = Math.PI / 2 - DIE_LEAN;
      const spin = new THREE.Group();
      stand.add(spin);
      const shadow = new THREE.Mesh(
        new THREE.PlaneGeometry(1, 1),
        new THREE.MeshBasicMaterial({ map: this.shadowTexture, transparent: true, depthWrite: false }),
      );
      shadow.renderOrder = -1;
      root.add(stand, shadow);
      this.scene.add(root);
      entry = { object, root, stand, spin, mesh: null, shadow, look: "", sides, value, animation: null, drawn: null, retargeted: null };
      this.entries.set(object.id, entry);
    }
    entry.object = object;
    entry.sides = sides;
    const flight = this.flights.get(object.id);
    if (entry.look !== look) {
      this._rebuild(entry, sides, skin);
      entry.look = look;
      entry.animation = null;
      entry.value = value;
      if (flight) flight.tumble = null;
      this._rest(entry, sides);
    }
    const pending = this.pending.get(object.id);
    this.pending.delete(object.id);
    let action = pending && performance.now() - pending.at < PENDING_MS ? pending : null;
    // A value `retarget` already turned to waits for its upsert's action (any re-place before it
    // keeps it): that action has been shown. It lapses with the action's own wait.
    if (entry.retargeted && performance.now() - entry.retargeted.at >= PENDING_MS) entry.retargeted = null;
    // Until then the die shows that value, whatever the store still holds.
    if (!action && entry.retargeted) value = entry.retargeted.value;
    if (action && entry.retargeted) {
      if (entry.retargeted.value === value && action.value === value) action = null;
      entry.retargeted = null;
    }
    if (value !== entry.value || (action && action.value === value)) {
      entry.value = value;
      const animate = !!action && action.value === value && !effectsReduced();
      // A tumbling die turns to any new value, announced or not.
      if (flight && (animate || flight.tumble)) this._tumbleTo(entry, flight, action?.action ?? "roll");
      else if (animate && action) this._animate(entry, sides, action.action);
      else {
        entry.animation = null;
        if (flight) flight.tumble = null;
        this._rest(entry, sides);
      }
    }
    this._place(entry, sides);
  }

  /** @param {string} id */
  untrack(id) {
    const entry = this.entries.get(id);
    if (!entry) return;
    this.entries.delete(id);
    this.pending.delete(id);
    this.scene.remove(entry.root);
    entry.mesh?.material.dispose();
    entry.shadow.geometry.dispose();
    entry.shadow.material.dispose();
  }

  /** Whether a die is turning or tumbling in place. */
  get animating() {
    return [...this.entries.values()].some((entry) => entry.animation);
  }

  /**
   * A rolled die's flight starts tumbling: from the face it shows across the way it travels,
   * onto its value (the one it shows until the server's arrives, `retarget`).
   * @param {string} id
   */
  beginTumble(id) {
    const entry = this.entries.get(id);
    const flight = this.flights.get(id);
    if (!entry || !flight) return;
    const THREE = this.three;
    const { width, height } = entry.object.data;
    const unit = Math.min(width, height) * DIE_UNIT;
    const radius = dieShape(entry.sides).inradius * unit;
    const dx = flight.to.x - flight.from.x;
    const dy = flight.to.y - flight.from.y;
    const length = Math.hypot(dx, dy);
    // The spin group's frame: the table's x is the model's x, the table's y (down the screen) its
    // z, turned with the box. A die rolling forward turns about up × the way it goes, tipped a
    // little so no two tumbles look the same.
    const travel = new THREE.Vector3(dx, 0, dy).applyAxisAngle(new THREE.Vector3(0, 1, 0), (flight.to.rotation * Math.PI) / 180);
    const axis = length > 1e-6 ? new THREE.Vector3(travel.z, 0, -travel.x).normalize() : new THREE.Vector3(1, 0, 0);
    axis.y = (Math.random() - 0.5) * 0.4;
    axis.normalize();
    flight.tumble = {
      axis,
      angle: tumbleAngle(length, radius),
      from: entry.mesh.quaternion.clone(),
      to: new THREE.Quaternion().fromArray(this._restTurn(entry, entry.sides)),
      blend: null,
    };
    // It rolls rather than spins flat; an in-place animation gives way.
    flight.turn = 0;
    entry.animation = null;
  }

  /**
   * The value a flying die lands on is known: turn the tumble to it (`RETARGET_MS`), or, with
   * too little flight left or no tumble, roll in place onto it; landed already, it rolls in
   * place. The server's echo does this by itself (`track`, the upsert with `die`); this is for a
   * value known before its upsert, which then does not roll the die again.
   * @param {string} id
   * @param {number} value
   */
  retarget(id, value) {
    const entry = this.entries.get(id);
    if (!entry) return;
    const flight = this.flights.get(id);
    entry.value = value;
    entry.retargeted = { value, at: performance.now() };
    if (effectsReduced()) this._rest(entry, entry.sides);
    else if (flight) this._tumbleTo(entry, flight, "roll");
    else this._animate(entry, entry.sides, "roll");
  }

  /**
   * @param {DieEntry} entry  showing its new value in `entry.value`
   * @param {Flight} flight
   * @param {"set" | "roll"} kind  how it got the value
   */
  _tumbleTo(entry, flight, kind) {
    const now = performance.now();
    const tumble = flight.tumble;
    const left = flight.start + flight.ms - now;
    if (!tumble && flight.fresh) {
      // Flung and rolled in one message: the tumble aims at the value from the start.
      this.beginTumble(entry.object.id);
      return;
    }
    if (!tumble || left < MOTION.RETARGET_MIN_MS) {
      // Sliding without a tumble, or about to land: the die rolls in place as it arrives.
      flight.tumble = null;
      this._animate(entry, entry.sides, kind);
      return;
    }
    const to = new this.three.Quaternion().fromArray(this._restTurn(entry, entry.sides));
    tumble.blend = { from: this._tumbleTarget(tumble, now).clone(), start: now, ms: Math.min(MOTION.RETARGET_MS, left) };
    tumble.to = to;
    this.schedule();
  }

  /**
   * Where a tumble's target is at `now`, turning from the earlier one while it blends.
   * @param {Tumble} tumble
   * @param {number} now
   * @returns {any}  THREE.Quaternion (shared: copy it to keep it)
   */
  _tumbleTarget(tumble, now) {
    const blend = tumble.blend;
    if (!blend) return tumble.to;
    const t = Math.min(1, (now - blend.start) / blend.ms);
    if (t >= 1) {
      tumble.blend = null;
      return tumble.to;
    }
    return this._target.slerpQuaternions(blend.from, tumble.to, t * t * (3 - 2 * t));
  }

  /**
   * A flight of this die ended or was cancelled: it rests on its value, unless it is rolling in
   * place, and lies on its box.
   * @param {string} id
   */
  settle(id) {
    const entry = this.entries.get(id);
    if (!entry) return;
    if (!entry.animation) this._rest(entry, entry.sides);
    this._place(entry, entry.sides);
  }

  /**
   * Follow the die's flight (the layer's loop, every frame): where it is drawn.
   * @param {string} id
   */
  move(id) {
    const entry = this.entries.get(id);
    if (entry) this._position(entry, entry.sides);
  }

  /**
   * A new mesh for other sides or another skin. The geometry is the type's and the texture the
   * skin's; the material is the die's own copy.
   * @param {DieEntry} entry
   * @param {number} sides
   * @param {string} skin
   */
  _rebuild(entry, sides, skin) {
    const THREE = this.three;
    if (entry.mesh) {
      entry.spin.remove(entry.mesh);
      entry.mesh.material.dispose();
    }
    const material = dieMaterial(THREE, sides, skin).clone();
    // setOpacity below remembers what the material was.
    delete material.userData.opacity;
    entry.mesh = new THREE.Mesh(dieGeometry(THREE, sides), material);
    entry.spin.add(entry.mesh);
  }

  /**
   * Follow the box: centre, size, rotation; faint while hidden.
   * @param {DieEntry} entry
   * @param {number} sides
   */
  _place(entry, sides) {
    this._position(entry, sides);
    const opacity = entry.object.data.hidden ? HIDDEN_OPACITY : 1;
    for (const material of [entry.mesh.material, entry.shadow.material]) {
      if (material.userData.opacity === undefined) material.userData.opacity = material.opacity;
      material.opacity = material.userData.opacity * opacity;
      const transparent = opacity < 1 || material === entry.shadow.material;
      if (material.transparent !== transparent) {
        material.transparent = transparent;
        material.needsUpdate = true;
      }
    }
  }

  /**
   * Centre, size and rotation: the box's, or where its flight is.
   * @param {DieEntry} entry
   * @param {number} sides
   */
  _position(entry, sides) {
    const { x, y, width, height, rotation } = entry.object.data;
    const flight = this.flights.get(entry.object.id);
    const centreX = flight ? flight.to.x + flight.offset.x : x + width / 2;
    const centreY = flight ? flight.to.y + flight.offset.y : y + height / 2;
    const turned = flight ? flight.to.rotation + flight.offset.rotation : rotation;
    entry.drawn = { x: centreX, y: centreY, rotation: turned };
    const unit = Math.min(width, height) * DIE_UNIT;
    const { inradius } = dieShape(sides);
    // Leaning back lifts the die's middle up the screen: lower it again, so it sits on its box.
    entry.root.position.set(centreX, -centreY - Math.sin(DIE_LEAN) * inradius * unit, 0);
    entry.stand.scale.setScalar(unit);
    entry.spin.rotation.y = (-turned * Math.PI) / 180;
    entry.shadow.scale.setScalar(unit * SHADOW_SIZE);
    entry.shadow.position.set(unit * 0.05, Math.sin(DIE_LEAN) * inradius * unit - unit * 0.12, 0.001);
  }

  /**
   * Show the value at rest, turned a little about the vertical, the same for every client.
   * @param {DieEntry} entry
   * @param {number} sides
   */
  _rest(entry, sides) {
    entry.mesh.quaternion.fromArray(this._restTurn(entry, sides));
    entry.mesh.position.set(0, dieShape(sides).inradius, 0);
  }

  /**
   * @param {DieEntry} entry
   * @param {number} sides
   */
  _restTurn(entry, sides) {
    const random = mulberry32(fnv1a(`${entry.object.id}:${entry.value}`));
    return dieOrientation(sides, entry.value, (random() * 2 - 1) * TWIST);
  }

  /**
   * Turn to the new face (set) or tumble in place onto it (roll).
   * @param {DieEntry} entry
   * @param {number} sides
   * @param {"set" | "roll"} kind
   */
  _animate(entry, sides, kind) {
    const THREE = this.three;
    const random = Math.random;
    // A spin axis mostly flat on the table, so the die rolls over rather than twirls.
    const angle = random() * Math.PI * 2;
    entry.animation = {
      kind,
      start: performance.now(),
      ms: kind === "roll" ? ROLL_MS : SET_MS,
      from: entry.mesh.quaternion.clone(),
      to: new THREE.Quaternion().fromArray(this._restTurn(entry, sides)),
      axis: new THREE.Vector3(Math.cos(angle), 0.35 * (random() - 0.5), Math.sin(angle)).normalize(),
      turns: (ROLL_TURNS + random()) * Math.PI * 2,
    };
    this.schedule();
  }

  /**
   * Move the dice that turn, tumble in place or tumble in flight to `now` (the layer's loop; it
   * draws). Positions of flights are the layer's (`move`), this sets how the dice lie.
   * @param {number} now
   * @returns {boolean}  an in-place animation needs more frames
   */
  step(now) {
    let busy = false;
    let worked = false;
    for (const entry of this.entries.values()) {
      const animation = entry.animation;
      const mesh = entry.mesh;
      const { inradius } = dieShape(entry.sides);
      if (!animation) {
        const flight = this.flights.get(entry.object.id);
        if (flight?.tumble) {
          this._tumble(entry, flight, now, inradius);
          worked = true;
        }
        continue;
      }
      worked = true;
      const t = Math.min(1, (now - animation.start) / animation.ms);
      if (animation.kind === "set") {
        const eased = 1 - (1 - t) ** 3;
        mesh.quaternion.slerpQuaternions(animation.from, animation.to, eased);
        mesh.position.y = inradius + Math.sin(Math.PI * t) * 0.18;
      } else {
        // The spin runs down to nothing as the die lands on its face; at the start it takes
        // over from the face it showed. Two hops, the second lower.
        const left = (1 - t) ** 2;
        this._spin.setFromAxisAngle(animation.axis, animation.turns * left);
        mesh.quaternion.copy(animation.to).premultiply(this._spin);
        if (t < 0.15) mesh.quaternion.slerpQuaternions(animation.from, mesh.quaternion.clone(), t / 0.15);
        const hop = t < 0.62 ? Math.sin((Math.PI * t) / 0.62) : 0.35 * Math.sin((Math.PI * (t - 0.62)) / 0.38);
        mesh.position.y = inradius + ROLL_HOP * hop;
      }
      if (t >= 1) {
        entry.animation = null;
        this._rest(entry, entry.sides);
      } else busy = true;
    }
    if (worked) this.frames += 1;
    return busy;
  }

  /**
   * A rolled die in flight: it rolls over across the way it goes, slower as it brakes, and comes
   * to rest on its target; it hops twice on the way, its shadow a little smaller while it is up.
   * @param {DieEntry} entry
   * @param {Flight} flight
   * @param {number} now
   * @param {number} inradius
   */
  _tumble(entry, flight, now, inradius) {
    const tumble = /** @type {Tumble} */ (flight.tumble);
    const mesh = entry.mesh;
    // Rolled back by what is still ahead: the turning left runs down with the distance left.
    this._spin.setFromAxisAngle(tumble.axis, -tumble.angle * (1 - flight.p));
    mesh.quaternion.copy(this._tumbleTarget(tumble, now)).premultiply(this._spin);
    if (flight.s < MOTION.TUMBLE_TAKE_OVER) {
      const k = flight.s / MOTION.TUMBLE_TAKE_OVER;
      mesh.quaternion.slerpQuaternions(tumble.from, mesh.quaternion.clone(), k * k * (3 - 2 * k));
    }
    const hop = dieHop(flight.s);
    mesh.position.y = inradius + hop;
    const unit = Math.min(entry.object.data.width, entry.object.data.height) * DIE_UNIT;
    entry.shadow.scale.setScalar(unit * SHADOW_SIZE * (1 - 0.25 * (hop / MOTION.DIE_HOP)));
  }
}
