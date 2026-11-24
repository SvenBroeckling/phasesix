// The access object (access.js): what each role sees and may do, asked on the object itself, and
// the table's gate (`Table._applyAccess`) that follows its `change` in both directions.
import assert from "node:assert/strict";
import test from "node:test";

import { fakeCamera, fakeStore, fakeTable } from "./fakes.mjs";

const { Access } = await import("../../static/table/js/access.js");
const { PathTool } = await import("../../static/table/js/PathTool.js");
const { TouchTaps } = await import("../../static/table/js/TouchTaps.js");

const GM = { user_id: 1, is_gm: true };
const PLAYER = { user_id: 2, is_gm: false };

/** A table row as the policy reads it. */
const row = (kind, data = {}) => ({
  kind,
  data: { kind, locked: false, hidden: false, fogged: false, controlled_by: [], created_by_id: 1, url: null, ...data },
});
const OBJECTS = {
  own: row("token", { controlled_by: [2], character_id: 11 }),
  foreign: row("token", { controlled_by: [3] }),
  hidden: row("token", { controlled_by: [2], hidden: true }),
  fogged: row("token", { fogged: true }),
  locked: row("token", { controlled_by: [2], locked: true }),
  ownNote: row("note", { controlled_by: [2] }),
  ownMarker: row("marker", { created_by_id: 2 }),
  otherMarker: row("marker", { created_by_id: 3 }),
  lockedMarker: row("marker", { created_by_id: 2, locked: true }),
  upload: row("image", { controlled_by: [2], url: "/media/map.png" }),
};
const names = (access, question) => Object.keys(OBJECTS).filter((name) => access[question](OBJECTS[name]));
const NOTHING = { sees: Object.keys(OBJECTS), edit: [], content: [], remove: [], copy: [], select: [], control: [], create: [] };
const PLAYER_SEES = ["own", "foreign", "locked", "ownNote", "ownMarker", "otherMarker", "lockedMarker", "upload"];

const CASES = [
  {
    name: "gm", access: () => new Access({ me: GM }),
    flags: { role: "gm", isGm: true, seesHidden: true, readOnly: false, mayManage: true, editsAll: false, mayPing: true, mayPlaceMarkers: true, hasViews: true, maySaveViews: true },
    sees: Object.keys(OBJECTS),
    edit: ["own", "foreign", "hidden", "fogged", "ownNote", "ownMarker", "otherMarker", "upload"],
    content: Object.keys(OBJECTS), remove: Object.keys(OBJECTS), copy: Object.keys(OBJECTS), select: Object.keys(OBJECTS),
    control: Object.keys(OBJECTS), create: ["note", "path", "measure"],
  },
  {
    name: "gm, locked", access: () => new Access({ me: GM, locked: true }),
    flags: { role: "gm", isGm: true, seesHidden: true, readOnly: true, mayManage: false, editsAll: false, mayPing: false, mayPlaceMarkers: false, hasViews: true, maySaveViews: false },
    ...NOTHING,
  },
  {
    name: "preview", access: () => new Access({ role: "preview", me: { user_id: null, is_gm: false, role: "preview" } }),
    flags: { role: "preview", isGm: false, seesHidden: true, readOnly: true, mayManage: false, editsAll: false, mayPing: false, mayPlaceMarkers: false, hasViews: true, maySaveViews: false },
    ...NOTHING,
  },
  {
    name: "player", access: () => new Access({ me: PLAYER }),
    flags: { role: "player", isGm: false, seesHidden: false, readOnly: false, mayManage: false, editsAll: false, mayPing: true, mayPlaceMarkers: true, hasViews: true, maySaveViews: true },
    sees: PLAYER_SEES,
    edit: ["own", "ownNote", "ownMarker", "upload"], content: ["ownMarker"], remove: ["ownMarker"], copy: ["ownMarker"],
    select: ["own", "foreign", "ownNote", "ownMarker", "otherMarker", "upload"],
    control: ["own", "locked", "ownNote", "upload"], create: ["measure"],
  },
  {
    name: "player with note rights, no pings", access: () => new Access({ me: PLAYER, permissions: { note: { create: true, text: true }, ping: false } }),
    flags: { role: "player", mayPing: false, editsAll: false },
    sees: PLAYER_SEES,
    edit: ["own", "ownNote", "ownMarker", "upload"], content: ["ownNote", "ownMarker"], remove: ["ownNote", "ownMarker"],
    copy: ["ownNote", "ownMarker"], create: ["note", "measure"],
  },
  {
    name: "player editing everything", access: () => new Access({ me: PLAYER, permissions: { edit_all: true } }),
    flags: { role: "player", readOnly: false, mayManage: false, editsAll: true },
    sees: PLAYER_SEES,
    // Everything they see and that is not locked, but never another player's marker; nothing
    // with an uploaded file is copied.
    edit: ["own", "foreign", "ownNote", "ownMarker", "upload"], content: ["own", "foreign", "ownNote", "ownMarker", "upload"],
    remove: ["own", "foreign", "ownNote", "ownMarker", "upload"], copy: ["own", "foreign", "ownNote", "ownMarker"],
    create: ["note", "path", "measure"],
  },
  {
    name: "viewer (state)", access: () => new Access({ me: { user_id: 9, is_gm: false, role: "viewer" }, permissions: { edit_all: true } }),
    flags: { role: "viewer", isGm: false, seesHidden: false, readOnly: true, mayManage: false, editsAll: false, mayPing: false, mayPlaceMarkers: false, hasViews: false, maySaveViews: false },
    ...NOTHING, sees: PLAYER_SEES,
  },
  {
    name: "viewer (page)", access: () => new Access({ role: "viewer", me: GM }),
    flags: { role: "viewer", isGm: false, seesHidden: false, readOnly: true, mayManage: false },
    ...NOTHING, sees: PLAYER_SEES,
  },
  {
    name: "denied", access: () => new Access({ role: "denied", me: GM }),
    flags: { role: "denied", isGm: false, seesHidden: false, readOnly: true, mayManage: false, hasViews: false },
    ...NOTHING, sees: PLAYER_SEES,
  },
  {
    name: "before the state", access: () => new Access(),
    flags: { role: "player", readOnly: false, mayManage: false, mayPlaceMarkers: false },
    ...NOTHING, sees: PLAYER_SEES, select: ["own", "foreign", "ownNote", "ownMarker", "otherMarker", "upload"], create: ["measure"],
  },
];

