import assert from "node:assert/strict";

class Element {
  constructor(tag = "div") {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.listeners = new Map();
    this.classes = new Set();
    this.classList = {
      add: (name) => this.classes.add(name),
      remove: (name) => this.classes.delete(name),
      contains: (name) => this.classes.has(name),
      toggle: (name, on) => (on ? this.classes.add(name) : this.classes.delete(name)),
    };
    this.isConnected = false;
    this.style = {};
  }
  set className(value) { this.classes = new Set(value.split(" ")); }
  get className() { return [...this.classes].join(" "); }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(name, callback) { this.listeners.set(name, callback); }
  contains(node) { return node === this || this.children.some((child) => child.contains?.(node)); }
  closest(selector) {
    for (let node = this; node; node = node.parent) if (selector === '[aria-modal="true"]' && node.attributes["aria-modal"] === "true") return node;
    return null;
  }
  append(...children) {
    for (const child of children) {
      child.parent = this;
      child.isConnected = this.isConnected;
      this.children.push(child);
    }
  }
  after(other) { this.parent?.append(other); }
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this);
    this.isConnected = false;
  }
  replaceChildren(...children) {
    for (const child of this.children) child.isConnected = false;
    this.children = [];
    this.append(...children);
  }
  querySelector(selector) {
    if (selector === "img") return this.children.find((child) => child.tag === "img") || null;
    return null;
  }
  focus() { document.activeElement = this; }
  get offsetWidth() { return 100; }
  async decode() {}
}

globalThis.HTMLElement = Element;
const keys = [];
globalThis.document = {
  documentElement: { lang: "en" },
  activeElement: null,
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
  // The showcase listens on `document`, below the dialogs capturing on `window`.
  addEventListener: (type, listener) => { if (type === "keydown") keys.push(listener); },
};
globalThis.window = {
  location: { origin: "http://table.test", href: "http://table.test/table/7/" },
  addEventListener: (type, listener) => { if (type === "keydown") keys.push(listener); },
  setTimeout: () => 1,
  clearTimeout() {},
};

const { Access } = await import("../static/table/js/access.js");
const { Showcase } = await import("../static/table/js/Showcase.js");
const { CharacterPanel, webImageUrl } = await import("../static/table/js/CharacterPanel.js");
const { Hud } = await import("../static/table/js/Hud.js");
const { Table } = await import("../static/table/js/Table.js");
const { TouchTaps } = await import("../static/table/js/TouchTaps.js");
const { Transformer } = await import("../static/table/js/Transformer.js");

const root = new Element();
root.isConnected = true;
const trigger = new Element("button");
document.activeElement = trigger;
let broadcasts = 0;
const showcase = new Showcase({ root, mayHideAll: () => true, onHideAll: () => broadcasts++ });
showcase.openPrivate({ name: "Zora", image_url: "/media/zora-full.png" });
await Promise.resolve();
assert.equal(showcase.isOpen, true);
assert.equal(showcase.hideAllButton.hidden, true);
assert.equal(showcase.element.attributes["aria-modal"], "true");
assert.equal(showcase.stage.children[0].querySelector("img").src, "/media/zora-full.png");
assert.equal(document.activeElement, showcase.closeButton);
assert.equal(broadcasts, 0);
// Without a share callback (players, the HUD's own portrait) there is no "Show to players".
assert.equal(showcase.shareButton.hidden, true);

let prevented = false;
keys[0]({ key: "Escape", preventDefault() { prevented = true; }, stopPropagation() {} });
assert.equal(prevented, true);
assert.equal(showcase.isOpen, false);
assert.equal(document.activeElement, trigger);
assert.equal(broadcasts, 0);

