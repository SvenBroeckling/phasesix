// @ts-check
import { Emitter } from "./Emitter.js";
import { allowedLook, playerMay, readPermissions } from "./permissions.js";

/** @typedef {import("./types.js").Me} Me */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./permissions.js").PlayerPermissions} PlayerPermissions */
/** @typedef {"gm" | "player" | "viewer" | "preview" | "denied"} Role */
/** @typedef {{kind: string, data: ObjectData}} AccessObject  a `TableObject`, or its plain row */

/** The roles a page or state can name that the user's `is_gm` does not decide. */
const PAGE_ROLES = new Set(["viewer", "preview", "denied"]);

/**
 * What the local user sees and may do on this table: the one place the client asks. The server
 * checks everything again; this only keeps the client from offering what would be refused.
 *
 * Two questions are kept apart:
 * - **seeing** (`seesHidden`, `sees`): whether GM content shows (hidden and fogged objects with
 *   their hidden look, fog of war half transparent, GM info);
 * - **doing** (`readOnly`, `mayManage`, `mayEdit` and the other `may…` questions).
 *
 * | role | sees hidden | changes |
 * |---|---|---|
 * | `gm` | yes | everything |
 * | `gm`, locked | yes | nothing |
 * | anyone, outdated | as before | nothing |
 * | `preview` | yes; no while sealed | nothing |
 * | `player` | no | what they control, as the table's player permissions say |
 * | `viewer` | no | nothing |
 * | `denied` | no | nothing |
 *
 * The role comes from the page (`role`: "viewer", "preview" and "denied" decide on their own) and
 * from the state's `me` (`is_gm`, or its `role`). `setLocked(true)` makes any role read-only until
 * `setLocked(false)`. While `readOnly`, every press on the table pans and nothing selects, as for
 * a viewer. `setSealed(true)` holds the GM content back from who would see it, until
 * `setSealed(false)`: a preview before its visitor asks for spoilers. `setOutdated()` makes any
 * role read-only for good: the server speaks another protocol version and takes nothing from this
 * page until it has reloaded (`protocolVersion.js`).
 *
 * `change` is emitted whenever an answer may differ (role, user, lock, seal, player permissions):
 * every gate applies itself again then, so nothing needs a reload.
 *
 * @extends {Emitter<{change: Access}>}
 */
export class Access extends Emitter {
  /**
   * @param {{role?: string | null, me?: Me, permissions?: unknown, locked?: boolean,
   *   characters?: number[]}} [options]  `role`: the page config's; `me` and `permissions`
   *   (`table.player_permissions`) arrive with the state; `characters`: the ids of the user's own
   *   characters, whose sheets and pets they may open
   */
  constructor({ role = null, me = { user_id: null, is_gm: false }, permissions = null, locked = false, characters = [] } = {}) {
    super();
    /** The page config's role; "viewer", "preview" and "denied" hold whatever the state says. */
    this.pageRole = role;
    /** The state's `me`, kept by reference (the store's `me` is this one). @type {Me} */
    this.me = me;
    /** What players may create and change (`table.player_permissions`). @type {PlayerPermissions} */
    this.permissions = readPermissions(permissions);
    this.characters = characters;
    this._locked = locked;
    this._sealed = false;
    this._outdated = false;
    this._signature = this._sign();
  }

  // ---- State ----

  /**
   * A new state's `me` and the table's player permissions (each left alone when undefined).
   * @param {{me?: Me, permissions?: unknown}} state
   */
  update({ me, permissions }) {
    if (me !== undefined) this.me = me;
    if (permissions !== undefined) this.permissions = readPermissions(permissions);
    this._changed();
  }

  /** Whether everything is locked for this user until `setLocked(false)`. */
  get locked() {
    return this._locked;
  }

  /**
   * Lock or unlock the table for this user, at once and without a reload.
   * @param {boolean} locked
   */
  setLocked(locked) {
    this._locked = !!locked;
    this._changed();
  }

  /**
   * The server speaks another protocol version than this page: nothing can be changed any more,
   * whatever the role, until the page has reloaded. There is no way back but that reload.
   */
  setOutdated() {
    this._outdated = true;
    this._changed();
  }

  /** Whether the GM content is held back from a role that would see it (`seesHidden`). */
  get sealed() {
    return this._sealed;
  }

