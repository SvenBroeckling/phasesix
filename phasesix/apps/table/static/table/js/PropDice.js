// @ts-check
import { dieGeometry, dieMaterial, dieOrientation, dieShape } from "./diceModels.js";
import { diceSkin } from "./diceSkins.js";
import { effectsReduced } from "./effectSettings.js";
import { fnv1a, mulberry32 } from "./math.js";
import { readDie } from "./objects/DieObject.js";

/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./types.js").DieAction} DieAction */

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
 * @typedef {Object} DieEntry
 * @property {TableObject} object
 * @property {any} root  on the box's centre, in world px
 * @property {any} stand  leans the die back, scaled to px per unit
 * @property {any} spin  turns it with its box
 * @property {any} mesh
 * @property {any} shadow
 * @property {string} look  sides and skin the mesh was built for
 * @property {number} value  shown at rest
 * @property {Animation | null} animation
 */

/**
 * The dice of `PropLayer`: each `kind: "die"` object's mesh (`diceModels.js`) in the props'
 * three.js scene, following its box like a prop, with its own material (it fades when hidden).
 * A die shows its value at rest; a `die` action that arrives with its upsert (`expect`) turns it
 * to the new face (set) or lets it tumble in place and land on it (roll), drawing frames only
 * while that lasts. Without one (a data write, the first state) it simply shows the value.
 */
export class PropDice {
  /**
   * @param {{three: any, scene: any, shadowTexture: any, render: () => void}} layer
   */
  constructor({ three, scene, shadowTexture, render }) {
    this.three = three;
    this.scene = scene;
    this.shadowTexture = shadowTexture;
    this.render = render;
    /** @type {Map<string, DieEntry>} */
    this.entries = new Map();
    /**
     * Actions announced for the next upsert of a die, by id, with when (an upsert the store
     * holds back while the user drags the die never comes).
     * @type {Map<string, DieAction & {at: number}>}
     */
    this.pending = new Map();
    this._frame = 0;
    /** Frames drawn for animations, for performance checks. */
    this.frames = 0;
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
    const { sides, value, skin } = readDie(object.data.data);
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
      entry = { object, root, stand, spin, mesh: null, shadow, look: "", value, animation: null };
      this.entries.set(object.id, entry);
    }
    entry.object = object;
    if (entry.look !== look) {
      this._rebuild(entry, sides, skin);
      entry.look = look;
      entry.animation = null;
      entry.value = value;
      this._rest(entry, sides);
    }
    const pending = this.pending.get(object.id);
    this.pending.delete(object.id);
    const action = pending && performance.now() - pending.at < PENDING_MS ? pending : null;
    if (value !== entry.value || (action && action.value === value)) {
      entry.value = value;
      if (action && action.value === value && !effectsReduced()) this._animate(entry, sides, action.action);
      else {
        entry.animation = null;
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

  /** Whether a die is turning or tumbling. */
  get animating() {
    return [...this.entries.values()].some((entry) => entry.animation);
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
    const { x, y, width, height, rotation, hidden } = entry.object.data;
    const unit = Math.min(width, height) * DIE_UNIT;
    const { inradius } = dieShape(sides);
    // Leaning back lifts the die's middle up the screen: lower it again, so it sits on its box.
    entry.root.position.set(x + width / 2, -(y + height / 2) - Math.sin(DIE_LEAN) * inradius * unit, 0);
    entry.stand.scale.setScalar(unit);
    entry.spin.rotation.y = (-rotation * Math.PI) / 180;
    entry.shadow.scale.setScalar(unit * 1.7);
    entry.shadow.position.set(unit * 0.05, Math.sin(DIE_LEAN) * inradius * unit - unit * 0.12, 0.001);
    const opacity = hidden ? HIDDEN_OPACITY : 1;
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
    this._tick();
  }

  /** Move the animated dice to now and draw; again on the next frame while any moves. */
  _tick() {
    if (this._frame) return;
    this._frame = requestAnimationFrame(() => {
      this._frame = 0;
      const now = performance.now();
      const THREE = this.three;
      const spin = new THREE.Quaternion();
      let busy = false;
      for (const entry of this.entries.values()) {
        const animation = entry.animation;
        if (!animation) continue;
        const { sides } = readDie(entry.object.data.data);
        const { inradius } = dieShape(sides);
        const t = Math.min(1, (now - animation.start) / animation.ms);
        const mesh = entry.mesh;
        if (animation.kind === "set") {
          const eased = 1 - (1 - t) ** 3;
          mesh.quaternion.slerpQuaternions(animation.from, animation.to, eased);
          mesh.position.y = inradius + Math.sin(Math.PI * t) * 0.18;
        } else {
          // The spin runs down to nothing as the die lands on its face; at the start it takes
          // over from the face it showed. Two hops, the second lower.
          const left = (1 - t) ** 2;
          spin.setFromAxisAngle(animation.axis, animation.turns * left);
          mesh.quaternion.copy(animation.to).premultiply(spin);
          if (t < 0.15) mesh.quaternion.slerpQuaternions(animation.from, mesh.quaternion.clone(), t / 0.15);
          const hop = t < 0.62 ? Math.sin((Math.PI * t) / 0.62) : 0.35 * Math.sin((Math.PI * (t - 0.62)) / 0.38);
          mesh.position.y = inradius + ROLL_HOP * hop;
        }
        if (t >= 1) {
          entry.animation = null;
          this._rest(entry, sides);
        } else busy = true;
      }
      this.frames += 1;
      this.render();
      if (busy) this._tick();
    });
  }
}
