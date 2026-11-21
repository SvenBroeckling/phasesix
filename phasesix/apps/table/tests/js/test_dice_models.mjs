// The dice models' shapes and turns: every value of every die type has a face (the d4 a
// corner) of its own, and the turn for a value puts exactly that one on top, numeral upright.
// Also OfflineSync's dice rules (setting, rolling and tossing dice as the server does).
import assert from "node:assert/strict";
import test from "node:test";

import { BOX_FACE_AXES, DIE_SIDES, dieAtlasCell, dieGeometry, dieOrientation, dieShape, dieTop, dieValueOnTop, faceValues } from "../../static/table/js/diceModels.js";
import * as THREE from "../../static/table/js/vendor/three-0.169.0.module.min.js";

const range = (count) => Array.from({ length: count }, (_, index) => index + 1);
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

/** v turned by the quaternion q = [x, y, z, w], written out apart from the module's own. */
function rotate([x, y, z, w], [vx, vy, vz]) {
  const ix = w * vx + y * vz - z * vy;
  const iy = w * vy + z * vx - x * vz;
  const iz = w * vz + x * vy - y * vx;
  const iw = -x * vx - y * vy - z * vz;
  return [ix * w + iw * -x + iy * -z - iz * -y, iy * w + iw * -y + iz * -x - ix * -z, iz * w + iw * -z + ix * -y - iy * -x];
}

const close = (actual, expected, message) => actual.forEach((part, index) => assert.ok(Math.abs(part - expected[index]) < 1e-9, `${message}: ${actual} is not ${expected}`));

test("every value of every die has its own face or corner, and its turn puts it on top", () => {
  assert.deepEqual([...DIE_SIDES], [4, 6, 8, 10, 12, 20]);
  for (const sides of DIE_SIDES) {
    const shape = dieShape(sides);
    const tops = range(sides).map((value) => dieTop(sides, value));
    tops.forEach((top, index) => {
      for (const other of tops.slice(index + 1)) assert.ok(dot(top, other) < 0.999, `d${sides}: ${index + 1} shares its direction`);
    });
    for (const value of range(sides)) {
      for (const turn of [0, 0.7, -2.4]) {
        const quaternion = dieOrientation(sides, value, turn);
        assert.ok(Math.abs(Math.hypot(...quaternion) - 1) < 1e-9, `d${sides} ${value}: not a unit quaternion`);
        close(rotate(quaternion, dieTop(sides, value)), [0, 1, 0], `d${sides} ${value} turned ${turn}`);
        assert.equal(dieValueOnTop(sides, quaternion), value, `d${sides} ${value} turned ${turn}`);
      }
      const rest = dieOrientation(sides, value);
      if (sides === 4) {
        // At rest on the face opposite the top corner.
        const vertex = shape.vertexValues.indexOf(value);
        close(rotate(rest, shape.faces[vertex].normal), [0, -1, 0], `d4 ${value}: the face below`);
        // A face around the top corner looks at the viewer (+z), and its numeral in that corner
        // points at the corner: up the screen (-z), not sideways.
        const front = shape.faces.filter((face) => face.corners.includes(vertex)).map((face) => rotate(rest, face.normal));
        const facing = front.filter(([x, , z]) => z > 0.9 && Math.abs(x) < 1e-9);
        assert.equal(facing.length, 1, `d4 ${value}: one face towards the viewer`);
        const face = shape.faces.find((one) => one.corners.includes(vertex) && rotate(rest, one.normal)[2] > 0.9);
        const centre = face.corners.reduce((sum, corner) => sum.map((part, axis) => part + shape.vertices[corner][axis] / 3), [0, 0, 0]);
        const towards = rotate(rest, shape.vertices[vertex].map((part, axis) => part - centre[axis]));
        assert.ok(towards[2] < 0 && Math.abs(towards[0]) < 1e-9, `d4 ${value}: its numeral is not upright`);
        continue;
      }
      // The face's numeral reads upright: its top towards -z.
      const face = shape.faces.find((one) => one.value === value);
      close(rotate(rest, face.normal), [0, 1, 0], `d${sides} ${value}: its face`);
      close(rotate(rest, face.up), [0, 0, -1], `d${sides} ${value}: its numeral`);
    }
  }
});

