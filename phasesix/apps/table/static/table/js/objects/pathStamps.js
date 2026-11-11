// @ts-check

/**
 * Artwork stamped along decorated paths (footprints, leaves, blood, runes, …) and drawn as path
 * markers. Inline SVG path data, like `icons.js`, filled with `currentColor` so the path's colour
 * applies. Uploaded SVGs are not used.
 *
 * Every shape lives in a 24×24 box centred on (12, 12) and points **up**: the top is the
 * direction of travel. A stamp at tangent angle `a` (radians, SVG coordinates) is rotated by
 * `a * 180 / π + 90` degrees. Left and right feet share one shape; the right one is mirrored.
 */

/** @param {number} cx  @param {number} cy  @param {number} r */
function circle(cx, cy, r) {
  return `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0z`;
}

/** @param {...[number, number, number]} circles */
function circles(...circles) {
  return circles.map(([cx, cy, r]) => circle(cx, cy, r)).join("");
}

/**
 * A closed polygon, turned by `degrees` around the box centre.
 * @param {[number, number][]} points
 * @param {number} [degrees]
 */
function polygon(points, degrees = 0) {
  const turn = (degrees * Math.PI) / 180;
  const cos = Math.cos(turn);
  const sin = Math.sin(turn);
  return (
    points
      .map(([x, y], index) => {
        const dx = x - 12;
        const dy = y - 12;
        return `${index ? "L" : "M"}${round(12 + dx * cos - dy * sin)} ${round(12 + dx * sin + dy * cos)}`;
      })
      .join("") + "z"
  );
}

/**
 * A star with `points` tips around the box centre, the first one up.
 * @param {number} outer
 * @param {number} inner
 * @param {number} points
 */
function star(outer, inner, points) {
  /** @type {[number, number][]} */
  const corners = [];
  for (let index = 0; index < points * 2; index++) {
    const angle = -Math.PI / 2 + (index * Math.PI) / points;
    const radius = index % 2 ? inner : outer;
    corners.push([12 + Math.cos(angle) * radius, 12 + Math.sin(angle) * radius]);
  }
  return polygon(corners);
}

/** A six-armed ice crystal: arms with a pair of side branches each. */
function iceCrystal() {
  let d = "";
  for (let arm = 0; arm < 6; arm++) {
    d += polygon([[11.35, 12], [12.65, 12], [12.65, 2.6], [11.35, 2.6]], arm * 60);
    d += polygon([[11.6, 7.2], [12.4, 6.4], [15.2, 3.9], [15.7, 4.6]], arm * 60);
    d += polygon([[12.4, 7.2], [11.6, 6.4], [8.8, 3.9], [8.3, 4.6]], arm * 60);
  }
  return d;
}

/**
 * A tentacle rising from the bottom of the box and curling over to the right at its tip,
 * with suckers cut out along its inner side.
 */
function tentacle() {
  /** @type {[number, number][]} */
  const spine = [];
  let x = 10.5;
  let y = 23;
  const steps = 14;
  for (let step = 0; step <= steps; step++) {
    const t = step / steps;
    spine.push([x, y]);
    // Up at first, then curling ever tighter to the right and down.
    const heading = -Math.PI / 2 + t * t * t * 4.6;
    const reach = (1 - t * 0.4) * (26 / steps);
    x += Math.cos(heading) * reach;
    y += Math.sin(heading) * reach;
  }
  const width = (/** @type {number} */ t) => 2.9 * (1 - t) + 0.35;
  /** @type {[number, number][]} */
  const left = [];
  /** @type {[number, number][]} */
  const right = [];
  /** @type {[number, number, number][]} */
  const suckers = [];
  spine.forEach(([px, py], index) => {
    const [nx, ny] = spine[Math.min(spine.length - 1, index + 1)];
    const [ox, oy] = spine[Math.max(0, index - 1)];
    const length = Math.hypot(nx - ox, ny - oy) || 1;
    // The normal, to the right of the direction of growth.
    const rx = -(ny - oy) / length;
    const ry = (nx - ox) / length;
    const t = index / steps;
    const w = width(t);
    left.push([px - rx * w, py - ry * w]);
    right.push([px + rx * w, py + ry * w]);
    if (index % 2 === 1 && t < 0.75) suckers.push([px + rx * w * 0.45, py + ry * w * 0.45, w * 0.32]);
  });
  const outline = [...left, ...right.reverse()];
  return outline.map(([px, py], index) => `${index ? "L" : "M"}${round(px)} ${round(py)}`).join("") + "z" + circles(...suckers.map(([cx, cy, r]) => /** @type {[number, number, number]} */ ([round(cx), round(cy), round(r)])));
}

