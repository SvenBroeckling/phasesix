// @ts-check
import { t as translate } from "../i18n.js";
import { bandSides, frameIdPrefix } from "./imageFrames.js";
import { area, div, dot, f, fresh, polyPath, rectPath, seeded, sheet } from "./imageFramesSet2.js";

/**
 * Image frames 26–30, the seafaring ones: a ship's porthole, a wanted poster, rope and fishing
 * net, a ship's hull and a treasure map. Drawn like set 2 (imageFramesSet2.js, whose helpers they
 * share): SVG sheets in world px, coloured by custom properties on `.if-<name>` (table.css).
 * Only the porthole's glint and the net move, on transform and opacity, and look right paused.
 */

/** @typedef {import("./imageFrames.js").FrameBox} FrameBox */
/** @typedef {import("./imageFrames.js").ImageFrame} ImageFrame */
/** @typedef {[number, number]} Point */

/**
 * A rectangle with round corners, as path data.
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 * @param {number} r
 */
function roundRect(x, y, w, h, r) {
  r = Math.max(0, Math.min(r, w / 2, h / 2));
  const arc = (/** @type {number} */ ex, /** @type {number} */ ey) => `A${f(r)} ${f(r)} 0 0 1 ${f(ex)} ${f(ey)}`;
  return (
    `M${f(x + r)} ${f(y)}H${f(x + w - r)}${arc(x + w, y + r)}V${f(y + h - r)}${arc(x + w - r, y + h)}` +
    `H${f(x + r)}${arc(x, y + h - r)}V${f(y + r)}${arc(x + r, y)}Z`
  );
}

/** @param {number} x @param {number} y @param {number} r */
const circle = (x, y, r) => `M${f(x - r)} ${f(y)}a${f(r)} ${f(r)} 0 1 0 ${f(2 * r)} 0a${f(r)} ${f(r)} 0 1 0 ${f(-2 * r)} 0Z`;

/**
 * Points every `step` along a rectangle's outline, clockwise from its top left corner.
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 * @param {number} step  roughly; each side gets a whole number of steps
 * @returns {Point[]}
 */
function around(x, y, w, h, step) {
  /** @type {Point[]} */
  const points = [];
  for (const [x0, y0, x1, y1] of [
    [x, y, x + w, y],
    [x + w, y, x + w, y + h],
    [x + w, y + h, x, y + h],
    [x, y + h, x, y],
  ]) {
    const n = Math.max(1, Math.round(Math.hypot(x1 - x0, y1 - y0) / step));
    for (let i = 0; i < n; i++) points.push([x0 + ((x1 - x0) * i) / n, y0 + ((y1 - y0) * i) / n]);
  }
  return points;
}

/**
 * The rectangle's outline with ragged, torn edges: every point moved in or out a little.
 * @param {Point[]} points  from `around`
 * @param {number} depth  how far a tear reaches inwards
 * @param {() => number} rand
 * @param {number} cx  the centre, to move towards
 * @param {number} cy
 * @param {number} w  the rectangle's size, to know which edge a point is on
 * @param {number} h
 */
function torn(points, depth, rand, cx, cy, w, h) {
  return points.map(([x, y]) => {
    const bite = rand() ** 1.6 * depth;
    // Move straight in from the point's edge.
    const horizontal = Math.abs(Math.abs(y - cy) - h / 2) < 0.01;
    const vertical = Math.abs(Math.abs(x - cx) - w / 2) < 0.01;
    return /** @type {Point} */ ([x + (vertical ? Math.sign(cx - x) * bite : 0), y + (horizontal ? Math.sign(cy - y) * bite : 0)]);
  });
}

// ---- 26 porthole ---------------------------------------------------------------------------

/**
 * A ship's porthole: a heavy brass ring round the image, its inner edge rounding the corners,
 * bolted down, hinged on the left and held by two wing-nut dogs on the right. A glint sweeps over
 * the glass now and then.
 */