test("each die has its faces numbered once, opposite faces adding up to sides + 1", () => {
  for (const sides of DIE_SIDES) {
    const shape = dieShape(sides);
    if (sides === 4) {
      assert.equal(shape.faces.length, 4);
      assert.deepEqual([...shape.vertexValues].sort(), [1, 2, 3, 4]);
      // Every face carries the three corners other than its opposite one.
      shape.faces.forEach((face, index) => assert.deepEqual([...face.corners].sort(), [0, 1, 2, 3].filter((corner) => corner !== index)));
      continue;
    }
    assert.equal(shape.faces.length, sides, `d${sides}`);
    assert.deepEqual(shape.faces.map((face) => face.value).sort((a, b) => a - b), range(sides), `d${sides}`);
    for (const face of shape.faces) {
      const opposite = shape.faces.find((other) => dot(other.normal, face.normal) < -0.999);
      assert.equal(face.value + opposite.value, sides + 1, `d${sides} ${face.value}`);
      // Flat faces at the same distance, numeral direction in the face's plane.
      for (const corner of face.corners) assert.ok(Math.abs(dot(shape.vertices[corner], face.normal) - shape.inradius) < 1e-9, `d${sides}: a bent face`);
      assert.ok(Math.abs(dot(face.up, face.normal)) < 1e-9, `d${sides} ${face.value}: numeral out of its face`);
    }
  }
  // The d6 is the tray's: the box faces in three's order, numbered as the tray numbers them.
  const d6 = dieShape(6);
  d6.faces.forEach((face, index) => close(face.normal, BOX_FACE_AXES[index], `d6 face ${index}`));
  assert.deepEqual(d6.faces.map((face) => face.value), faceValues(2, 1));
  // Odd numbers around one pole of the d10, even ones around the other.
  const d10 = dieShape(10);
  for (const face of d10.faces) assert.equal(face.value % 2 === 1, face.normal[1] > 0, `d10 ${face.value}`);
});

test("the tray's d6 numbering puts any value on any face, opposites adding up to 7", () => {
  for (const upFace of range(6).map((value) => value - 1)) {
    for (const value of range(6)) {
      const values = faceValues(upFace, value);
      assert.equal(values[upFace], value);
      assert.deepEqual([...values].sort(), range(6));
      for (let face = 0; face < 6; face += 2) assert.equal(values[face] + values[face + 1], 7);
    }
  }
});

test("the face on top shows its value's texture cell, upright and not mirrored", () => {
  for (const sides of DIE_SIDES) {
    const shape = dieShape(sides);
    const geometry = dieGeometry(THREE, sides);
    const position = geometry.attributes.position;
    const normal = geometry.attributes.normal;
    const uv = geometry.attributes.uv;
    // The values shown on top: d4 reads its corners, every other face's value its own cell.
    if (sides === 4) continue;
    for (const value of range(sides)) {
      const quaternion = new THREE.Quaternion().fromArray(dieOrientation(sides, value));
      const face = shape.faces.findIndex((one) => one.value === value);
      const [u0, v0, u1, v1] = dieAtlasCell(sides, face);
      const top = [];
      const n = new THREE.Vector3();
      const p = new THREE.Vector3();
      for (let index = 0; index < position.count; index++) {
        n.fromBufferAttribute(normal, index).applyQuaternion(quaternion);
        if (n.y < 0.9999) continue;
        p.fromBufferAttribute(position, index).applyQuaternion(quaternion);
        top.push({ x: p.x, z: p.z, u: uv.getX(index), v: uv.getY(index) });
      }
      assert.ok(top.length >= 3, `d${sides} ${value}: no flat top`);
      for (const point of top) {
        assert.ok(point.u >= u0 && point.u <= u1 && point.v >= v0 && point.v <= v1, `d${sides} ${value}: top textured from another cell`);
      }
      // Right on the screen is right in the texture, up the screen (-z) is up in it.
      const fit = (key) => {
        const spread = Math.max(...top.map((point) => point.x)) - Math.min(...top.map((point) => point.x));
        const [a, b] = [...top].sort((p1, p2) => p1[key] - p2[key]).filter((_, i, all) => i === 0 || i === all.length - 1);
        return { a, b, spread };
      };
      const across = fit("x");
      if (across.spread > 1e-3) assert.ok(across.b.u > across.a.u, `d${sides} ${value}: mirrored`);
      const down = fit("z");
      assert.ok(down.b.v < down.a.v, `d${sides} ${value}: upside down`);
    }
  }
});