/**
 * A closed band between two point lists, the left one in order, the right one back.
 * @param {[number, number][]} left
 * @param {[number, number][]} right
 */
function ribbon(left, right) {
  return [...left, ...right.slice().reverse()].map(([x, y], index) => `${index ? "L" : "M"}${round(x)} ${round(y)}`).join("") + "z";
}

/** A wavy arrow pointing up: a sea current. */
function currentArrow() {
  /** @type {[number, number][]} */
  const left = [];
  /** @type {[number, number][]} */
  const right = [];
  const sway = (/** @type {number} */ t) => 12 + Math.sin(t * Math.PI * 1.6) * 2.2;
  for (let step = 0; step <= 10; step++) {
    const t = step / 10;
    const y = 22 - t * 13;
    const half = 0.8 + t * 0.6;
    left.push([sway(t) - half, y]);
    right.push([sway(t) + half, y]);
  }
  const x = sway(1);
  return ribbon(left, right) + `M${round(x - 5)} 9.8L${round(x)} 2.2L${round(x + 5)} 9.8L${round(x)} 7.9z`;
}

/** A kelp frond growing up from the bottom: a ruffled blade on a stalk, two floats at its base. */
function kelpFrond() {
  /** @type {[number, number][]} */
  const left = [];
  /** @type {[number, number][]} */
  const right = [];
  for (let step = 0; step <= 16; step++) {
    const t = step / 16;
    const x = 12 + Math.sin(t * Math.PI * 1.2) * 1.8;
    const y = 23 - t * 21;
    // Narrow at the stalk and the tip, ruffled along the blade.
    const half = Math.max(0.35, 2.9 * Math.sin(Math.PI * Math.min(1, t * 1.1)) ** 0.6 * (1 + 0.16 * Math.sin(t * 19)));
    left.push([x - half, y]);
    right.push([x + half * 0.9, y]);
  }
  return ribbon(left, right) + circles([9.6, 19.8, 1.5], [14.3, 16.4, 1.3]);
}

/**
 * A square sail on mast `x` from `top` to `bottom`, `width` across, bellied to the right, with a
 * crease cut out of it so it reads as cloth.
 * @param {number} x @param {number} top @param {number} bottom @param {number} width
 */
function sail(x, top, bottom, width) {
  const half = width / 2;
  const mid = (top + bottom) / 2;
  return (
    `M${round(x - half)} ${top}H${round(x + half)}Q${round(x + half + 1.7)} ${round(mid)} ${round(x + half)} ${bottom}` +
    `H${round(x - half)}Q${round(x - half + 1.1)} ${round(mid)} ${round(x - half)} ${top}z` +
    `M${round(x - half * 0.15)} ${round(top + 1)}Q${round(x + half * 0.75)} ${round(mid)} ${round(x - half * 0.15)} ${round(bottom - 1)}` +
    `Q${round(x + half * 0.35)} ${round(mid)} ${round(x - half * 0.15)} ${round(top + 1)}z`
  );
}

/** A galleon from the side, bow to the right. The parts only touch, so even-odd cuts only the creases. */
function galleon() {
  return (
    // Hull: a curved sheer, a raised stern castle on the left, the bow rising to the right.
    "M.8 14.6h4.6v1.2h15.4l2.4-1.6-.9 2.8c-.9 2.6-3 4-5.6 4.1H6.6C3.6 21 1.6 18.6.8 14.6z" +
    // Bowsprit.
    "M22 14.5l1.9-2.9.5.3-1.8 2.8z" +
    // Masts, between the sails.
    "M6.2 4.4h.6v1h-.6zM6.2 13.2h.6v1.4h-.6zM11.7 1.4h.6v1.2h-.6zM11.7 7.6h.6v.6h-.6zM11.7 13.6h.6v2.2h-.6zM16.9 3.4h.6v1.4h-.6zM16.9 8.8h.6v.6h-.6zM16.9 13.6h.6v2.2h-.6z" +
    // A lateen sail aft, two square sails each on main and fore mast.
    "M6.8 5.4 3 13.2h3.8z" +
    sail(12, 2.6, 7.6, 7.4) +
    sail(12, 8.2, 13.6, 8.4) +
    sail(17.2, 4.8, 8.8, 5.6) +
    sail(17.2, 9.4, 13.6, 6.6) +
    // A pennant at the main top.
    "M12.3 .2l3.8.8-3.8.8z"
  );
}

