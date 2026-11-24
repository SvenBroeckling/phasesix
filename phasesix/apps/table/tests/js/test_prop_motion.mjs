// The motion of tossed dice and props (PropMotion.js): the toss gate, reach, the view clip,
// durations, a set's fan-out and separation, and the flight curve. Tables of cases.
import assert from "node:assert/strict";
import test from "node:test";

import {
  angleBetween,
  clipRay,
  dieHop,
  flatTurn,
  flightMs,
  flightProgress,
  landingArea,
  mayFly,
  MOTION,
  releaseVelocity,
  sampleFlight,
  tossDistance,
  tossLandings,
  tossVelocity,
  tumbleAngle,
  uncoveredArea,
} from "../../static/table/js/PropMotion.js";

const near = (actual, expected, message, digits = 6) => assert.ok(Math.abs(actual - expected) < 10 ** -digits, `${message}: ${actual} ≠ ${expected}`);

/** Samples every `step` ms along x at `speed` px/s, starting at the press (t = 0). */
const line = (count, speed, step = 16, dy = 0) =>
  Array.from({ length: count }, (_, i) => ({ x: (speed * i * step) / 1000, y: (dy * i * step) / 1000, t: i * step }));

test("only dice and props can fly", () => {
  for (const [kind, flies] of [
    ["die", true],
    ["prop", true],
    ["token", false],
    ["image", false],
    ["note", false],
    ["measure", false],
    ["path", false],
    ["marker", false],
    ["gminfo", false],
  ]) {
    assert.equal(mayFly(kind), flies, kind);
  }
});

test("the release speed is the average over the 80 ms before the release, a late frame allowed", () => {
  for (const [name, samples, expected, now] of [
    ["steady 1500 px/s", line(10, 1500), { x: 1500, y: 0 }],
    ["diagonal", line(10, 1200, 16, -900), { x: 1200, y: -900 }],
    ["fast, then slow for the last 80 ms", [...line(6, 3000), { x: 240 + 8, t: 96 }, { x: 240 + 16, t: 112 }, { x: 240 + 24, t: 128 }, { x: 240 + 32, t: 144 }, { x: 240 + 40, t: 160 }], { x: 500, y: 0 }],
    ["slow, then fast for the last 80 ms", [{ x: 0, t: 0 }, { x: 10, t: 200 }, { x: 50, t: 240 }, { x: 130, t: 280 }], { x: 1500, y: 0 }],
    ["moves once per frame at 30 fps", line(8, 900, 33), { x: 900, y: 0 }],
    ["only 32 ms of samples", line(3, 2000), { x: 2000, y: 0 }],
    // The release a frame after the last move is no stop; any longer stop counts.
    ["released at once", line(10, 1500), { x: 1500, y: 0 }, 144],
    ["released one frame later", line(10, 1500), { x: 1500, y: 0 }, 144 + 17],
    ["released three frames later: two of them standing still", line(10, 1500), { x: 1500 * (47 / 80), y: 0 }, 144 + 50],
    ["standing still for longer than the window", line(10, 1500), { x: 0, y: 0 }, 144 + 17 + 100],
  ]) {
    const velocity = releaseVelocity(samples.map((sample) => ({ y: 0, ...sample })), now);
    assert.ok(velocity, name);
    near(velocity.x, expected.x, `${name} x`, 3);
    near(velocity.y, expected.y, `${name} y`, 3);
    near(velocity.speed, Math.hypot(expected.x, expected.y), `${name} speed`, 3);
  }
  assert.equal(releaseVelocity([{ x: 0, y: 0, t: 0 }]), null, "one sample");
  assert.equal(releaseVelocity([{ x: 0, y: 0, t: 5 }, { x: 9, y: 0, t: 5 }]), null, "no time between them");
});

