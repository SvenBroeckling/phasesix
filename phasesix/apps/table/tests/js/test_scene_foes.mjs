// Foes at an offline table (OfflineSync, the dev harness and the sandbox's base): "place N" from
// a scene works like the server's `table:plot_foe_add`, and the world foe search filters by role
// and tier like `table:world_foes`. Also the adventure picker's count field rule.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout, addEventListener() {}, removeEventListener() {} });
const { OfflineSync, freeSpots, sceneFoeNames } = await import("../../static/table/js/OfflineSync.js");
const { readCount } = await import("../../static/table/js/AdventurePicker.js");

const GHOUL = { id: 5, name: "Ghoul", image_url: null, health: 14, type: "Undead", role: "bruiser", role_display: "Bruiser", tier: 2 };
const plot = {
  name: "Crypt",
  elements: [
    { id: 1, name: "Hall", depth: 0, has_player_summary: false, has_gm_notes: false, locations: [], handouts: [], foes: [{ ...GHOUL, count: 3, is_visible: true }] },
  ],
};

test("placing a scene's foe makes that many numbered tokens with full health on free cells", async () => {
  const blocker = { id: "pc", kind: "token", layer: "tokens", x: 50, y: -50, width: 100, height: 100, controlled_by: [], data: {} };
  const sync = new OfflineSync({ table: { id: 1 }, plot, objects: [blocker] });
  /** @type {any[]} */
  const upserts = [];
  sync.on("message", (message) => message.type === "object.upserted" && upserts.push(message.object));
  const tokens = await sync.addSceneFoe({ x: 0, y: 0, element: 1, foe: 5, count: 3, hidden: true });
  assert.deepEqual(tokens.map((token) => token.name), ["Ghoul 1", "Ghoul 2", "Ghoul 3"]);
  assert.ok(tokens.every((token) => token.foe_id === 5 && token.hidden && token.data.health.value === 14 && token.data.health.max === 14));
  // Each its own health, not one shared object.
  sync.objects.get(tokens[0].id).data.health.value = 1;
  assert.equal(sync.objects.get(tokens[1].id).data.health.value, 14);
  // The first on the drop point, none on the character's token or on each other.
  assert.deepEqual([tokens[0].x, tokens[0].y], [-50, -50]);
  const boxes = [blocker, ...tokens];
  for (const [i, a] of boxes.entries()) {
    for (const b of boxes.slice(i + 1)) {
      const apart = a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y;
      assert.ok(apart, `${a.name || a.id} and ${b.name} overlap`);
    }
  }
  await new Promise((resolve) => setTimeout(resolve, 5));
  assert.equal(upserts.length, 3, "each token is broadcast");

  // Placed again, the numbers go on: no two tokens of the foe share a name.
  const one = await sync.addSceneFoe({ x: 900, y: 900, element: 1, foe: 5, count: 1 });
  assert.deepEqual([one.length, one[0].name, one[0].hidden], [1, "Ghoul 4", false]);
  const more = await sync.addSceneFoe({ x: 1900, y: 900, element: 1, foe: 5, count: 2 });
  assert.deepEqual(more.map((token) => token.name), ["Ghoul 5", "Ghoul 6"]);

  // Alone on a table without the foe, a single token keeps the foe's name.
  const empty = new OfflineSync({ table: { id: 1 }, plot });
  const single = await empty.addSceneFoe({ x: 0, y: 0, element: 1, foe: 5, count: 1 });
  assert.equal(single[0].name, "Ghoul");
  const next = await empty.addSceneFoe({ x: 900, y: 0, element: 1, foe: 5, count: 1 });
  assert.equal(next[0].name, "Ghoul 1", "a plain token of the foe is there: the next gets a number");
});