test("OfflineSync keeps the server's dice rules: fewer sides clamp the value, players copy their own dice", async () => {
  globalThis.document ??= { documentElement: { lang: "en" } };
  globalThis.window ??= /** @type {any} */ ({ setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout, addEventListener() {}, removeEventListener() {} });
  const { OfflineSync } = await import("../../static/table/js/OfflineSync.js");
  const die = (id, controlled_by, data) => ({ id, kind: "die", x: 0, y: 0, width: 64, height: 64, controlled_by, data });
  const objects = [die("own", [2], { sides: 20, value: 17, skin: "light" }), die("gm", [], { sides: 20, value: 3, skin: "light" })];
  const settle = () => new Promise((resolve) => setTimeout(resolve, 5));

  const gm = new OfflineSync({ table: { id: 1 }, objects: structuredClone(objects) });
  gm.update("own", { data: { sides: 6 } });
  gm.update("gm", { data: { sides: 8 } });
  assert.deepEqual([gm.objects.get("own").data.value, gm.objects.get("gm").data.value], [6, 3], "17 can't stay on a d6, 3 can on a d8");

  const player = new OfflineSync({ table: { id: 1 }, me: { user_id: 2, is_gm: false }, objects: structuredClone(objects) });
  /** @type {any[]} */
  const errors = [];
  player.on("message", (message) => message.type === "error" && errors.push(message.message));
  assert.equal((await player.duplicate(["own"], 200, 200)).length, 1, "a player copies their own die");
  assert.deepEqual(await player.duplicate(["gm"], 200, 200), [], "but not the GM's");
  await settle();
  assert.equal(errors.length, 1);
  // Without the create switch, not even their own.
  player.updateTable({ player_permissions: { die: { create: false } } });
  assert.deepEqual(await player.duplicate(["own"], 200, 200), []);
});

