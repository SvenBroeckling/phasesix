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
  }
  set className(value) { this.classes = new Set(value.split(" ")); }
  get className() { return [...this.classes].join(" "); }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(name, callback) { this.listeners.set(name, callback); }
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
globalThis.document = {
  documentElement: { lang: "en" },
  activeElement: null,
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
};
const keys = [];
globalThis.window = {
  location: { origin: "http://table.test" },
  addEventListener: (type, listener) => { if (type === "keydown") keys.push(listener); },
  setTimeout: () => 1,
  clearTimeout() {},
};

const { Showcase } = await import("../static/table/js/Showcase.js");
const { CharacterPanel } = await import("../static/table/js/CharacterPanel.js");
const { Hud } = await import("../static/table/js/Hud.js");
const { Table } = await import("../static/table/js/Table.js");

const root = new Element();
root.isConnected = true;
const trigger = new Element("button");
document.activeElement = trigger;
let broadcasts = 0;
const showcase = new Showcase({ root, isGm: () => true, onHideAll: () => broadcasts++ });
showcase.openPrivate({ name: "Zora", image_url: "/media/zora-full.png" });
await Promise.resolve();
assert.equal(showcase.isOpen, true);
assert.equal(showcase.hideAllButton.hidden, true);
assert.equal(showcase.element.attributes["aria-modal"], "true");
assert.equal(showcase.stage.children[0].querySelector("img").src, "/media/zora-full.png");
assert.equal(document.activeElement, showcase.closeButton);
assert.equal(broadcasts, 0);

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

// Another character's whole portrait is fetched for a token the user sees; their own comes with
// the page; without a whole portrait the token image shows.
const portraits = [];
const fetched = [];
const tokens = [
  { id: "wren", kind: "token", data: { character_id: 2, name: "Wren", url: "/media/wren-thumb.png" } },
  { id: "secret", kind: "token", data: { character_id: 3, name: "Secret", hidden: true } },
  { id: "blank", kind: "token", data: { character_id: 4, name: "Blank", url: "/media/blank-thumb.png" } },
];
const table = {
  myCharacters: [{ id: 1, name: "Zora", image_url: "/media/zora-thumb.png", full_image_url: "/media/zora-full.png" }],
  store: { me: { is_gm: false }, all: () => tokens, get: (id) => tokens.find((token) => token.id === id) },
  showcase: { openPrivate: (portrait) => portraits.push(portrait) },
  sync: {
    showcase: () => { throw new Error("private portrait was broadcast"); },
    fetchPortrait: async (id) => { fetched.push(id); return id === "wren" ? "/media/wren-full.png" : null; },
  },
  _portraitAllowed: Table.prototype._portraitAllowed,
};
for (const id of [1, 2, 3, 4]) await Table.prototype.showPrivatePortrait.call(table, id);
assert.deepEqual(portraits, [
  { name: "Zora", image_url: "/media/zora-full.png" },
  { name: "Wren", image_url: "/media/wren-full.png" },
  { name: "Blank", image_url: "/media/blank-thumb.png" },
]);
assert.deepEqual(fetched, ["wren", "blank"]);
table.store.me.is_gm = true;
await Table.prototype.showPrivatePortrait.call(table, 3);
assert.deepEqual(portraits.at(-1), { name: "Secret", image_url: null });
// Hidden while the portrait loaded: the viewer stays closed.
table.store.me.is_gm = false;
table.sync.fetchPortrait = async () => { tokens[0].data.hidden = true; return "/media/wren-full.png"; };
await Table.prototype.showPrivatePortrait.call(table, 2);
assert.equal(portraits.length, 4);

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
  store: { me: { is_gm: false } },
  myCharacters: [{ id: 1, name: "Zora" }],
  isViewer: false,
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
routing.store.me.is_gm = true;
assert.equal(Table.prototype.canOpenCharacter.call(routing, { ...ownPet, data: { ...ownPet.data, hidden: true } }), true);
routing.isViewer = true;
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
