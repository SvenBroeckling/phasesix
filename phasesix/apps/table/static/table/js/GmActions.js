// @ts-check
import { SCENE_KIND } from "./objects/scene.js";
import { readBorder } from "./objects/token.js";

/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./types.js").Layer} Layer */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./objects/token.js").Border} Border */
/** @typedef {import("./objects/token.js").TokenShape} TokenShape */

/**
 * GM operations on one or more objects, shared by the inspector and the context menu. Every
 * change is shown locally at once and sent as `object.update` (unless it is only a preview).
 */
export class GmActions {
  /**
   * @param {ObjectStore} store
   * @param {Sync} sync
   */
  constructor(store, sync) {
    this.store = store;
    this.sync = sync;
  }

  /**
   * @param {Iterable<string>} ids
   * @param {ObjectPatch | ((object: TableObject) => ObjectPatch | null)} patch  a patch, or a
   *   function returning the patch per object (null skips the object)
   * @param {boolean} [final]  false: local preview only (e.g. while a slider moves)
   */
  apply(ids, patch, final = true) {
    for (const id of [...ids]) {
      const object = this.store.get(id);
      if (!object) continue;
      const change = typeof patch === "function" ? patch(object) : patch;
      if (!change || !Object.keys(change).length) continue;
      this.store.patchLocal(id, change);
      if (final) this.sync.update(id, change);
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
   * @param {Iterable<string>} ids
   * @param {TokenShape} shape
   */
  setShape(ids, shape) {
    this.apply(ids, (object) => (object.kind === "token" ? { data: { shape } } : null));
  }

  /**
   * Background colour of every scene among the objects.
   * @param {Iterable<string>} ids
   * @param {string} background  `#rrggbb`
   * @param {boolean} [final]
   */
  setSceneBackground(ids, background, final = true) {
    this.apply(ids, (object) => (object.kind === SCENE_KIND ? { data: { background } } : null), final);
  }

  /**
   * Upload a scene's background image, or remove it with `null`.
   * @param {string} id
   * @param {File | null} file
   */
  async setSceneImage(id, file) {
    this.store.upsert(await this.sync.setSceneImage(id, file));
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