test("each role sees and may do what its row says", async (t) => {
  for (const { name, access: build, flags, ...expected } of CASES) {
    await t.test(name, () => {
      const access = build();
      for (const [flag, value] of Object.entries(flags)) assert.equal(access[flag], value, flag);
      const asked = { sees: "sees", edit: "mayEdit", content: "mayEditContent", remove: "mayCopyOrDelete", copy: "mayCopy", select: "maySelect" };
      for (const [key, question] of Object.entries(asked)) {
        if (expected[key]) assert.deepEqual(names(access, question), expected[key], question);
      }
      if (expected.control) {
        assert.deepEqual(Object.keys(OBJECTS).filter((key) => access.mayControl(OBJECTS[key].data)), expected.control, "mayControl");
      }
      assert.deepEqual(["note", "path", "measure"].filter((kind) => access.may(kind, "create")), expected.create, "may create");
    });
  }
});

test("sheets open for the GM, and a player's own characters and the pets they see", () => {
  const pet = (data = {}) => row("token", { character_foe_id: 9, owner_character_id: 11, ...data });
  const player = new Access({ me: PLAYER, characters: [11] });
  assert.equal(player.mayOpenSheet(OBJECTS.own), true);
  assert.equal(player.mayOpenSheet(row("token", { character_id: 12 })), false);
  assert.equal(player.mayOpenSheet(row("token", { foe_id: 4 })), false);
  assert.equal(player.mayOpenSheet(pet()), true);
  assert.equal(player.mayOpenSheet(pet({ owner_character_id: 12 })), false);
  assert.equal(player.mayOpenSheet(pet({ fogged: true })), false);
  assert.equal(player.mayOpenSheet(OBJECTS.ownNote), false);
  const gm = new Access({ me: GM });
  assert.equal(gm.mayOpenSheet(pet({ hidden: true })), true);
  gm.setLocked(true);
  assert.equal(gm.mayOpenSheet(OBJECTS.own), false);
});

test("a player's new look keeps only what the table allows", () => {
  const look = { style: "parchment", color: "#fff", text: "x" };
  assert.deepEqual(new Access({ me: PLAYER, permissions: { note: { style: true } } }).allowedLook("note", look), { style: "parchment" });
  assert.deepEqual(new Access({ me: PLAYER, permissions: { edit_all: true } }).allowedLook("note", look), look);
  assert.deepEqual(new Access({ me: GM }).allowedLook("note", look), look);
});

