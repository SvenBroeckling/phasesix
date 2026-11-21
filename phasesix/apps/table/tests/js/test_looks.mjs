// What a table shows of its members' looks: the presence dots' colours, markers that follow their
// creator's colour, and whose frame the game master's tokens wear; and the looks a user last gave
// notes and text labels, remembered for the next one.
import assert from "node:assert/strict";
import test from "node:test";

const { fakeStore, fakeTable } = await import("./fakes.mjs");
const { PresenceDots } = await import("../../static/table/js/PresenceDots.js");
const { tokenLooks } = await import("../../static/table/js/objects/tokenFrames.js");
const { automaticColor, setUserColors } = await import("../../static/table/js/userColors.js");
const { RememberedLooks } = await import("../../static/table/js/rememberedLooks.js");

/** @param {object} fields */
const person = (fields) => ({ key: "u7", user_id: 7, name: "x", role: "player", color: null, rtt: null, count: 1, ...fields });
const dotColor = (fields) => PresenceDots.prototype.color.call({}, person(fields));

test("a member's dot follows the looks, also back to the automatic colour", () => {
  setUserColors({ 7: "#112233" });
  for (const role of ["gm", "player"]) assert.equal(dotColor({ role }), "#112233");
  // The member gave the colour up: the looks drop it. A colour the server still sends with the
  // person (an entry made when they connected) must not bring it back.
  setUserColors({});
  for (const role of ["gm", "player"]) {
    assert.equal(dotColor({ role }), automaticColor(7));
    assert.equal(dotColor({ role, color: "#112233" }), automaticColor(7));
  }
});

test("a viewer's dot shows the colour sent with them, a visitor's is grey", () => {
  setUserColors({});
  assert.equal(dotColor({ role: "viewer", color: "#445566" }), "#445566");
  assert.equal(dotColor({ role: "viewer" }), automaticColor(7));
  assert.equal(dotColor({ role: "viewer", user_id: null, color: "#445566" }), "var(--table-muted)");
});

test("markers without a colour of their own are drawn again, nothing else", () => {
  const drawn = [];
  const object = (id, kind, data) => ({ id, kind, data: { id, kind, data }, renderContent: () => drawn.push(id) });
  const table = fakeTable({
    store: fakeStore({
      objects: [
        object("follows", "marker", { group: "position", style: "pin", color: null }),
        object("unset", "marker", { group: "position", style: "pin" }),
        object("keeps", "marker", { group: "position", style: "pin", color: "#ff6b6b" }),
        object("token", "token", {}),
        object("note", "note", { color: null }),
      ],
    }),
  });
  table._refreshMarkers();
  assert.deepEqual(drawn, ["follows", "unset"]);
});

test("the game master's tokens wear one frame: only its owner's choice shows on them", () => {
  const gm = (userId) => fakeTable({ store: fakeStore({ me: { user_id: userId, is_gm: true } }) });
  // The campaign's creator, or the author of a master plot: their frame is the GM's.
  tokenLooks.set({ gm: "arcane", gm_id: 1, characters: { 5: "vine" } });
  gm(1)._showOwnFrame("gears");
  assert.equal(tokenLooks.gm, "gears");
  assert.equal(tokenLooks.gmId, 1);
  assert.equal(tokenLooks.characters.get(5), "vine");
  // Another game master of a master plot's table chooses a frame: the tokens keep the author's.
  tokenLooks.set({ gm: "arcane", gm_id: 1, characters: {} });
  gm(2)._showOwnFrame("gears");
  assert.equal(tokenLooks.gm, "arcane");
  assert.equal(tokenLooks.gmId, 1);
  // Looks that name nobody (the sandbox): the frame is the user's own.
  tokenLooks.set({ gm: "arcane", characters: {} });
  assert.equal(tokenLooks.gmId, null);
  gm(2)._showOwnFrame("gears");
  assert.equal(tokenLooks.gm, "gears");
  // A player's frame goes on their characters, never on the GM's tokens.
  tokenLooks.set({ gm: "arcane", gm_id: 1, characters: { 5: "vine" } });
  const player = fakeTable({ store: fakeStore({ me: { user_id: 3, is_gm: false } }) });
  player.myCharacters = [{ id: 5 }];
  player._showOwnFrame("neon");
  assert.equal(tokenLooks.gm, "arcane");
  assert.equal(tokenLooks.gmId, 1);
  assert.equal(tokenLooks.characters.get(5), "neon");
});

test("a paper's look and a text label's are remembered apart", () => {
  const looks = new RememberedLooks(() => 1);
  looks.remember("note", { style: "parchment", font: "serif", color: "#ffeeaa" });
  looks.remember("label", { size: "3xl", ink: "red", font: "pirate", style: "label", color: "#000000" });
  // A label's look never names its style or a paper colour.
  assert.deepEqual(looks.get("note"), { style: "parchment", font: "serif", color: "#ffeeaa" });
  assert.deepEqual(looks.get("label"), { size: "3xl", ink: "red", font: "pirate" });
  // A paper's look never takes the label style, even from a stale entry: "Note" adds a paper.
  looks.remember("note", { style: "label", ink: "blue" });
  assert.deepEqual(looks.get("note"), { font: "serif", color: "#ffeeaa" });
});
