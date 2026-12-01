// @ts-check
import { DiePacer } from "./dieInput.js";
import { readImageEffect } from "./ImageEffects.js";
import { readGrid } from "./objects/grid.js";
import { readBorder } from "./objects/token.js";
import { arrangePositions } from "./selectionGeometry.js";

/** @typedef {import("./selectionGeometry.js").ArrangeAction} ArrangeAction */

/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./types.js").Layer} Layer */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./objects/token.js").Border} Border */
/** @typedef {import("./objects/token.js").TokenShape} TokenShape */

/** Kinds that can carry an animated effect (`data.effect`, ImageEffects.js) and a frame (`data.imageFrame`). */
export const IMAGE_KINDS = new Set(["image", "map"]);

/**
 * GM operations on one or more objects, shared by the inspector and the context menu. Every
 * change is shown locally at once and sent as `object.update` (unless it is only a preview).
 * On a read-only table (the store's `access`) none of them does anything.
 */
export class GmActions {
  /**
   * @param {ObjectStore} store
   * @param {Sync} sync
   * @param {(object: TableObject, change: ObjectPatch) => void} [onChange]  after every change
   *   that is sent (not after previews)
   * @param {{noteLook?: (change: Record<string, any>) => Record<string, any>,
   *   canArrange?: (object: TableObject) => boolean,
   *   snap?: (object: TableObject, box: import("./types.js").Transform) => {x: number, y: number} | null}} [options]
   *   `noteLook`: the part of a note look change the user may make; `snap`: where an arranged
   *   object lands on a battlemap that snaps (like a dragged one), null off the grid
   */
  constructor(store, sync, onChange = () => {}, { noteLook = (change) => change, canArrange = () => true, snap = () => null } = {}) {
    this.store = store;
    this.sync = sync;
    this.onChange = onChange;
    /** The part of a note look change the user may make (all for the GM, see permissions.js). */
    this.noteLook = noteLook;
    this.canArrange = canArrange;
    this.snap = snap;
    /** Sets and rolls, kept under the server's limit (dieInput.js). */
    /** Told when sets or rolls waiting for a slot were given up (the connection went). */
    this.onDiceDropped = () => {};
    this.diePacer = new DiePacer({
      send: (id, action, value) => this.sync.die?.(id, action, value) ?? false,
      onDropped: () => this.onDiceDropped(),
    });
  }

  /** Objects the GM may arrange. A battlemap (any map-layer object with a grid on, as the
   * Transformer and the server carry them) stays put with its tokens.
   * @param {Iterable<string>} ids
   */
  arrangementObjects(ids) {
    return [...ids].map((id) => this.store.get(id)).filter(
      /** @returns {object is TableObject} */
      (object) => !!object && !object.data.locked && this.canArrange(object) &&
        !(object.data.layer === "map" && readGrid(object.data.data)?.enabled),
    );
  }

  /** Align, distribute or form the eligible objects through the validated update path. On a
   * battlemap that snaps, each result lands on the grid like a dragged object; elsewhere it is
   * placed freely.
   * @param {Iterable<string>} ids
   * @param {ArrangeAction} action
   */
  arrange(ids, action) {
    const objects = this.arrangementObjects(ids);
    const positions = arrangePositions(objects, action);
    this.apply(positions.keys(), (object) => {
      const point = positions.get(object.id);
      if (!point) return null;
      const { width, height, rotation } = object.data;
      const target = this.snap(object, { x: point.x, y: point.y, width, height, rotation }) || point;
      return target.x !== object.data.x || target.y !== object.data.y ? { x: target.x, y: target.y } : null;
    });
  }

  /** Ask the server to gather existing character and companion tokens atomically.
   * @param {{x: number, y: number}} point  the clicked world position, without grid snapping
   * @returns {boolean} whether the live request was sent
   */
  gatherTokens(point) {
    if (this.store.access.readOnly) return false;
    return this.sync.gatherTokens?.(point) ?? false;
  }