test("a toss needs 900 px/s, a move in the last 50 ms and 24 px of drag", () => {
  for (const [name, samples, now, tossed] of [
    ["fast and long", line(10, 1500), 150, true],
    ["just fast enough", line(10, 905), 144, true],
    ["too slow", line(10, 880), 144, false],
    ["released 60 ms after the last move", line(10, 1500), 144 + 60, false],
    ["30 fps moves at 1200 px/s, released a frame later", line(8, 1200, 33), 231 + 33, true],
    ["30 fps moves at 1000 px/s, released a frame later: the late frame counts", line(8, 1000, 33), 231 + 33, false],
    ["released 50 ms after the last move, still fast", line(20, 3000), 304 + 50, true],
    ["fast but only 20 px of drag", [{ x: 0, y: 0, t: 0 }, { x: 10, y: 0, t: 5 }, { x: 20, y: 0, t: 10 }], 10, false],
    ["fast over 24 px", [{ x: 0, y: 0, t: 0 }, { x: 12, y: 0, t: 5 }, { x: 24, y: 0, t: 10 }], 10, true],
    ["a press only", [{ x: 0, y: 0, t: 0 }], 0, false],
  ]) {
    assert.equal(!!tossVelocity(samples, now), tossed, name);
  }
});

test("the free part of the view leaves out the panels and bars over it", () => {
  const viewport = { left: 0, top: 0, right: 1400, bottom: 900 };
  for (const [name, covers, expected] of [
    ["nothing over it", [], viewport],
    ["the inspector on the right", [{ left: 1144, top: 64, right: 1384, bottom: 555 }], { ...viewport, right: 1144 }],
    ["and the HUD bar at the bottom", [{ left: 1144, top: 64, right: 1384, bottom: 555 }, { left: 822, top: 848, right: 1384, bottom: 884 }], { left: 0, top: 0, right: 1144, bottom: 848 }],
    ["a side panel on the left", [{ left: 0, top: 0, right: 380, bottom: 900 }], { ...viewport, left: 380 }],
    ["a bar at the top", [{ left: 400, top: 10, right: 1000, bottom: 60 }], { ...viewport, top: 60 }],
    ["a panel off the screen", [{ left: 1400, top: 0, right: 1820, bottom: 900 }], viewport],
    ["a panel over almost the whole phone: the viewport counts whole", [{ left: 40, top: 0, right: 1400, bottom: 900 }], viewport],
    // A player's short inspector at the top right cuts the right strip, not the whole top.
    ["a short inspector at the top right", [{ left: 1144, top: 64, right: 1384, bottom: 304 }], { ...viewport, right: 1144 }],
  ]) {
    assert.deepEqual(uncoveredArea(viewport, covers), expected, name);
  }
  // A phone: the dice log or the inspector as a sheet over the full width, up to 42 % high.
  const phone = { left: 0, top: 0, right: 390, bottom: 800 };
  for (const [name, covers, expected] of [
    ["the dice log as a sheet at the bottom", [{ left: 0, top: 464, right: 390, bottom: 800 }], { ...phone, bottom: 464 }],
    ["and the HUD bar above it", [{ left: 0, top: 464, right: 390, bottom: 800 }, { left: 8, top: 410, right: 382, bottom: 456 }], { ...phone, bottom: 410 }],
    ["a sheet a little wider than the screen", [{ left: -10, top: 500, right: 400, bottom: 900 }], { ...phone, bottom: 500 }],
  ]) {
    assert.deepEqual(uncoveredArea(phone, covers), expected, name);
  }
});

test("the reach is a quarter second of the release speed in world px, 1.5 to 8 cells", () => {
  for (const [name, speed, scale, cell, expected] of [
    ["2000 px/s at zoom 1", 2000, 1, 64, 500],
    ["2000 px/s zoomed in twice", 2000, 2, 64, 250],
    ["2000 px/s zoomed out to half", 2000, 0.5, 64, 512],
    ["slow: at least 1.5 cells", 300, 1, 64, 96],
    ["a battlemap's 50 px cells", 200, 1, 50, 75],
    ["very fast: at most 8 cells", 9000, 1, 64, 512],
    ["very fast on 100 px cells", 9000, 1, 100, 800],
  ]) {
    near(tossDistance(speed, scale, cell), expected, name);
  }
});

