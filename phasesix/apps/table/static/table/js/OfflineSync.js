// @ts-check
import { Emitter } from "./Emitter.js";
import { t } from "./i18n.js";

/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").ObjectKind} ObjectKind */
/** @typedef {import("./types.js").ServerMessage} ServerMessage */
/** @typedef {import("./types.js").SyncEvents} SyncEvents */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").Me} Me */
/** @typedef {import("./types.js").TableInfo} TableInfo */

const MAX_IMAGE_SIDE = 1024;

/**
 * In-memory stand-in for the server with the same interface as SyncClient. It answers like the
 * consumer would (asynchronously), so the dev harness exercises the real message flow.
 *
 * @extends {Emitter<SyncEvents>}
 * @implements {Sync}
 */
export class OfflineSync extends Emitter {
  /**
   * @param {{table: TableInfo, me?: Me, objects?: Partial<ObjectData>[]}} options
   */
  constructor({ table, me = { user_id: 1, is_gm: true }, objects = [] }) {
    super();
    this.table = table;
    this.me = me;
    /** @type {Map<string, ObjectData>} */
    this.objects = new Map();
    for (const object of objects) {
      const full = this._complete(object);
      this.objects.set(full.id, full);
    }
    /** Counters for the dev harness and checks. */
    this.stats = { previews: 0, updates: 0 };
  }

  connect() {
    this.emit("status", "offline");
    this._reply({
      type: "state",
      me: this.me,
      table: this.table,
      objects: [...this.objects.values()].map((object) => structuredClone(object)),
    });
  }

  /**
   * @param {string} id
   * @param {ObjectPatch} patch
   */
  update(id, patch) {
    this.stats.updates += 1;
    const object = this.objects.get(id);
    if (!object) {
      this._reply({ type: "error", message: "Unknown object", id });
      return;
    }
    const { data, ...rest } = patch;
    Object.assign(object, rest);
    if (data) object.data = { ...object.data, ...data };
    this._reply({ type: "object.upserted", object: structuredClone(object) });
  }

  /**
   * Nobody else is connected, so previews go nowhere; they are only counted.
   * @param {string} _id
   * @param {ObjectPatch} _patch
   */
  preview(_id, _patch) {
    this.stats.previews += 1;
  }

  /**
   * @param {ObjectKind} kind
   * @param {Record<string, any>} props
   */
  create(kind, props) {
    const object = this._complete({ ...props, kind });
    this.objects.set(object.id, object);
    this._reply({ type: "object.upserted", object: structuredClone(object) });
  }

  /** @param {string} id */
  delete(id) {
    this.objects.delete(id);
    this._reply({ type: "object.deleted", id });
  }

  /**
   * Images, audio and video become objects backed by an object URL; other files are rejected
   * like on the server.
   * @param {File} file
   * @param {number} x
   * @param {number} y
   * @returns {Promise<ObjectData>}
   */
  async upload(file, x, y) {
    const kind = ["image", "audio", "video"].find((prefix) => file.type.startsWith(`${prefix}/`));
    if (!kind) throw new Error(t("upload.unsupported", { type: file.type || "?" }));
    const url = URL.createObjectURL(file);
    const { width, height } =
      kind === "image" ? await imageSize(url) : kind === "video" ? { width: 480, height: 270 } : { width: 320, height: 112 };
    const scale = Math.min(1, MAX_IMAGE_SIDE / Math.max(width, height));
    const w = Math.round(width * scale);
    const h = Math.round(height * scale);
    // Centred on the paste / drop position.
    const object = this._complete({
      kind,
      name: file.name,
      url,
      x: Math.round(x - w / 2),
      y: Math.round(y - h / 2),
      width: w,
      height: h,
      data: kind === "image" ? {} : { playback: { playing: false, loop: false, volume: 0.8, position: 0, updated_at: 0 } },
    });
    this.objects.set(object.id, object);
    this._reply({ type: "object.upserted", object: structuredClone(object) });
    return structuredClone(object);
  }

  /** @param {ServerMessage} message */
  _reply(message) {
    window.setTimeout(() => this.emit("message", message), 0);
  }

  /**
   * @param {Partial<ObjectData>} object
   * @returns {ObjectData}
   */
  _complete(object) {
    const z = Math.max(0, ...[...this.objects.values()].map((other) => other.z)) + 1;
    return {
      id: crypto.randomUUID(),
      kind: "note",
      name: "",
      x: 0,
      y: 0,
      width: 200,
      height: 200,
      rotation: 0,
      z,
      layer: "objects",
      hidden: false,
      locked: false,
      url: null,
      controlled_by: [],
      character_id: null,
      campaign_foe_id: null,
      ...object,
      data: { ...(object.data || {}) },
    };
  }
}

/**
 * @param {string} url
 * @returns {Promise<{width: number, height: number}>}
 */
function imageSize(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve({ width: img.naturalWidth || 256, height: img.naturalHeight || 256 });
    img.onerror = () => reject(new Error(t("upload.unreadable")));
    img.src = url;
  });
}