  /**
   * @param {Iterable<string>} ids
   * @param {ObjectPatch | ((object: TableObject) => ObjectPatch | null)} patch  a patch, or a
   *   function returning the patch per object (null skips the object)
   * @param {boolean} [final]  false: local preview only (e.g. while a slider moves)
   */
  apply(ids, patch, final = true) {
    if (this.store.access.readOnly) return;
    for (const id of [...ids]) {
      const object = this.store.get(id);
      if (!object) continue;
      const change = typeof patch === "function" ? patch(object) : patch;
      if (!change || !Object.keys(change).length) continue;
      this.store.patchLocal(id, change);
      if (!final) continue;
      this.sync.update(id, change);
      this.onChange(object, change);
    }
  }

  /**
   * @param {Iterable<string>} ids
   * @param {boolean} hidden
   */
  setHidden(ids, hidden) {
    this.apply(ids, (object) => (object.data.hidden === hidden ? null : { hidden }));
  }

  /**
   * Whether players see the tokens' status effect icons (`hide_status`) or civic stars
   * (`hide_civic`); only the GM writes these switches.
   * @param {Iterable<string>} ids
   * @param {"hide_status" | "hide_civic"} key
   * @param {boolean} hide
   */
  setTokenHide(ids, key, hide) {
    this.apply(ids, (object) => ((object.data.data?.[key] === true) === hide ? null : { data: { [key]: hide } }));
  }

  /**
   * @param {Iterable<string>} ids
   * @param {boolean} locked
   */
  setLocked(ids, locked) {
    this.apply(ids, (object) => (object.data.locked === locked ? null : { locked }));
  }

  /**
   * @param {Iterable<string>} ids
   * @param {Layer} layer
   */
  setLayer(ids, layer) {
    this.apply(ids, (object) => (object.data.layer === layer ? null : { layer }));
  }

  /**
   * @param {string} id
   * @param {string} name
   */
  rename(id, name) {
    this.apply([id], (object) => (object.data.name === name ? null : { name }));
  }

  /**
   * Add or remove one player from `controlled_by` of every object.
   * @param {Iterable<string>} ids
   * @param {number} userId
   * @param {boolean} control
   */
  setController(ids, userId, control) {
    this.apply(ids, (object) => {
      const current = object.data.controlled_by;
      if (current.includes(userId) === control) return null;
      return {
        controlled_by: control ? [...current, userId] : current.filter((other) => other !== userId),
      };
    });
  }

  /**
   * Change part of the border of every token among the objects.
   * @param {Iterable<string>} ids
   * @param {Partial<Border>} change
   * @param {boolean} [final]
   */
  setBorder(ids, change, final = true) {
    this.apply(
      ids,
      (object) =>
        object.kind === "token" ? { data: { border: { ...readBorder(object.data.data), ...change } } } : null,
      final,
    );
  }

  /**
   * Give every token among the objects its own frame, or with null let it follow its player's
   * (or the GM's) again.
   * @param {Iterable<string>} ids
   * @param {import("./objects/tokenFrames.js").TokenFrame | null} frame
   */
  setFrame(ids, frame) {
    this.apply(ids, (object) => (object.kind === "token" ? { data: { frame } } : null));
  }

  /**
   * @param {Iterable<string>} ids
   * @param {TokenShape} shape
   */
  setShape(ids, shape) {
    this.apply(ids, (object) => (object.kind === "token" ? { data: { shape } } : null));
  }

  /**
   * Change the paper, font, text size, alignment or (of a text label) ink of the notes among the
   * objects.
   * @param {Iterable<string>} ids
   * @param {Partial<{style: import("./objects/noteStyles.js").NoteStyle,
   *   font: import("./objects/noteStyles.js").NoteFont, size: import("./objects/noteStyles.js").NoteSize,
   *   align: import("./objects/noteStyles.js").NoteAlign, ink: import("./objects/noteStyles.js").NoteInk}>} change
   */
  setNoteLook(ids, change) {
    const allowed = this.noteLook(change);
    if (!Object.keys(allowed).length) return;
    this.apply(ids, (object) => (object.kind === "note" ? { data: allowed } : null));
  }