test("change is emitted when an answer may differ, and only then", () => {
  const access = new Access();
  let changes = 0;
  access.on("change", () => changes++);
  access.update({ me: GM, permissions: null });
  assert.equal(changes, 1);
  // A reconnect's state says the same again.
  access.update({ me: { ...GM }, permissions: {} });
  assert.equal(changes, 1);
  access.update({ permissions: { edit_all: true } });
  assert.equal(changes, 2);
  assert.equal(access.me.is_gm, true, "permissions alone leave me alone");
  access.setLocked(true);
  access.setLocked(true);
  assert.deepEqual([changes, access.locked, access.mayManage, access.seesHidden], [3, true, false, true]);
  access.setLocked(false);
  assert.deepEqual([changes, access.locked, access.mayManage], [4, false, true]);
  // A server of another protocol version: read-only for good, told once.
  access.setOutdated();
  access.setOutdated();
  assert.deepEqual([changes, access.readOnly, access.mayManage, access.seesHidden], [5, true, false, true]);
  access.deny();
  assert.deepEqual([changes, access.role, access.readOnly], [6, "denied", true]);
});

/** A GM's table whose HUD, sync and Add menu record what the gate tells them. */
function gateTable() {
  const calls = [];
  const sent = [];
  const note = {
    id: "n", ...row("note"),
    setViewer(viewer) { this.viewer = viewer; },
    applyPatch(patch) { Object.assign(this.data, patch); },
    destroy() {},
  };
  const table = fakeTable({
    store: fakeStore({ me: { ...GM }, table: { id: 1 }, objects: [note] }),
    sync: {
      setReadOnly: (readOnly) => calls.push(["readOnly", readOnly]),
      update: (...args) => sent.push(["update", ...args]),
      delete: (...args) => sent.push(["delete", ...args]),
      create: async (...args) => { sent.push(["create", ...args]); return null; },
      duplicate: async (...args) => { sent.push(["duplicate", ...args]); return []; },
      updateTable: (...args) => sent.push(["updateTable", ...args]),
      showcase: (...args) => sent.push(["showcase", ...args]),
      pullView: (...args) => sent.push(["pullView", ...args]),
      ping: (...args) => sent.push(["ping", ...args]),
      convert: async (...args) => { sent.push(["convert", ...args]); return []; },
    },
    hud: {
      setAdd: (visible) => calls.push(["add", visible]),
      setGmSearch: (visible) => calls.push(["gmSearch", visible]),
      setViewOnly: (visible) => calls.push(["viewOnly", visible]),
      setSelectionMode: (_mode, visible) => calls.push(["selectionMode", visible]),
      setViews() {}, setRuler() {}, notify() {}, flashViews() {}, settings: {},
    },
    uploader: { enabled: () => table.access.mayManage },
    pings: { take: () => true, show() {} },
    looks: { get: () => ({}), remember() {} },
    characterPanel: null,
  });
  table.addMenu = { get hasEntries() { return table._addEntries().some((entry) => entry.when()); }, close() {} };
  table.access.on("change", () => table._applyAccess());
  return { table, calls, sent, note };
}
const last = (calls, key) => calls.filter(([name]) => name === key).at(-1)?.[1];

test("locking the table closes every gate, and unlocking opens them again", () => {
  const { table, calls, sent, note } = gateTable();
  table._applyAccess();
  assert.deepEqual([last(calls, "add"), last(calls, "readOnly"), last(calls, "selectionMode"), last(calls, "gmSearch")], [true, false, true, true]);
  assert.deepEqual([note.viewer.canEdit, note.viewer.mayManage, note.viewer.seesHidden], [true, true, true]);
  table.selection.set(["n"]);

  table.access.setLocked(true);
  assert.deepEqual([last(calls, "add"), last(calls, "readOnly"), last(calls, "selectionMode")], [false, true, false]);
  assert.equal(last(calls, "gmSearch"), true, "the GM info search only reads");
  assert.equal(last(calls, "viewOnly"), false, "the badge is the viewer's");
  assert.deepEqual([...table.selection.ids], [], "nothing stays selected");
  assert.deepEqual([note.viewer.canEdit, note.viewer.canEditContent, note.viewer.mayManage, note.viewer.seesHidden], [false, false, false, true]);
  // Whatever still gets called changes nothing, here or on the server.
  assert.equal(table.tableMenu.menuAt(note, 0, 0), null);
  table.selection.set(["n"]);
  table.deleteSelection();
  table.store.patchLocal("n", { x: 99 });
  table.actions.setHidden(["n"], true);
  table.addNote({ x: 0, y: 0 });
  table.addLabel({ x: 0, y: 0 });
  table.setStartView({ x: 0, y: 0, scale: 1 });
  table.saveView("here");
  table.pullPlayers({ x: 0, y: 0 });
  table.ping({ x: 0, y: 0 });
  table.showcaseSource({ kind: "character", id: 1 });
  table.convertObjects(["n"], "gminfo");
  assert.equal(table._pasteObjects(JSON.stringify({ phasesix_table: 1, ids: ["n"] }), { x: 0, y: 0 }), true);
  assert.deepEqual([note.data.x, note.data.hidden], [undefined, false]);
  assert.deepEqual(sent, []);
  table.selection.clear();

  table.access.setLocked(false);
  assert.deepEqual([last(calls, "add"), last(calls, "readOnly"), last(calls, "selectionMode")], [true, false, true]);
  assert.deepEqual([note.viewer.canEdit, note.viewer.mayManage], [true, true]);
  assert.notEqual(table.tableMenu.menuAt(note, 0, 0), null);
  table.store.patchLocal("n", { x: 99 });
  assert.equal(note.data.x, 99);

  table.access.setLocked(true);
  assert.equal(last(calls, "add"), false);
});

