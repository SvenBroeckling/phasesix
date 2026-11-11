import assert from "node:assert/strict";
import { MARKER_STYLES } from "../static/table/js/objects/markerStyles.js";
import { automaticColor } from "../static/table/js/userColors.js";

class Element {
  constructor(tag = "div") {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.listeners = new Map();
    this.classes = new Set();
    this.properties = {};
    this.style = { setProperty: (key, value) => { this.properties[key] = value; } };
    this.classList = { add: (name) => this.classes.add(name) };
    this.hidden = false;
  }
  set className(value) { this.classes = new Set(value.split(" ")); }
  setAttribute(key, value) { this.attributes[key] = value; }
  append(...children) { for (const child of children) { child.parent = this; this.children.push(child); } }
  replaceChildren(...children) { this.children = []; this.append(...children); }
  addEventListener(type, callback) {
    const list = this.listeners.get(type) || [];
    list.push(callback);
    this.listeners.set(type, list);
  }
  querySelectorAll(tag) {
    return this.children.flatMap((child) => [
      ...(child.tag === tag ? [child] : []), ...child.querySelectorAll(tag),
    ]);
  }
  cloneNode(deep) {
    const copy = new Element(this.tag);
    copy.attributes = { ...this.attributes };
    copy.classes = new Set(this.classes);
    // Like the DOM: data-* attributes and inline styles come along.
    copy.dataset = { ...this.dataset };
    copy.properties = { ...this.properties };
    if (deep) copy.append(...this.children.map((child) => child.cloneNode(true)));
    return copy;
  }
  focus() { document.activeElement = this; }
  click() { for (const callback of this.listeners.get("click") || []) callback({ target: this }); }
  remove() { this.parent.children = this.parent.children.filter((child) => child !== this); }
}

globalThis.document = {
  activeElement: null,
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
};
const keyListeners = new Set();
globalThis.window = {
  addEventListener: (type, callback) => { if (type === "keydown") keyListeners.add(callback); },
  removeEventListener: (type, callback) => { if (type === "keydown") keyListeners.delete(callback); },
};
function key(name, extra = {}) {
  const event = {
    key: name, shiftKey: false, prevented: false, stopped: false,
    preventDefault() { this.prevented = true; },
    stopImmediatePropagation() { this.stopped = true; },
    ...extra,
  };
  for (const listener of keyListeners) listener(event);
  return event;
}

const { MarkerStylePicker } = await import("../static/table/js/MarkerStylePicker.js");
const labels = {
  title: "Choose a marker", chooseGroup: "Which group?", chooseStyle: "Which style?",
  back: "Back", cancel: "Cancel", groups: { position: "Map position", effect: "Visual effect" },
  styles: Object.fromEntries(Object.entries(MARKER_STYLES).map(([group, styles]) => [
    group, Object.fromEntries(styles.map((style) => [style, `Named ${style.replaceAll("-", " ")}`])),
  ])),
};
const root = new Element();
const trigger = new Element("button");
document.activeElement = trigger;
assert.throws(() => new MarkerStylePicker({ root, labels: { ...labels, styles: { ...labels.styles, effect: {} } } }), /missing marker style name/);
assert.throws(() => new MarkerStylePicker({ root, labels: { ...labels, groups: { ...labels.groups, position: "" } } }), /missing marker group name/);