function renderPorthole(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const a = area(box, "outer");
  const { t } = a;
  const p = frameIdPrefix(layer);
  const outerRadius = Math.min(t * 2.2, a.width / 2, a.height / 2);
  const innerRadius = Math.min(t * 1.1, a.w / 2, a.h / 2);
  // The ring overlaps the image a little, so its inner edge rounds the corners.
  const lip = t * 0.08;
  const ring = roundRect(0, 0, a.width, a.height, outerRadius) + roundRect(a.x + lip, a.y + lip, a.w - 2 * lip, a.h - 2 * lip, innerRadius);
  const groove = roundRect(t * 0.45, t * 0.45, a.width - t * 0.9, a.height - t * 0.9, outerRadius * 0.75);
  let bolts = "";
  for (const [x, y] of around(t * 0.45, t * 0.45, a.width - t * 0.9, a.height - t * 0.9, Math.max(t * 1.6, 4))) {
    // Skip the corners' bolts where the groove rounds off, and the hinge and dogs.
    const nearCorner = (x < outerRadius || x > a.width - outerRadius) && (y < outerRadius || y > a.height - outerRadius);
    if (!nearCorner) bolts += circle(x, y, t * 0.11);
  }
  const hingeY = a.height / 2;
  const dogs = [a.height * 0.3, a.height * 0.7];
  let dogMarkup = "";
  for (const y of dogs) {
    const x = a.width - t * 0.5;
    dogMarkup +=
      `<path class="if-po-dog" d="${roundRect(x - t * 0.16, y - t * 0.42, t * 0.32, t * 0.84, t * 0.12)}"/>` +
      `<path class="if-po-dog if-po-dog--wing" d="${roundRect(x - t * 0.42, y - t * 0.1, t * 0.84, t * 0.2, t * 0.1)}"/>` +
      `<path class="if-po-shine" d="${circle(x, y, t * 0.09)}"/>`;
  }
  const glass = div("if-po-glass");
  glass.append(div("if-po-glint"));
  layer.append(
    sheet(
      "if-po",
      a.width,
      a.height,
      `<defs><linearGradient id="${p}brass" x1="0" y1="0" x2="1" y2="1">` +
        `<stop offset="0" class="if-po-brass-light"/><stop offset="0.45" class="if-po-brass"/><stop offset="1" class="if-po-brass-dark"/></linearGradient></defs>` +
        `<path class="if-po-shadow" fill-rule="evenodd" d="${roundRect(a.x - t * 0.02, a.y - t * 0.02, a.w + t * 0.04, a.h + t * 0.04, innerRadius)}${roundRect(a.x + t * 0.3, a.y + t * 0.3, a.w - t * 0.6, a.h - t * 0.6, innerRadius)}"/>` +
        `<path fill="url(#${p}brass)" fill-rule="evenodd" d="${ring}"/>` +
        `<path class="if-po-groove" fill="none" stroke-width="${f(Math.max(0.5, t * 0.07))}" d="${groove}"/>` +
        `<path class="if-po-rim" fill="none" stroke-width="${f(Math.max(0.5, t * 0.05))}" d="${roundRect(a.x + lip, a.y + lip, a.w - 2 * lip, a.h - 2 * lip, innerRadius)}"/>` +
        `<path class="if-po-edge" fill="none" stroke-width="${f(Math.max(0.5, t * 0.05))}" d="${roundRect(t * 0.03, t * 0.03, a.width - t * 0.06, a.height - t * 0.06, outerRadius)}"/>` +
        `<path class="if-po-bolt" d="${bolts}"/>` +
        `<path class="if-po-hinge" d="${roundRect(-t * 0.05, hingeY - t * 1.1, t * 0.7, t * 2.2, t * 0.2)}"/>` +
        `<path class="if-po-shine" d="${circle(t * 0.3, hingeY - t * 0.6, t * 0.1)}${circle(t * 0.3, hingeY + t * 0.6, t * 0.1)}"/>` +
        dogMarkup,
    ),
    glass,
  );
  glass.style.borderRadius = `${f(innerRadius)}px`;
}

// ---- 27 wanted -----------------------------------------------------------------------------

/**
 * A wanted poster: the image printed on a torn sheet of rough paper, "Wanted" above it in bold
 * type, "Dead or alive" below, nailed to the wall at its top corners; the paper round the image
 * is stained and creased.
 */
