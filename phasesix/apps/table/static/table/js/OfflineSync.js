// @ts-check
import { IMAGE_PATTERN, PATTERNS, readPattern } from "./clothPatterns.js";
import { Emitter } from "./Emitter.js";
import { t } from "./i18n.js";
import { OfflineCombat } from "./OfflineCombat.js";
import { activeFog, emptyMask, encodeMask, isFogged, maskSize, revealCapsule, revealRangePx, revealsFog } from "./objects/fog.js";
import { battlemapAt, carriedPatch, carryChange, keptOnGridChange, readGridDefaults, toLocal, tokensOn } from "./objects/grid.js";
import { converted, convertRefusal, MAX_CONVERT } from "./objects/convert.js";
import { GM_INFO_KIND, GM_INFO_SIZE } from "./objects/GmInfoObject.js";
import { readDie } from "./objects/DieObject.js";
import { DEFAULT_BORDER } from "./objects/token.js";
import { playerMay, readPermissions } from "./permissions.js";
import { MAX_SAVED_VIEWS, MAX_VIEW_NAME } from "./SavedViewsMenu.js";
import { readEffect } from "./TableEffects.js";

/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./types.js").Fling} Fling */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").ObjectKind} ObjectKind */
/** @typedef {import("./types.js").ServerMessage} ServerMessage */
/** @typedef {import("./types.js").SyncEvents} SyncEvents */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").Me} Me */
/** @typedef {import("./types.js").TableInfo} TableInfo */
/** @typedef {import("./types.js").TokenSource} TokenSource */
/**
 * What an object's upsert carries besides the object, like the server's `broadcast_upserted`:
 * who changed it, and for a toss `fling` and a roll's `die`.
 * @typedef {{by?: number, fling?: {ms: number}, die?: import("./types.js").DieAction}} UpsertExtras
 */
/** @typedef {import("./types.js").PlotListing} PlotListing */
/** @typedef {import("./objects/fog.js").FogMask} FogMask */

const MAX_IMAGE_SIDE = 1024;
/** A new die's box without a size of its own (`protocol.DIE_SIZE`). */
const DIE_SIZE = 64;
/** Most pages one wiki search lists (`world_items.MAX_RESULTS`). */
const WIKI_RESULTS = 30;
/** The demo world foe search answers at most this many, like the server (`WORLD_FOE_LIMIT`). */
const WORLD_FOE_RESULTS = 50;
/** The most tokens one "place N" makes (`PlotElementFoe.MAX_COUNT`). */
const MAX_SCENE_FOES = 99;
/** The longest token name (`TableObject.name`). */
const TOKEN_NAME_MAX = 120;
/** What flies when tossed, and what a toss may change (`protocol.FLING_KINDS`, `FLING_FIELDS`). */
const FLING_KINDS = ["die", "prop"];
const FLING_FIELDS = ["x", "y", "rotation"];
/** The longest flight a toss names (`protocol.FLING_MAX_MS`). */
const FLING_MAX_MS = 1500;

/**
 * The campaign world's wiki for the dev harness: its pages with their texts.
 * @typedef {{name: string, pages: (Omit<import("./types.js").WikiPageInfo, "has_text"> & {text: string | null})[]}} DemoWiki
 */

/**
 * A user's saved views cleaned like `saved_views.clean_saved_views`, or null if they are invalid.
 * @param {any} list
 * @returns {import("./types.js").SavedView[] | null}
 */
function readSavedViews(list) {
  if (!Array.isArray(list) || list.length > MAX_SAVED_VIEWS) return null;
  const round = (/** @type {number} */ value, /** @type {number} */ digits) => Number(value.toFixed(digits));
  const views = [];
  for (const view of list) {
    if (!view || typeof view !== "object") return null;
    const { id, x, y, scale } = view;
    const name = typeof view.name === "string" ? view.name.trim() : "";
    if (typeof id !== "string" || !/^[0-9A-Za-z_-]{1,32}$/.test(id) || !name || name.length > MAX_VIEW_NAME) return null;
    if (![x, y, scale].every(Number.isFinite) || Math.abs(x) > 1e6 || Math.abs(y) > 1e6) return null;
    if (scale < 0.1 || scale > 6) return null;
    views.push({ id, name, x: round(x, 2), y: round(y, 2), scale: round(scale, 4) });
  }
  return new Set(views.map((view) => view.id)).size === views.length ? views : null;
}

/**
 * In-memory stand-in for the server with the same interface as SyncClient. It answers like the
 * consumer would (asynchronously), so the dev harness exercises the real message flow.
 *
 * It keeps the fog of war like the server: player characters' tokens (sources of kind
 * `character`; NPCs don't count) explore the battlemaps they are placed, moved or shown on,
 * switching fog on or growing its range (in cells) explores around them, `fogReset` starts over,
 * and a player never receives objects in unexplored fog (`fogged`). Copies explore nothing. Maps
 * that start with fog on are explored as if it had just been switched on. `removeBattlemap` makes
 * a battlemap a plain image again, and what its fog hid comes out.
 *
 * @extends {Emitter<SyncEvents>}
 * @implements {Sync}
 */