  /**
   * Change the animated effect of the images and battlemaps among the objects.
   * @param {Iterable<string>} ids
   * @param {Partial<import("./ImageEffects.js").ImageEffectSetting>} change
   * @param {boolean} [final]
   */
  setImageEffect(ids, change, final = true) {
    this.apply(
      ids,
      (object) =>
        IMAGE_KINDS.has(object.kind) ? { data: { effect: { ...readImageEffect(object.data.data), ...change } } } : null,
      final,
    );
  }

  /**
   * Put a frame (imageFrames.js) around the images and battlemaps among the objects.
   * @param {Iterable<string>} ids
   * @param {string | null} frame  null: no frame
   */
  setImageFrame(ids, frame) {
    this.apply(ids, (object) => (IMAGE_KINDS.has(object.kind) ? { data: { imageFrame: frame } } : null));
  }

  /**
   * Give the dice among the objects another skin.
   * @param {Iterable<string>} ids
   * @param {string} skin
   */
  setDieSkin(ids, skin) {
    this.apply(ids, (object) => (object.kind === "die" && object.data.data?.skin !== skin ? { data: { skin } } : null));
  }

  /**
   * Make the dice among the objects another type (the GM's); a value the new type cannot show
   * becomes its highest, on the server.
   * @param {Iterable<string>} ids
   * @param {number} sides
   */
  setDieSides(ids, sides) {
    this.apply(ids, (object) => (object.kind === "die" && object.data.data?.sides !== sides ? { data: { sides } } : null));
  }

  /**
   * Set or roll dice (`die.set`, `die.roll`): they turn or tumble when the server answers. Paced
   * under the server's limit (`DiePacer`): a roll of many dice goes out five at a time.
   * @param {Iterable<string>} ids
   * @param {"set" | "roll"} action
   * @param {number} [value]
   * @returns {boolean} false when nothing could be sent (offline)
   */
  dice(ids, action, value) {
    if (this.store.access.readOnly || !this.sync.die) return false;
    let sent = true;
    for (const id of [...ids]) {
      if (this.store.get(id)?.kind === "die") sent = this.diePacer.request(id, action, value) && sent;
    }
    return sent;
  }

  /**
   * Put the objects above everything else on their layer, keeping their own order.
   * @param {Iterable<string>} ids
   */
  bringToFront(ids) {
    this._restack([...ids], "front");
  }

  /**
   * Put the objects below everything else on their layer, keeping their own order.
   * @param {Iterable<string>} ids
   */
  sendToBack(ids) {
    this._restack([...ids], "back");
  }

  /** @param {Iterable<string>} ids */
  delete(ids) {
    if (this.store.access.readOnly) return;
    for (const id of [...ids]) this.sync.delete(id);
  }

  /**
   * @param {string[]} ids
   * @param {"front" | "back"} where
   */
  _restack(ids, where) {
    const chosen = new Set(ids);
    const moving = ids
      .map((id) => this.store.get(id))
      .filter(/** @returns {o is TableObject} */ (o) => !!o)
      .sort((a, b) => a.data.z - b.data.z);
    for (const layer of new Set(moving.map((object) => object.data.layer))) {
      const inLayer = moving.filter((object) => object.data.layer === layer);
      const others = this.store
        .all()
        .filter((object) => object.data.layer === layer && !chosen.has(object.id))
        .map((object) => object.data.z);
      if (where === "front") {
        const top = others.length ? Math.max(...others) : 0;
        inLayer.forEach((object, index) => this.apply([object.id], { z: top + 1 + index }));
      } else {
        const bottom = others.length ? Math.min(...others) : 0;
        inLayer.forEach((object, index) => this.apply([object.id], { z: bottom - inLayer.length + index }));
      }
    }
  }
}
