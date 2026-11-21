// The dice models' shapes and turns: every value of every die type has a face (the d4 a
// corner) of its own, and the turn for a value puts exactly that one on top, numeral upright.
import assert from "node:assert/strict";
import test from "node:test";

import { BOX_FACE_AXES, DIE_SIDES, dieOrientation, dieShape, dieTop, dieValueOnTop, faceValues } from "../../static/table/js/diceModels.js";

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
        const bottom = shape.faces[shape.vertexValues.indexOf(value)];
        close(rotate(rest, bottom.normal), [0, -1, 0], `d4 ${value}: the face below`);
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