export class OfflineSync extends Emitter {
  /**
   * @param {{table: TableInfo, me?: Me, objects?: Partial<ObjectData>[], sources?: TokenSource[],
   *   plot?: PlotListing | null, plotTexts?: Record<string, string>,
   *   combat?: import("./OfflineCombat.js").CombatSeed | null, rollOnSite?: boolean,
   *   props?: import("./types.js").PropDef[], wiki?: DemoWiki | null,
   *   worldFoes?: import("./types.js").WorldFoeInfo[], looks?: import("./types.js").TableLooks}} options  `props`: the
   *   campaign's 3D props; `wiki`: the campaign world's wiki pages with their texts;
   *   `worldFoes`: the campaign's foes that are no plot foes; `looks`: the members' token frames;
   *   `plotTexts`: the plot's texts by `plotTextKey`; `combat`: a running combat; `rollOnSite`
   *   false: initiative is entered by hand, as with `campaign.roll_on_site` off
   */
  constructor({
    table,
    me = { user_id: 1, is_gm: true },
    objects = [],
    sources = [],
    plot = null,
    plotTexts = {},
    combat = null,
    rollOnSite = true,
    props = [],
    wiki = null,
    worldFoes = [],
    looks = { gm: "classic", characters: {} },
  }) {
    super();
    // The server's table dict always has the cloth and the battlemap defaults.
    table = {
      cloth_image_url: null,
      ...table,
      pattern: readPattern(table.pattern),
      grid_defaults: readGridDefaults(table.grid_defaults),
      player_permissions: readPermissions(table.player_permissions),
    };
    this.sources = sources;
    /** The player characters among the sources: only their tokens explore the fog. */
    const pcs = new Set(sources.filter((source) => source.kind === "character").map((source) => source.id));
    /** @type {import("./objects/fog.js").IsPc} */
    this.isPc = (id) => pcs.has(id);
    this.props = props;
    this.plot = plot;
    this.plotTexts = plotTexts;
    this.wiki = wiki;
    this.worldFoes = worldFoes;
    this.looks = looks;
    this.table = table;
    this.me = me;
    /** @type {Map<string, ObjectData>} */
    this.objects = new Map();
    for (const object of objects) {
      const full = this._complete(object);
      this.objects.set(full.id, full);
    }
    /**
     * The explored samples of each fog map, like the server's `fog_explored`.
     * @type {Map<string, FogMask>}
     */
    this.fogMasks = new Map();
    for (const map of this.objects.values()) {
      if (activeFog(map) && this._revealAround(map)) this._storeFog(map);
    }
    this._refreshFogged();
    /** @type {import("./types.js").ShowcaseData | null} */
    this.currentShowcase = null;
    this.combatRules = new OfflineCombat({ me, objects: this.objects, sources, rollOnSite, seed: combat });
    /** This user's own saved views, kept in memory only. @type {import("./types.js").SavedView[]} */
    this.savedViews = [];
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
      objects: [...this.objects.values()].filter((object) => this._visible(object)).map((object) => structuredClone(object)),
      showcase: this.currentShowcase,
      combat: this.combatRules.snapshot(),
      props: Object.fromEntries(this.props.map((def) => [def.identifier, structuredClone(def)])),
      looks: structuredClone(this.looks),
      saved_views: structuredClone(this.savedViews),
    });
  }

  /**
   * Like the consumer: a fresh snapshot after every change, `error` (code `combat.manual` when
   * dice are rolled by hand) otherwise.
   * @param {import("./types.js").CombatRequest} request
   */
  combat(request) {
    const answer = this.combatRules.handle(request);
    if (answer.error) {
      this._reply({ type: "error", ...answer.error });
      return;
    }
    if (answer.roll) this._reply(answer.roll);
    if (answer.combat !== undefined) this._reply({ type: "combat", combat: answer.combat });
  }

  /**
   * Like the consumer, but with the picker's (cropped) image: there is no whole image offline.
   * @param {import("./types.js").SourceLink | null} props
   */
  showcase(props) {
    /** @type {import("./types.js").ShowcaseData | null} */
    let showcase = null;
    if (props) {
      const foeId = "foe_id" in props ? props.foe_id : null;
      const source = this.sources.find((candidate) => sourceMatches(candidate, props)) || this._worldFoeSource(foeId);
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
   * With `fling` a toss, checked like the consumer does, in its order, all or nothing: the hint,
   * the object, the move, its kind and patch (`protocol.check_fling`), a roll's permission. The
   * server's toss budget (`FLING_LIMIT` per socket) is not mirrored: there is no one else here.
   * A rolling toss draws the value here; the upsert carries `by`, `fling: {ms}` and, for a roll,
   * `die`, like the server's. `fling` is not stored.
   * @param {string} id
   * @param {ObjectPatch} patch
   * @param {Fling} [fling]
   */
  update(id, patch, fling) {
    this.stats.updates += 1;
    const refusal = fling === undefined ? "" : flingRefusal(fling);
    if (refusal) {
      this._reply({ type: "error", message: refusal, id });
      return;
    }
    const object = this.objects.get(id);
    if (!object || (fling !== undefined && !this._visible(object))) {
      this._reply({ type: "error", message: fling === undefined ? "Unknown object" : "unknown object", id });
      return;
    }
    /** @type {UpsertExtras} */
    const extras = this.me.user_id == null ? {} : { by: this.me.user_id };
    if (fling !== undefined) {
      const roll = "roll" in fling;
      const rule = this._tossRefusal(object, patch, roll);
      if (rule) {
        this._reply({ type: "error", message: rule, id });
        return;
      }
      extras.fling = { ms: fling.ms };
      if (roll) {
        const value = 1 + Math.floor(Math.random() * readDie(object.data).sides);
        patch = { ...patch, data: { value } };
        extras.die = { action: "roll", value };
      }
    }
    if (object.kind === GM_INFO_KIND && patch.hidden === false) {
      this._reply({ type: "error", message: "GM info is never shown to players", id });
      return;
    }
    const visibility = this._visibility();
    const before = structuredClone(object);
    const { data, ...rest } = patch;
    Object.assign(object, rest);
    if (data) object.data = { ...object.data, ...data };
    // Like `protocol.die_data`: fewer sides keep the value when the die can show it, else the new
    // highest.
    if (object.kind === "die" && data && "sides" in data) object.data = { ...object.data, ...readDie(object.data) };
    if (object.kind === GM_INFO_KIND) {
      // Like the server (protocol.fixed_box): a square around the anchor, upright.
      const cx = object.x + object.width / 2;
      const cy = object.y + object.height / 2;
      Object.assign(object, { x: cx - GM_INFO_SIZE / 2, y: cy - GM_INFO_SIZE / 2, width: GM_INFO_SIZE, height: GM_INFO_SIZE, rotation: 0 });
      if (data && "text" in data) delete object.html;
    }
    const changed = [object.id];
    // Like the consumer: a battlemap whose box or grid size changed carries its tokens.
    const change = carryChange(before, object);
    if (change) {
      const table = [...this.objects.values()].map((other) => (other.id === object.id ? before : other));
      for (const token of tokensOn(table, before)) {
        // Hidden tokens move with the GM only; locked ones only when the map's box changed.
        if ((token.hidden && !this.me.is_gm) || (keptOnGridChange(token) && !change.box)) continue;
        const { data, ...box } = carriedPatch(token, before, object);
        Object.assign(token, box);
        if (data) token.data = { ...token.data, ...data };
        changed.push(token.id);
      }
    }
    // Fog that became active or a range that grew in cells explores around the player
    // characters on the map (after the carry). A moved PC token explores the way it went, one
    // the GM shows only where it stands; carried tokens explore nothing.
    const fogBefore = activeFog(before);
    const fogAfter = activeFog(object);
    if (fogAfter && (!fogBefore || fogAfter.cells > fogBefore.cells) && this._revealAround(object)) {
      this._storeFog(object);
    }
    const moved = (/** @type {const} */ (["x", "y", "width", "height", "rotation"])).some((key) => before[key] !== object[key]);
    if (moved || before.hidden) {
      const map = this._revealBy(object, before.hidden ? null : { x: before.x + before.width / 2, y: before.y + before.height / 2 });
      if (map) changed.push(map.id);
    }
    this._publish([...changed, ...this._refreshFogged()], visibility, { [object.id]: extras });
    // Players get a fresh snapshot when a combatant's token is hidden or shown.
    if (before.hidden !== object.hidden && this.combatRules.state) {
      this._reply({ type: "combat", combat: this.combatRules.snapshot() });
    }
  }

  /**
   * Like the consumer's `fog.reset` (GM only, map-layer objects only): the map's explored area
   * is cleared and made for its size now, then the player characters' tokens on it explore
   * around them again, also while its fog is off.
   * @param {string} id
   */
  fogReset(id) {
    const map = this.objects.get(id);
    if (!this.me.is_gm || !map || map.layer !== "map") {
      const message = !this.me.is_gm ? "only the game master may do this" : map ? "only battlemaps have fog of war" : "Unknown object";
      this._reply({ type: "error", message, id });
      return;
    }
    const visibility = this._visibility();
    this.fogMasks.delete(id);
    this._revealAround(map);
    this._storeFog(map);
    this._publish([id, ...this._refreshFogged()], visibility);
  }

  /**
   * Like the consumer's `battlemap.remove` (GM only, images and maps): the battlemap goes to the
   * bottom of the objects layer, without its grid, fog settings and explored area. The tokens on
   * it stay where they are, and what its fog hid comes out of it.
   * @param {string} id
   */
  removeBattlemap(id) {
    const map = this.objects.get(id);
    const image = !!map && (map.kind === "image" || map.kind === "map");
    const battlemap = image && (map.layer === "map" || "grid" in map.data || "fog" in map.data || !!map.fog);
    if (!this.me.is_gm || !map || !battlemap) {
      const message = !this.me.is_gm
        ? "only the game master may do this"
        : !map
          ? "Unknown object"
          : image
            ? "this image is no battlemap"
            : "only images can be battlemaps";
      this._reply({ type: "error", message, id });
      return;
    }
    const visibility = this._visibility();
    const others = [...this.objects.values()].filter((other) => other.layer === "objects" && other.id !== id);
    const bottom = Math.min(...others.map((other) => other.z));
    if (others.length && bottom <= map.z) map.z = bottom - 1;
    map.layer = "objects";
    const { grid: _grid, fog: _fog, ...data } = map.data;
    map.data = data;
    // The server sends `fog` only for map-layer objects and explored fog.
    delete map.fog;
    this.fogMasks.delete(id);
    this._publish([id, ...this._refreshFogged()], visibility);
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
   * Nobody else sees rulers offline.
   * @param {{x: number, y: number}} _from
   * @param {{x: number, y: number}} _to
   */
  ruler(_from, _to) {}

  rulerClear() {}

  /**
   * @param {number} _x
   * @param {number} _y
   */
  cursor(_x, _y) {}

  cursorLeave() {}

  /**
   * @param {import("./types.js").Rect} _rect
   * @param {{x: number, y: number}} _center
   */
  pullView(_rect, _center) {
    // Nobody else is at this table: nothing to pull.
    return false;
  }

  /**
   * Like the consumer's `object.convert` (GM only, all or nothing): notes become GM info or GM
   * info notes, keeping their ids (`objects/convert.js`, the server's rules). A player who saw a
   * converted note loses it. Resolves with the ids after their upserts, none when refused.
   * @param {string[]} ids
   * @param {"gminfo" | "note"} to
   * @returns {Promise<string[]>}
   */
  async convert(ids, to) {
    const objects = ids.map((id) => this.objects.get(id));
    const refusal = !this.me.is_gm
      ? "only the game master may do this"
      : !ids.length || ids.length > MAX_CONVERT || new Set(ids).size !== ids.length || !objects.every(Boolean)
        ? "unknown object"
        : objects.map((object) => convertRefusal(/** @type {ObjectData} */ (object), to)).find(Boolean);
    if (refusal) {
      this._reply({ type: "error", message: refusal });
      return [];
    }
    const visibility = this._visibility();
    for (const object of /** @type {ObjectData[]} */ (objects)) this.objects.set(object.id, converted(object, to));
    this._publish([...ids, ...this._refreshFogged()], visibility);
    await new Promise((resolve) => window.setTimeout(resolve, 0));
    return ids;
  }

  /**
   * Like the consumer's `object.create`; resolves with the new id after its upsert (null when
   * refused).
   * @param {ObjectKind} kind
   * @param {Record<string, any>} props
   * @returns {Promise<string | null>}
   */
  async create(kind, props) {
    const id = this._create(kind, props);
    await new Promise((resolve) => window.setTimeout(resolve, 0));
    return id;
  }

  /**
   * @param {ObjectKind} kind
   * @param {Record<string, any>} props
   * @returns {string | null} the new object's id
   */
  _create(kind, props) {
    if (kind === "token") return this._createToken(props);
    if (kind === "prop") return this._createProp(props);
    if (kind === GM_INFO_KIND) return this._createGmInfo(props);
    if (kind === "die") props = this._dieProps(props);
    /** @type {Record<string, any>} */
    let extra = {};
    const permissions = readPermissions(this.table.player_permissions);
    // Like the server: everyone at the table places markers, whatever the permissions say.
    if (kind !== "marker" && !this.me.is_gm && !permissions.edit_all && !playerMay(permissions, kind, "create")) {
      this._reply({ type: "error", message: "only the game master may do this" });
      return null;
    }
    if (kind === "measure") extra = { layer: "objects" };
    // A marker is its creator's (`may_edit_marker`), shown in their colour.
    if (kind === "marker") extra = { created_by_id: this.me.user_id };
    if (!this.me.is_gm) {
      // Like the server: what a player creates (measures; notes and paths if the GM allows, or
      // any kind while players edit everything) is visible and theirs.
      const z = Math.max(0, ...[...this.objects.values()].map((other) => other.z)) + 1;
      extra = { ...extra, hidden: false, locked: false, controlled_by: kind === "marker" ? [] : [this.me.user_id], z };
    }
    const object = this._complete({ ...props, ...extra, kind });
    this._insert(object);
    return object.id;
  }

  /**
   * Like the server's `die_patch`: complete data (the creator's dice skin), the box centred on
   * x/y, 64 px unless the request names a size.
   * @param {Record<string, any>} props
   */
  _dieProps(props) {
    const width = Number(props.width ?? props.height) || DIE_SIZE;
    const height = Number(props.height) || width;
    const asked = props.data || {};
    const data = readDie({ skin: this._dieSkin(), ...asked });
    return {
      ...props,
      layer: "objects",
      x: (Number(props.x) || 0) - width / 2,
      y: (Number(props.y) || 0) - height / 2,
      width,
      height,
      data: { ...data, value: Number.isInteger(asked.value) ? data.value : data.sides },
    };
  }

  /** The skin of a die the user places without naming one; the sandbox takes the visitor's. */
  _dieSkin() {
    return "light";
  }

  /**
   * Like the consumer's `die.set` and `die.roll`: the GM any die, a player the unlocked ones they
   * control (or every one while players edit everything) while the value switch is on. A roll
   * draws the value here. Everyone (here: this client) gets the upsert with the action.
   * @param {string} id
   * @param {"set" | "roll"} action
   * @param {number} [value]
   */
  die(id, action, value) {
    const object = this.objects.get(id);
    if (!object || object.kind !== "die" || !this._visible(object)) {
      this._reply({ type: "error", message: "unknown object", id });
      return true;
    }
    const refusal = this._dieRefusal(object);
    if (refusal) {
      this._reply({ type: "error", message: refusal, id });
      return true;
    }
    const { sides } = readDie(object.data);
    const shown = action === "roll" ? 1 + Math.floor(Math.random() * sides) : Number(value);
    if (!Number.isInteger(shown) || shown < 1 || shown > sides) {
      this._reply({ type: "error", message: `a d${sides} shows a whole number from 1 to ${sides}`, id });
      return true;
    }
    object.data = { ...object.data, value: shown };
    this._reply({ type: "object.upserted", object: structuredClone(object), by: this.me.user_id ?? undefined, die: { action, value: shown } });
    return true;
  }

  /**
   * Why this user may not set or roll the die `object`, "" when they may
   * (`TableConsumer.check_die_change`): the GM any; a player an unlocked one they control while
   * the value switch is on, or, while players edit everything, every unlocked one whatever the
   * switch says.
   * @param {ObjectData} object
   */
  _dieRefusal(object) {
    if (this.me.is_gm) return "";
    const permissions = readPermissions(this.table.player_permissions);
    if (object.locked) return "This die is locked.";
    if (!permissions.edit_all && !object.controlled_by.includes(/** @type {number} */ (this.me.user_id))) {
      return "Only the game master and whoever controls a die may set or roll it.";
    }
    if (!permissions.edit_all && !playerMay(permissions, "die", "value")) return "Players may not set or roll a die.";
    return "";
  }

  /**
   * Why the visible `object` may not be tossed with `patch`, "" when it may: the move
   * (`check_player_may_move`: the GM any, a player the unlocked ones they control or, with
   * `edit_all`, every unlocked one), then `protocol.check_fling`, then a roll's permission.
   * @param {ObjectData} object
   * @param {any} patch
   * @param {boolean} roll
   */
  _tossRefusal(object, patch, roll) {
    const permissions = readPermissions(this.table.player_permissions);
    const controls = object.controlled_by.includes(/** @type {number} */ (this.me.user_id));
    if (!this.me.is_gm && (object.locked || (!controls && !permissions.edit_all))) return "not allowed to move this object";
    if (!FLING_KINDS.includes(object.kind)) return "only dice and 3D objects can be tossed";
    const keys = patch && typeof patch === "object" && !Array.isArray(patch) ? Object.keys(patch) : [];
    if (!keys.length || keys.some((key) => !FLING_FIELDS.includes(key))) return "a toss changes only x, y and rotation";
    if (roll && object.kind !== "die") return "only dice can be set or rolled";
    return roll ? this._dieRefusal(object) : "";
  }

  /**
   * Like the consumer (`saved_views.replace_saved_views`): the whole list, cleaned, back as
   * `saved_views.updated`.
   * @param {import("./types.js").SavedView[]} views
   */
  setSavedViews(views) {
    const cleaned = readSavedViews(views);
    if (!cleaned) {
      this._reply({ type: "error", message: "invalid saved views" });
      return;
    }
    this.savedViews = cleaned;
    this._reply({ type: "saved_views.updated", saved_views: structuredClone(cleaned) });
  }

  /**
   * Like the consumer: validated, merged and sent to everyone as `table.updated`.
   * @param {import("./types.js").TablePatch} patch
   */
  updateTable(patch) {
    const table = { ...this.table };
    if (typeof patch.name === "string" && patch.name.trim()) table.name = patch.name.trim().slice(0, 80);
    if (typeof patch.background_color === "string" && /^#[0-9a-f]{6}$/i.test(patch.background_color)) {
      table.background_color = patch.background_color;
    }
    if (patch.pattern) table.pattern = mergePattern(table.pattern, patch.pattern);
    if (patch.grid_defaults) table.grid_defaults = readGridDefaults({ ...table.grid_defaults, ...patch.grid_defaults });
    if (patch.effect) table.effect = readEffect({ ...table.effect, ...patch.effect });
    if (patch.player_permissions) {
      const current = readPermissions(table.player_permissions);
      /** @type {Record<string, any>} */
      const merged = { ...current };
      for (const [key, value] of Object.entries(patch.player_permissions)) {
        merged[key] = value && typeof value === "object" ? { ...merged[key], ...value } : value;
      }
      table.player_permissions = readPermissions(merged);
    }
    if (patch.start_view === null) table.start_view = null;
    else if (patch.start_view) {
      const { x, y, scale } = patch.start_view;
      if ([x, y, scale].every(Number.isFinite) && scale >= 0.1 && scale <= 6) table.start_view = { x, y, scale };
    }
    this.table = table;
    this._reply({ type: "table.updated", table: structuredClone(table) });
  }

  /**
   * The cloth image as an object URL, or none.
   * @param {File | null} file
   * @returns {Promise<TableInfo>}
   */
  async setCloth(file) {
    if (file && !file.type.startsWith("image/")) throw new Error(t("upload.unsupported", { type: file.type || "?" }));
    this.table = { ...this.table, cloth_image_url: file ? URL.createObjectURL(file) : null };
    this._reply({ type: "table.updated", table: structuredClone(this.table) });
    return structuredClone(this.table);
  }

  /**
   * Like the consumer's `object.duplicate`: the copies keep their offsets around the sources'
   * bounding box centre, which moves to x/y, and go on top in the sources' order. File objects
   * share the object URL (there is no storage to copy). A player copies the visible, unlocked
   * measures they control (any visible, unlocked object while players edit everything), and
   * controls the copies.
   * @param {string[]} ids
   * @param {number} x
   * @param {number} y
   * @returns {Promise<string[]>}
   */
  async duplicate(ids, x, y) {
    const sources = ids.map((id) => this.objects.get(id));
    const permissions = readPermissions(this.table.player_permissions);
    const editsAll = permissions.edit_all;
    // Like the server: a player copies the measures they control, and those of a kind they may
    // create (notes, paths, dice).
    const allowed = (/** @type {ObjectData | undefined} */ object) =>
      !!object &&
      (this.me.is_gm ||
        (!object.hidden &&
          !object.locked &&
          (editsAll ||
            ((object.kind === "measure" || playerMay(permissions, object.kind, "create")) &&
              this.me.user_id !== null &&
              object.controlled_by.includes(this.me.user_id)))));
    if (!ids.length || ids.length > 50 || !sources.every(allowed)) {
      this._reply({ type: "error", message: "not allowed to copy these objects" });
      return [];
    }
    const objects = /** @type {ObjectData[]} */ (sources);
    const left = Math.min(...objects.map((object) => object.x));
    const top = Math.min(...objects.map((object) => object.y));
    const right = Math.max(...objects.map((object) => object.x + object.width));
    const bottom = Math.max(...objects.map((object) => object.y + object.height));
    const dx = x - (left + right) / 2;
    const dy = y - (top + bottom) / 2;
    const maxZ = Math.max(0, ...[...this.objects.values()].map((other) => other.z));
    const byZ = [...objects].sort((a, b) => a.z - b.z);
    const copies = objects.map((source) => {
      // A copied map starts unexplored.
      const { id: _id, fog: _fog, ...rest } = structuredClone(source);
      return this._complete({
        ...rest,
        x: source.x + dx,
        y: source.y + dy,
        z: maxZ + 1 + byZ.indexOf(source),
        ...(this.me.is_gm ? {} : { controlled_by: [this.me.user_id ?? 0] }),
      });
    });
    for (const copy of copies) this._insert(copy, false);
    const request = "offline";
    this._reply({ type: "object.duplicated", request, ids: copies.map((copy) => copy.id) });
    // Answered after the copies' upserts, like the server.
    await new Promise((resolve) => window.setTimeout(resolve, 0));
    return copies.map((copy) => copy.id);
  }

  /** @param {string} id */
  delete(id) {
    const visibility = this._visibility();
    this.objects.delete(id);
    this.fogMasks.delete(id);
    this._reply({ type: "object.deleted", id });
    this._publish(this._refreshFogged(), visibility);
    if (this.combatRules.dropToken(id)) this._reply({ type: "combat", combat: this.combatRules.snapshot() });
  }

  /**
   * Images, audio and video become objects backed by an object URL; other files are rejected
   * like on the server. A given name is the object's; nothing is kept (there is no plot).
   * @param {File} file
   * @param {number} x
   * @param {number} y
   * @param {import("./types.js").UploadOptions} [options]
   * @returns {Promise<{object: ObjectData}>}
   */
  async upload(file, x, y, { name = "" } = {}) {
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
      name: name.trim() || file.name,
      url,
      x: Math.round(x - w / 2),
      y: Math.round(y - h / 2),
      width: w,
      height: h,
      data: kind === "image" ? {} : { playback: { playing: false, loop: false, volume: 0.8, position: 0, updated_at: 0 } },
    });
    this._insert(object);
    return { object: structuredClone(object) };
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
  async addFromPlot({ x, y, element, what, id, hidden }) {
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
      const name = item ? item.name : entry.name;
      // An element's GM notes become GM info, like on the server (plot_items.create_gminfo).
      props =
        what === "gm_notes"
          ? { kind: GM_INFO_KIND, name, hidden: true, width: GM_INFO_SIZE, height: GM_INFO_SIZE, data: { text, icon: "info", section: false } }
          : { kind: "note", name, width: 320, height: 240, data: { text } };
    }
    const width = /** @type {number} */ (props.width);
    const height = /** @type {number} */ (props.height);
    const object = this._complete({
      ...props,
      hidden: !!(hidden || props.hidden),
      x: Math.round(x - width / 2),
      y: Math.round(y - height / 2),
    });
    this._insert(object);
    return structuredClone(object);
  }

  /**
   * The demo wiki's pages whose name contains the query, like the server's `table:world`.
   * @param {string} query
   * @returns {Promise<import("./types.js").WorldListing>}
   */
  async fetchWorld(query) {
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    if (!this.wiki) return { world: null, pages: [], more: false };
    const needle = query.trim().toLowerCase();
    const pages = this.wiki.pages
      .filter((page) => page.name.toLowerCase().includes(needle))
      .map(({ text, ...page }) => ({ ...page, has_text: !!text }));
    return { world: { name: this.wiki.name }, pages: pages.slice(0, WIKI_RESULTS), more: pages.length > WIKI_RESULTS };
  }

  /**
   * A wiki page's image or text as an image or note object centred on x/y, like the server.
   * @param {import("./types.js").WorldAddRequest} request
   * @returns {Promise<ObjectData>}
   */
  async addFromWorld({ x, y, page, what, hidden }) {
    const entry = this.wiki?.pages.find((candidate) => candidate.id === page);
    /** @type {Partial<ObjectData>} */
    let props;
    if (what === "image" && entry?.image_url) {
      const size = await imageSize(entry.image_url);
      const scale = Math.min(1, MAX_IMAGE_SIDE / Math.max(size.width, size.height, 1));
      props = { kind: "image", name: entry.name, url: entry.image_url, width: Math.round(size.width * scale), height: Math.round(size.height * scale) };
    } else if (what === "text" && entry?.text) {
      props = { kind: "note", name: entry.name, width: 360, height: 240, data: { text: entry.text } };
    } else {
      throw new Error("Not found");
    }
    const width = /** @type {number} */ (props.width);
    const height = /** @type {number} */ (props.height);
    const object = this._complete({
      ...props,
      hidden: !!(hidden || props.hidden),
      x: Math.round(x - width / 2),
      y: Math.round(y - height / 2),
    });
    this._insert(object);
    return structuredClone(object);
  }

  /**
   * A scene's foe as `count` tokens, like the server's `table:plot_foe_add`: each with the foe's
   * full health, numbered when there are several, the first in the cell at x/y and the others
   * on the cells around it nearest first, where no other token lies (GM only).
   * @param {import("./types.js").SceneFoeRequest} request
   * @returns {Promise<ObjectData[]>}
   */
  async addSceneFoe({ x, y, element, foe, count, hidden }) {
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    if (!this.me.is_gm) throw new Error("only the game master may do this");
    const entry = this.plot?.elements.find((candidate) => candidate.id === element)?.foes?.find((candidate) => candidate.id === foe);
    if (!entry) throw new Error(t("adventure.notFound"));
    if (!Number.isInteger(count) || count < 1 || count > MAX_SCENE_FOES) {
      throw new Error(t("adventure.countRange", { max: MAX_SCENE_FOES }));
    }
    const size = battlemapAt(this.objects.values(), x, y)?.grid.size ?? 100;
    /** @type {TokenSource} */
    const source = {
      kind: "plot_foe",
      id: entry.id,
      name: entry.name,
      image_url: entry.image_url,
      owner_user_id: null,
      health: { value: entry.health, max: entry.health },
    };
    const taken = [...this.objects.values()].filter((object) => object.layer === "tokens");
    const names = sceneFoeNames(
      entry.name,
      count,
      [...this.objects.values()].filter((object) => object.kind === "token" && object.foe_id === entry.id).map((object) => object.name || ""),
    );
    const made = [];
    for (const spot of freeSpots(taken, x, y, size, count)) {
      const object = this._tokenObject(source, spot.x, spot.y);
      object.name = names[made.length];
      object.hidden = !!hidden;
      taken.push(object);
      made.push(object);
    }
    for (const object of made) this._insert(object);
    return structuredClone(made);
  }

  /**
   * The demo world's foes whose name contains the query, with the role and tier asked for, like
   * the server's `table:world_foes`.
   * @param {string} query
   * @param {import("./types.js").FoeFilters} [filters]
   * @returns {Promise<import("./types.js").WorldFoeListing>}
   */
  async fetchWorldFoes(query, { role, tier } = {}) {
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    const needle = query.trim().toLowerCase();
    const foes = this.worldFoes.filter(
      (foe) => foe.name.toLowerCase().includes(needle) && (!role || foe.role === role) && (!tier || foe.tier === tier),
    );
    return { foes: structuredClone(foes.slice(0, WORLD_FOE_RESULTS)), truncated: foes.length > WORLD_FOE_RESULTS };
  }

  /** The campaign's props, like the server's `table:props`. */
  async fetchProps() {
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    return structuredClone(this.props);
  }

  /**
   * Like the server: an available prop, square, `size` metres on the grid under the drop point
   * (feet converted, at least 24 px; 64 px off the maps), centred on it.
   * @param {Record<string, any>} props
   * @returns {string | null}
   */
  _createProp(props) {
    const def = this.props.find((candidate) => candidate.identifier === props.data?.prop);
    if (!def || !(this.me.is_gm || readPermissions(this.table.player_permissions).edit_all)) {
      this._reply({ type: "error", message: def ? "only the game master may do this" : "unknown prop" });
      return null;
    }
    const x = Number(props.x) || 0;
    const y = Number(props.y) || 0;
    const grid = battlemapAt(this.objects.values(), x, y)?.grid;
    const metres = grid?.unit === "ft" ? def.size / 0.3048 : def.size;
    const size = grid ? Math.max(24, Math.round((metres / grid.amount) * grid.size * 100) / 100) : 64;
    const object = this._complete({
      kind: "prop",
      name: def.name,
      layer: "objects",
      x: x - size / 2,
      y: y - size / 2,
      width: size,
      height: size,
      data: { prop: def.identifier },
    });
    this._insert(object);
    return object.id;
  }

  /** @returns {Promise<TokenSource[]>} */
  async fetchSources() {
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    return structuredClone(this.sources);
  }

  /**
   * Like the server: name, image and health from the source, one grid cell of the map under the
   * drop point (else 100), centred on it; PCs and their pets are controlled by their owner.
   * @param {Record<string, any>} props
   * @returns {string | null}
   */
  _createToken(props) {
    const source = this.sources.find((candidate) => sourceMatches(candidate, props)) || this._worldFoeSource(props.foe_id);
    if (!source) {
      this._reply({ type: "error", message: "Unknown token source" });
      return null;
    }
    const object = this._tokenObject(source, Number(props.x) || 0, Number(props.y) || 0);
    this._insert(object);
    return object.id;
  }

  /**
   * A new token of a source, centred on x/y, one grid cell of the map there (else 100) large.
   * @param {TokenSource} source
   * @param {number} x
   * @param {number} y
   * @returns {ObjectData}
   */
  _tokenObject(source, x, y) {
    // A vehicle spans `source.cells` cells across and `source.cells_down` down (sources.vehicle_footprint).
    const vehicle = source.kind === "vehicle";
    const cell = battlemapAt(this.objects.values(), x, y)?.grid.size ?? 100;
    const width = cell * (vehicle ? source.cells ?? 1 : 1);
    const height = cell * (vehicle ? source.cells_down ?? source.cells ?? 1 : 1);
    return this._complete({
      kind: "token",
      name: source.name,
      url: source.image_url,
      layer: "tokens",
      x: x - width / 2,
      y: y - height / 2,
      width,
      height,
      character_id: source.kind === "character" || source.kind === "npc" ? source.id : null,
      foe_id: source.kind === "plot_foe" || source.kind === "world_foe" ? source.id : null,
      character_foe_id: source.kind === "pet" ? source.id : null,
      character_vehicle_id: source.kind === "vehicle" ? source.id : null,
      // Offline the pet's or vehicle's owner is unknown: it opens no sheet (the harness has none anyway).
      owner_character_id: null,
      controlled_by:
        (source.kind === "character" || source.kind === "pet" || source.kind === "vehicle") && source.owner_user_id
          ? [source.owner_user_id]
          : [],
      data: {
        border: { ...DEFAULT_BORDER },
        shape: source.kind === "vehicle" ? "square" : "round",
        ...(source.health ? { health: { ...source.health } } : {}),
      },
    });
  }

  /**
   * A world foe as a token source, so it is placed like a plot foe.
   * @param {unknown} foeId
   * @returns {TokenSource | undefined}
   */
  _worldFoeSource(foeId) {
    const foe = this.worldFoes.find((candidate) => candidate.id === foeId);
    if (!foe) return undefined;
    const health = { value: foe.health, max: foe.health };
    return { kind: "world_foe", id: foe.id, name: foe.name, image_url: foe.image_url, owner_user_id: null, health };
  }

  /**
   * Add a new object like the server: a player character's token explores around it, a map
   * with fog on explores around the tokens on it, and players get it only outside unexplored
   * fog. Copies (`reveal` false) explore nothing, like the consumer's `object.duplicate`.
   * @param {ObjectData} object
   * @param {boolean} [reveal]
   */
  _insert(object, reveal = true) {
    const visibility = this._visibility();
    this.objects.set(object.id, object);
    const ids = [object.id];
    if (reveal && activeFog(object) && this._revealAround(object)) this._storeFog(object);
    const map = reveal ? this._revealBy(object, null) : null;
    if (map) ids.push(map.id);
    this._publish([...ids, ...this._refreshFogged()], visibility);
  }

  /**
   * Whether this client receives an object: players get no hidden or fogged ones, and no GM info.
   * A preview's state carries everything, like the GM's.
   */
  _visible(/** @type {ObjectData} */ object) {
    return this.me.is_gm || this.me.role === "preview" || (!object.hidden && !object.fogged && object.kind !== GM_INFO_KIND);
  }

  /**
   * Like the consumer's GM info: the GM's alone, always hidden, a fixed square centred on x/y.
   * @param {Record<string, any>} props
   */
  _createGmInfo(props) {
    if (!this.me.is_gm) {
      this._reply({ type: "error", message: "only the game master may do this" });
      return null;
    }
    const object = this._complete({
      name: typeof props.name === "string" ? props.name : "",
      kind: GM_INFO_KIND,
      x: (props.x ?? 0) - GM_INFO_SIZE / 2,
      y: (props.y ?? 0) - GM_INFO_SIZE / 2,
      width: GM_INFO_SIZE,
      height: GM_INFO_SIZE,
      hidden: true,
      locked: !!props.locked,
      data: { text: "", icon: "info", section: false, ...(props.data || {}) },
    });
    this._insert(object);
    return object.id;
  }

  /** Who sees what before a change, for `_publish`. */
  _visibility() {
    return new Map([...this.objects.values()].map((object) => [object.id, this._visible(object)]));
  }

  /**
   * Send changed objects like the server's broadcasts: an upsert while this client may see one,
   * a deletion when it just went out of sight (into the fog). Each id once, in order.
   * @param {string[]} ids
   * @param {Map<string, boolean>} visibility  from before the change
   * @param {Record<string, UpsertExtras>} [extras]  what an object's upsert carries besides it
   *   (the updated object's `by`, a toss's `fling` and `die`); a deletion carries none
   */
  _publish(ids, visibility, extras = {}) {
    for (const id of new Set(ids)) {
      const object = this.objects.get(id);
      if (!object) continue;
      if (this._visible(object)) this._reply({ type: "object.upserted", object: structuredClone(object), ...extras[id] });
      else if (visibility.get(id)) this._reply({ type: "object.deleted", id });
    }
  }

  /**
   * A fog map's explored mask, made on first use.
   * @param {ObjectData} map
   * @returns {FogMask}
   */
  _mask(map) {
    let mask = this.fogMasks.get(map.id);
    if (!mask) {
      mask = emptyMask(maskSize(map.width, map.height));
      this.fogMasks.set(map.id, mask);
    }
    return mask;
  }

  /**
   * Put a map's explored area into its `fog` (null while nothing is explored).
   * @param {ObjectData} map
   */
  _storeFog(map) {
    const mask = this.fogMasks.get(map.id);
    map.fog = mask?.bits.some((byte) => byte !== 0) ? encodeMask(mask) : null;
  }

  /**
   * A character token explores the fog map under its centre: the capsule from `from` (where its
   * centre was, if that is on the same map) to its centre, as wide as the map's range plus half
   * the token.
   * @param {ObjectData} token
   * @param {{x: number, y: number} | null} from
   * @returns {ObjectData | null} the map, when more of it is explored now
   */
  _revealBy(token, from) {
    if (!revealsFog(token, this.isPc)) return null;
    const objects = [...this.objects.values()];
    const skip = (/** @type {ObjectData} */ other) => other.id === token.id;
    const centre = { x: token.x + token.width / 2, y: token.y + token.height / 2 };
    const map = battlemapAt(objects, centre.x, centre.y, skip)?.map;
    const active = map && activeFog(map);
    if (!map || !active) return null;
    const start = from && battlemapAt(objects, from.x, from.y, skip)?.map.id === map.id ? from : centre;
    const a = toLocal(map, start.x, start.y);
    const b = toLocal(map, centre.x, centre.y);
    if (!revealCapsule(this._mask(map), map.width, map.height, a, b, active.rangePx + token.width / 2)) return null;
    this._storeFog(map);
    return map;
  }

  /**
   * Explore around every visible player character's token on a battlemap (fog switched on, a
   * longer range, a reset), like `fog.reveal_present`. It doesn't ask whether fog is on.
   * @param {ObjectData} map
   * @returns {boolean} whether more of it is explored now
   */
  _revealAround(map) {
    const rangePx = revealRangePx(map);
    if (rangePx === null) return false;
    const objects = [...this.objects.values()];
    let changed = false;
    for (const token of objects) {
      if (!revealsFog(token, this.isPc)) continue;
      const x = token.x + token.width / 2;
      const y = token.y + token.height / 2;
      if (battlemapAt(objects, x, y)?.map.id !== map.id) continue;
      const centre = toLocal(map, x, y);
      changed = revealCapsule(this._mask(map), map.width, map.height, centre, centre, rangePx + token.width / 2) || changed;
    }
    return changed;
  }

  /**
   * Work out `fogged` for every object again.
   * @returns {string[]} the objects whose `fogged` changed
   */
  _refreshFogged() {
    const objects = [...this.objects.values()];
    /** @type {string[]} */
    const changed = [];
    for (const object of objects) {
      const fogged = isFogged(objects, object, (id) => this.fogMasks.get(id), this.isPc);
      if (fogged !== !!object.fogged) changed.push(object.id);
      object.fogged = fogged;
    }
    return changed;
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
      foe_id: null,
      character_foe_id: null,
      character_vehicle_id: null,
      owner_character_id: null,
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

/**
 * Whether a token source is the one a create or showcase message names.
 * @param {TokenSource} source
 * @param {Record<string, any>} link
 */
function sourceMatches(source, link) {
  if (link.character_foe_id != null) return source.kind === "pet" && source.id === link.character_foe_id;
  if (link.character_vehicle_id != null) return source.kind === "vehicle" && source.id === link.character_vehicle_id;
  if (link.foe_id != null) return source.kind === "plot_foe" && source.id === link.foe_id;
  return (source.kind === "character" || source.kind === "npc") && source.id === link.character_id;
}

/**
 * A pattern change merged over the current pattern, invalid values dropped (like
 * `table_settings.clean_pattern`, which refuses them instead).
 * @param {import("./clothPatterns.js").PatternSettings | undefined} current
 * @param {Partial<import("./clothPatterns.js").PatternSettings>} patch
 */
function mergePattern(current, patch) {
  const pattern = readPattern(current);
  if (typeof patch.enabled === "boolean") pattern.enabled = patch.enabled;
  if (typeof patch.key === "string" && (Object.hasOwn(PATTERNS, patch.key) || patch.key === IMAGE_PATTERN)) pattern.key = patch.key;
  if (patch.color === null || (typeof patch.color === "string" && /^#[0-9a-f]{6}$/i.test(patch.color))) pattern.color = patch.color;
  if (typeof patch.opacity === "number" && patch.opacity >= 0 && patch.opacity <= 1) pattern.opacity = patch.opacity;
  if (typeof patch.scale === "number" && patch.scale >= 0.25 && patch.scale <= 4) pattern.scale = patch.scale;
  return pattern;
}

/**
 * Why a toss's hint is refused, "" when it is valid (`protocol.clean_fling`): an object with a
 * whole `ms` from 0 to `FLING_MAX_MS` and, at most, `roll: true`.
 * @param {any} fling
 */
function flingRefusal(fling) {
  const keys = fling && typeof fling === "object" && !Array.isArray(fling) ? Object.keys(fling) : [];
  if (!keys.length || keys.some((key) => key !== "ms" && key !== "roll")) return "fling must be an object with ms and optionally roll";
  if (!Number.isInteger(fling.ms) || fling.ms < 0 || fling.ms > FLING_MAX_MS) {
    return `fling ms must be a whole number from 0 to ${FLING_MAX_MS}`;
  }
  if ("roll" in fling && fling.roll !== true) return "fling roll may only be true";
  return "";
}

/**
 * The names of `count` new tokens of a foe named `name`, next to the names `taken` by that foe's
 * tokens already on the table, like the server's `plot_items.scene_foe_names`: the new tokens go
 * on from the highest number ("Ghoul 1" to "Ghoul 3" there, three more are "Ghoul 4" to "Ghoul 6").
 * One token alone keeps the plain name unless a token of the foe has it or a number already. A
 * name too long for its number is cut to make room for it.
 * @param {string} name
 * @param {number} count
 * @param {string[]} taken
 * @returns {string[]}
 */
export function sceneFoeNames(name, count, taken) {
  let highest = 0;
  let plain = false;
  for (const other of taken) {
    if (other === name) {
      plain = true;
      continue;
    }
    const match = /^(.+) ([0-9]+)$/.exec(other);
    // A name cut for its number is the start of `name`, as long as a name can be.
    if (match && (match[1] === name || (other.length === TOKEN_NAME_MAX && name.startsWith(match[1])))) {
      highest = Math.max(highest, Number(match[2]));
    }
  }
  if (count === 1 && !plain && !highest) return [name];
  return Array.from({ length: count }, (_, index) => {
    const suffix = ` ${highest + index + 1}`;
    return `${name.slice(0, TOKEN_NAME_MAX - suffix.length)}${suffix}`;
  });
}

/**
 * Where `count` tokens of `size` go around x/y, like `placement.free_positions`: the cell at x/y
 * first, then the cells of a lattice through it, one token apart, nearest first, skipping those
 * an existing token overlaps. Gives fewer spots only when the rings run out.
 * @param {{x: number, y: number, width: number, height: number}[]} taken
 * @param {number} x
 * @param {number} y
 * @param {number} size
 * @param {number} count
 * @returns {{x: number, y: number}[]}
 */
export function freeSpots(taken, x, y, size, count) {
  const boxes = taken.map((box) => ({ ...box }));
  /** @type {{x: number, y: number}[]} */
  const spots = [];
  const overlaps = (/** @type {number} */ cx, /** @type {number} */ cy) =>
    boxes.some((box) => cx - size / 2 < box.x + box.width && box.x < cx + size / 2 && cy - size / 2 < box.y + box.height && box.y < cy + size / 2);
  for (let ring = 0; ring <= 12 && spots.length < count; ring++) {
    /** @type {{x: number, y: number, d: number}[]} */
    const cells = [];
    for (let i = -ring; i <= ring; i++) {
      for (let j = -ring; j <= ring; j++) {
        if (Math.max(Math.abs(i), Math.abs(j)) !== ring) continue;
        cells.push({ x: x + i * size, y: y + j * size, d: i * i + j * j });
      }
    }
    cells.sort((a, b) => a.d - b.d || a.y - b.y || a.x - b.x);
    for (const cell of cells) {
      if (spots.length >= count) break;
      if (overlaps(cell.x, cell.y)) continue;
      spots.push({ x: cell.x, y: cell.y });
      boxes.push({ x: cell.x - size / 2, y: cell.y - size / 2, width: size, height: size });
    }
  }
  return spots;
}
