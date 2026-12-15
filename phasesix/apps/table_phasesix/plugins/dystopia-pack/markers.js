// @ts-check
/**
 * The marker styles, drawn by Taflor's core like the ones of its `markers` plugin: a surveillance
 * camera, a drone and a bounty notice mark a position, a jammer, a gas cloud and burning ground
 * fill an area. All are data: path parts in a box of 64 × 64, or layers and an element tree whose
 * looks are in `dystopia-a.css`.
 */

import { effects } from "@taflor/api";

/** @typedef {[string, Record<string, string>, any[]]} TreeNode  an element tree */

/** @param {number} value */
const n = (value) => String(Math.round(value * 100) / 100);
/** @param {number} cx @param {number} cy @param {number} rx @param {number} [ry] */
const oval = (cx, cy, rx, ry = rx) => `M${n(cx - rx)} ${n(cy)}a${n(rx)} ${n(ry)} 0 1 0 ${n(rx * 2)} 0a${n(rx)} ${n(ry)} 0 1 0 ${n(-rx * 2)} 0Z`;
/** A ring with a hole. @param {number} cx @param {number} cy @param {number} r @param {number} hole */
const hoop = (cx, cy, r, hole) => `${oval(cx, cy, r)}M${n(cx - hole)} ${n(cy)}a${n(hole)} ${n(hole)} 0 1 1 ${n(hole * 2)} 0a${n(hole)} ${n(hole)} 0 1 1 ${n(-hole * 2)} 0Z`;

/** The side of an extruded shape, a little lower and to the right of its face. */
const DEPTH = "translate(1.6 2.6)";

const CAMERA = {
  arm: "M8 12h6v22H8ZM14 20l10 3.4v6L14 26Z",
  body: "M20.6 14.6 54 24.4 49.4 40.6 16 30.8Z",
  hood: "M18.8 9.8 57.6 21.2 56.4 25.4 17.6 14Z",
  lens: "M54 24.4 59.4 26 54.8 42.2 49.4 40.6Z",
};
const ROTORS = [[14, 15], [50, 15], [14, 49], [50, 49]];
const DRONE = {
  arms: "M14 12.6 16.4 15 50 46.6 47.6 49 14 17.4 11.6 15ZM50 12.6 52.4 15 16.4 49 14 46.6 47.6 15Z",
  body: "M26 20h12l5 7v10l-5 8H26l-5-8V27Z",
};
const NOTICE = "M12 7h40v50H12Z";
const BUST = `${oval(32, 23, 6.6, 7.6)}M19.6 42c.6-7.4 5.2-10.6 12.4-10.6S43.8 34.6 44.4 42Z`;

/**
 * The position markers. `--marker-color` tints them through the core's `mk-*` classes, and the
 * idle motion comes from the core's stylesheet.
 */
