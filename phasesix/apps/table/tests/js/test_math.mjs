// The seeded generators of math.js draw what a table looks like (path stamps, frame cracks, dice
// faces, effect textures), so every client must get the same numbers from the same seed. The
// values below are the first ones of each generator as it was before they moved into math.js.
import assert from "node:assert/strict";
import test from "node:test";

import { clamp, distance, fnv1a, mod, mulberry32, parkMiller, round2, roundTo, seededRandom } from "../../static/table/js/math.js";
import { seeded as frameSeeded } from "../../static/table/js/objects/imageFramesSet2.js";
import { seeded as effectSeeded, wrap } from "../../static/table/js/tableEffects/common.js";

const first = (next) => [next(), next(), next()];

test("a text seeds the same sequence as the path, dice and frame generators did", () => {
  // objects/pathGeometry.js seededRandom(object id), diceSkins.js seededRandom("skin:value").
  for (const [text, hash, values] of [
    ["swatch-solid", 396761603, [0.3019644948653877, 0.9642341881990433, 0.39132957393303514]],
    ["9f1c2a4e-7b1d-4c58-a1f0-3e5d6c7b8a90", 4037521865, [0.46507460717111826, 0.9281350881792605, 0.3976260020863265]],
    ["light:6", 1458674363, [0.9914746205322444, 0.2535707128699869, 0.8471829243935645]],
    ["painted:5", 773608855, [0.29927032976411283, 0.2361662699840963, 0.48391263256780803]],
    ["Zöe ✦ 🎲", 2734378824, [0.0014852187596261501, 0.8099361048080027, 0.21329912566579878]],
    ["", 2166136261, [0.6112444521859288, 0.4935242917854339, 0.7740248835179955]],
  ]) {
    assert.equal(fnv1a(text), hash, text);
    assert.deepEqual(first(seededRandom(text)), values, text);
  }
  // objects/imageFramesSet2.js seeded(frame, box): the frame and the rounded box size.
  for (const [name, width, height, values] of [
    ["parchment", 200.4, 279.6, [0.15315273799933493, 0.6447968552820385, 0.39260222273878753]],
    ["stone", 3200, 2000, [0.7875465743709356, 0.9257809887640178, 0.643866102444008]],
    ["tape", 64, 64, [0.0005237096920609474, 0.4772620720323175, 0.37053389521315694]],
  ]) {
    assert.deepEqual(first(frameSeeded(name, { width, height, thickness: 8 })), values, name);
  }
  assert.deepEqual(first(seededRandom("parchment/200x280")), first(frameSeeded("parchment", { width: 200.4, height: 279.6, thickness: 8 })));
});

test("a number seeds the same sequence as the cracked glass, token frame and effect generators did", () => {
  // objects/imageFramesSet3.js random(hash): mulberry32, whether the seed is signed or not.
  for (const [seed, values] of [
    [0, [0.26642920868471265, 0.0003297457005828619, 0.2232720274478197]],
    [1, [0.6270739405881613, 0.002735721180215478, 0.5274470399599522]],
    [4067321360, [0.13930225023068488, 0.21416053548455238, 0.9954423527233303]],
    [4294967295, [0.8964226141106337, 0.189478256739676, 0.7156526781618595]],
  ]) {
    assert.deepEqual(first(mulberry32(seed)), values, String(seed));
    assert.deepEqual(first(mulberry32(seed | 0)), values, `${seed} signed`);
  }
  // objects/tokenFrames.js seeded(3 | 5 | 7 | 11): Park–Miller from the seed itself.
  for (const [seed, values] of [
    [3, [2.3479107778276833e-5, 0.39461336442949874, 0.2668159665850997]],
    [5, [3.9131846297128054e-5, 0.6576889407158312, 0.7780266109751661]],
    [7, [5.4784584815979276e-5, 0.9207645170021637, 0.2892372553652326]],
    [11, [8.609006185368172e-5, 0.44691566957482864, 0.3116585441453655]],
  ]) {
    assert.deepEqual(first(parkMiller(seed)), values, String(seed));
  }
  // tableEffects/sea.js and water.js seeded(seed): Park–Miller from seed * 7919 + 17.
  for (const [seed, values] of [
    [1, [0.06211006644280165, 0.8838867041672984, 0.4838369397836909]],
    [11, [0.6818802480967158, 0.3613297615020209, 0.8693015644649517]],
    [23, [0.4256044660814127, 0.1342614303036879, 0.5318591140824646]],
    [271129, [0.7670912126857281, 0.5020116090318242, 0.30911299786954793]],
  ]) {
    assert.deepEqual(first(effectSeeded(seed)), values, String(seed));
  }
});

test("the numeric helpers round, clamp, wrap and measure like the copies they replace", () => {
  assert.deepEqual([round2(1.005), round2(-2.3456), round2(7), roundTo(0.123456, 4), roundTo(12.25, 1), roundTo(3.14159, 2)], [1, -2.35, 7, 0.1235, 12.3, 3.14]);
  assert.deepEqual([clamp(5, 0, 3), clamp(-1, 0, 3), clamp(2, 0, 3), clamp(9, 4, 12)], [3, 0, 2, 9]);
  assert.deepEqual([mod(7, 5), mod(-1, 5), mod(-5, 5) + 0, mod(370.5, 360), wrap(-90, 360)], [2, 4, 0, 10.5, 270]);
  assert.equal(distance({ x: 1, y: 2 }, { x: 4, y: 6 }), 5);
  assert.equal(distance({ x: 4, y: 6 }, { x: 1, y: 2 }), 5);
});
