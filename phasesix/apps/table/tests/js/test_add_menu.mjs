// The "Add" menu (AddMenu.js) with the table's entries (Table._addEntries): every entry has an
// icon and a headed group, hidden entries leave no empty group, and the arrows skip the headings.
import assert from "node:assert/strict";
import test from "node:test";

/** Just enough DOM for the menu: elements with children, attributes and listeners. */
class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.listeners = {};
    this.style = {};
    this.hidden = false;
    this.id = "";
    this.className = "";
    this.textContent = "";
    this.classList = { add() {}, remove() {}, toggle() {}, contains: () => false };
  }
  get childElementCount() { return this.children.length; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  contains(node) { return node === this || this.children.some((child) => child.contains?.(node)); }
  focus() { globalThis.document.activeElement = this; }
  click() { for (const listener of this.listeners.click ?? []) listener({}); }
  getBoundingClientRect() { return { left: 0, top: 0, right: 100, bottom: 30, width: 100, height: 30 }; }
  /** Only the selector the menu uses: its entries. */
  querySelectorAll(selector) {
    assert.equal(selector, "button");
    return this.children.flatMap((child) => [...(child.tagName === "BUTTON" ? [child] : []), ...(child.querySelectorAll?.("button") ?? [])]);
  }
}
globalThis.document = {
  documentElement: { lang: "en" },
  activeElement: null,
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
};
globalThis.window = { addEventListener() {}, removeEventListener() {} };

const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { ADD_GROUPS } = await import("../../static/table/js/Table.js");
const { AddMenu } = await import("../../static/table/js/AddMenu.js");

/** The menu as text: "## heading" for a group's heading, "---" for a line, else entry ids. */
function outline(menu) {
  const walk = (element) => element.children.flatMap((child) => {
    if (child.className === "table-menu__separator") return ["---"];
    if (child.className === "table-menu__heading") return [`## ${child.textContent}`];
    if (child.tagName === "BUTTON") return [child.dataset.entry];
    return walk(child);
  });
  return walk(menu.element);
}

function menuFor(table) {
  const menu = new AddMenu(new Element("div"), new Element("button"), table._addEntries(), { headings: ADD_GROUPS, onFiles() {} });
  table.addMenu = menu;
  return menu;
}

const gmTable = () => fakeTable({ store: fakeStore({ me: { user_id: 1, is_gm: true } }), uploader: { enabled: () => true } });
const playerTable = (permissions = null) => {
  const table = fakeTable({ store: fakeStore({ me: { user_id: 2, is_gm: false } }), uploader: { enabled: () => false } });
  table.access.update({ permissions });
  return table;
};

test("every entry has an icon and a group with a heading", () => {
  for (const entry of gmTable()._addEntries()) {
    assert.ok(entry.icon, `${entry.id} has no icon`);
    assert.ok(Object.hasOwn(ADD_GROUPS, entry.group), `${entry.id} has no headed group`);
  }
});

test("the GM sees every group under its heading, a player only the groups with entries left", () => {
  assert.deepEqual(outline(menuFor(gmTable())), [
    "## Pieces", "tokens", "props", "dice", "---",
    "## Notes & media", "media", "note", "label", "gminfo", "---",
    "## Draw & mark", "marker", "measure", "path", "---",
    "## Sources", "adventure", "world",
  ]);
  // By default players may place dice but not add notes or paths: that group is gone with its
  // heading and line.
  assert.deepEqual(outline(menuFor(playerTable())), ["## Pieces", "dice", "---", "## Draw & mark", "marker", "measure"]);
  assert.deepEqual(outline(menuFor(playerTable({ note: { create: true }, path: { create: true }, die: { create: false } }))), [
    "## Notes & media", "note", "---", "## Draw & mark", "marker", "measure", "path",
  ]);
  // "Text" makes a label: a note of the style "label" that starts with its text being written,
  // so it needs the style and text switches too.
  assert.deepEqual(outline(menuFor(playerTable({ note: { create: true, style: true }, die: { create: false } }))), [
    "## Notes & media", "note", "---", "## Draw & mark", "marker", "measure",
  ]);
  assert.deepEqual(outline(menuFor(playerTable({ note: { create: true, style: true, text: true }, die: { create: false } }))), [
    "## Notes & media", "note", "label", "---", "## Draw & mark", "marker", "measure",
  ]);

  // A group is named by its heading, which is no entry.
  const [group] = menuFor(gmTable()).element.children;
  const [heading] = group.children;
  assert.deepEqual([group.getAttribute("role"), group.getAttribute("aria-labelledby")], ["group", heading.id]);
  assert.deepEqual([heading.getAttribute("aria-hidden"), heading.id], ["true", "table-add-menu-pieces"]);
});

test("the arrows move over the entries only, across the groups and around", () => {
  const menu = menuFor(gmTable());
  menu.open();
  const focused = () => document.activeElement.dataset.entry;
  const press = (key) => menu._key({ key, preventDefault() {}, stopPropagation() {} });
  assert.equal(focused(), "tokens");
  press("ArrowDown");
  press("ArrowDown");
  press("ArrowDown");
  assert.equal(focused(), "media");
  press("ArrowUp");
  press("ArrowUp");
  press("ArrowUp");
  press("ArrowUp");
  assert.equal(focused(), "world");
  press("Home");
  assert.equal(focused(), "tokens");
});

test("Text sends only what the user may set: the label style's defaults do the rest", async () => {
  const remembered = { font: "pirate", size: "3xl", align: "right", ink: "red" };
  /** The data and box a new label is created with by a user of `table`. */
  const created = async (table) => {
    let sent = null;
    table.sync = { create: async (kind, props) => { sent = { kind, ...props }; return null; } };
    table.looks = { get: (kind) => (kind === "label" ? remembered : {}) };
    await table.addLabel({ x: 0, y: 0 });
    return sent;
  };
  // A player with just the switches that show "Text": style and text, nothing of the look.
  const minimal = await created(playerTable({ note: { create: true, style: true, text: true } }));
  assert.deepEqual(minimal.data, { style: "label", text: "" });
  // The box is sized for what the label shows then: the label style's own size (xl, 32 px).
  assert.deepEqual([minimal.kind, minimal.width, minimal.height], ["note", 339, 40]);
  // With the look switches, the remembered look comes along.
  const all = await created(playerTable({ note: { create: true, style: true, text: true, font: true, size: true, align: true, color: true } }));
  assert.deepEqual(all.data, { ...remembered, style: "label", text: "" });
  assert.equal(all.height, 90);
  assert.deepEqual((await created(gmTable())).data, { ...remembered, style: "label", text: "" });
});