showcase.openPrivate({ name: "No image", image_url: null });
await Promise.resolve();
assert.equal(showcase.stage.children.at(-1).querySelector("img"), null);
assert.equal(showcase.stage.children.at(-1).children[0].className, "table-showcase__sigil");
showcase.close();
showcase.set({ key: "shared", kind: "npc", name: "Innkeeper", image_url: null });
assert.equal(showcase.hideAllButton.hidden, false);
assert.equal(showcase.element.attributes["aria-modal"], undefined);
showcase.openPrivate({ name: "Zora", image_url: "/media/zora-full.png" });
keys[0]({ key: "Escape", preventDefault() {}, stopPropagation() {} });
await Promise.resolve();
assert.equal(showcase.isOpen, true);
assert.equal(showcase.shown.key, "shared");
assert.equal(showcase.hideAllButton.hidden, false);
assert.equal(showcase.element.attributes["aria-modal"], undefined);
assert.equal(showcase.dismissedKey, "");
showcase.close();
showcase.openPrivate({ name: "Zora", image_url: "/media/zora-full.png" });
showcase.close();
assert.equal(showcase.isOpen, false);
assert.equal(showcase.dismissedKey, "shared");
assert.equal(broadcasts, 0);

// The GM's panel portrait offers "Show to players": it closes the private view and asks the
// table to showcase it; a shared showcase and closing take the button away again.
let shared = 0;
showcase.openPrivate({ name: "Zora", image_url: "/media/zora-full.png" }, () => shared++);
assert.equal(showcase.shareButton.hidden, false);
showcase.shareButton.listeners.get("click")();
assert.equal(shared, 1);
assert.equal(showcase.isModal, false);
assert.equal(showcase.shareButton.hidden, true);
showcase.openPrivate({ name: "Zora", image_url: "/media/zora-full.png" }, () => shared++);
showcase.set({ key: "shared-share", kind: "character", name: "Zora", image_url: null });
assert.equal(showcase.shareButton.hidden, true);
showcase.close();
assert.equal(shared, 1);

// A reconnect's state brings the same shared showcase again: an open private portrait stays;
// closing it brings the shared one back.
showcase.set({ key: "shared-2", kind: "npc", name: "Smith", image_url: null });
showcase.openPrivate({ name: "Zora", image_url: "/media/zora-full.png" });
showcase.set({ key: "shared-2", kind: "npc", name: "Smith", image_url: null });
assert.equal(showcase.isModal, true);
showcase.close();
assert.equal(showcase.shown.key, "shared-2");
assert.equal(showcase.isModal, false);
// Escape inside another modal dialog, or one a dialog above already handled, is not the showcase's.
const settingsDialog = new Element("section");
settingsDialog.setAttribute("aria-modal", "true");
const settingsButton = new Element("button");
settingsDialog.append(settingsButton);
keys[0]({ key: "Escape", target: settingsButton, preventDefault() {}, stopPropagation() {} });
keys[0]({ key: "Escape", defaultPrevented: true, preventDefault() {}, stopPropagation() {} });
assert.equal(showcase.isOpen, true);
showcase.close();