/** @param {number} value */
function round(value) {
  return Math.round(value * 100) / 100;
}

/** @type {Record<string, {d: string, evenOdd?: boolean}>} */
export const STAMPS = {
  // A left shoe print: sole and a separate heel.
  shoe: {
    d:
      "M11.2 2.5c2.9 0 4.6 2.4 4.6 6.1 0 2.8-.9 4.6-1.4 6.1H8.6C8 13.3 7 11.3 7.3 8.3 7.7 5 9 2.5 11.2 2.5z" +
      "M8.4 16.6h5.7c.5 1.6.2 4.6-2.8 4.6s-3.4-3-2.9-4.6z",
  },
  // A left boot print: a squarish sole with tread bars and a block heel with a groove.
  boot: {
    d:
      "M9 2.2h5.6c1.9 0 2.9 1.6 2.9 4.1v6.3c0 1.4-.8 2.4-2.2 2.4H8.6c-1.4 0-2.1-1-2.1-2.4V6.3C6.5 3.8 7.3 2.2 9 2.2z" +
      "M8.6 5.3h6.8v1.3H8.6zM8.6 8.2h6.8v1.3H8.6zM8.6 11.1h6.8v1.3H8.6z" +
      "M7.8 16.6h7.6v5.2H7.8zM9.2 18.6h4.8v1.2H9.2z",
    evenOdd: true,
  },
  // A bare left foot: sole and five toes, the big toe on the inner (right) side.
  bareFoot: {
    d:
      "M11.6 7.4c2.6 0 4.1 1.9 3.8 4.6-.2 2.1-1.3 3.4-1.5 5.3-.2 2.1-1 3.8-3 3.8s-3-1.6-2.8-3.6c.1-1.6 1-2.6.8-4.3C8.6 11.1 8.6 7.4 11.6 7.4z" +
      circles([13.7, 4.6, 1.7], [11.1, 3.8, 1.15], [9, 4.4, 1], [7.4, 5.7, 0.9], [6.4, 7.5, 0.8]),
  },
  // A dog's or wolf's paw: main pad and four toes.
  paw: {
    d:
      "M12 12.3c2.8 0 5 2.5 5 4.8 0 1.9-1.4 2.7-2.8 2.7-.9 0-1.4-.5-2.2-.5s-1.3.5-2.2.5C8.4 19.8 7 19 7 17.1c0-2.3 2.2-4.8 5-4.8z" +
      circles([7.2, 10.1, 1.75], [10.2, 6.7, 1.85], [13.8, 6.7, 1.85], [16.8, 10.1, 1.75]),
  },
  // A horseshoe print, toe forward.
  hoof: {
    d:
      "M12 3c4 0 6.5 3.4 6.5 7.9 0 4-1.5 7.5-3 9.6l-2.1-1.1c1.1-1.8 2.3-4.8 2.3-8.3 0-3.4-1.6-5.8-3.7-5.8s-3.7 2.4-3.7 5.8c0 3.5 1.2 6.5 2.3 8.3l-2.1 1.1C7 18.4 5.5 14.9 5.5 10.9 5.5 6.4 8 3 12 3z",
  },
  // A beast's or dragon's track: three clawed toes and a pad.
  claw: {
    d:
      "M12 1.8l1.5 4.6c.5 1.6.6 3.6.1 5.6h-3.2c-.5-2-.4-4 .1-5.6z" +
      "M5 5l3.3 3.6c1.1 1.2 2 3 2.1 4.8l-2.7 1.5c-1.3-1.6-2-3.5-2.2-5z" +
      "M19 5l-3.3 3.6c-1.1 1.2-2 3-2.1 4.8l2.7 1.5c1.3-1.6 2-3.5 2.2-5z" +
      "M12 13.2c2.6 0 4 1.6 4 3.6 0 2.2-1.8 4.4-4 4.4s-4-2.2-4-4.4c0-2 1.4-3.6 4-3.6z",
  },
  // A leaf with its midrib and veins cut out, stem at the bottom.
  leaf: {
    d:
      "M12 1.8c4.6 3.6 6.1 7.6 6.1 11.1 0 4.2-2.7 7-6.1 7s-6.1-2.8-6.1-7c0-3.5 1.5-7.5 6.1-11.1z" +
      "M11.6 5.5h.8v14h-.8zM12.4 10.6l2.9-2.1.5.6-3.4 2.5zM12.4 14.6l3.2-2.3.5.6-3.7 2.7z" +
      "M11.6 10.6 8.7 8.5l-.5.6 3.4 2.5zM11.6 14.6l-3.2-2.3-.5.6 3.7 2.7z" +
      "M11.6 19.9h.8v3h-.8z",
    evenOdd: true,
  },
  // A blossom petal with a notch at its tip.
  petal: {
    d: "M12 5.6 10.3 3.3C8.4 5.7 7.4 8.6 7.4 12c0 3.6 2 6.2 4.6 6.2s4.6-2.6 4.6-6.2c0-3.4-1-6.3-2.9-8.7z",
  },
  // Three pebble outlines, picked at random.
  pebbleA: {
    d: "M7 8.5c1.5-2.8 6.5-3.6 9.3-1.6 2.6 1.9 3 6 1.2 8.6-1.9 2.7-6.6 3.4-9.3 1.6C5.5 15.3 5.4 11.4 7 8.5z",
  },
  pebbleB: {
    d: "M6 12c0-3.4 2.8-5.6 6.3-5.4 3.4.2 5.9 2.3 5.7 5.6-.2 3-3 5.4-6.4 5.2C8.4 17.2 6 15.2 6 12z",
  },
  pebbleC: {
    d: "M8 7.5c2.2-1.5 6.2-1.2 8.2.8 2 2 1.7 5.7.4 7.5-1.6 2.3-5.4 2.8-7.8 1.4C6.2 15.6 5 12 5.8 10c.4-1 1.2-1.9 2.2-2.5z",
  },
  // A falling drop, tip pointing back along the path.
  drop: {
    d: "M12 21c2.8-4.2 5.5-7.4 5.5-10.8a5.5 5.5 0 0 0-11 0c0 3.4 2.7 6.6 5.5 10.8z",
  },
  // A splat with satellite droplets.
  splat: {
    d:
      "M11.5 6.5c1.2.2 1.4 1.8 2.6 1.9 1.3.1 2-1.4 3.1-.7 1 .7-.2 2.1.4 3.1.6 1 2.4.9 2.4 2.2 0 1.2-1.8 1.2-2.2 2.3-.4 1.2 1 2.6-.1 3.4-1 .7-2-.6-3.2-.4-1.2.2-1.6 1.9-2.9 1.7-1.2-.2-1-1.9-2.1-2.5-1-.6-2.6.2-3-1-.4-1.1 1.1-1.8 1.1-3s-1.6-1.8-1.2-2.9c.4-1.1 2-.6 2.9-1.4.9-.8.9-2.9 2.2-2.7z" +
      circles([4.6, 5, 0.9], [19.6, 5.8, 0.7], [20.6, 17.6, 1], [4.8, 19, 0.8], [12.6, 21.6, 0.6]),
  },
  // A long smear in the direction of travel.
  smear: {
    d: "M11.1 2.5c-.9 3.4-1.1 9-.3 13.5.3 2.3.7 5.5 1.2 5.5s.9-3.2 1.2-5.5c.8-4.5.6-10.1-.3-13.5-.3-.7-1.5-.7-1.8 0z",
  },
  // An ember: a small flame.
  ember: {
    d: "M12 3.5c1.6 3.1 4.3 5.2 4.3 8.9a4.3 4.3 0 0 1-8.6 0c0-2 .9-3.2 1.9-4.2.1 1.3.7 2.1 1.4 2.4-.4-2.6.2-4.9 1-7.1z",
  },
  // A four-pointed sparkle and a small one.
  sparkle: {
    d: "M12 2l1.9 7.1L21 12l-7.1 1.9L12 21l-1.9-7.1L3 12l7.1-1.9z",
  },
  mote: {
    d: "M12 7l1.1 3.9L17 12l-3.9 1.1L12 17l-1.1-3.9L7 12l3.9-1.1z",
  },
  // Runes in the manner of the elder futhark.
  runeFehu: {
    d: "M8 3h1.9v18H8zM9.9 7.4l6.1-3.6.9 1.6-7 4.1zM9.9 12.4l6.1-3.6.9 1.6-7 4.1z",
  },
  runeAlgiz: {
    d: "M11.05 3h1.9v18h-1.9zM11.4 12.1 6.1 5.5l1.5-1.2 5.3 6.6zM12.6 12.1l5.3-6.6-1.5-1.2-5.3 6.6z",
  },
  runeTiwaz: {
    d: "M11.05 4.5h1.9V21h-1.9zM12 2.6l6.4 6.4-1.4 1.4L12 5.4l-5 5-1.4-1.4z",
  },
  runeIngwaz: {
    d: "M12 3.5l6.4 8.5-6.4 8.5L5.6 12zM12 7 8.2 12l3.8 5 3.8-5z",
    evenOdd: true,
  },
  runeSowilo: {
    d: "M14.4 2.8l1.6 1.1-5 7.2 4.7 1.3-5.3 8.8-1.6-1 4.1-6.8-4.7-1.3z",
  },
  runeKenaz: {
    d: "M15.4 3.6l1.3 1.4L9.9 12l6.8 7-1.3 1.4L7.2 12z",
  },
  // A chevron pointing the way.
  chevron: {
    d: "M5.5 16.2 12 9.7l6.5 6.5-2.1 2.1-4.4-4.4-4.4 4.4z",
  },
  // A chain link seen from above, and the next one seen edge-on.
  linkRing: {
    d:
      "M12 2.5c3.1 0 4.7 2 4.7 4.7v9.6c0 2.7-1.6 4.7-4.7 4.7s-4.7-2-4.7-4.7V7.2C7.3 4.5 8.9 2.5 12 2.5z" +
      "M12 5c-1.5 0-2.3 1-2.3 2.6v8.8c0 1.6.8 2.6 2.3 2.6s2.3-1 2.3-2.6V7.6C14.3 6 13.5 5 12 5z",
    evenOdd: true,
  },
  linkBar: {
    d: "M10.8 2.5h2.4c.6 0 1 .4 1 1v17c0 .6-.4 1-1 1h-2.4c-.6 0-1-.4-1-1v-17c0-.6.4-1 1-1z",
  },
  // A slanted strand of a twisted rope.
  ropeTwist: {
    d: "M7 15.5 15.8 6.7c.6-.6 1.6-.6 2.2 0s.6 1.6 0 2.2L9.2 17.7c-.6.6-1.6.6-2.2 0s-.6-1.6 0-2.2z",
  },
  // A thorn, pointing outwards, and a small vine leaf.
  thorn: {
    d: "M9.5 21 12 4.5 14.5 21z",
  },
  vineLeaf: {
    d: "M12 3c3.6 2.6 5 5.8 5 8.8 0 3.5-2.2 6.2-5 6.2s-5-2.7-5-6.2c0-3 1.4-6.2 5-8.8zM11.6 17.6h.8V22h-.8z",
  },
  // A drawing pin's round head (for the red string).
  pin: {
    d: circle(12, 12, 6) + circle(10, 10, 1.8),
    evenOdd: true,
  },
  // A frost crystal (the frozen crack).
  iceCrystal: {
    d: iceCrystal(),
  },
  // A cross stitch: two thread bars crossing over the seam.
  crossStitch: {
    d: polygon([[4.4, 5.8], [5.8, 4.4], [19.6, 18.2], [18.2, 19.6]]) + polygon([[18.2, 4.4], [19.6, 5.8], [5.8, 19.6], [4.4, 18.2]]),
  },
  // A barb of barbed wire: two sharp crossing wires round a little coil.
  barb: {
    d:
      polygon([[3.6, 3.6], [12.7, 11.3], [20.4, 20.4], [11.3, 12.7]]) +
      polygon([[20.4, 3.6], [12.7, 12.7], [3.6, 20.4], [11.3, 11.3]]) +
      "M9.2 10.4h5.6c.7 0 1.2.6 1.2 1.6s-.5 1.6-1.2 1.6H9.2C8.5 13.6 8 13 8 12s.5-1.6 1.2-1.6z",
  },
  // A railway sleeper, across the direction of travel, with a little grain.
  tie: {
    d: "M1.6 9.8h20.8v4.4H1.6zM3.6 11.2h7.4v.55H3.6zM12.8 12.4h7.2v.55h-7.2z",
    evenOdd: true,
  },
  // A five-pointed star (the constellation).
  star: {
    d: star(10.5, 4.3, 5),
  },
  // A tentacle, curling at its tip, its suckers cut out.
  tentacle: {
    d: tentacle(),
    evenOdd: true,
  },
  // A torch's shaft and its iron cup; the flame is an ember stamp above it.
  torch: {
    d: "M11.1 12.6h1.8l-.35 9.4h-1.1zM8.6 10.4h6.8l-1 2.8H9.6z",
  },
  // Markers. The arrow points along the path; dot, cross and flag stay upright.
  arrow: {
    d: "M12 2.5 19.5 19 12 15.2 4.5 19z",
  },
  dot: {
    d: circle(12, 12, 5.5),
  },
  cross: {
    d: "M6.3 4.2 12 9.9l5.7-5.7 2.1 2.1-5.7 5.7 5.7 5.7-2.1 2.1-5.7-5.7-5.7 5.7-2.1-2.1 5.7-5.7-5.7-5.7z",
  },
  flag: {
    d: "M6.5 2.5h1.7v19.5H6.5zM8.2 3.2h11L16.4 7.4l2.8 4.2h-11z",
  },
  // A peg leg's print: a round ring with its tip pressed in the middle.
  // A peg leg's print: a deep round dent with the rim it pushed up around it.
  peg: { d: circles([12, 12, 4.8], [12, 12, 3.9], [12, 12, 3]), evenOdd: true },
  // A drifting current: a wavy arrow.
  currentArrow: { d: currentArrow() },
  kelp: { d: kelpFrond() },
  // A galleon from the side, bow to the right, standing upright (drawn with angle 0): a curved
  // hull with a raised stern, three masts, sails bellied by the wind (a crease cut into each), a
  // bowsprit and a pennant.
  ship: { d: galleon(), evenOdd: true },
  // An upright anchor: ring, stock, shank and curved arms with flukes.
  anchor: {
    d:
      circles([12, 3.6, 2.4], [12, 3.6, 1.2]) +
      // Even-odd: the parts only touch, never overlap, or the overlap would show as a hole.
      "M11.1 6h1.8v12.4h-1.8zM7 6.9h4.1v1.6H7zM12.9 6.9H17v1.6h-4.1z" +
      "M3.4 13.3l2.5-1 .5 1.2c.9 3.1 3 4.9 5.6 4.9s4.7-1.8 5.6-4.9l.5-1.2 2.5 1-2.2.9C17.3 18.2 14.9 21 12 21s-5.3-2.8-6.4-6.8z",
    evenOdd: true,
  },
};