test("scene foe names go on from the foe's highest number, like the server's", () => {
  // The cases of apps/table/tests/test_plot_items.py (test_scene_foe_names_go_on_from_the_foes_tokens).
  // As long as a token name can be with a number up to 9.
  const long = "x".repeat(118);
  const cases = [
    ["first one", 1, [], ["Skelett"]],
    ["first three", 3, [], ["Skelett 1", "Skelett 2", "Skelett 3"]],
    ["after three", 2, ["Skelett 1", "Skelett 3"], ["Skelett 4", "Skelett 5"]],
    ["after the plain name", 1, ["Skelett"], ["Skelett 1"]],
    ["three after it", 2, ["Skelett"], ["Skelett 1", "Skelett 2"]],
    ["one after numbers", 1, ["Skelett 2"], ["Skelett 3"]],
    // A hand-set name, or one of another name, takes no number.
    ["other names", 1, ["Knochenmann", "Skelettkrieger 7"], ["Skelett"]],
    ["cut for the number", 2, [`${long} 9`], [`${long.slice(0, -1)} 10`, `${long.slice(0, -1)} 11`]],
    ["after a cut one", 1, [`${long.slice(0, -1)} 11`], [`${long.slice(0, -1)} 12`]],
    // "07" is 7.
    ["a padded number", 1, ["Skelett 07"], ["Skelett 8"]],
  ];
  for (const [name, count, taken, expected] of cases) {
    assert.deepEqual(sceneFoeNames(name.includes("cut") ? long : "Skelett", count, taken), expected, name);
  }
});

test("placing refuses a bad count, an unknown foe and a player", async () => {
  const sync = new OfflineSync({ table: { id: 1 }, plot });
  for (const count of [0, 100, 2.5]) {
    await assert.rejects(sync.addSceneFoe({ x: 0, y: 0, element: 1, foe: 5, count }), /between 1 and 99/);
  }
  await assert.rejects(sync.addSceneFoe({ x: 0, y: 0, element: 1, foe: 6, count: 1 }));
  await assert.rejects(sync.addSceneFoe({ x: 0, y: 0, element: 2, foe: 5, count: 1 }));
  const player = new OfflineSync({ table: { id: 1 }, plot, me: { user_id: 2, is_gm: false } });
  await assert.rejects(player.addSceneFoe({ x: 0, y: 0, element: 1, foe: 5, count: 1 }));
  assert.equal(sync.objects.size + player.objects.size, 0);
});

test("the world foe search filters by role and tier", async () => {
  const worldFoes = [
    { ...GHOUL, id: 1, name: "Troll", role: "bruiser", tier: 3 },
    { ...GHOUL, id: 2, name: "Priest", role: "leader", tier: 2 },
    { ...GHOUL, id: 3, name: "Wisp", role: null, role_display: null, tier: null },
  ];
  const sync = new OfflineSync({ table: { id: 1 }, worldFoes });
  const names = async (query, filters) => (await sync.fetchWorldFoes(query, filters)).foes.map((foe) => foe.name);
  assert.deepEqual(await names(""), ["Troll", "Priest", "Wisp"]);
  assert.deepEqual(await names("", { role: "leader" }), ["Priest"]);
  assert.deepEqual(await names("", { tier: 3 }), ["Troll"]);
  assert.deepEqual(await names("", { role: "", tier: null }), ["Troll", "Priest", "Wisp"], "empty filters filter nothing");
  assert.deepEqual(await names("w", { role: "bruiser" }), []);
});

test("free spots fill rings around the drop point, nearest first", () => {
  const spots = freeSpots([], 0, 0, 10, 9);
  assert.deepEqual(spots[0], { x: 0, y: 0 });
  assert.deepEqual(new Set(spots.map((spot) => `${spot.x},${spot.y}`)).size, 9);
  assert.ok(spots.slice(1, 5).every((spot) => Math.abs(spot.x) + Math.abs(spot.y) === 10), "the four sides before the corners");
});

test("the count field takes whole numbers from 1 to 99", () => {
  assert.deepEqual(["1", " 7 ", "99"].map(readCount), [1, 7, 99]);
  assert.deepEqual(["", "0", "100", "2.5", "-3", "3e1", "x"].map(readCount), [null, null, null, null, null, null, null]);
});
