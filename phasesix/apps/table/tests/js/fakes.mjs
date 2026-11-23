// Shared fakes for the node client tests. A helper module, not a test (test_js_clients.py skips it).
//
// `fakeTable()` is a real `Table` (its prototype, so every method and getter is the real one)
// without the DOM: every field the constructor sets exists, as a working fake (store, selection,
// actions, camera, access, ...) or as an inert component that accepts any call. Tests override
// only what they look at, so a method that starts reading another field doesn't break them.
// `js/test_fakes.mjs` keeps `TABLE_FIELDS` equal to the constructor's fields.

globalThis.document ??= { documentElement: { lang: "en" } };

const { Table } = await import("../../static/table/js/Table.js");
const { Access } = await import("../../static/table/js/access.js");
const { GmActions } = await import("../../static/table/js/GmActions.js");
const { ObjectStore } = await import("../../static/table/js/ObjectStore.js");
const { Selection } = await import("../../static/table/js/Selection.js");
const { readPingStyle } = await import("../../static/table/js/Ping.js");
const { TableMenu } = await import("../../static/table/js/TableMenu.js");
const { MarkerTool } = await import("../../static/table/js/MarkerTool.js");
const { PressGuard } = await import("../../static/table/js/pressGuard.js");

export { Table };

/**
 * A stand-in that accepts everything: any property is another inert value, any call returns
 * undefined. `fields` are real values that win over that.
 * @param {Record<string, any>} [fields]
 */
export function inert(fields = {}) {
  const values = new Map(Object.entries(fields));
  return new Proxy(function inertComponent() {}, {
    get(_target, key) {
      if (typeof key === "symbol" || key === "then") return undefined;
      if (!values.has(key)) values.set(key, inert());
      return values.get(key);
    },
    set(_target, key, value) {
      values.set(key, value);
      return true;
    },
    has: (_target, key) => values.has(key),
    apply: () => undefined,
  });
}

/** A camera without zoom or pan: screen and world coordinates are the same. */
export function fakeCamera(fields = {}) {
  return inert({
    scale: 1,
    screenToWorld: (x, y) => ({ x, y }),
    worldToScreen: (x, y) => ({ x, y }),
    center: () => ({ x: 0, y: 0 }),
    ...fields,
  });
}

/**
 * The real store, filled without the DOM: `objects` are plain `{id, kind, data}` rows. Its `me`
 * is its access's (`store.access`), so a test changes the role through either.
 * @param {{me?: object, table?: object | null, objects?: any[]}} [state]
 */
export function fakeStore({ me = {}, table = null, objects = [] } = {}) {
  const store = new ObjectStore();
  store.me = { user_id: 1, is_gm: false, ...me };
  store.table = table;
  for (const object of objects) store.objects.set(object.id, object);
  return store;
}

/** Every field `Table`'s constructor sets, in its order. */
export const TABLE_FIELDS = Object.freeze([
  "root", "sync", "access", "accessDialog", "_dialogLinks", "playerNames", "myCharacters", "viewport", "dots",
  "world", "layers", "overlay", "marquee", "pings", "_glideTarget", "camera",
  "cloth", "clothPattern", "effects", "ghostCursors", "cursorsOn", "_online", "_syncStatus", "cursorShare", "store",
  "tokenMotion", "imageEffects", "offscreen", "propLayer", "rulers", "measureLabels", "selection",
  "transformer", "stepArrows", "menu", "tableMenu", "markerTool", "gmInfos", "uploader", "looks", "_labelFits", "_labelsToFit", "actions", "inspector", "measureBar",
  "pathBar", "rulerTool", "pathTool", "dice", "dicePanel", "diceLog", "looksPanel", "settings",
  "combat", "initiativePrompt", "characterPanel", "showcase", "hud", "masterLock", "diceBag", "addMenu", "savedViewsMenu", "gmSearch",
  "tokenPicker", "propPicker", "markerPicker", "adventurePicker", "worldPicker", "mapPanel",
  "savedViews", "startView", "pingStyle", "cursorSection", "_busyToast",
  "_queuedNotice", "touch", "_spaceHeld", "_panKeysHeld", "_keyPanFast", "taps", "pressGuard", "_swallowPress", "diceKeys", "dieValuePrompt",
  "uploadDialog", "keepAsPrompt", "_lastPaste", "_throttledAt", "_flingThrottledAt", "_tossed",
]);

/** Fields that stay null until their feature exists (no URL, no preferences, a viewer, ...). */
const OPTIONAL = new Set(["accessDialog", "pings", "_glideTarget", "dicePanel", "diceLog", "looksPanel",
  "characterPanel", "startView", "cursorSection", "_busyToast", "_lastPaste", "_tossed", "_swallowPress"]);

/**
 * A `Table` for one test. `overrides` replace fields (getters too: `isMaster: true` shadows the
 * real one); a getter-backed state is better set through its source (`store.me`, `store.table`,
 * `access.pageRole`). A plain `store` object gets an `access` that shares its `me`.
 * @param {Record<string, any>} [overrides]
 */
export function fakeTable(overrides = {}) {
  const table = Object.create(Table.prototype);
  for (const field of TABLE_FIELDS) table[field] = OPTIONAL.has(field) ? null : inert();
  const store = overrides.store || fakeStore();
  store.access ??= new Access({ me: store.me });
  const sync = overrides.sync || inert();
  Object.assign(table, {
    access: store.access,
    _dialogLinks: { loginUrl: null, backUrl: null },
    playerNames: new Map(),
    myCharacters: [],
    layers: {},
    camera: fakeCamera(),
    cursorsOn: true,
    _online: false,
    store,
    sync,
    selection: new Selection(),
    actions: new GmActions(store, sync, () => {}, { canArrange: (object) => table.access.mayEdit(object) }),
    // Real, as they only act through the table.
    tableMenu: new TableMenu(table),
    markerTool: new MarkerTool(table),
    savedViews: [],
    pingStyle: readPingStyle(undefined),
    _queuedNotice: false,
    _spaceHeld: false,
    _keyPanFast: false,
    _panKeysHeld: new Set(),
    _labelFits: new Map(),
    _labelsToFit: new Set(),
    pressGuard: new PressGuard(),
  });
  Object.defineProperties(table, Object.getOwnPropertyDescriptors(overrides));
  return table;
}