/** @typedef {keyof typeof STAMPS} StampName */

/** Degrees to add to a tangent's angle so that a stamp's top points along it. */
export const STAMP_ROTATION = 90;

/** The shapes are drawn in a 24 px box around (12, 12). */
export const STAMP_BOX = 24;

/** @type {Map<string, {x: number, y: number, width: number, height: number}>} */
const bounds = new Map();

/**
 * The box a stamp's artwork fills within its 24 px box, measured once per stamp; the whole box
 * where it can't be measured (no rendered document).
 * @param {string} name
 */
export function stampBounds(name) {
  let box = bounds.get(name);
  if (!box) {
    box = { x: 0, y: 0, width: STAMP_BOX, height: STAMP_BOX };
    try {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("style", "position: absolute; width: 0; height: 0; visibility: hidden");
      const path = stampPath(name, "");
      path.removeAttribute("id");
      svg.append(path);
      document.body.append(svg);
      const measured = path.getBBox();
      svg.remove();
      if (measured.width > 0 && measured.height > 0) box = { x: measured.x, y: measured.y, width: measured.width, height: measured.height };
    } catch {
      // Keep the whole box.
    }
    bounds.set(name, box);
  }
  return box;
}

/**
 * A `<path>` with a stamp's artwork, for a `<defs>` block: `<use>` elements then place it.
 * @param {string} name
 * @param {string} id
 * @returns {SVGPathElement}
 */
export function stampPath(name, id) {
  const stamp = STAMPS[name];
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.id = id;
  path.setAttribute("d", stamp.d);
  path.setAttribute("fill", "currentColor");
  if (stamp.evenOdd) path.setAttribute("fill-rule", "evenodd");
  return path;
}