test("a landing stays in the view, the ray shortened and never turned", () => {
  const view = { x: 0, y: 0, width: 1000, height: 600 };
  // A 64 px box at zoom 1: centres 32 + 24 px from the edges.
  const area = landingArea(view, { width: 64, height: 64 }, 1);
  assert.deepEqual(area, { left: 56, right: 944, top: 56, bottom: 544 });
  // Zoomed in twice: the 24 screen px are 12 world px.
  assert.deepEqual(landingArea(view, { width: 64, height: 64 }, 2), { left: 44, right: 956, top: 44, bottom: 556 });
  // A view smaller than the box: its middle.
  assert.deepEqual(landingArea({ x: 0, y: 0, width: 60, height: 40 }, { width: 64, height: 64 }, 1), { left: 30, right: 30, top: 20, bottom: 20 });
  for (const [name, from, direction, length, expected] of [
    ["inside all the way", { x: 500, y: 300 }, { x: 1, y: 0 }, 300, 300],
    ["shortened at the right edge", { x: 800, y: 300 }, { x: 1, y: 0 }, 300, 144],
    ["shortened at the top", { x: 500, y: 100 }, { x: 0, y: -1 }, 300, 44],
    ["diagonal into the corner: the nearer edge counts", { x: 900, y: 500 }, { x: Math.SQRT1_2, y: Math.SQRT1_2 }, 300, 44 * Math.SQRT2],
    ["already at the edge, going out", { x: 944, y: 300 }, { x: 1, y: 0 }, 300, 0],
    ["outside, going further out", { x: 990, y: 300 }, { x: 1, y: 0 }, 300, 0],
    ["outside, coming in", { x: 990, y: 300 }, { x: -1, y: 0 }, 300, 300],
    ["along the edge", { x: 100, y: 56 }, { x: 1, y: 0 }, 300, 300],
  ]) {
    near(clipRay(from, direction, length, area), expected, name);
  }
});

test("props fly 350-700 ms and dice 700-1000 ms, longer the further they go", () => {
  for (const [kind, distance, cell, expected] of [
    ["prop", 0, 64, 350],
    ["prop", 96, 64, 350],
    ["prop", 256, 64, 519],
    ["prop", 512, 64, 700],
    ["prop", 2000, 64, 700],
    ["die", 50, 64, 700],
    ["die", 96, 64, 700],
    ["die", 256, 64, 845],
    ["die", 512, 64, 1000],
    ["die", 800, 100, 1000],
  ]) {
    assert.equal(flightMs(kind, distance, cell), expected, `${kind} ${distance} px`);
  }
});

const view = { x: -500, y: -400, width: 1600, height: 1000 };
const die = (id, x, y, size = 64) => ({ id, kind: "die", x, y, width: size, height: size });
/** Two boxes overlap by more than a hair. */
const overlapping = (a, b) => a.x + a.width - 0.5 > b.x && b.x + b.width - 0.5 > a.x && a.y + a.height - 0.5 > b.y && b.y + b.height - 0.5 > a.y;

test("one object flies straight along the throw, as far as the speed says", () => {
  for (const [name, object, velocity, scale, expected] of [
    ["right at zoom 1", die("a", 0, 0), { x: 1600, y: 0 }, 1, { x: 400, y: 0, ms: 939 }],
    ["down-left", die("a", 0, 0), { x: -1200, y: 1600 }, 1, { x: -300, y: 400, ms: 994 }],
    ["clipped by the bottom edge", die("a", 0, 400), { x: 0, y: 4000 }, 1, { x: 0, y: 512, ms: 718 }],
    ["slow: the least reach", { ...die("p", 0, 0), kind: "prop" }, { x: 0, y: -300 }, 1, { x: 0, y: -96, ms: 350 }],
  ]) {
    const [landing] = tossLandings([object], { velocity, scale, view });
    near(landing.x, expected.x, `${name} x`, 3);
    near(landing.y, expected.y, `${name} y`, 3);
    assert.equal(landing.ms, expected.ms, `${name} ms`);
    near(landing.distance, Math.hypot(expected.x - object.x, expected.y - object.y), `${name} distance`, 3);
  }
});

