import assert from "node:assert/strict";

let svgPartsCreated = 0;
class Element {
  constructor(tag = "div") {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.classes = new Set();
    this.properties = {};
    this.style = { setProperty: (key, value) => { this.properties[key] = value; } };
    this.classList = {
      add: (...names) => names.forEach((name) => this.classes.add(name)),
      contains: (name) => this.classes.has(name),
      toggle: (name, on) => (on ? this.classes.add(name) : this.classes.delete(name)),
    };
  }
  set className(value) { this.classes = new Set(value.split(" ")); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = [...children]; }
  setAttribute(key, value) { this.attributes[key] = value; }
  querySelector() { return null; }
  cloneNode(deep) {
    const clone = new Element(this.tag);
    clone.attributes = { ...this.attributes };
    clone.classes = new Set(this.classes);
    // Like the DOM: data-* attributes and inline styles come along.
    clone.dataset = { ...this.dataset };
    clone.properties = { ...this.properties };
    if (deep) clone.children = this.children.map((child) => child.cloneNode(true));
    return clone;
  }
}
globalThis.document = {
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => { svgPartsCreated++; return new Element(tag); },
};

const { createObject } = await import("../static/table/js/objects/registry.js");
const { MARKER_STYLES } = await import("../static/table/js/objects/markerStyles.js");
const { markerColor } = await import("../static/table/js/objects/markerStyles.js");
const { automaticColor, setUserColors } = await import("../static/table/js/userColors.js");
const { MarkerObject } = await import("../static/table/js/objects/MarkerObject.js");

const wire = (id, group, style, color = "#a1b2c3") => ({
  id, kind: "marker", name: "", layer: "objects", x: 10, y: 20,
  width: 64, height: 64, rotation: 0, z: 1, hidden: false, locked: false,
  data: { group, style, color },
});

const paths = new Set();
for (const [group, styles] of Object.entries(MARKER_STYLES)) {
  assert.equal(styles.length, group === "effect" ? 11 : 10);
  for (const style of styles) {
    const marker = createObject(wire(`${group}:${style}`, group, style));
    assert.ok(marker instanceof MarkerObject);
    assert.equal(marker.content.dataset.group, group);
    assert.equal(marker.content.dataset.style, style);
    assert.equal(marker.content.properties["--marker-color"], "#a1b2c3");
    const art = marker.content.children[0];
    assert.equal(art.attributes["aria-hidden"], "true");
    if (group === "effect") {
      // An effect is area art (effectArt) that inherits the box's colour.
      assert.equal(art.dataset.effect, style);
      assert.equal(art.properties?.["--marker-color"], undefined);
    } else {
      // A layered pseudo-3D drawing tinted only through the mk-* classes, with an idle motion.
      assert.equal(art.tag, "svg");
      assert.ok([...art.classes].some((name) => /^table-marker__glyph--(bob|sway|breathe)$/.test(name)), style);
      assert.ok(art.children.length >= 4, style);
      assert.ok(art.children.every((part) => /\bmk-/.test(part.attributes.class) && !("fill" in part.attributes)), style);
      paths.add(art.children.map((part) => part.attributes.d).join(""));
    }
  }
}
assert.equal(paths.size, 10, "every position marker needs a distinct static silhouette");

const marker = createObject(wire("saved", "effect", "fire", "#123456"));
const originalGlyph = marker.content.children[0];
marker.applyPatch({ x: 70 });
assert.equal(marker.content.children[0], originalGlyph, "movement does not redraw artwork");
marker.applyPatch({ data: { color: "#fedcba" } });
assert.equal(marker.content.children[0], originalGlyph, "colour changes do not redraw artwork");
assert.equal(marker.content.properties["--marker-color"], "#fedcba");
const autoHue360 = automaticColor(610);
assert.equal(autoHue360, "hsl(360 85% 62%)", "user 610 reaches the rounded hue boundary");
marker.applyPatch({ data: { color: autoHue360 } });
assert.equal(marker.content.properties["--marker-color"], autoHue360);
marker.setData(wire("saved", "effect", "fire", autoHue360));
assert.equal(marker.content.properties["--marker-color"], autoHue360, "automatic saved colour survives reload");
marker.applyPatch({ data: { group: "position", style: "banner" } });
assert.equal(marker.content.properties["--marker-color"], autoHue360, "restyling preserves the saved hue");
assert.equal(markerColor("hsl(0 85% 62%)"), "hsl(0 85% 62%)");
for (const unsafe of ["hsl(361 85% 62%)", "hsl(1 100% 50%)", "hsl(1 85% 62%);color:red", "url(evil)", "#aabbcc;foo"]) {
  assert.equal(markerColor(unsafe), "var(--table-accent)");
}
// No colour of its own (its creator had none): the creator's colour now, like the dice tint.
const automatic = createObject({ ...wire("auto", "position", "pin", null), created_by_id: 610 });
assert.equal(automatic.content.properties["--marker-color"], autoHue360);
setUserColors({ 610: "#112233" });
automatic.applyPatch({ data: { style: "banner" } });
assert.equal(automatic.content.properties["--marker-color"], "#112233");
setUserColors({});
assert.equal(markerColor(null), "var(--table-accent)", "no colour and no creator");
// A table copy is the copier's but shows its creator's colour (data.color_user_id).
const copied = createObject({ ...wire("copy", "position", "pin", null), created_by_id: 1 });
copied.applyPatch({ data: { color_user_id: 610 } });
assert.equal(copied.content.properties["--marker-color"], autoHue360);
copied.applyPatch({ data: { color_user_id: null } });
assert.equal(copied.content.properties["--marker-color"], "var(--table-accent)", "its creator is gone");
marker.setData(wire("saved", "position", "banner", "#123456"));
assert.equal(marker.content.dataset.style, "banner", "reloaded state selects saved style");
assert.notEqual(marker.content.children[0], originalGlyph);
marker.applyPatch({ data: { color: "url(evil)" } });
assert.equal(marker.content.properties["--marker-color"], "var(--table-accent)");
const malformed = createObject(wire("bad", "__proto__", "<script>"));
assert.equal(malformed.content.dataset.group, "position");
assert.equal(malformed.content.dataset.style, "pin");

const before = svgPartsCreated;
for (let i = 0; i < 250; i++) createObject(wire(`bulk-${i}`, "position", "pin"));
assert.equal(svgPartsCreated, before, "bulk markers clone cached SVG instead of rebuilding it");
console.log(JSON.stringify(MARKER_STYLES));