test("OfflineSync tosses like the server: in one upsert, a die rolls on the way, a broken rule moves nothing", async () => {
  globalThis.document ??= { documentElement: { lang: "en" } };
  globalThis.window ??= /** @type {any} */ ({ setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout, addEventListener() {}, removeEventListener() {} });
  const { OfflineSync } = await import("../../static/table/js/OfflineSync.js");
  const object = (id, kind, fields = {}) => ({ id, kind, x: 0, y: 0, width: 64, height: 64, controlled_by: [], ...fields });
  const objects = [
    object("gm", "die", { data: { sides: 20, value: 20, skin: "light" } }),
    object("own", "die", { controlled_by: [2], data: { sides: 20, value: 17, skin: "light" } }),
    object("locked", "die", { controlled_by: [2], locked: true, data: { sides: 6, value: 6, skin: "light" } }),
    object("hidden", "die", { controlled_by: [2], hidden: true, data: { sides: 6, value: 6, skin: "light" } }),
    object("candle", "prop", { data: { prop: "old-candle" } }),
    object("note", "note"),
  ];
  /** Every message `update` answers with. */
  const answers = async (sync, ...args) => {
    const messages = [];
    const stop = sync.on("message", (message) => messages.push(message));
    sync.update(...args);
    await new Promise((resolve) => setTimeout(resolve, 5));
    stop();
    return messages;
  };
  const random = Math.random;
  Math.random = () => 0.6; // 1 + floor(0.6 * 20): a 13 on a d20
  try {
    const gm = new OfflineSync({ table: { id: 1 }, objects: structuredClone(objects) });
    const [rolled] = await answers(gm, "gm", { x: 300, y: 200.5, rotation: 45 }, { ms: 800, roll: true });
    assert.deepEqual([rolled.type, rolled.by, rolled.fling, rolled.die], ["object.upserted", 1, { ms: 800 }, { action: "roll", value: 13 }]);
    assert.deepEqual([rolled.object.x, rolled.object.y, rolled.object.rotation, rolled.object.data.value], [300, 200.5, 45, 13]);
    for (const [id, patch, fling, value] of [["gm", { x: 10 }, { ms: 0 }, 13], ["candle", { x: 40, y: 50 }, { ms: 1500 }, undefined]]) {
      const [slid] = await answers(gm, id, patch, fling);
      assert.deepEqual([slid.fling, "die" in slid, slid.object.data.value], [fling, false, value], `${id} flies without a roll`);
    }
    const [moved] = await answers(gm, "gm", { y: 0 });
    assert.deepEqual(["fling" in moved, "die" in moved, moved.by], [false, false, 1], "a plain update: no hint, no roll, by like the server's");
    const stored = gm.objects.get("gm");
    assert.deepEqual([stored.x, stored.y, stored.data.value, "fling" in stored], [10, 0, 13, false], "the hint is not stored");

    const badToss = "a toss changes only x, y and rotation";
    const badFling = "fling must be an object with ms and optionally roll";
    const badMs = "fling ms must be a whole number from 0 to 1500";
    const badRoll = "fling roll may only be true";
    const move = { x: 500 };
    const toss = { ms: 500 };
    const refused = [
      [gm, "note", move, toss, "only dice and 3D objects can be tossed"],
      [gm, "candle", move, { ms: 5, roll: true }, "only dice can be set or rolled"],
      ...[{}, [1], { x: 1, width: 9 }, { data: { value: 3 } }].map((patch) => [gm, "gm", patch, toss, badToss]),
      ...[null, [], {}, { ms: 5, spin: 1 }].map((fling) => [gm, "gm", move, fling, badFling]),
      ...["8", true, -1, 1501, null, 1.5].map((ms) => [gm, "gm", move, { ms }, badMs]),
      [gm, "gm", move, { roll: true }, badMs],
      ...[false, "yes", 1].map((roll) => [gm, "gm", move, { ms: 5, roll }, badRoll]),
      [gm, "nope", move, toss, "unknown object"],
    ];
    // A player whose dice may not be set or rolled: their own die slides, but a roll is refused.
    const player = new OfflineSync({
      table: { id: 1, player_permissions: { die: { value: false } } },
      me: { user_id: 2, is_gm: false },
      objects: structuredClone(objects),
    });
    refused.push(
      [player, "own", move, { ms: 5, roll: true }, "Players may not set or roll a die."],
      [player, "gm", move, toss, "not allowed to move this object"],
      [player, "locked", move, { ms: 5, roll: true }, "not allowed to move this object"],
      [player, "hidden", move, toss, "unknown object"],
    );
    const before = [structuredClone([...gm.objects.values()]), structuredClone([...player.objects.values()])];
    for (const [sync, id, patch, fling, message] of refused) {
      assert.deepEqual(await answers(sync, id, patch, fling), [{ type: "error", message, id }], `${id} ${JSON.stringify([patch, fling])}`);
    }
    assert.deepEqual([[...gm.objects.values()], [...player.objects.values()]], before, "nothing moved");
    const [slides] = await answers(player, "own", { x: 600 }, toss);
    assert.deepEqual([slides.by, slides.fling, "die" in slides, slides.object.x, slides.object.data.value], [2, toss, false, 600, 17]);
  } finally {
    Math.random = random;
  }
});