// Another character's whole portrait is fetched for a token the user sees; their own comes with
// the page; without a whole portrait the token image shows.
const portraits = [];
const fetched = [];
const tokens = [
  { id: "wren", kind: "token", data: { character_id: 2, name: "Wren", url: "/media/wren-thumb.png" } },
  { id: "secret", kind: "token", data: { character_id: 3, name: "Secret", hidden: true } },
  { id: "blank", kind: "token", data: { character_id: 4, name: "Blank", url: "/media/blank-thumb.png" } },
  { id: "wolf", kind: "token", data: { character_id: null, foe_id: 9, name: "Wolf", url: "/media/wolf-thumb.png" } },
];
const table = {
  myCharacters: [{ id: 1, name: "Zora", image_url: "/media/zora-thumb.png", full_image_url: "/media/zora-full.png" }],
  access: new Access({ me: { user_id: 5, is_gm: false } }),
  store: { all: () => tokens, get: (id) => tokens.find((token) => token.id === id) },
  showcase: { openPrivate: (portrait) => portraits.push(portrait) },
  sync: {
    showcase: () => { throw new Error("private portrait was broadcast"); },
    fetchPortrait: async (id) => { fetched.push(id); return id === "wren" ? "/media/wren-full.png" : null; },
  },
  _portraitAllowed: Table.prototype._portraitAllowed,
};
for (const id of [1, 2, 3, 4]) await Table.prototype.showPrivatePortrait.call(table, id);
// A foe token (no character) is fetched by its token too.
await Table.prototype.showPrivatePortrait.call(table, null, tokens[3]);
assert.deepEqual(portraits.splice(3), [{ name: "Wolf", image_url: "/media/wolf-thumb.png" }]);
assert.deepEqual(portraits, [
  { name: "Zora", image_url: "/media/zora-full.png" },
  { name: "Wren", image_url: "/media/wren-full.png" },
  { name: "Blank", image_url: "/media/blank-thumb.png" },
]);
assert.deepEqual(fetched, ["wren", "blank", "wolf"]);
table.access.me.is_gm = true;
await Table.prototype.showPrivatePortrait.call(table, 3);
assert.deepEqual(portraits.at(-1), { name: "Secret", image_url: null });
// Hidden while the portrait loaded: the viewer stays closed.
table.access.me.is_gm = false;
table.sync.fetchPortrait = async () => { tokens[0].data.hidden = true; return "/media/wren-full.png"; };
await Table.prototype.showPrivatePortrait.call(table, 2);
assert.equal(portraits.length, 4);
// Two portraits asked for in a row: only the later one opens, whatever answers first.
tokens[0].data.hidden = false;
const answers = [];
table.sync.fetchPortrait = (id) => new Promise((resolve) => answers.push(() => resolve(`/media/${id}-full.png`)));
const slower = Table.prototype.showPrivatePortrait.call(table, 2);
const later = Table.prototype.showPrivatePortrait.call(table, 4);
answers[1]();
await later;
answers[0]();
await slower;
assert.deepEqual(portraits.slice(4), [{ name: "Blank", image_url: "/media/blank-full.png" }]);

// While the portrait is open (modal), no table key acts behind it; Delete belongs to the table
// only, not to a focused panel control.
const { fakeTable } = await import("./js/fakes.mjs");
const keyed = fakeTable({ showcase, pathTool: { drawing: false, editing: null } });
let deletes = 0;
keyed.deleteSelection = () => deletes++;
keyed.selection.set(["wren"]);
const key = (name, target) => keyed._onKeyDown({ key: name, code: name, target, preventDefault() {} });
showcase.openPrivate({ name: "Zora", image_url: "/media/zora-full.png" });
key("Delete");
key("Backspace");
assert.equal(deletes, 0);
showcase.close();
key("Delete");
assert.equal(deletes, 1);
globalThis.Node = Element;
key("Backspace", new Element("button"));
assert.equal(deletes, 1, "a focused Inspector or settings control keeps its Backspace");
// In the viewport, the focused table deletes; a focused overlay control (a path or measure bar
// button, the token toggle, the portrait button, a step arrow) keeps its key.
keyed.viewport = new Element("div");
keyed.overlay = new Element("div");
const onTable = new Element("div");
const overlayButton = new Element("button");
keyed.overlay.append(overlayButton);
keyed.viewport.append(onTable, keyed.overlay);
key("Delete", keyed.viewport);
key("Delete", onTable);
assert.equal(deletes, 3);
key("Backspace", overlayButton);
key("Delete", overlayButton);
assert.equal(deletes, 3, "an overlay control keeps Delete and Backspace");
delete globalThis.Node;

// The panel's portrait message names sorl's URL, absolute where MEDIA_URL is: any http(s) URL is
// an image; other schemes are not.
for (const url of ["http://localhost:8000/media/cache/a.jpg", "https://cdn.example/media/a.jpg", "/media/a.jpg", "media/a.jpg"]) {
  assert.equal(webImageUrl(url), url, url);
}
for (const url of ["javascript:alert(1)", "data:image/png;base64,AAAA", "", null, 7]) {
  assert.equal(webImageUrl(url), null, String(url));
}