export const POSITIONS = {
  camera: {
    motion: "sway",
    parts: [
      ["mk-metal-d mk-o", CAMERA.arm],
      ["mk-metal", "M8 12h2.2v22H8Z"],
      ["mk-d mk-o", CAMERA.body, DEPTH],
      ["mk-m mk-o", CAMERA.body],
      ["mk-l mk-soft", "M20.6 14.6 54 24.4 53 28 19.6 18.2Z"],
      ["mk-dd mk-o", CAMERA.hood],
      ["mk-metal-d mk-o", CAMERA.lens],
      ["mk-ink", oval(55, 34.2, 3.4, 5.6)],
      ["mk-s", oval(54.2, 31.8, 1.1, 1.8)],
      // The record light, and what the camera sees.
      ["mk-s", oval(24.8, 25.8, 1.9)],
      ["mk-m", oval(24.8, 25.8, 1.2)],
      ["mk-l mk-soft", "M50.6 42.4 55.4 43.8 63 60H30Z"],
    ],
  },
  drone: {
    motion: "bob",
    parts: [
      ["mk-metal-d mk-o", DRONE.arms],
      ...ROTORS.map(([x, y]) => ["mk-l mk-soft", oval(x, y, 11.4)]),
      ...ROTORS.map(([x, y]) => ["mk-dd mk-o", hoop(x, y, 12, 9.8)]),
      ...ROTORS.map(([x, y], i) => ["mk-ink", i % 3 ? `M${x - 9} ${y + 2.6}L${x + 9} ${y - 2.6}L${x + 9} ${y - 0.6}L${x - 9} ${y + 4.4}Z` : `M${x - 9} ${y - 2.6}L${x + 9} ${y + 2.6}L${x + 9} ${y + 4.4}L${x - 9} ${y - 0.6}Z`]),
      ["mk-d mk-o", DRONE.body, DEPTH],
      ["mk-m mk-o", DRONE.body],
      ["mk-l mk-soft", "M26 20h12l1.8 2.6H24.2Z"],
      ["mk-ink", oval(32, 31, 5.6)],
      ["mk-s", oval(30.2, 29, 1.7)],
      ["mk-metal", "M27 39.4h10v2H27Z"],
    ],
  },
  bounty: {
    motion: "sway",
    parts: [
      ["mk-dd mk-o", NOTICE, DEPTH],
      ["mk-dd mk-o", NOTICE],
      ["mk-ink", "M14.4 9.4h35.2v33.8H14.4Z"],
      ["mk-d mk-soft", "M14.4 9.4h35.2v11L14.4 33Z"],
      ["mk-l", BUST],
      // Corner marks round the head.
      ["mk-m", "M18 12.4h6.4v1.8h-4.6v4.6H18ZM46 12.4h-6.4v1.8h4.6v4.6H46ZM18 36h1.8v-6H18ZM46 36h-1.8v-6H46Z"],
      // The reward: a number of bars and a round coin.
      ["mk-m", "M14.4 45.6h35.2v9H14.4Z"],
      ["mk-ink", "M27 48h3v4.2h-3ZM31.6 48h3v4.2h-3ZM38 48h3v4.2h-3ZM42.6 48h3v4.2h-3Z"],
      ["mk-gold mk-o", oval(21, 50.1, 4.6)],
      ["mk-ink", "M20.2 47.4h1.6v5.4h-1.6ZM18.6 49.2h4.8v1.6h-4.8Z"],
      ["mk-metal mk-o", oval(32, 7.4, 2.6)],
    ],
  },
};

/** @param {string} aspect @param {any[]} children @returns {TreeNode} */
const drawing = (aspect, children) => ["svg", { viewBox: "0 0 100 100", preserveAspectRatio: aspect, "aria-hidden": "true", class: "table-effect__drawing" }, children];
/** @param {string} name @param {string} d @param {Record<string, any>} [more] @returns {TreeNode} */
const shape = (name, d, more = {}) => ["path", { d, class: `table-effect__${name}`, ...more }, []];

/**
 * A ragged closed outline round (50, 50).
 * @param {number} seed
 * @param {number} radius
 * @param {number} rough  0..1
 * @param {number} [points]
 */
function patch(seed, radius, rough, points = 40) {
  const random = effects.seeded(seed);
  const phase = random() * 7;
  let d = "";
  for (let i = 0; i < points; i++) {
    const angle = (i / points) * Math.PI * 2;
    const r = radius * (1 - rough * (0.5 + 0.3 * Math.sin(angle * 3 + phase) + 0.2 * Math.sin(angle * 7 + phase * 2)) - rough * 0.35 * random());
    d += `${i ? "L" : "M"}${n(50 + Math.cos(angle) * r)} ${n(50 + Math.sin(angle) * r)}`;
  }
  return `${d}Z`;
}

/** Cracks from the middle of the burnt ground outwards, forking once. @param {number} seed */
function cracks(seed) {
  const random = effects.seeded(seed);
  let d = "";
  for (let arm = 0; arm < 9; arm++) {
    let angle = (arm / 9) * Math.PI * 2 + random() * 0.4;
    let [x, y] = [50 + Math.cos(angle) * 5, 50 + Math.sin(angle) * 5];
    d += `M${n(x)} ${n(y)}`;
    for (let step = 0; step < 5; step++) {
      angle += (random() - 0.5) * 1.1;
      const length = 4 + random() * 4.4;
      [x, y] = [x + Math.cos(angle) * length, y + Math.sin(angle) * length];
      d += `L${n(x)} ${n(y)}`;
      if (step === 2) {
        const fork = angle + (random() < 0.5 ? 0.9 : -0.9);
        d += `l${n(Math.cos(fork) * 7)} ${n(Math.sin(fork) * 7)}M${n(x)} ${n(y)}`;
      }
    }
  }
  return d;
}

