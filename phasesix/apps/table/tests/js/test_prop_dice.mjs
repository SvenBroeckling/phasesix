// PropDice's flights with real three.js: a rolled die's tumble turns to the value that arrives in
// flight, and a value `retarget` already turned to is not rolled a second time by its echo.
import assert from "node:assert/strict";
import test from "node:test";

import { dieValueOnTop } from "../../static/table/js/diceModels.js";
import * as THREE from "../../static/table/js/vendor/three-0.169.0.module.min.js";

// effectSettings asks the system and the device for reduced motion: neither here.
globalThis.window = { matchMedia: () => ({ matches: false }), localStorage: { getItem: () => null }, addEventListener() {} };
const { PropDice } = await import("../../static/table/js/PropDice.js");

/** A die object as the store holds it. */
const die = (value) => ({ id: "d1", kind: "die", data: { id: "d1", x: 0, y: 0, width: 64, height: 64, rotation: 0, hidden: false, data: { sides: 20, value, skin: "light" } } });

/** A layer with one die (a plain mesh: textures need a canvas) and maybe a flight to (300, 32). */
function layer(value, flying) {
  /** @type {Map<string, any>} */
  const flights = new Map();
  const dice = new PropDice({ three: THREE, scene: new THREE.Scene(), shadowTexture: null, flights, schedule: () => {} });
  dice._rebuild = (entry) => {
    entry.mesh = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial());
    entry.spin.add(entry.mesh);
  };
  dice.track(die(value));
  if (flying) {
    const now = performance.now();
    flights.set("d1", {
      id: "d1", kind: "die", start: now, ms: 900, from: { x: 32, y: 32, rotation: 0 }, to: { x: 300, y: 32, rotation: 0 },
      turn: 0, hidden: false, offset: { x: -268, y: 0, rotation: 0 }, s: 0, p: 0, tumble: null, fresh: false,
    });
    dice.beginTumble("d1");
  }
  return { dice, flights, entry: dice.entries.get("d1") };
}

const onTop = (entry) => {
  const q = entry.mesh.quaternion;
  return dieValueOnTop(20, [q.x, q.y, q.z, q.w]);
};

test("a value that arrives in flight turns the tumble; landed, the die rests on it", () => {
  const { dice, flights, entry } = layer(7, true);
  const tumble = flights.get("d1").tumble;
  assert.ok(tumble, "it tumbles");
  dice.expect("d1", { action: "roll", value: 15 });
  dice.track(die(15));
  assert.equal(entry.value, 15);
  assert.ok(tumble.blend, "it turns to the new value");
  assert.equal(entry.animation, null, "no roll in place on top");
  flights.delete("d1");
  dice.settle("d1");
  assert.equal(onTop(entry), 15);
});

test("a value retarget already shows is not rolled again by its echo", () => {
  for (const [name, flying, between] of [
    ["in flight, the echo at once", true, []],
    ["in flight, a re-place before the echo", true, [7]],
    ["in flight, two re-places, landed before the echo", true, [7, 7, "land"]],
    ["landed already: it rolls in place once", false, [7]],
  ]) {
    const { dice, flights, entry } = layer(7, flying);
    dice.retarget("d1", 12);
    const rolledInPlace = !!entry.animation;
    assert.equal(rolledInPlace, !flying, `${name}: in place only without a flight`);
    entry.animation = null;
    for (const step of between) {
      if (step === "land") {
        flights.delete("d1");
        dice.settle("d1");
      } else dice.track(die(step));
      assert.equal(entry.value, 12, `${name}: still shows the new value`);
    }
    dice.expect("d1", { action: "roll", value: 12 });
    dice.track(die(12));
    assert.equal(entry.animation, null, `${name}: the echo does not roll it again`);
    assert.equal(entry.retargeted, null, `${name}: used up`);
    flights.delete("d1");
    dice.settle("d1");
    assert.equal(onTop(entry), 12, `${name}: rests on it`);
  }
});

test("a retarget lapses with the action's wait; another value of the echo still rolls", () => {
  const lapsed = layer(7, false);
  lapsed.dice.retarget("d1", 12);
  lapsed.entry.animation = null;
  lapsed.entry.retargeted.at -= 5000;
  lapsed.dice.expect("d1", { action: "roll", value: 12 });
  lapsed.dice.track(die(12));
  assert.ok(lapsed.entry.animation, "lapsed: the echo rolls it");

  const other = layer(7, true);
  other.dice.retarget("d1", 12);
  other.dice.expect("d1", { action: "roll", value: 4 });
  other.dice.track(die(4));
  assert.equal(other.entry.value, 4, "the server's value wins");
  assert.ok(other.flights.get("d1").tumble.blend, "turned to it");
});