test("a GM's long press with Shift pings and pulls the players' view there, anyone else just pings", () => {
  const { table, sent } = gateTable();
  table.camera = fakeCamera({ viewRect: () => ({ x: 0, y: 0, width: 400, height: 200 }) });
  // Only its long press: the ring and the timer stay out of the way.
  const taps = Object.assign(Object.create(TouchTaps.prototype), { table, ring: {}, press: null });
  const longPress = ({ shift }) => {
    const press = { pointerId: 1, x: 100.4, y: 49.6, tolerance: 3, touch: false, timer: 0, selection: [], object: null, shift: false };
    taps.press = press;
    taps.setShift(shift); // Shift pressed while holding
    taps._fire(press);
    return sent.splice(0);
  };
  const ping = ["ping", 100, 50];
  const pull = ["pullView", { x: -100, y: -50, width: 400, height: 200 }, { x: 100, y: 50 }];
  // The press as the table starts it: Shift's state comes from the pointer event, then follows
  // the key until the press fires (`setShift`, also on the window's blur).
  const pressed = ({ start, during }) => {
    table.camera.rect = { left: 0, top: 0 };
    taps.ring = { hidden: true, offsetWidth: 0, style: { transform: "", setProperty() {} } };
    taps.startLongPress({ pointerId: 1, clientX: 100.4, clientY: 49.6, shiftKey: start, pointerType: "mouse" }, null);
    if (during !== undefined) taps.setShift(during);
    taps._fire(/** @type {any} */ (taps.press));
    return sent.splice(0);
  };
  const window = globalThis.window;
  globalThis.window = { clearTimeout() {}, setTimeout: () => 0 };
  try {
    assert.deepEqual(longPress({ shift: false }), [ping]);
    assert.deepEqual(longPress({ shift: true }), [ping, pull], "centred on the ping, the GM's view size");
    assert.deepEqual(pressed({ start: true }), [ping, pull], "Shift already held when the press starts");
    assert.deepEqual(pressed({ start: true, during: false }), [ping], "Shift let go before the press fires");
    assert.deepEqual(pressed({ start: false }), [ping]);
    table.store.table = { id: 1, master: true };
    assert.deepEqual(longPress({ shift: true }), [ping], "a master table has no players to pull");
    table.store.table = { id: 1 };
    table.access.update({ me: PLAYER });
    assert.deepEqual(longPress({ shift: true }), [ping]);
  } finally {
    globalThis.window = window;
  }
});

test("a server of another protocol version closes every gate until the page reloads", () => {
  const { table, calls, sent, note } = gateTable();
  table.hud.setStatus = (status) => calls.push(["status", status]);
  table.hud.presence = { set() {} };
  table._applyAccess();
  table.selection.set(["n"]);

  table._onSyncStatus("outdated");
  assert.equal(last(calls, "status"), "outdated");
  assert.deepEqual([table.access.readOnly, table.access.mayManage], [true, false]);
  // The sync drops what is still made, so nothing is queued "for the reconnect".
  assert.deepEqual([last(calls, "add"), last(calls, "readOnly"), last(calls, "selectionMode")], [false, true, false]);
  assert.deepEqual([...table.selection.ids], []);
  assert.deepEqual([note.viewer.canEdit, note.viewer.canEditContent], [false, false]);
  table.store.patchLocal("n", { x: 99 });
  table.addNote({ x: 0, y: 0 });
  table.addLabel({ x: 0, y: 0 });
  table.deleteSelection();
  assert.equal(note.data.x, undefined);
  assert.deepEqual(sent, []);
  // A player's table closes the same way.
  const player = new Access({ me: PLAYER, permissions: { edit_all: true } });
  player.setOutdated();
  assert.deepEqual([player.readOnly, player.editsAll, player.mayEdit(OBJECTS.own)], [true, false, false]);
});

