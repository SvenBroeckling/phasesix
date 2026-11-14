// GM info's client constants, printed for test_js_clients to match the server's (protocol,
// convert.py, plot_items): the pin's size and icons, the conversion's constants and the height of
// notes made from GM info for a few texts. Every icon has its own sigil, a section its bookmark.
import assert from "node:assert/strict";

const { GM_INFO_SIZE } = await import("../static/table/js/objects/GmInfoObject.js");
const { GM_INFO_ICONS } = await import("../static/table/js/GmInfoCard.js");
const { gmInfoIcon } = await import("../static/table/js/objects/icons.js");
const convert = await import("../static/table/js/objects/convert.js");

const sigils = GM_INFO_ICONS.map((name) => gmInfoIcon({ icon: name }));
assert.equal(new Set(sigils).size, GM_INFO_ICONS.length, "every icon has its own sigil");
assert.equal(gmInfoIcon({ icon: "clue", section: true }), "section");
assert.equal(gmInfoIcon({ icon: "unknown" }), gmInfoIcon({ icon: "info" }));
assert.equal(gmInfoIcon(null), gmInfoIcon({ icon: "info" }));

/** Texts whose note height both sides compute (test_js_clients.NOTE_HEIGHT_TEXTS). */
const texts = ["", "x\n", "a".repeat(100), "one\ntwo\n\nthree\n", `a\r\nb\u2028c${"y".repeat(300)}`, "line\n".repeat(10)];
console.log(JSON.stringify({
  size: GM_INFO_SIZE,
  icons: GM_INFO_ICONS,
  anchorOffset: convert.ANCHOR_OFFSET,
  maxConvert: convert.MAX_CONVERT,
  maxText: convert.GM_INFO_MAX_TEXT,
  maxName: convert.MAX_NAME,
  maxCoordinate: convert.MAX_COORDINATE,
  noteWidth: convert.NOTE_WIDTH,
  noteHeights: convert.NOTE_HEIGHTS,
  noteLineCharacters: convert.NOTE_LINE_CHARACTERS,
  noteLineHeight: convert.NOTE_LINE_HEIGHT,
  noteHeightOf: texts.map(convert.noteHeight),
}));