function renderWanted(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const a = area(box, "outer");
  const { t } = a;
  const rand = seeded("wanted", box);
  const p = frameIdPrefix(layer);
  const edge = polyPath(torn(around(0, 0, a.width, a.height, Math.max(2, t * 0.35)), t * 0.14, rand, a.width / 2, a.height / 2, a.width, a.height));
  // Pirata One's capitals are blackletter, hard to read all in a row: the words keep their case.
  const title = translate("imageFrame.wanted.title");
  const subtitle = translate("imageFrame.wanted.subtitle");
  /**
   * A line of type, letter-spaced out to its width but never wider than the sheet; the glyphs
   * keep their shape. The estimate is a little wider than Pirata One's letters.
   * @param {string} text
   * @param {number} y  baseline
   * @param {number} size  font size
   * @param {string} className
   */
  const type = (text, y, size, className) => {
    const natural = size * 0.48 * text.length;
    const length = Math.min(a.w * 0.92, natural * 1.3);
    return (
      `<text class="${className}" x="${f(a.width / 2)}" y="${f(y)}" font-size="${f(size)}" text-anchor="middle" ` +
      `textLength="${f(length)}" lengthAdjust="spacing">${escapeXml(text)}</text>`
    );
  };
  let stains = "";
  for (let i = 0; i < 4; i++) {
    stains += `<ellipse cx="${f(rand() * a.width)}" cy="${f(rand() * a.height)}" rx="${f(t * (0.8 + rand() * 1.6))}" ry="${f(t * (0.6 + rand() * 1.2))}" fill="url(#${p}stain)"/>`;
  }
  const crease = polyPath(
    [
      [0, a.height * (0.35 + rand() * 0.3)],
      [a.width, a.height * (0.35 + rand() * 0.3)],
    ],
    false,
  );
  const nail = (/** @type {number} */ x, /** @type {number} */ y) =>
    `<path class="if-wa-nail-shadow" d="${circle(x + t * 0.06, y + t * 0.08, t * 0.13)}"/>` +
    `<path class="if-wa-nail" d="${circle(x, y, t * 0.12)}"/><path class="if-wa-nail-shine" d="${circle(x - t * 0.04, y - t * 0.04, t * 0.04)}"/>`;
  layer.append(
    sheet(
      "if-wa",
      a.width,
      a.height,
      `<defs><filter id="${p}soft" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="${f(Math.max(0.6, t * 0.18))}"/></filter>` +
        `<radialGradient id="${p}paper" cx="0.45" cy="0.4" r="0.75"><stop offset="0" class="if-wa-paper"/><stop offset="1" class="if-wa-paper-edge"/></radialGradient>` +
        `<radialGradient id="${p}stain"><stop offset="0" class="if-wa-stain"/><stop offset="1" class="if-wa-stain if-wa-stain--clear"/></radialGradient>` +
        `<clipPath id="${p}sheet"><path clip-rule="evenodd" d="${edge}${rectPath(a.x, a.y, a.w, a.h)}"/></clipPath></defs>` +
        `<path class="if-wa-shadow" filter="url(#${p}soft)" transform="translate(${f(t * 0.12)} ${f(t * 0.18)})" fill-rule="evenodd" d="${edge}${rectPath(a.x, a.y, a.w, a.h)}"/>` +
        `<path fill="url(#${p}paper)" fill-rule="evenodd" d="${edge}${rectPath(a.x, a.y, a.w, a.h)}"/>` +
        `<g clip-path="url(#${p}sheet)"><g class="if-wa-stains">${stains}</g>` +
        `<path class="if-wa-crease" fill="none" stroke-width="${f(Math.max(0.4, t * 0.03))}" d="${crease}"/></g>` +
        `<path class="if-wa-rule" fill="none" stroke-width="${f(Math.max(0.5, t * 0.06))}" d="${rectPath(a.x - t * 0.14, a.y - t * 0.14, a.w + t * 0.28, a.h + t * 0.28)}"/>` +
        type(title, t * 0.8, t * 0.74, "if-wa-title") +
        type(subtitle, a.height - t * 0.28, t * 0.42, "if-wa-subtitle") +
        nail(t * 0.5, t * 0.45) +
        nail(a.width - t * 0.5, t * 0.45),
    ),
  );
}

