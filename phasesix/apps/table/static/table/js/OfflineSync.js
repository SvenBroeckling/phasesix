// @ts-check
import { Emitter } from "./Emitter.js";
import { t } from "./i18n.js";
import { battlemapAt, defaultGrid, readGrid, scaledTokenBox } from "./objects/grid.js";
import { DEFAULT_BORDER } from "./objects/token.js";

/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").ObjectKind} ObjectKind */
/** @typedef {import("./types.js").ServerMessage} ServerMessage */
/** @typedef {import("./types.js").SyncEvents} SyncEvents */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").Me} Me */
/** @typedef {import("./types.js").TableInfo} TableInfo */
/** @typedef {import("./types.js").TokenSource} TokenSource */
/** @typedef {import("./types.js").PlotListing} PlotListing */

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
   * @param {{table: TableInfo, me?: Me, objects?: Partial<ObjectData>[], sources?: TokenSource[],
   *   plot?: PlotListing | null, plotTexts?: Record<string, string>}} options  `plotTexts`: the
   *   plot's texts by `plotTextKey`
   */
  constructor({ table, me = { user_id: 1, is_gm: true }, objects = [], sources = [], plot = null, plotTexts = {} }) {
    super();
    this.sources = sources;
    this.plot = plot;
    this.plotTexts = plotTexts;
    this.table = table;
    this.me = me;
    /** @type {Map<string, ObjectData>} */
    this.objects = new Map();
    for (const object of objects) {
      const full = this._complete(object);
      this.objects.set(full.id, full);
    }
    /** @type {import("./types.js").ShowcaseData | null} */
    this.currentShowcase = null;
    /** Counters for the dev harness and checks. */
    this.stats = { previews: 0, updates: 0 };
  }

  connect() {
    this.emit("status", "offline");
    this._reply({
      type: "state",
      // Same shape as the server; the in-memory "server" shares the client's clock.
      server_time: Date.now(),
      me: this.me,
      table: this.table,
      objects: [...this.objects.values()].map((object) => structuredClone(object)),
      showcase: this.currentShowcase,
    });
  }

  /**
   * Like the consumer, but with the picker's (cropped) image: there is no whole image offline.
   * @param {{character_id?: number, campaign_foe_id?: number} | null} props
   */
  showcase(props) {
    /** @type {import("./types.js").ShowcaseData | null} */
    let showcase = null;
    if (props) {
      const source = this.sources.find((candidate) =>
        props.campaign_foe_id != null
          ? candidate.kind === "foe" && candidate.id === props.campaign_foe_id
          : candidate.kind !== "foe" && candidate.id === props.character_id,
      );
      if (!source) {
        this._reply({ type: "error", message: "Unknown token source" });
        return;
      }
      showcase = { key: crypto.randomUUID(), kind: source.kind, name: source.name, image_url: source.image_url };
    }
    this.currentShowcase = showcase;
    this._reply({ type: "showcase", showcase });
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
    const tokens = this._tokensToRescale(object, patch);
    const oldGrid = readGrid(object.data);
    const { data, ...rest } = patch;
    Object.assign(object, rest);
    if (data) object.data = { ...object.data, ...data };
    this._reply({ type: "object.upserted", object: structuredClone(object) });
    // Like the consumer: tokens on a battlemap whose grid was switched on or resized follow it.
    const newGrid = readGrid(object.data);
    for (const token of tokens) {
      Object.assign(token, scaledTokenBox(token, oldGrid?.enabled ? oldGrid.size : null, /** @type {import("./objects/grid.js").Grid} */ (newGrid).size));
      this._reply({ type: "object.upserted", object: structuredClone(token) });
    }
  }

  /**
   * The unlocked tokens whose battlemap is this map-layer object, when the patch switches its
   * grid on or changes its size; judged before the patch, with the map counting as gridded.
   * @param {ObjectData} object
   * @param {ObjectPatch} patch
   * @returns {ObjectData[]}
   */
  _tokensToRescale(object, patch) {
    if (object.layer !== "map" || !patch.data || !("grid" in patch.data)) return [];
    const before = readGrid(object.data);
    const after = readGrid({ ...object.data, ...patch.data });
    if (!after?.enabled || (before?.enabled && before.size === after.size)) return [];
    const gridded = { ...object, data: { ...object.data, grid: { ...(before || defaultGrid()), enabled: true } } };
    const others = [...this.objects.values()].map((other) => (other.id === object.id ? gridded : other));
    return [...this.objects.values()].filter(
      (token) =>
        token.kind === "token" &&
        !token.locked &&
        battlemapAt(others, token.x + token.width / 2, token.y + token.height / 2, (other) => other.id === token.id)?.map.id ===
          object.id,
    );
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
   * Nobody else is connected: the local ripple is all there is to show.
   * @param {number} _x
   * @param {number} _y
   */
  ping(_x, _y) {}

  /**
   * @param {import("./types.js").Rect} _rect
   * @param {{x: number, y: number}} _center
   */
  pullView(_rect, _center) {}

  /**
   * @param {ObjectKind} kind
   * @param {Record<string, any>} props
   */
  create(kind, props) {
    if (kind === "token") {
      this._createToken(props);
      return;
    }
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

  /** The demo plot, if any. */
  async fetchPlot() {
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    return structuredClone(this.plot);
  }

  /**
   * A plot image or text as an image or note object centred on x/y, like the server (offline
   * there is no free placement).
   * @param {import("./types.js").PlotAddRequest} request
   * @returns {Promise<ObjectData>}
   */
  async addFromPlot({ x, y, element, what, id }) {
    const entry = this.plot?.elements.find((candidate) => candidate.id === element);
    if (!entry) throw new Error("Not found");
    /** @type {Partial<ObjectData>} */
    let props;
    if (what === "location" || what === "handout") {
      const item = (what === "location" ? entry.locations : entry.handouts).find((candidate) => candidate.id === id);
      if (!item?.image_url) throw new Error("Not found");
      const size = await imageSize(item.image_url);
      const scale = Math.min(1, MAX_IMAGE_SIDE / Math.max(size.width, size.height, 1));
      props = {
        kind: "image",
        name: item.name,
        url: item.image_url,
        width: Math.round(size.width * scale),
        height: Math.round(size.height * scale),
      };
    } else {
      const text = this.plotTexts[plotTextKey(element, what, id)];
      if (!text) throw new Error("Not found");
      const item =
        what === "location_text" ? entry.locations.find((candidate) => candidate.id === id)
        : what === "handout_text" ? entry.handouts.find((candidate) => candidate.id === id)
        : null;
      const name = item ? item.name : what === "gm_notes" ? `${entry.name} (GM)` : entry.name;
      props = { kind: "note", name, hidden: what === "gm_notes", width: 320, height: 240, data: { text } };
    }
    const width = /** @type {number} */ (props.width);
    const height = /** @type {number} */ (props.height);
    const object = this._complete({ ...props, x: Math.round(x - width / 2), y: Math.round(y - height / 2) });
    this.objects.set(object.id, object);
    this._reply({ type: "object.upserted", object: structuredClone(object) });
    return structuredClone(object);
  }

  /** @returns {Promise<TokenSource[]>} */
  async fetchSources() {
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    return structuredClone(this.sources);
  }

  /**
   * Like the server: name, image and health from the source, one grid cell of the map under the
   * drop point (else 100), centred on it; PCs are controlled by their owner.
   * @param {Record<string, any>} props
   */
  _createToken(props) {
    const source = this.sources.find((candidate) =>
      props.campaign_foe_id != null
        ? candidate.kind === "foe" && candidate.id === props.campaign_foe_id
        : candidate.kind !== "foe" && candidate.id === props.character_id,
    );
    if (!source) {
      this._reply({ type: "error", message: "Unknown token source" });
      return;
    }
    const x = Number(props.x) || 0;
    const y = Number(props.y) || 0;
    const size = battlemapAt(this.objects.values(), x, y)?.grid.size ?? 100;
    const object = this._complete({
      kind: "token",
      name: source.name,
      url: source.image_url,
      layer: "tokens",
      x: x - size / 2,
      y: y - size / 2,
      width: size,
      height: size,
      character_id: source.kind === "foe" ? null : source.id,
      campaign_foe_id: source.kind === "foe" ? source.id : null,
      controlled_by: source.kind === "character" && source.owner_user_id ? [source.owner_user_id] : [],
      data: { border: { ...DEFAULT_BORDER }, shape: "round", ...(source.health ? { health: source.health } : {}) },
    });
    this.objects.set(object.id, object);
    this._reply({ type: "object.upserted", object: structuredClone(object) });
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
 * Where OfflineSync finds a plot text: `<element>:<what>` or `<element>:<what>:<id>`.
 * @param {number} element
 * @param {string} what
 * @param {number} [id]
 */
export function plotTextKey(element, what, id) {
  return id == null ? `${element}:${what}` : `${element}:${what}:${id}`;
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