const selected = [];
const panel = new CharacterPanel({
  root, urlTemplate: "/character/{id}/", onPortrait: (id) => selected.push(id),
});
panel.open(1, "Zora");
assert.equal(panel.portraitButton.hidden, false);
assert.equal(panel.portraitButton.attributes["aria-label"], "View portrait of Zora");
panel.portraitButton.listeners.get("click")();
assert.deepEqual(selected, [1]);
showcase.openPrivate({ name: "Zora", image_url: "/media/zora-full.png" });
const escape = { key: "Escape", defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() {} };
keys[0](escape);
keys[1](escape);
assert.equal(panel.isOpen, true);
panel.close();
assert.equal(broadcasts, 0);

const petPanel = new CharacterPanel({
  root, urlTemplate: "/character/{id}/", foeUrlTemplate: "/foe/{id}/", petUrlTemplate: "/pet/{id}/",
});
petPanel.openPet("token-a", 9, "Ash");
assert.equal(petPanel._pending.src, "/pet/token-a/");
assert.equal(petPanel.frame.title, "Companion panel of Ash");
assert.equal(petPanel.portraitButton.hidden, true);
assert.equal(petPanel._shows({ character_id: 1, character_foe_id: 9, token_id: "token-a" }), true);
assert.equal(petPanel._shows({ character_id: 1, character_foe_id: 9, token_id: "token-b" }), false);
assert.equal(petPanel._shows({ character_id: 1, character_foe_id: 9, token_id: null }), true);
root.getBoundingClientRect = () => ({ width: 400 });
petPanel.element.getBoundingClientRect = () => ({ width: 300 });
const restorePetPanel = petPanel.stepAsideFor({ character_id: 1, character_foe_id: 9, token_id: "token-a" });
assert.equal(petPanel.isAside, true);
restorePetPanel();
assert.equal(petPanel.isAside, false);
petPanel.open(1, "Zora");
assert.equal(petPanel._shows({ character_id: 1, character_foe_id: 9, token_id: "token-a" }), false);
assert.equal(petPanel._shows({ character_id: 1, character_foe_id: null }), true);

const opened = [];
const routing = {
  characterPanel: {
    hasFoes: true, hasPets: true,
    open: (...args) => opened.push(["character", ...args]),
    openPet: (...args) => opened.push(["pet", ...args]),
    openFoe: (...args) => opened.push(["foe", ...args]),
  },
  access: new Access({ me: { user_id: 5, is_gm: false }, characters: [1] }),
  myCharacters: [{ id: 1, name: "Zora" }],
  _characterName: () => "Zora",
  _syncCharacterButton() {},
  canOpenCharacter: Table.prototype.canOpenCharacter,
};
const ownPet = { kind: "token", id: "token-a", data: { character_foe_id: 9, owner_character_id: 1, name: "Ash", hidden: false, fogged: false } };
assert.equal(Table.prototype.canOpenCharacter.call(routing, ownPet), true);
Table.prototype.openCharacter.call(routing, ownPet);
assert.deepEqual(opened, [["pet", "token-a", 9, "Ash"]]);
const ownCharacter = { kind: "token", id: "character-token", data: { character_id: 1, name: "Zora" } };
Table.prototype.openCharacter.call(routing, ownCharacter);
assert.deepEqual(opened.at(-1), ["character", 1, "Zora"]);
assert.equal(Table.prototype.canOpenCharacter.call(routing, { ...ownPet, data: { ...ownPet.data, owner_character_id: 2 } }), false);
assert.equal(Table.prototype.canOpenCharacter.call(routing, { ...ownPet, data: { ...ownPet.data, hidden: true } }), false);
assert.equal(Table.prototype.canOpenCharacter.call(routing, { ...ownPet, data: { ...ownPet.data, fogged: true } }), false);
routing.access.me.is_gm = true;
assert.equal(Table.prototype.canOpenCharacter.call(routing, { ...ownPet, data: { ...ownPet.data, hidden: true } }), true);
routing.access.setLocked(true);
assert.equal(Table.prototype.canOpenCharacter.call(routing, ownPet), false);