const picker = new MarkerStylePicker({ root, labels, color: "#aabbcc" });
assert.equal(picker.element.hidden, true);
assert.equal(picker.dialog.attributes.role, "dialog");
assert.equal(picker.dialog.attributes["aria-modal"], "true");
assert.equal(picker.dialog.attributes["aria-labelledby"], picker.dialog.children[0].id);
assert.equal(picker.dialog.attributes["aria-describedby"], picker.prompt.id);
let choice = picker.open();
assert.equal(picker.open(), choice, "repeated open keeps the same pending choice");
assert.equal(picker.stage, "group");
assert.equal(picker.grid.children.length, 2);
assert.equal(document.activeElement, picker.grid.children[0]);
assert.equal(picker.grid.children[0].children[1].textContent, "Map position");
assert.equal(picker.grid.children[0].children[0].children[0].tag, "svg");
assert.equal(picker.grid.children[0].children[0].properties["--marker-color"], "#aabbcc");
picker.color = automaticColor(610);
picker.chooseGroup("position");
assert.equal(picker.grid.children[0].children[0].properties["--marker-color"], "hsl(360 85% 62%)");
picker.back();
picker.color = "hsl(137 85% 62%);url(evil)";
picker.chooseGroup("position");
assert.equal(picker.grid.children[0].children[0].properties["--marker-color"], "var(--table-accent)");
picker.back();
picker.color = "#aabbcc";
assert.equal(picker.chooseGroup("toString"), false);
picker.grid.children[1].click();
assert.equal(picker.stage, "style");
assert.equal(picker.grid.children.length, 11);
assert.deepEqual(picker.grid.children.map((button) => button.dataset.style), MARKER_STYLES.effect);
// Effects preview their area art (effectArt) on a dark tile, one per style.
assert.ok(picker.grid.children.every((button) => {
  const [swatch, name] = button.children;
  const art = swatch.children[0];
  return swatch.classes.has("table-marker-picker__swatch--effect") && art.classes.has(`table-effect--${button.dataset.style}`)
    && art.dataset.effect === button.dataset.style && name.textContent.startsWith("Named ");
}));
assert.equal(picker.grid.children[0].children[1].textContent, "Named fire");
assert.equal(picker.chooseStyle("effect", "unknown"), false);
// effectArt: a fresh, hidden element per call; unknown styles show a light; a colour is optional.
const { effectArt } = await import("../static/table/js/objects/effectArt.js");
for (const style of MARKER_STYLES.effect) {
  const art = effectArt(style);
  assert.notEqual(art, effectArt(style));
  assert.equal(art.attributes["aria-hidden"], "true");
  assert.ok(art.children.length > 0, style);
}
assert.equal(effectArt("unknown").dataset.effect, "light");
assert.equal(effectArt("portal", "#123456").properties["--marker-color"], "#123456");
assert.equal(effectArt("portal").properties["--marker-color"], undefined, "else the marker's colour is inherited");
assert.equal(picker.chooseStyle("position", "pin"), false);
assert.equal(picker.element.hidden, false);
assert.equal(key("ArrowDown").prevented, true);
assert.equal(document.activeElement, picker.grid.children[1]);
assert.equal(key("End").prevented, true);
assert.equal(document.activeElement, picker.actions.children.at(-1));
assert.equal(key("Tab").prevented, true);
assert.equal(document.activeElement, picker.grid.children[0]);
assert.equal(key("Tab", { shiftKey: true }).prevented, true);
assert.equal(document.activeElement, picker.actions.children.at(-1));
assert.equal(key("Backspace").prevented, true);
assert.equal(picker.stage, "group");
const escape = key("Escape");
assert.equal(escape.prevented, true);
assert.equal(escape.stopped, true, "cancel must not propagate to table selection shortcuts");
assert.equal(await choice, null);
assert.equal(picker.element.hidden, true);
assert.equal(document.activeElement, trigger);
assert.equal(keyListeners.size, 0);

choice = picker.open();
picker.chooseGroup("position");
assert.deepEqual(picker.grid.children.map((button) => button.dataset.style), MARKER_STYLES.position);
assert.equal(picker.chooseStyle("position", "ground-arrow"), true);
assert.deepEqual(await choice, { group: "position", style: "ground-arrow" });
assert.equal(picker.element.hidden, true);
choice = picker.open();
picker.element.listeners.get("pointerdown")[0]({ target: picker.element });
assert.equal(await choice, null);
picker.destroy();
assert.equal(root.children.length, 0);