/** Snaps a box's centre to the centre of its 64 px cell, like a battlemap at the origin. */
const grid64 = (_object, box) => {
  const cell = (c) => Math.floor(c / 64) * 64 + 32;
  return { x: cell(box.x + box.width / 2) - box.width / 2, y: cell(box.y + box.height / 2) - box.height / 2 };
};
/** The view of an 1600×1000 px screen at a zoom, its top left at a world point. */
const viewAt = (x, y, scale) => ({ x, y, width: 1600 / scale, height: 1000 / scale });

test("a tossed set fans out, lands clear of each other and in the view, and flies for varied times", () => {
  for (const [name, objects, velocity, { snap, scale = 1, area: rect = view } = {}] of [
    ["three dice in a row across the throw", [die("a", 0, 0), die("b", 0, 70), die("c", 0, 140)], { x: 2400, y: 0 }],
    ["twelve dice in a clump", Array.from({ length: 12 }, (_, i) => die(`d${i}`, (i % 4) * 20, Math.floor(i / 4) * 20)), { x: 1800, y: -600 }],
    ["twelve dice on a 64 px grid", Array.from({ length: 12 }, (_, i) => die(`g${i}`, (i % 4) * 64, Math.floor(i / 4) * 64)), { x: 0, y: 2000 }, { snap: grid64 }],
    ["two stacked on each other", [die("a", 0, 0), die("b", 0, 0)], { x: 2000, y: 0 }],
    [
      "mixed sizes on a 64 px grid",
      [die("s1", 0, 0, 32), die("s2", 40, 0, 32), die("m", 0, 40, 64), { ...die("crate", 80, 0, 128), kind: "prop" }, die("s3", 0, 120, 24)],
      { x: 2400, y: 600 },
      { snap: grid64 },
    ],
    ["mixed sizes, free", [die("s1", 0, 0, 32), { ...die("crate", 0, 0, 192), kind: "prop" }, die("m", 0, 0, 64)], { x: -2400, y: 0 }],
    ["zoom 0.1, twelve on a grid", Array.from({ length: 12 }, (_, i) => die(`z${i}`, (i % 4) * 64, Math.floor(i / 4) * 64)), { x: 4000, y: 0 }, { snap: grid64, scale: 0.1, area: viewAt(-8000, -5000, 0.1) }],
    // Zoomed in on a grid's corner: a snapped landing beyond the inset steps a cell back in.
    ["zoom 6, small dice at the right edge", [die("e1", 120, -20, 24), die("e2", 120, 30, 24), die("e3", 90, 0, 24)], { x: 6000, y: 0 }, { snap: grid64, scale: 6, area: viewAt(-100, -80, 6) }],
    ["zoom 2, a die at the bottom edge", [die("b1", 0, 100)], { x: 300, y: 6000 }, { snap: grid64, scale: 2, area: viewAt(-300, -300, 2) }],
  ]) {
    const landings = tossLandings(objects, { velocity, scale, view: rect, snap });
    assert.equal(landings.length, objects.length, name);
    assert.deepEqual(landings.map((landing) => landing.id), objects.map((object) => object.id), `${name}: in the given order`);
    const boxes = landings.map((landing, i) => ({ x: landing.x, y: landing.y, width: objects[i].width, height: objects[i].height }));
    for (let i = 0; i < landings.length; i++) {
      for (let j = i + 1; j < landings.length; j++) {
        assert.ok(!overlapping(boxes[i], boxes[j]), `${name}: ${landings[i].id} and ${landings[j].id} overlap`);
      }
      const centre = { x: boxes[i].x + boxes[i].width / 2, y: boxes[i].y + boxes[i].height / 2 };
      const area = landingArea(rect, objects[i], scale);
      assert.ok(centre.x >= area.left - 1e-6 && centre.x <= area.right + 1e-6 && centre.y >= area.top - 1e-6 && centre.y <= area.bottom + 1e-6, `${name}: ${landings[i].id} at ${centre.x}, ${centre.y} in the view`);
      if (snap) assert.ok((centre.x - 32) % 64 === 0 && (centre.y - 32) % 64 === 0, `${name}: ${landings[i].id} snapped`);
      // ±15 % around the time its own distance takes (one object: exactly that).
      const own = flightMs(objects[i].kind, landings[i].distance);
      const spread = objects.length > 1 ? 0.15 : 0;
      assert.ok(landings[i].ms >= Math.floor(own * (1 - spread)) && landings[i].ms <= Math.ceil(own * (1 + spread)), `${name}: ${landings[i].id} ${landings[i].ms} ms`);
    }
    if (objects.length > 2) assert.ok(new Set(landings.map((landing) => landing.ms)).size > 1, `${name}: the times differ`);
    // Deterministic, whatever order the selection had.
    const again = tossLandings([...objects].reverse(), { velocity, scale, view: rect, snap }).reverse();
    assert.deepEqual(again, landings, `${name}: the same again`);
  }
  // A view too small for the set: every landing stays in it, finite (they may overlap).
  for (const landing of tossLandings([die("a", 30, 43), die("b", 40, 43), die("c", 50, 43)], { velocity: { x: 3000, y: 0 }, scale: 1, view: { x: 0, y: 0, width: 200, height: 150 }, snap: grid64 })) {
    const centre = { x: landing.x + 32, y: landing.y + 32 };
    assert.ok(Number.isFinite(landing.x) && Number.isFinite(landing.y) && landing.ms > 0, `tiny view: ${JSON.stringify(landing)}`);
    assert.ok(centre.x >= 56 - 1e-6 && centre.x <= 144 + 1e-6 && centre.y >= 56 - 1e-6 && centre.y <= 94 + 1e-6, `tiny view: ${landing.id} at ${centre.x}, ${centre.y}`);
  }
  // Nonsense in: a plain drop out, never NaN.
  for (const [name, objects, toss] of [
    ["infinite speed", [die("a", 3, 4)], { velocity: { x: Infinity, y: 0 }, scale: 1, view }],
    ["NaN speed", [die("a", 3, 4)], { velocity: { x: NaN, y: 1000 }, scale: 1, view }],
    ["NaN position", [die("a", 3, 4), { ...die("b", 0, 0), x: NaN }], { velocity: { x: 2000, y: 0 }, scale: 1, view }],
    ["zero scale", [die("a", 3, 4)], { velocity: { x: 2000, y: 0 }, scale: 0, view }],
    ["NaN view", [die("a", 3, 4)], { velocity: { x: 2000, y: 0 }, scale: 1, view: { ...view, width: NaN } }],
  ]) {
    const landings = tossLandings(objects, toss);
    assert.deepEqual(landings.map(({ id, distance, ms }) => ({ id, distance, ms })), objects.map(({ id }) => ({ id, distance: 0, ms: 0 })), name);
    assert.deepEqual(landings.map(({ x, y }) => [x, y]), objects.map(({ x, y }) => [x, y]), `${name}: where it lies`);
  }
  // The fan: the object on the left of the throw goes left of it, the right one right.
  const [left, middle, right] = tossLandings([die("a", 0, -70), die("b", 0, 0), die("c", 0, 70)], { velocity: { x: 2400, y: 0 }, scale: 1, view });
  assert.ok(left.y < -70 && right.y > 70, `fanned: ${left.y}, ${right.y}`);
  near(middle.y, 0, "the middle one flies straight", 3);
  // At the view's top edge the upper object's fan narrows instead of ending at the edge.
  const edge = tossLandings([die("a", 0, -344), die("b", 0, -270), die("c", 0, -196)], { velocity: { x: 2400, y: 0 }, scale: 1, view });
  for (const landing of edge) assert.ok(landing.x > 0.8 * 512 * 0.88, `${landing.id} flies on at the edge: x ${landing.x}`);
  // Nothing to fly.
  assert.deepEqual(tossLandings([die("a", 3, 4)], { velocity: { x: 0, y: 0 }, scale: 1, view }), [{ id: "a", x: 3, y: 4, distance: 0, ms: 0 }]);
});