let badgeOpens = 0;
let badgePortraits = 0;
const hud = new Hud(root, {
  onZoomIn() {}, onZoomOut() {}, onFit() {}, onEnableSound() {}, onToggleRuler() {}, onViews() {},
  onToggleCharacter: () => badgeOpens++,
  onPortrait: () => badgePortraits++,
});
hud.setCharacter(true, false);
hud.setCharacterLook({ name: "Zora", image: null, health: null });
assert.equal(hud.characterFrame.hidden, false);
assert.equal(hud.characterPortraitButton.attributes["aria-label"], "View portrait of Zora");
hud.character.listeners.get("click")();
hud.characterPortraitButton.listeners.get("click")();
assert.equal(badgeOpens, 1);
assert.equal(badgePortraits, 1);

// A viewer on a touch screen neither selects nor hovers: a tap on a visible character or foe token
// shows its portrait button beside it, a tap elsewhere hides it.
globalThis.requestAnimationFrame = () => 1;
const viewerTokens = [
  { id: "hero", kind: "token", data: { character_id: 5, name: "Hero", x: 100, y: 100, width: 64, height: 64, rotation: 0 } },
  { id: "wolf", kind: "token", data: { foe_id: 9, name: "Wolf", x: 400, y: 100, width: 64, height: 64, rotation: 0 } },
];
for (const object of viewerTokens) object.serializeTransform = () => ({ ...object.data });
const viewerAccess = new Access({ role: "viewer" });
const viewerStore = {
  access: viewerAccess,
  all: () => viewerTokens,
  get: (id) => viewerTokens.find((object) => object.id === id),
  on() {},
};
const viewerCamera = {
  scale: 1, rect: { left: 0, top: 0, width: 800, height: 600 }, on() {},
  worldToScreen: (x, y) => ({ x, y }),
};
const viewerOpened = [];
const viewerTransformer = new Transformer({
  overlay: new Element(), camera: viewerCamera, store: viewerStore,
  selection: { ids: new Set(), size: 0, has: () => false, on() {} }, sync: {}, canEdit: () => false,
  portrait: { allowed: (object) => Table.prototype._portraitAllowed.call({ access: viewerAccess }, object), open: (object) => viewerOpened.push(object.id) },
});
const viewer = {
  access: viewerAccess,
  store: viewerStore,
  camera: viewerCamera,
  viewport: new Element(),
  overlay: new Element(),
  transformer: viewerTransformer,
  _portraitAllowed: Table.prototype._portraitAllowed,
};
const viewerTaps = new TouchTaps(viewer);
viewerTaps.doubleTap = () => { throw new Error("a viewer's tap is no double-tap"); };
document.elementFromPoint = () => ({ closest: () => null });
const tap = (x, y, moved = false) => {
  viewerTaps.tap = { pointerId: 1, x, y, moved };
  viewerTaps.tapEnd({ pointerId: 1 });
  viewerTransformer.update();
};
tap(132, 132);
assert.equal(viewerTransformer.portraitAction.hidden, false);
assert.equal(viewerTransformer.portraitAction.dataset.portraitFor, "hero");
assert.equal(Number.parseFloat(viewerTransformer.portraitAction.style.left), 164 + 10);
viewerTransformer.portraitAction.listeners.get("click")();
assert.deepEqual(viewerOpened, ["hero"]);
tap(140, 300, true);
assert.equal(viewerTransformer.portraitAction.hidden, false);
tap(432, 132);
assert.equal(viewerTransformer.portraitAction.hidden, false);
assert.equal(viewerTransformer.portraitAction.dataset.portraitFor, "wolf");
tap(132, 132);
tap(600, 500);
assert.equal(viewerTransformer.portraitAction.hidden, true);
tap(132, 132);
viewerTokens[0].data.fogged = true;
viewerTransformer.update();
assert.equal(viewerTransformer.portraitAction.hidden, true);
