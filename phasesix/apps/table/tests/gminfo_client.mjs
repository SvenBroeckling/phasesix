// GM info's client constants, printed for test_js_clients to match protocol.GMINFO_SIZE and
// GMINFO_ICONS; and every icon has its own sigil, a section its bookmark.
import assert from "node:assert/strict";

const { GM_INFO_SIZE } = await import("../static/table/js/objects/GmInfoObject.js");
const { GM_INFO_ICONS } = await import("../static/table/js/GmInfoCard.js");
const { gmInfoIcon } = await import("../static/table/js/objects/icons.js");

const sigils = GM_INFO_ICONS.map((name) => gmInfoIcon({ icon: name }));
assert.equal(new Set(sigils).size, GM_INFO_ICONS.length, "every icon has its own sigil");
assert.equal(gmInfoIcon({ icon: "clue", section: true }), "section");
assert.equal(gmInfoIcon({ icon: "unknown" }), gmInfoIcon({ icon: "info" }));
assert.equal(gmInfoIcon(null), gmInfoIcon({ icon: "info" }));
console.log(JSON.stringify({ size: GM_INFO_SIZE, icons: GM_INFO_ICONS }));