/** @param {string} text */
function escapeXml(text) {
  return text.replace(/[&<>"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[char] || char);
}

// ---- 28 netrope ----------------------------------------------------------------------------

/**
 * Rope and net: a thick twisted rope laid round the image, two cork floats on it, a fishing net
 * caught over two corners (it sways a little) and a starfish clinging to a third.
 */
function renderNetrope(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const a = area(box, "outer");
  const { t } = a;
  const p = frameIdPrefix(layer);
  const rope = roundRect(t * 0.5, t * 0.5, a.width - t, a.height - t, t * 0.9);
  const twist = Math.max(1.5, t * 0.32);
  const width = t * 0.62;
  let floats = "";
  for (const u of [0.3, 0.7]) {
    const x = a.width * u;
    floats +=
      `<path class="if-nr-float" d="${roundRect(x - t * 0.55, t * 0.2, t * 1.1, t * 0.6, t * 0.28)}"/>` +
      `<path class="if-nr-float-band" fill="none" stroke-width="${f(Math.max(0.4, t * 0.06))}" d="M${f(x - t * 0.2)} ${f(t * 0.22)}V${f(t * 0.78)}M${f(x + t * 0.2)} ${f(t * 0.22)}V${f(t * 0.78)}"/>`;
  }
  // A starfish on the bottom left corner.
  const star = /** @type {Point[]} */ ([]);
  const [sx, sy, sr] = [t * 0.8, a.height - t * 0.8, t * 0.75];
  for (let i = 0; i < 10; i++) {
    const angle = -Math.PI / 2 + (i * Math.PI) / 5 + 0.2;
    const r = i % 2 ? sr * 0.42 : sr;
    star.push([sx + Math.cos(angle) * r, sy + Math.sin(angle) * r]);
  }
  let starDots = "";
  for (let i = 0; i < 5; i++) {
    const angle = -Math.PI / 2 + (i * 2 * Math.PI) / 5 + 0.2;
    for (const k of [0.35, 0.6]) starDots += dot(sx + Math.cos(angle) * sr * k, sy + Math.sin(angle) * sr * k);
  }
  layer.append(
    sheet(
      "if-nr",
      a.width,
      a.height,
      `<defs><pattern id="${p}twist" width="${f(twist)}" height="${f(twist)}" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">` +
        `<rect width="${f(twist)}" height="${f(twist)}" class="if-nr-strand"/><rect width="${f(twist * 0.32)}" height="${f(twist)}" class="if-nr-groove"/></pattern></defs>` +
        `<path class="if-nr-shadow" fill="none" stroke-width="${f(width * 1.1)}" transform="translate(${f(t * 0.06)} ${f(t * 0.1)})" d="${rope}"/>` +
        `<path class="if-nr-edge" fill="none" stroke-width="${f(width + Math.max(0.6, t * 0.08))}" d="${rope}"/>` +
        `<path fill="none" stroke="url(#${p}twist)" stroke-width="${f(width)}" d="${rope}"/>` +
        `<path class="if-nr-light" fill="none" stroke-width="${f(width * 0.22)}" transform="translate(${f(-width * 0.15)} ${f(-width * 0.15)})" d="${rope}"/>` +
        floats +
        `<path class="if-nr-star" stroke-linejoin="round" stroke-width="${f(Math.max(0.4, t * 0.04))}" d="${polyPath(star)}"/>` +
        `<path class="if-nr-star-dots" fill="none" stroke-linecap="round" stroke-width="${f(Math.max(0.6, t * 0.09))}" d="${starDots}"/>`,
    ),
  );
  // The net over the top left and the bottom right corner, each on its own sheet so it sways
  // from its corner.
  const reach = Math.min(t * 4, a.width * 0.4, a.height * 0.4);
  const mesh = Math.max(3, t * 0.7);
  for (const corner of /** @type {const} */ (["tl", "br"])) {
    // In net coordinates the corner is at 0,0 and the net fills the triangle u + v < reach; the
    // bottom right net is the same turned half round.
    const at = (/** @type {number} */ u, /** @type {number} */ v) => /** @type {Point} */ (corner === "tl" ? [u, v] : [reach - u, reach - v]);
    let lines = "";
    let knots = "";
    const steps = Math.ceil(reach / mesh);
    for (let k = -steps; k <= steps; k++) {
      const c = k * mesh;
      // Lines u - v = c across the triangle, and lines u + v = c (k > 0) parallel to its edge.
      const u0 = Math.max(0, c);
      const u1 = (reach + c) / 2;
      if (u1 > u0) lines += polyPath([at(u0, u0 - c), at(u1, u1 - c)], false);
      if (k > 0 && c < reach) lines += polyPath([at(c, 0), at(0, c)], false);
    }
    // A knot wherever two lines cross: u - v = j mesh meets u + v = k mesh.
    for (let k = 1; k * mesh < reach; k++) {
      for (let j = -k; j <= k; j++) {
        const [x, y] = at(((k + j) * mesh) / 2, ((k - j) * mesh) / 2);
        knots += dot(x, y);
      }
    }
    layer.append(
      sheet(
        `if-nr-net if-nr-net--${corner}`,
        reach,
        reach,
        `<path class="if-nr-mesh" fill="none" stroke-width="${f(Math.max(0.35, t * 0.045))}" d="${lines}"/>` +
          `<path class="if-nr-knot" fill="none" stroke-linecap="round" stroke-width="${f(Math.max(0.6, t * 0.11))}" d="${knots}"/>`,
        corner === "tl" ? { left: t * 0.15, top: t * 0.15 } : { left: a.width - reach - t * 0.15, top: a.height - reach - t * 0.15 },
      ),
    );
  }
}

// ---- 29 hull -------------------------------------------------------------------------------

/**
 * A ship's hull: the image set in a frame of tarred oak planks, three to a side with butt joints
 * and treenails, brass brackets on the corners and a blank brass plate below.
 */
function renderHull(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const a = area(box, "outer");
  const { t } = a;
  const rand = seeded("hull", box);
  const p = frameIdPrefix(layer);
  const sides = bandSides(a.width, a.height, 0, t);
  // Plank seams a third and two thirds in from the outer edge, mitred like the band.
  let seams = "";
  for (const depth of [t / 3, (t * 2) / 3]) seams += roundRect(depth, depth, a.width - 2 * depth, a.height - 2 * depth, 0);
  // Butt joints: where one plank ends and the next begins, with a treenail either side.
  let joints = "";
  let nails = "";
  for (const [length, along] of /** @type {const} */ ([
    [a.width, "top"],
    [a.height, "right"],
    [a.width, "bottom"],
    [a.height, "left"],
  ])) {
    for (let row = 0; row < 3; row++) {
      let u = t * (1.2 + rand() * 2.5);
      while (u < length - t * 1.5) {
        const v0 = (row * t) / 3;
        const v1 = ((row + 1) * t) / 3;
        /** @param {number} uu @param {number} vv @returns {Point} */
        const at = (uu, vv) =>
          ({
            top: [uu, vv],
            right: [a.width - vv, uu],
            bottom: [a.width - uu, a.height - vv],
            left: [vv, a.height - uu],
          })[along];
        // Joints stay out of the mitred corners.
        if (u > v1 + t * 0.2 && u < length - v1 - t * 0.2) {
          joints += polyPath([at(u, v0), at(u, v1)], false);
          nails += dot(...at(u - t * 0.22, (v0 + v1) / 2)) + dot(...at(u + t * 0.22, (v0 + v1) / 2));
        }
        u += t * (3 + rand() * 5);
      }
    }
  }
  let brackets = "";
  let rivets = "";
  const leg = t * 1.9;
  const band = t * 0.42;
  for (const [cx, cy, sx, sy] of /** @type {const} */ ([
    [0, 0, 1, 1],
    [a.width, 0, -1, 1],
    [a.width, a.height, -1, -1],
    [0, a.height, 1, -1],
  ])) {
    brackets += polyPath([
      [cx, cy],
      [cx + sx * leg, cy],
      [cx + sx * leg, cy + sy * band],
      [cx + sx * band, cy + sy * band],
      [cx + sx * band, cy + sy * leg],
      [cx, cy + sy * leg],
    ]);
    for (const [u, v] of [
      [band / 2, band / 2],
      [leg - band * 0.55, band / 2],
      [band / 2, leg - band * 0.55],
    ]) {
      rivets += circle(cx + sx * u, cy + sy * v, t * 0.07);
    }
  }
  const plateWidth = Math.min(t * 4, a.w * 0.5);
  const plate = roundRect(a.width / 2 - plateWidth / 2, a.height - t * 0.82, plateWidth, t * 0.62, t * 0.1);
  layer.append(
    sheet(
      "if-hu",
      a.width,
      a.height,
      `<defs><linearGradient id="${p}brass" x1="0" y1="0" x2="1" y2="1"><stop offset="0" class="if-hu-brass-light"/><stop offset="1" class="if-hu-brass-dark"/></linearGradient></defs>` +
        Object.values(sides)
          .map((points, i) => `<polygon class="if-hu-wood if-hu-wood--${i}" points="${points}"/>`)
          .join("") +
        `<path class="if-hu-grain" fill="none" stroke-width="${f(Math.max(0.3, t * 0.02))}" stroke-dasharray="${f(t * 1.4)} ${f(t * 0.5)}" d="${roundRect(t / 6, t / 6, a.width - t / 3, a.height - t / 3, 0)}${roundRect(t / 2, t / 2, a.width - t, a.height - t, 0)}${roundRect((t * 5) / 6, (t * 5) / 6, a.width - (t * 5) / 3, a.height - (t * 5) / 3, 0)}"/>` +
        `<path class="if-hu-seam" fill="none" stroke-width="${f(Math.max(0.4, t * 0.05))}" d="${seams}"/>` +
        `<path class="if-hu-seam" fill="none" stroke-width="${f(Math.max(0.4, t * 0.045))}" d="${joints}"/>` +
        `<path class="if-hu-nail" fill="none" stroke-linecap="round" stroke-width="${f(Math.max(0.6, t * 0.09))}" d="${nails}"/>` +
        `<path class="if-hu-edge" fill="none" stroke-width="${f(Math.max(0.6, t * 0.08))}" d="${rectPath(a.x, a.y, a.w, a.h)}${rectPath(0, 0, a.width, a.height)}"/>` +
        `<path fill="url(#${p}brass)" class="if-hu-bracket" stroke-width="${f(Math.max(0.3, t * 0.03))}" d="${brackets}"/>` +
        `<path class="if-hu-rivet" d="${rivets}"/>` +
        `<path fill="url(#${p}brass)" class="if-hu-bracket" stroke-width="${f(Math.max(0.3, t * 0.03))}" d="${plate}"/>` +
        `<path class="if-hu-engrave" fill="none" stroke-width="${f(Math.max(0.3, t * 0.025))}" d="${roundRect(a.width / 2 - plateWidth / 2 + t * 0.1, a.height - t * 0.72, plateWidth - t * 0.2, t * 0.42, t * 0.06)}"/>` +
        `<path class="if-hu-rivet" d="${circle(a.width / 2 - plateWidth / 2 + t * 0.22, a.height - t * 0.51, t * 0.06)}${circle(a.width / 2 + plateWidth / 2 - t * 0.22, a.height - t * 0.51, t * 0.06)}"/>`,
    ),
  );
}

// ---- 30 treasure map -----------------------------------------------------------------------

/**
 * A treasure map's border: old paper with a scorched, torn outer edge, the graduated neatline of a
 * chart round the image, a compass rose on the top right corner and a red X on the bottom left.
 */
function renderTreasuremap(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const a = area(box, "outer");
  const { t } = a;
  const rand = seeded("treasuremap", box);
  const p = frameIdPrefix(layer);
  const edge = polyPath(torn(around(0, 0, a.width, a.height, Math.max(2, t * 0.3)), t * 0.3, rand, a.width / 2, a.height / 2, a.width, a.height));
  // The neatline: two thin rules with alternating filled segments between them.
  const n0 = t * 0.55;
  const n1 = t * 0.8;
  const segment = Math.max(3, t * 0.9);
  let filled = "";
  let i = 0;
  for (const [x0, y0, x1, y1] of [
    [n0, n0, a.width - n0, n0],
    [a.width - n1, n0, a.width - n1, a.height - n0],
    [a.width - n0, a.height - n1, n0, a.height - n1],
    [n0, a.height - n0, n0, n0],
  ]) {
    const length = Math.hypot(x1 - x0, y1 - y0);
    const count = Math.max(1, Math.round(length / segment));
    const dx = (x1 - x0) / count;
    const dy = (y1 - y0) / count;
    for (let k = 0; k < count; k++, i++) {
      if (i % 2) continue;
      // A segment: from the outer rule to the inner one, `dx, dy` long.
      const sx = x0 + dx * k;
      const sy = y0 + dy * k;
      const width = n1 - n0;
      const rect = dy === 0 ? [Math.min(sx, sx + dx), sy, Math.abs(dx), width] : [sx, Math.min(sy, sy + dy), width, Math.abs(dy)];
      filled += rectPath(rect[0], rect[1], rect[2], rect[3]);
    }
  }
  // The rose, on the top right corner of the image.
  const rx = a.x + a.w - t * 0.2;
  const ry = a.y + t * 0.2;
  const rr = Math.min(t * 1.25, a.w * 0.2, a.h * 0.2);
  let rose = "";
  let roseDark = "";
  for (let k = 0; k < 8; k++) {
    const angle = (k * Math.PI) / 4 - Math.PI / 2;
    const length = k % 2 ? rr * 0.6 : rr;
    const side = rr * (k % 2 ? 0.1 : 0.15);
    const tip = /** @type {Point} */ ([rx + Math.cos(angle) * length, ry + Math.sin(angle) * length]);
    const left = /** @type {Point} */ ([rx + Math.cos(angle - Math.PI / 2) * side, ry + Math.sin(angle - Math.PI / 2) * side]);
    const right = /** @type {Point} */ ([rx + Math.cos(angle + Math.PI / 2) * side, ry + Math.sin(angle + Math.PI / 2) * side]);
    rose += polyPath([[rx, ry], left, tip]);
    roseDark += polyPath([[rx, ry], tip, right]);
  }
  // X marks the spot, on the bottom left corner where the neatline turns.
  const [xx, xy] = [(n0 + n1) / 2, a.height - (n0 + n1) / 2];
  const arm = t * 0.32;
  const cross = `M${f(xx - arm)} ${f(xy - arm)}L${f(xx + arm)} ${f(xy + arm)}M${f(xx + arm)} ${f(xy - arm)}L${f(xx - arm)} ${f(xy + arm)}`;
  layer.append(
    sheet(
      "if-tm",
      a.width,
      a.height,
      `<defs><radialGradient id="${p}paper" cx="0.5" cy="0.5" r="0.72"><stop offset="0.6" class="if-tm-paper"/><stop offset="1" class="if-tm-paper-edge"/></radialGradient>` +
        `<filter id="${p}soft" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="${f(Math.max(0.5, t * 0.12))}"/></filter></defs>` +
        `<path fill="url(#${p}paper)" fill-rule="evenodd" d="${edge}${rectPath(a.x, a.y, a.w, a.h)}"/>` +
        `<path class="if-tm-scorch" fill="none" filter="url(#${p}soft)" stroke-width="${f(t * 0.32)}" d="${edge}"/>` +
        `<path class="if-tm-char" fill="none" stroke-width="${f(Math.max(0.5, t * 0.06))}" d="${edge}"/>` +
        `<path class="if-tm-rule" fill="none" stroke-width="${f(Math.max(0.4, t * 0.04))}" d="${rectPath(n0, n0, a.width - 2 * n0, a.height - 2 * n0)}${rectPath(n1, n1, a.width - 2 * n1, a.height - 2 * n1)}${rectPath(a.x - t * 0.06, a.y - t * 0.06, a.w + t * 0.12, a.h + t * 0.12)}"/>` +
        `<path class="if-tm-ink" d="${filled}"/>` +
        `<path class="if-tm-x" fill="none" stroke-linecap="round" stroke-width="${f(Math.max(0.8, t * 0.12))}" d="${cross}"/>` +
        `<circle class="if-tm-rose-ring" fill="none" cx="${f(rx)}" cy="${f(ry)}" r="${f(rr * 0.42)}" stroke-width="${f(Math.max(0.4, t * 0.04))}"/>` +
        `<path class="if-tm-rose" stroke-width="${f(Math.max(0.3, t * 0.025))}" d="${rose}"/>` +
        `<path class="if-tm-rose if-tm-rose--dark" stroke-width="${f(Math.max(0.3, t * 0.025))}" d="${roseDark}"/>`,
    ),
  );
}

/** @type {ImageFrame[]} */
export const IMAGE_FRAMES_SET5 = [
  {
    name: "porthole",
    placement: "outer",
    animated: true,
    render: fresh(renderPorthole),
  },
  {
    name: "wanted",
    placement: "outer",
    animated: false,
    render: fresh(renderWanted),
  },
  {
    name: "netrope",
    placement: "outer",
    animated: true,
    render: fresh(renderNetrope),
  },
  {
    name: "hull",
    placement: "outer",
    animated: false,
    render: fresh(renderHull),
  },
  {
    name: "treasuremap",
    placement: "outer",
    animated: false,
    render: fresh(renderTreasuremap),
  },
];
