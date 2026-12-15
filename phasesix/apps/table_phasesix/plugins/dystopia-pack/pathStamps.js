// @ts-check
/**
 * The artwork the pack's path styles and end markers stamp along a path: SVG path data in a 24 × 24
 * box round (12, 12), its top the direction of travel, filled with `currentColor`. With `evenOdd`
 * the parts may only touch or lie wholly inside one another, since an overlap would show as a hole.
 */

/** @param {number} cx @param {number} cy @param {number} r */
function circle(cx, cy, r) {
  return `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0z`;
}

/** @param {number} x @param {number} y @param {number} width @param {number} height */
function box(x, y, width, height) {
  return `M${x} ${y}h${width}v${height}h${-width}z`;
}

/** @type {Record<string, {d: string, evenOdd?: boolean}>} */
export const STAMPS = {
  // A work boot's left sole: an outline with a tread of chevrons, and the heel with bars.
  boot: {
    d:
      "M11.4 1.4c3.4 0 5.4 2.7 5.4 6.7 0 2.7-.7 4.4-1.1 6.1H8.3C7.8 12.6 6.8 10.6 7 7.6 7.3 3.9 8.9 1.4 11.4 1.4z" +
      "M11.6 3.2L8.9 5.4v1.5l2.8-2.1 3.2 2.3V5.6z" +
      "M11.6 6.6L8.7 8.8v1.5l2.9-2.1 3.5 2.4V9.1z" +
      "M11.7 10L9.2 11.9v1.3h1l1.5-1.1 1.7 1.1h1.2v-1.1z" +
      "M8.4 15.8h7c.6 2.9.1 6.6-3.5 6.6s-4.1-3.8-3.5-6.6z" +
      "M9.8 17.2v1.1h4.3v-1.1zM9.9 19.4v1.1h4v-1.1z",
    evenOdd: true,
  },
  // The pool of light round a glowing print.
  pool: { d: "M12 1c4 0 6.8 4.6 6.8 11s-2.8 11-6.8 11-6.8-4.6-6.8-11S8 1 12 1z" },
  // A clip that holds a cable down, across it, with its two screws.
  clip: {
    d: `${box(8.4, 8, 7.2, 8)}M1.6 9.4h6v5.2h-6zM16.4 9.4h6v5.2h-6z${circle(4.6, 12, 1.3)}${circle(19.4, 12, 1.3)}`,
    evenOdd: true,
  },
  // A barrier post from above: a round foot with its ring and the post.
  post: { d: `${circle(12, 12, 10)}${circle(12, 12, 7.4)}${circle(12, 12, 5)}`, evenOdd: true },
  // A magnet coil of the maglev's bed, across the track.
  coil: { d: "M2.4 7.6h19.2v8.8H2.4zM4.6 9.6v4.8h6.2V9.6zM13.2 9.6v4.8h6.2V9.6z", evenOdd: true },
  // A flake of ash, torn.
  flake: { d: "M6.4 5.2l4.8-2.4 3 3.2 4.4.6-.4 4.8 2.6 3.4-4.4 2.2-1.6 4.2-4.6-2-4.8 1.6.2-4.8L2.8 12l3.6-2.4z" },
  // Markers, upright: a surveillance camera on its wall arm.
  camera: {
    d:
      "M3.2 5.4l14.6-2.2 1.2 7.4L4.4 12.8z" +
      "M19.6 4.2l2.6-.4.8 5-2.6.4z" +
      "M5.4 7.2l.5 3.2 2-.3-.5-3.2z" +
      "M10.4 12.8l2.8-.4.6 3.6 4.4 1v2.4h-6.8v-2.4z" +
      "M18.8 14.6h2.4v7.2h-2.4z",
    evenOdd: true,
  },
  // A target: two broken rings and the cross hair.
  target: {
    d:
      `${circle(12, 12, 9.6)}${circle(12, 12, 7.8)}${circle(12, 12, 4.6)}${circle(12, 12, 1.9)}` +
      "M11.2 .2h1.6v1.8h-1.6zM11.2 22h1.6v1.8h-1.6zM.2 11.2H2v1.6H.2zM22 11.2h1.8v1.6H22z",
    evenOdd: true,
  },
  // A flame with its core cut out, over a short bed of embers.
  flame: {
    d:
      "M12 20.4c-4.8 0-7.4-2.9-7.4-6.6 0-3 1.9-4.6 3.3-6.6C9.2 5.4 9.8 3.4 9.4.8c4.3 2 6.4 5 6.3 8 1-.6 1.6-1.6 1.8-2.8 1.5 2 2.3 4.3 2.1 7.2-.3 4.2-3 7.2-7.6 7.2z" +
      "M12.1 18.6c2.1 0 3.4-1.4 3.4-3.3 0-2.2-1.6-3.2-2.4-5.4-.5 2-3.9 2.8-3.9 5.5 0 1.8 1.1 3.2 2.9 3.2z" +
      "M3.4 21.6h5v1.6h-5zM9.8 21.6h7.4v1.6H9.8zM18.6 21.6h2.4v1.6h-2.4z",
    evenOdd: true,
  },
  // A warning triangle, its mark cut out.
  warning: {
    d: "M12 1.6c.7 0 1.2.3 1.6 1l9 16.2c.7 1.3-.1 2.8-1.6 2.8H3c-1.5 0-2.3-1.5-1.6-2.8l9-16.2c.4-.7.9-1 1.6-1zM10.7 7.6l.5 7.4h1.6l.5-7.4zM10.6 16.6v2.6h2.8v-2.6z",
    evenOdd: true,
  },
  // An uplink dish on its mast, sending.
  uplink: {
    d:
      "M2.6 6.2C2 12.2 6.6 17 12.8 16.6z" +
      "M8.4 9.6l4.2-4.2 1.2 1.2-4.2 4.2z" +
      "M7.4 17h3.2l2.4 5.4H5z" +
      "M14.2 2.6V1c4.9 0 8.8 3.9 8.8 8.8h-1.6c0-4-3.2-7.2-7.2-7.2z" +
      "M14.2 6.2V4.6c2.9 0 5.2 2.3 5.2 5.2h-1.6c0-2-1.6-3.6-3.6-3.6z",
    evenOdd: true,
  },
};
