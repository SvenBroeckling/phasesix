// @ts-check
/**
 * What players may create and change on this table (`table.player_permissions`, set by the GM in
 * the settings dialog). It mirrors `apps/table/permissions.py`, which enforces it: per kind a
 * `create` switch and one switch per property, each guarding some data keys (`name`: the
 * object's name) of the objects a player controls. `edit_all` lets players move, change, copy and
 * delete every object they see (but its visibility, lock, layer and controllers, and nothing
 * locked) and create every kind, past those switches. The GM may always do everything.
 */

/** @typedef {"measure" | "note" | "path"} PermissionKind */
/** @typedef {Record<PermissionKind, Record<string, boolean>> & {ping: boolean, edit_all: boolean}} PlayerPermissions */

/** @type {PermissionKind[]} */
export const PERMISSION_KINDS = ["measure", "note", "path"];

/** Per kind: property -> the data keys it guards (in display order). */
export const PERMISSION_PROPERTIES = /** @type {Record<PermissionKind, Record<string, string[]>>} */ ({
  measure: { shape: ["shape", "angle"], color: ["color"], label: ["name"] },
  note: { text: ["text", "name"], style: ["style"], font: ["font"], size: ["size"], color: ["color"], align: ["align"] },
  path: {
    shape: ["nodes", "closed"],
    style: ["style"],
    color: ["color"],
    width: ["width"],
    spacing: ["spacing"],
    opacity: ["opacity"],
    markers: ["start", "end"],
    label: ["label", "label_side", "name"],
    motion: ["motion", "motion_speed", "animate"],
  },
});

/**
 * What players could always do: measures, restyling the paths they control, pings.
 * @returns {PlayerPermissions}
 */
export function defaultPermissions() {
  /** @param {Record<string, string[]>} properties @param {boolean} value */
  const all = (properties, value) => Object.fromEntries(Object.keys(properties).map((key) => [key, value]));
  return {
    measure: { create: true, ...all(PERMISSION_PROPERTIES.measure, true) },
    note: { create: false, ...all(PERMISSION_PROPERTIES.note, false) },
    path: { create: false, ...all(PERMISSION_PROPERTIES.path, true) },
    ping: true,
    edit_all: false,
  };
}

/**
 * Complete, valid permissions from the table dict (missing or broken parts are the defaults).
 * @param {unknown} raw
 * @returns {PlayerPermissions}
 */
export function readPermissions(raw) {
  const result = defaultPermissions();
  const value = raw && typeof raw === "object" ? /** @type {Record<string, any>} */ (raw) : {};
  for (const kind of PERMISSION_KINDS) {
    const stored = value[kind];
    if (!stored || typeof stored !== "object") continue;
    for (const key of Object.keys(result[kind])) {
      if (typeof stored[key] === "boolean") result[kind][key] = stored[key];
    }
  }
  if (typeof value.ping === "boolean") result.ping = value.ping;
  if (typeof value.edit_all === "boolean") result.edit_all = value.edit_all;
  return result;
}

/**
 * Whether a player may create a kind (`create`) or set one of its properties.
 * @param {PlayerPermissions} permissions
 * @param {string} kind
 * @param {string} what  "create" or a property of PERMISSION_PROPERTIES
 */
export function playerMay(permissions, kind, what) {
  const switches = /** @type {Record<string, Record<string, boolean>>} */ (/** @type {unknown} */ (permissions))[kind];
  return !!switches && switches[what] === true;
}

/**
 * The part of a remembered look (style, colour, ...) a player may set on a new object: keys whose
 * property is switched off are left out, so the server's default stays.
 * @template {Record<string, any>} T
 * @param {PlayerPermissions} permissions
 * @param {PermissionKind} kind
 * @param {T} look
 * @returns {Partial<T>}
 */
export function allowedLook(permissions, kind, look) {
  /** @type {Record<string, string>} */
  const guard = {};
  for (const [property, keys] of Object.entries(PERMISSION_PROPERTIES[kind])) {
    for (const key of keys) guard[key] = property;
  }
  return /** @type {Partial<T>} */ (
    Object.fromEntries(Object.entries(look).filter(([key]) => guard[key] && playerMay(permissions, kind, guard[key])))
  );
}

/**
 * Whether the user sees the object: the GM everything, players and viewers only what is neither
 * hidden by the GM nor in unexplored fog. The server sends players no such objects; the client's
 * own checks (editing, selecting, portraits, guides) ask this one rule.
 * @param {{data: {hidden?: boolean, fogged?: boolean}}} object
 * @param {{is_gm?: boolean} | null | undefined} me
 */
export function visibleTo(object, me) {
  return !!me?.is_gm || (!object.data.hidden && !object.data.fogged);
}