test("drawing a path starts only for who may create one, whoever calls", () => {
  // The tool asks the access object itself: the Add menu hides its entry, but the tool is also
  // reached directly (a key, another module).
  const tool = (access) => {
    const calls = [];
    const fake = {
      store: { access },
      stopEditing: () => calls.push("stopEditing"),
      selection: { clear: () => calls.push("clear") },
      draftElement: { isConnected: true, style: {} },
      viewport: { classList: { add: () => {} }, addEventListener: () => {} },
      _renderDraft: () => {},
      onChange: () => calls.push("change"),
      draft: null,
    };
    PathTool.prototype.startDraw.call(fake);
    return { drawing: fake.draft !== null, calls };
  };
  const locked = new Access({ me: GM, locked: true });
  const paths = { path: { create: true } };
  for (const [name, access, drawing] of [
    ["gm", new Access({ me: GM }), true],
    ["gm, locked", locked, false],
    ["player", new Access({ me: PLAYER }), false],
    ["player who may draw paths", new Access({ me: PLAYER, permissions: paths }), true],
    ["viewer", new Access({ role: "viewer", me: PLAYER }), false],
    ["preview", new Access({ role: "preview", me: { user_id: null, is_gm: false, role: "preview" } }), false],
  ]) {
    const result = tool(access);
    assert.equal(result.drawing, drawing, name);
    // Refused, it touches nothing: no selection cleared, no edit mode ended.
    if (!drawing) assert.deepEqual(result.calls, [], name);
  }
  // Unlocked again, the same tool draws.
  locked.setLocked(false);
  assert.equal(tool(locked).drawing, true);
});

test("a preview sees the GM's content and changes nothing", () => {
  const { table, calls } = gateTable();
  table.store.apply({ type: "state", me: { user_id: null, is_gm: false, role: "preview" }, table: { id: 1 }, objects: [] });
  assert.equal(table.access.role, "preview");
  assert.deepEqual([last(calls, "add"), last(calls, "readOnly"), last(calls, "gmSearch"), last(calls, "viewOnly")], [false, true, true, false]);
  assert.deepEqual([table.access.seesHidden, table.access.mayManage], [true, false]);
});

test("dice: the GM sets, rolls and reskins any; a player their own unlocked ones, as the switches say", () => {
  const dice = {
    own: row("die", { controlled_by: [2] }),
    foreign: row("die", { controlled_by: [3] }),
    locked: row("die", { controlled_by: [2], locked: true }),
    hidden: row("die", { controlled_by: [2], hidden: true }),
  };
  const ask = (access, question) => Object.keys(dice).filter((name) => access[question](dice[name]));
  const gm = new Access({ me: GM });
  assert.deepEqual(ask(gm, "mayRollDie"), ["own", "foreign", "locked", "hidden"]);
  assert.deepEqual(ask(gm, "mayChangeDieSkin"), ["own", "foreign", "locked", "hidden"]);
  assert.deepEqual(ask(new Access({ me: GM, locked: true }), "mayRollDie"), []);
  const player = new Access({ me: PLAYER });
  assert.deepEqual([ask(player, "mayRollDie"), ask(player, "mayChangeDieSkin")], [["own"], ["own"]]);
  assert.ok(player.may("die", "create"), "players place dice by default");
  player.update({ permissions: { die: { create: false, value: false, skin: false } } });
  assert.deepEqual([ask(player, "mayRollDie"), ask(player, "mayChangeDieSkin"), player.may("die", "create")], [[], [], false]);
  player.update({ permissions: { edit_all: true } });
  assert.deepEqual(ask(player, "mayRollDie"), ["own", "foreign"]);
  assert.deepEqual(ask(new Access({ role: "viewer", me: { user_id: 4, is_gm: false, role: "viewer" } }), "mayRollDie"), []);
  // Not a die: nothing to roll.
  assert.equal(gm.mayRollDie(row("token")), false);
});
