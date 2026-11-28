// The token picker's group headings (TokenPicker.render): a campaign table lists its player
// characters, a master plot's table its pregens under their own heading (MN1).
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document = {
  documentElement: { lang: "en" },
  createElement: (tag) => ({ tagName: tag, className: "", textContent: "" }),
};

const { TokenPicker } = await import("../../static/table/js/TokenPicker.js");

/** The headings `render` writes for `sources` on a master plot's table or not. */
function headings(master, sources) {
  const list = { children: [], replaceChildren() { this.children = []; }, append(...nodes) { this.children.push(...nodes); } };
  const picker = Object.assign(Object.create(TokenPicker.prototype), {
    sources,
    search: { value: "" },
    list,
    isMaster: () => master,
    _row: (source) => ({ className: "row", textContent: source.name }),
  });
  picker.render();
  return list.children.filter((node) => node.className === "table-token-picker__group").map((node) => node.textContent);
}

const SOURCES = [
  { kind: "character", id: 1, name: "Tilda" },
  { kind: "vehicle", id: 2, name: "Pickup" },
  { kind: "npc", id: 3, name: "Innkeeper" },
];

test("a campaign table heads its characters as player characters", () => {
  assert.deepEqual(headings(false, SOURCES), ["Player characters", "Vehicles", "NPCs"]);
});

test("a master plot's table heads its characters as predefined characters", () => {
  assert.deepEqual(headings(true, SOURCES), ["Predefined characters", "Vehicles", "NPCs"]);
});