  /**
   * Seal or open the GM content for this user, at once: the preview's spoiler switch.
   * @param {boolean} sealed
   */
  setSealed(sealed) {
    this._sealed = !!sealed;
    this._changed();
  }

  /** The user may not see this table (any more): nothing is left to do. */
  deny() {
    this.pageRole = "denied";
    this._changed();
  }

  /** Emit `change` if any answer may differ from the last time. */
  _changed() {
    const signature = this._sign();
    if (signature === this._signature) return;
    this._signature = signature;
    this.emit("change", this);
  }

  _sign() {
    return JSON.stringify([this.role, this.userId, this._locked, this._sealed, this._outdated, this.permissions]);
  }

  // ---- Who ----

  /** @returns {Role} */
  get role() {
    if (this.pageRole === "denied") return "denied";
    for (const role of [this.pageRole, this.me.role]) {
      if (role && PAGE_ROLES.has(role)) return /** @type {Role} */ (role);
    }
    return this.me.is_gm ? "gm" : "player";
  }

  get userId() {
    return this.me.user_id;
  }

  /**
   * The user is the table's GM, locked or not. Who they are, not what they may do: for the GM's
   * token frame, markers and view. Ask `mayManage` before changing anything.
   */
  get isGm() {
    return this.role === "gm";
  }

  // ---- Seeing ----

  /**
   * GM content shows: hidden and fogged objects, fog of war half transparent, GM info. Not
   * while it is sealed (`setSealed`).
   */
  get seesHidden() {
    const role = this.role;
    return (role === "gm" || role === "preview") && !this._sealed;
  }

  /**
   * Whether the user sees the object: everything with `seesHidden`, else only what is neither
   * hidden by the GM nor in unexplored fog. The server sends players no such objects; the
   * client's own checks (selecting, portraits, guides) ask this one rule.
   * @param {{data: {hidden?: boolean, fogged?: boolean}}} object
   */
  sees(object) {
    return this.seesHidden || (!object.data.hidden && !object.data.fogged);
  }

  // ---- Doing ----

  /** Nothing on the table can be changed: a viewer, a preview, no access, locked, or outdated. */
  get readOnly() {
    return this._locked || this._outdated || PAGE_ROLES.has(this.role);
  }

  /** The GM's own work: table settings, uploads, GM info, hiding, locking, layers, GM actions. */
  get mayManage() {
    return this.role === "gm" && !this._locked && !this._outdated;
  }

  /** A player while the GM lets players edit everything they see. */
  get editsAll() {
    return !this.readOnly && !this.mayManage && this.permissions.edit_all;
  }

  /**
   * Whether the user may move, resize and rotate the object: the GM any unlocked one, a player
   * the unlocked ones they control, or every unlocked one they see while players edit everything.
   * A marker belongs to whoever placed it (and the GM).
   * @param {AccessObject} object
   */
  mayEdit(object) {
    if (this.readOnly || object.data.locked) return false;
    if (this.mayManage) return true;
    const userId = this.userId;
    if (userId == null) return false;
    if (object.kind === "marker") return object.data.created_by_id === userId;
    return this.sees(object) && (this.permissions.edit_all || object.data.controlled_by.includes(userId));
  }

  /**
   * Whether the user may change the object's `data` in place (note text, grid, playback, border,
   * ...): the GM any (without an object: at all), a player the text of the notes they may move
   * while the GM allows it, or the data of everything they may move while they edit everything.
   * @param {AccessObject | null} [object]
   */
  mayEditContent(object) {
    if (this.mayManage) return true;
    if (!object || !this.mayEdit(object)) return false;
    if (object.kind === "marker") return true;
    return this.permissions.edit_all || (object.kind === "note" && this.may("note", "text"));
  }

  /**
   * Whether the user may copy or delete the object: the GM any (locked ones too), a player the
   * objects they may move that are measures, their own markers or of a kind they may create.
   * @param {AccessObject} object
   */
  mayCopyOrDelete(object) {
    if (this.mayManage) return true;
    if (!this.mayEdit(object)) return false;
    return object.kind === "marker" || object.kind === "measure" || this.may(object.kind, "create");
  }