test("a flight brakes evenly and its offset runs down to nothing", () => {
  for (const [s, p] of [
    [-1, 0],
    [0, 0],
    [0.25, 0.4375],
    [0.5, 0.75],
    [0.75, 0.9375],
    [1, 1],
    [2, 1],
  ]) {
    near(flightProgress(s), p, `p(${s})`);
  }
  const flight = { start: 1000, ms: 800, from: { x: 0, y: 0, rotation: 350 }, to: { x: 400, y: -200, rotation: 10 }, turn: -360 };
  for (const [now, expected] of [
    [900, { s: 0, dx: -400, dy: 200, rotation: -20 - 360, done: false }],
    [1000, { s: 0, dx: -400, dy: 200, rotation: -20 - 360, done: false }],
    [1200, { s: 0.25, dx: -225, dy: 112.5, rotation: (-20 - 360) * 0.5625, done: false }],
    [1400, { s: 0.5, dx: -100, dy: 50, rotation: (-20 - 360) * 0.25, done: false }],
    [1800, { s: 1, dx: 0, dy: 0, rotation: 0, done: true }],
    [5000, { s: 1, dx: 0, dy: 0, rotation: 0, done: true }],
  ]) {
    const sample = sampleFlight(flight, now);
    near(sample.s, expected.s, `s at ${now}`);
    near(sample.dx, expected.dx, `dx at ${now}`);
    near(sample.dy, expected.dy, `dy at ${now}`);
    near(sample.rotation, expected.rotation, `rotation at ${now}`);
    assert.equal(sample.done, expected.done, `done at ${now}`);
  }
  assert.equal(sampleFlight({ ...flight, ms: 0 }, 1000).done, true, "no time: landed");
  for (const [from, to, expected] of [
    [0, 90, 90],
    [350, 10, 20],
    [10, 350, -20],
    [0, 180, 180],
    [-720, 45, 45],
  ]) {
    assert.equal(angleBetween(from, to), expected, `${from} → ${to}`);
  }
});