/** Arcs of a broken ring. @param {number} r @param {number} count @param {number} share @param {number} turn */
function arcs(r, count, share, turn) {
  let d = "";
  for (let i = 0; i < count; i++) {
    const from = ((i / count) * 360 + turn) * (Math.PI / 180);
    const to = from + ((share * 360) / count) * (Math.PI / 180);
    d += `M${n(50 + Math.cos(from) * r)} ${n(50 + Math.sin(from) * r)}A${r} ${r} 0 0 1 ${n(50 + Math.cos(to) * r)} ${n(50 + Math.sin(to) * r)}`;
  }
  return d;
}

/** Bars of noise strewn over the jammed area, as horizontal dashes. @param {number} seed */
function noiseBars(seed) {
  const random = effects.seeded(seed);
  let d = "";
  for (let i = 0; i < 46; i++) {
    const angle = random() * Math.PI * 2;
    const r = 14 + Math.sqrt(random()) * 31;
    const length = 2 + random() * 7;
    d += `M${n(50 + Math.cos(angle) * r - length / 2)} ${n(50 + Math.sin(angle) * r)}h${n(length)}`;
  }
  return d;
}

/** The area markers. Every layer's resting look shows the whole effect. */
export const AREAS = {
  jammer: {
    layers: [["field", 1], ["wave", 3]],
    drawing: drawing("xMidYMid meet", [
      shape("static table-effect__static--a", noiseBars(61)),
      shape("static table-effect__static--b", noiseBars(62)),
      ["g", { class: "table-effect__ring" }, [shape("arc", arcs(44, 5, 0.62, 10)), shape("arc table-effect__arc--thin", arcs(40, 10, 0.4, 0))]],
      ["g", { class: "table-effect__ring table-effect__ring--back" }, [shape("arc", arcs(29, 3, 0.7, 40))]],
      // The device: a case with three aerials and its light.
      shape("case", "M42 47h16l2.4 4v9.6H39.6V51Z"),
      shape("aerial", "M44 47V35.6M50 47V31.6M56 47V35.6"),
      shape("tip", `${oval(44, 35, 1.5)}${oval(50, 31, 1.5)}${oval(56, 35, 1.5)}`),
      shape("slots", "M43 53.6h7M43 56.4h7"),
      shape("lamp", oval(55, 55, 1.9)),
    ]),
  },
  gascloud: {
    layers: [["pall", 1], ["puff", 6], ["wisp", 2]],
    drawing: drawing("xMidYMid meet", [
      // The canister it comes from, lying on its side.
      ["g", { class: "table-effect__canister", transform: "rotate(-24 50 54)" }, [
        shape("can", "M38 49.4a2 2 0 0 1 2-2h19a2 2 0 0 1 2 2v9.2a2 2 0 0 1-2 2H40a2 2 0 0 1-2-2Z"),
        shape("can-light", "M40 48.6h19v2.2H40Z"),
        shape("band", "M44 47.4h3.4v13.2H44ZM50 47.4h3.4v13.2H50Z"),
        shape("nozzle", "M61 51h3.4v6H61ZM64.4 49.6h2.2v8.8h-2.2Z"),
      ]],
    ]),
  },
  burnzone: {
    layers: [["scorch", 1], ["heat", 1], ["flame", 7], ["ash", 5]],
    drawing: drawing("none", [
      shape("ground", patch(71, 47, 0.2)),
      shape("ground table-effect__ground--deep", patch(72, 38, 0.24)),
      shape("crack table-effect__crack--glow", cracks(73)),
      shape("crack", cracks(73)),
      shape("rim", patch(71, 47, 0.2)),
    ]),
  },
};