  /**
   * As `mayCopyOrDelete`, but players copy nothing with an uploaded file (the server refuses it,
   * so the table's storage can't be multiplied).
   * @param {AccessObject} object
   */
  mayCopy(object) {
    return this.mayCopyOrDelete(object) && (this.mayManage || !hasUploadedFile(object.data));
  }

  /**
   * Whether the user may create a kind (`create`) or set one of its properties (see
   * permissions.js): the GM always, a player as the table's permissions say.
   * @param {string} kind
   * @param {string} what
   */
  may(kind, what) {
    if (this.readOnly) return false;
    return this.mayManage || this.permissions.edit_all || playerMay(this.permissions, kind, what);
  }

  /**
   * The part of a remembered look the user may set on a new object: all of it for the GM.
   * @template {Record<string, any>} T
   * @param {"note" | "path"} kind
   * @param {T} look
   * @returns {Partial<T>}
   */
  allowedLook(kind, look) {
    return this.mayManage || this.editsAll ? look : allowedLook(this.permissions, kind, look);
  }

  /**
   * Whether the user may set or roll a die (the server's `may_set_die`): the GM any, hidden and
   * locked ones too; a player an unlocked one they see and control while the dice's value switch
   * is on, or every unlocked one they see while players edit everything.
   * @param {AccessObject} die
   */
  mayRollDie(die) {
    if (this.readOnly || die.kind !== "die") return false;
    if (this.mayManage) return true;
    const userId = this.userId;
    if (userId == null || die.data.locked || !this.sees(die)) return false;
    if (this.permissions.edit_all) return true;
    return die.data.controlled_by.includes(userId) && playerMay(this.permissions, "die", "value");
  }

  /**
   * Whether the user may give a die another skin: the GM any, a player one they may move while
   * the dice's skin switch is on (or while they edit everything).
   * @param {AccessObject} die
   */
  mayChangeDieSkin(die) {
    if (this.mayManage) return true;
    return die.kind === "die" && this.mayEdit(die) && this.may("die", "skin");
  }

  /**
   * Whether a click or tap selects the object: the GM any, locked ones too (for their inspector);
   * a player an unlocked one they see.
   * @param {AccessObject | null | undefined} object
   */
  maySelect(object) {
    if (!object || this.readOnly) return false;
    return this.mayManage || (!object.data.locked && this.sees(object));
  }

  /**
   * Whether the user may roll for, enter the initiative of or remove a token: the rule for moving
   * it, without the lock (the GM any token, a player the visible ones they control).
   * @param {ObjectData} token
   */
  mayControl(token) {
    if (this.readOnly) return false;
    if (this.mayManage) return true;
    return !token.hidden && this.userId != null && token.controlled_by.includes(this.userId);
  }

  /**
   * Whether the user may open a token's sheet: the GM any character, foe, pet or vehicle; a player
   * their own characters and the pets and vehicles of those that they see. (The table adds whether it has a panel.)
   * @param {AccessObject | null | undefined} object
   */
  mayOpenSheet(object) {
    if (!object || object.kind !== "token" || this.readOnly) return false;
    if (this.mayManage) return true;
    const {
      character_id: characterId,
      character_foe_id: petId,
      character_vehicle_id: vehicleId,
      owner_character_id: ownerId,
    } = object.data;
    if (petId != null || vehicleId != null) return this.sees(object) && ownerId != null && this.characters.includes(ownerId);
    return characterId != null && this.characters.includes(characterId);
  }

  /** Pings: the GM always, a player while the table allows them. */
  get mayPing() {
    return !this.readOnly && (this.mayManage || this.permissions.ping);
  }

  /** Everyone with an account at the table places markers. */
  get mayPlaceMarkers() {
    return !this.readOnly && this.userId != null;
  }

  /** The saved views popup: everyone but viewers (they jump to the start view instead). */
  get hasViews() {
    const role = this.role;
    return role !== "viewer" && role !== "denied";
  }

  /** Saving, renaming and removing the user's own views. */
  get maySaveViews() {
    return !this.readOnly;
  }
}

/**
 * Whether the object has its own uploaded file: a url that is no linked token's source image.
 * @param {ObjectData} data
 */
function hasUploadedFile(data) {
  if (!data.url) return false;
  if (data.kind !== "token") return true;
  return data.character_id == null && data.foe_id == null && data.character_foe_id == null;
}
