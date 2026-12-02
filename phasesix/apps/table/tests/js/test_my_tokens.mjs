// "Go to my token" on the character badge (myTokens.js): which tokens it cycles through.
import assert from "node:assert/strict";
import test from "node:test";

import { nextToken, ownTokens } from "../../static/table/js/myTokens.js";

const token = (id, characterId, extra = {}) => ({ id, kind: "token", data: { character_id: characterId, ...extra } });

test("only the user's own character tokens they see count", () => {
  const objects = [
    token("a", 7),
    token("other", 8),
    token("hidden", 7, { hidden: true }),
    token("fogged", 7, { fogged: true }),
    { id: "note", kind: "note", data: { character_id: 7 } },
    token("b", 9),
  ];
  assert.deepEqual(ownTokens(objects, [7, 9]).map((object) => object.id), ["a", "b"]);
  assert.deepEqual(ownTokens(objects, []), []);
});

test("each click goes to the next token, then from the first again", () => {
  const tokens = [token("a", 7), token("b", 7), token("c", 9)];
  const visited = [];
  let last = null;
  for (let click = 0; click < 4; click += 1) {
    last = nextToken(tokens, last).id;
    visited.push(last);
  }
  assert.deepEqual(visited, ["a", "b", "c", "a"]);
  // The last one went away: start at the first again.
  assert.equal(nextToken(tokens, "gone").id, "a");
  assert.equal(nextToken([], null), null);
});