test("props turn once on a long flight, dice tumble as far as they roll and hop twice", () => {
  for (const [kind, from, to, expected] of [
    ["prop", { x: 0, y: 0 }, { x: 100, y: 0 }, 0],
    ["prop", { x: 0, y: 0 }, { x: 200, y: 0 }, -360],
    ["prop", { x: 0, y: 0 }, { x: -200, y: 30 }, 360],
    ["die", { x: 0, y: 0 }, { x: 0, y: 60 }, 0],
    ["die", { x: 0, y: 0 }, { x: 0, y: 96 }, -360],
  ]) {
    assert.equal(flatTurn(kind, from, to), expected, `${kind} to ${to.x}, ${to.y}`);
  }
  const turn = Math.PI * 2;
  for (const [distance, radius, expected] of [
    [96, 23, MOTION.TUMBLE_MIN_TURNS * turn],
    [400, 23, 400 / 23],
    [5000, 23, MOTION.TUMBLE_MAX_TURNS * turn],
  ]) {
    near(tumbleAngle(distance, radius), expected, `tumble over ${distance} px`);
  }
  for (const [s, expected] of [
    [0, 0],
    [0.21, MOTION.DIE_HOP],
    [0.42, MOTION.DIE_HOP * MOTION.DIE_HOP_SECOND * 0],
    [0.57, MOTION.DIE_HOP * MOTION.DIE_HOP_SECOND],
    [0.72, 0],
    [1, 0],
  ]) {
    near(dieHop(s), expected, `hop at ${s}`);
  }
});
