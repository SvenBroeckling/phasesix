// @ts-check
/**
 * The image frames: neon tubes, a surveillance screen, charred print, a hazard plate and a
 * glitch. All lie around the image and are SVG sheets in world px, drawn with `@taflor/api`'s
 * `frames.image` and coloured by `dystopia-a.css`. What moves is a whole sheet, on transform and
 * opacity, and looks right wherever it is paused.
 */
import { frames } from "@taflor/api";

const { area, dot, frameIdPrefix, fresh, polyPath, px: f, rectPath, roundRect, seeded, sheet } = frames.image;

/** @typedef {{width: number, height: number, thickness: number}} FrameBox */
/** @typedef {[number, number]} Point */

/** @param {number} x @param {number} y @param {number} r */
const circle = (x, y, r) => `M${f(x - r)} ${f(y)}a${f(r)} ${f(r)} 0 1 0 ${f(2 * r)} 0a${f(r)} ${f(r)} 0 1 0 ${f(-2 * r)} 0Z`;

/**
 * Points every `step` or so along a rectangle's outline, clockwise from its top left corner, each
 * with the direction that leads out of the rectangle.
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 * @param {number} step
 * @returns {{x: number, y: number, nx: number, ny: number}[]}
 */
function around(x, y, w, h, step) {
  const points = [];
  for (const [x0, y0, x1, y1, nx, ny] of [
    [x, y, x + w, y, 0, -1],
    [x + w, y, x + w, y + h, 1, 0],
    [x + w, y + h, x, y + h, 0, 1],
    [x, y + h, x, y, -1, 0],
  ]) {
    const n = Math.max(1, Math.round(Math.hypot(x1 - x0, y1 - y0) / step));
    for (let i = 0; i < n; i++) points.push({ x: x0 + ((x1 - x0) * i) / n, y: y0 + ((y1 - y0) * i) / n, nx, ny });
  }
  return points;
}

// ---- Neon tubes ----------------------------------------------------------------------------

/**
 * Two bent glass tubes run round the image side by side, each open at one place, where its ends
 * turn away from the wall into black caps. Clips hold them, and a cable joins them. The glow
 * swells and sinks a little.
 * @param {HTMLElement} layer
 * @param {FrameBox} box
 */
function renderNeontube(layer, box) {
  const a = area(box, "outer");
  const { t } = a;
  /**
   * A tube `d` px inside the sheet's edge, open over `gap` px around its middle on the top (1) or
   * the bottom side (-1).
   * @param {number} d
   * @param {number} at  where the gap is, 0..1 from the left
   * @param {number} gap
   * @param {1 | -1} side
   */
  const tube = (d, at, gap, side) => {
    const [x0, y0, x1, y1] = [d, d, a.width - d, a.height - d];
    const r = Math.min(t * 1.1 - d * 0.5, (x1 - x0) / 2, (y1 - y0) / 2);
    const [near, far] = side > 0 ? [y0, y1] : [y1, y0];
    const middle = Math.min(x1 - r - gap, Math.max(x0 + r + gap, x0 + (x1 - x0) * at));
    const s = side;
    const sweep = side > 0 ? 1 : 0;
    const arc = (/** @type {number} */ x, /** @type {number} */ y) => `A${f(r)} ${f(r)} 0 0 ${sweep} ${f(x)} ${f(y)}`;
    const ends = [middle + gap / 2, middle - gap / 2];
    const path =
      `M${f(ends[0])} ${f(near)}H${f(x1 - r)}${arc(x1, near + r * s)}V${f(far - r * s)}${arc(x1 - r, far)}` +
      `H${f(x0 + r)}${arc(x0, far - r * s)}V${f(near + r * s)}${arc(x0 + r, near)}H${f(ends[1])}`;
    return { path, ends, near };
  };
  const tubes = /** @type {const} */ ([
    ["a", tube(t * 0.3, 0.68, t * 1.5, 1)],
    ["b", tube(t * 0.74, 0.3, t * 1.2, -1)],
  ]);
  const thick = t * 0.17;
  let wall = "";
  let glass = "";
  let glow = "";
  for (const [name, { path, ends, near }] of tubes) {
    const stroke = (/** @type {string} */ part, /** @type {number} */ width) =>
      `<path class="dpa-nt-${part} dpa-nt-${name}" stroke-width="${f(width)}" d="${path}"/>`;
    wall += stroke("shadow", thick * 1.5);
    glow += stroke("halo", thick * 6) + stroke("halo", thick * 3.4);
    glass += stroke("tube", thick) + stroke("core", thick * 0.42);
    for (const [end, out] of [[ends[0], 1], [ends[1], -1]]) {
      glass += `<path class="dpa-nt-cap" d="${roundRect(out > 0 ? end - t * 0.3 : end, near - t * 0.13, t * 0.3, t * 0.26, t * 0.05)}"/>`;
    }
  }
  // The cable hangs between the caps of the upper tube.
  const [right, left] = tubes[0][1].ends;
  const y = tubes[0][1].near;
  wall += `<path class="dpa-nt-cable" stroke-width="${f(Math.max(0.6, t * 0.07))}" d="M${f(left + t * 0.28)} ${f(y)}Q${f((left + right) / 2)} ${f(y + t * 0.55)} ${f(right - t * 0.28)} ${f(y)}"/>`;
  // Clips over both tubes, away from the corners and the gaps.
  let clips = "";
  const clip = (/** @type {number} */ x, /** @type {number} */ cy, /** @type {boolean} */ upright) => {
    const [w, h] = upright ? [t * 0.16, t * 0.78] : [t * 0.78, t * 0.16];
    clips += `<path class="dpa-nt-clip" d="${roundRect(x - w / 2, cy - h / 2, w, h, t * 0.06)}"/><path class="dpa-nt-screw" d="${circle(x, cy, t * 0.05)}"/>`;
  };
  for (const u of [0.18, 0.5]) clip(a.width * u, t * 0.52, true);
  for (const u of [0.52, 0.82]) clip(a.width * u, a.height - t * 0.52, true);
  for (const u of [0.34, 0.66]) {
    clip(t * 0.52, a.height * u, false);
    clip(a.width - t * 0.52, a.height * u, false);
  }
  layer.append(
    sheet("dpa-nt", a.width, a.height, wall),
    sheet("dpa-nt dpa-nt-glow", a.width, a.height, glow),
    sheet("dpa-nt", a.width, a.height, glass + clips),
  );
}

// ---- Surveillance screen -------------------------------------------------------------------

/**
 * A screen set in a wall that looks back: a heavy enamelled housing, a lens over the picture with
 * a red light in it, speaker slots below. The light swells and fades slowly.
 * @param {HTMLElement} layer
 * @param {FrameBox} box
 */
function renderWallscreen(layer, box) {
  const a = area(box, "outer");
  const { t } = a;
  const p = frameIdPrefix(layer);
  const outer = roundRect(0, 0, a.width, a.height, t * 0.42);
  // The housing overlaps the picture's edge a little and rounds its corners.
  const lip = t * 0.06;
  const opening = roundRect(a.x + lip, a.y + lip, a.w - 2 * lip, a.h - 2 * lip, t * 0.5);
  const cx = a.width / 2;
  const lensY = t * 0.5;
  // The speaker: upright slots, as many as fit in a third of the width.
  let slots = "";
  const pitch = t * 0.17;
  const count = Math.max(5, Math.min(25, Math.floor((a.width * 0.34) / pitch) | 1));
  for (let i = 0; i < count; i++) {
    const height = t * 0.42;
    slots += roundRect(cx + (i - (count - 1) / 2) * pitch - pitch * 0.24, a.height - t * 0.5 - height / 2, pitch * 0.48, height, pitch * 0.2);
  }
  let screws = "";
  let notches = "";
  for (const [x, y, turn] of [[t * 0.42, t * 0.42, 0.5], [a.width - t * 0.42, t * 0.42, 1.9], [t * 0.42, a.height - t * 0.42, 2.6], [a.width - t * 0.42, a.height - t * 0.42, 1.1]]) {
    screws += circle(x, y, t * 0.14);
    const [dx, dy] = [Math.cos(turn) * t * 0.1, Math.sin(turn) * t * 0.1];
    notches += `M${f(x - dx)} ${f(y - dy)}L${f(x + dx)} ${f(y + dy)}`;
  }
  // A riveted number plate on the right of the lens, on frames with room for it.
  const plate =
    a.w > t * 9
      ? `<path class="dpa-ws-plate" d="${roundRect(a.width - t * 3.5, t * 0.27, t * 2.2, t * 0.46, t * 0.06)}"/>` +
        `<text class="dpa-ws-type" x="${f(a.width - t * 2.4)}" y="${f(t * 0.6)}" font-size="${f(t * 0.3)}" text-anchor="middle">UNIT 08-31</text>`
      : "";
  layer.append(
    sheet(
      "dpa-ws",
      a.width,
      a.height,
      `<defs><linearGradient id="${p}case" x1="0" y1="0" x2="0" y2="1"><stop offset="0" class="dpa-ws-case-light"/><stop offset="0.5" class="dpa-ws-case"/><stop offset="1" class="dpa-ws-case-dark"/></linearGradient>` +
        `<radialGradient id="${p}lens" cx="0.4" cy="0.35" r="0.75"><stop offset="0" class="dpa-ws-lens-light"/><stop offset="0.5" class="dpa-ws-lens"/><stop offset="1" class="dpa-ws-lens-dark"/></radialGradient></defs>` +
        `<path fill="url(#${p}case)" fill-rule="evenodd" d="${outer}${opening}"/>` +
        `<path class="dpa-ws-edge" stroke-width="${f(t * 0.07)}" d="${roundRect(t * 0.04, t * 0.04, a.width - t * 0.08, a.height - t * 0.08, t * 0.4)}"/>` +
        `<path class="dpa-ws-gasket" stroke-width="${f(t * 0.2)}" d="${opening}"/>` +
        `<path class="dpa-ws-bevel" stroke-width="${f(t * 0.05)}" d="${roundRect(a.x - t * 0.07, a.y - t * 0.07, a.w + t * 0.14, a.h + t * 0.14, t * 0.58)}"/>` +
        `<path class="dpa-ws-slot" d="${slots}"/>` +
        `<path class="dpa-ws-screw" d="${screws}"/><path class="dpa-ws-notch" stroke-width="${f(t * 0.05)}" d="${notches}"/>` +
        plate +
        `<path class="dpa-ws-collar" d="${circle(cx, lensY, t * 0.46)}"/><path fill="url(#${p}lens)" d="${circle(cx, lensY, t * 0.34)}"/>`,
    ),
    sheet(
      "dpa-ws dpa-ws-watch",
      a.width,
      a.height,
      `<defs><radialGradient id="${p}red"><stop offset="0" class="dpa-ws-red"/><stop offset="0.35" class="dpa-ws-red dpa-ws-red--mid"/><stop offset="1" class="dpa-ws-red dpa-ws-red--clear"/></radialGradient></defs>` +
        `<path fill="url(#${p}red)" d="${circle(cx, lensY, t * 0.95)}"/><path class="dpa-ws-pupil" d="${circle(cx, lensY, t * 0.11)}"/>`,
    ),
    sheet("dpa-ws", a.width, a.height, `<path class="dpa-ws-shine" stroke-width="${f(t * 0.06)}" d="M${f(cx - t * 0.22)} ${f(lensY - t * 0.1)}A${f(t * 0.25)} ${f(t * 0.25)} 0 0 1 ${f(cx - t * 0.02)} ${f(lensY - t * 0.24)}"/>`),
  );
}

// ---- Charred print -------------------------------------------------------------------------

/**
 * The image as a plate in a book that burnt: a margin of printed page round it, eaten away from
 * outside, black where the fire was and still glowing in places.
 * @param {HTMLElement} layer
 * @param {FrameBox} box
 */
function renderCharred(layer, box) {
  const a = area(box, "outer");
  const { t } = a;
  const p = frameIdPrefix(layer);
  const rand = seeded("dystopia-charred", box);
  const step = Math.max(2, t * 0.24);
  // How deep the fire came in: slow waves with small bites on top.
  const waves = Array.from({ length: 4 }, (_, i) => ({ rate: 0.11 + i * 0.17, phase: rand() * 7, depth: 0.2 / (i + 1) }));
  const spots = around(0, 0, a.width, a.height, step);
  const depths = spots.map((_, i) => {
    const wave = waves.reduce((sum, { rate, phase, depth }) => sum + Math.sin(i * rate + phase) * depth, 0.3);
    return Math.min(0.82, Math.max(0.03, wave + rand() * 0.16));
  });
  /** @param {number} more  further in, in frame widths */
  const edge = (more) =>
    polyPath(spots.map(({ x, y, nx, ny }, i) => /** @type {Point} */ ([x - nx * t * (depths[i] + more), y - ny * t * (depths[i] + more)])));
  const hole = rectPath(a.x, a.y, a.w, a.h);
  const outline = edge(0);
  // Lines of print in the margin, above, below and at the sides.
  let print = "";
  const line = t * 0.2;
  for (let y = t * 0.2; y < a.height - t * 0.1; y += line) {
    const beside = y > a.y - line && y < a.y + a.h;
    for (const [from, to] of beside ? [[t * 0.15, a.x - t * 0.12], [a.x + a.w + t * 0.12, a.width - t * 0.15]] : [[t * 0.15, a.width - t * 0.15]]) {
      for (let x = from; x < to; ) {
        const word = Math.min(to - x, t * (0.12 + rand() * 0.4));
        print += `M${f(x)} ${f(y)}h${f(word)}`;
        x += word + t * 0.09;
      }
    }
  }
  // Where it still glows: some stretches of the edge.
  const glowing = `${f(t * 1.5)} ${f(t * 0.7)} ${f(t * 0.5)} ${f(t * 2.1)}`;
  let flakes = "";
  for (let i = 0; i < 18; i++) {
    const { x, y, nx, ny } = spots[Math.floor(rand() * spots.length)];
    const [fx, fy, size] = [x - nx * t * rand() * 0.3, y - ny * t * rand() * 0.3, t * (0.05 + rand() * 0.09)];
    flakes += polyPath([[fx - size, fy], [fx, fy - size * 0.7], [fx + size, fy - size * 0.2], [fx + size * 0.3, fy + size * 0.8]]);
  }
  layer.append(
    sheet(
      "dpa-ch",
      a.width,
      a.height,
      `<defs><clipPath id="${p}page"><path clip-rule="evenodd" d="${outline}${hole}"/></clipPath></defs>` +
        `<path class="dpa-ch-shadow" fill-rule="evenodd" transform="translate(${f(t * 0.08)} ${f(t * 0.12)})" d="${outline}${hole}"/>` +
        `<g clip-path="url(#${p}page)"><path class="dpa-ch-paper" d="${rectPath(0, 0, a.width, a.height)}"/>` +
        `<path class="dpa-ch-print" stroke-width="${f(t * 0.07)}" d="${print}"/>` +
        `<path class="dpa-ch-scorch dpa-ch-scorch--wide" stroke-width="${f(t * 0.95)}" d="${edge(0.05)}"/>` +
        `<path class="dpa-ch-scorch" stroke-width="${f(t * 0.6)}" d="${edge(0)}"/>` +
        `<path class="dpa-ch-char" stroke-width="${f(t * 0.34)}" d="${outline}"/></g>` +
        `<path class="dpa-ch-rule" stroke-width="${f(Math.max(0.5, t * 0.05))}" d="${rectPath(a.x - t * 0.05, a.y - t * 0.05, a.w + t * 0.1, a.h + t * 0.1)}"/>` +
        `<path class="dpa-ch-flake" d="${flakes}"/>`,
    ),
    sheet(
      "dpa-ch dpa-ch-embers",
      a.width,
      a.height,
      `<path class="dpa-ch-heat" stroke-width="${f(t * 0.3)}" stroke-dasharray="${glowing}" d="${outline}"/>` +
        `<path class="dpa-ch-ember" stroke-width="${f(t * 0.11)}" stroke-dasharray="${glowing}" d="${outline}"/>` +
        `<path class="dpa-ch-spark" stroke-width="${f(t * 0.045)}" stroke-dasharray="${glowing}" d="${outline}"/>`,
    ),
  );
}

// ---- Hazard plate --------------------------------------------------------------------------

/**
 * A steel plate with warning stripes: hazard yellow and black round the image, worn at the edges,
 * a bolted bracket on each corner and a stencilled number.
 * @param {HTMLElement} layer
 * @param {FrameBox} box
 */
function renderHazard(layer, box) {
  const a = area(box, "outer");
  const { t } = a;
  const p = frameIdPrefix(layer);
  const rand = seeded("dystopia-hazard", box);
  const ring = `${roundRect(0, 0, a.width, a.height, t * 0.16)}${rectPath(a.x, a.y, a.w, a.h)}`;
  const band = `${rectPath(t * 0.16, t * 0.16, a.width - t * 0.32, a.height - t * 0.32)}${rectPath(a.x - t * 0.16, a.y - t * 0.16, a.w + t * 0.32, a.h + t * 0.32)}`;
  const pitch = t * 1.1;
  // Chips in the paint show the steel, scratches run along the sides.
  let chips = "";
  let scratches = "";
  for (const { x, y, nx, ny } of around(t * 0.5, t * 0.5, a.width - t, a.height - t, t * 0.8)) {
    if (rand() < 0.5) {
      const out = (rand() < 0.5 ? -0.32 : 0.32) * t;
      const [cx, cy, size] = [x + nx * out, y + ny * out, t * (0.04 + rand() * 0.1)];
      chips += polyPath([[cx - size, cy - size * 0.3], [cx + size * 0.2, cy - size * 0.6], [cx + size, cy + size * 0.2], [cx - size * 0.1, cy + size * 0.6]]);
    }
    if (rand() < 0.35) {
      const [along, off] = [t * (0.3 + rand() * 0.8), (rand() - 0.5) * 0.5 * t];
      scratches += ny ? `M${f(x)} ${f(y + off)}l${f(along)} ${f((rand() - 0.5) * t * 0.1)}` : `M${f(x + off)} ${f(y)}l${f((rand() - 0.5) * t * 0.1)} ${f(along)}`;
    }
  }
  let brackets = "";
  let bolts = "";
  let sockets = "";
  for (const [x, y, sx, sy] of [[0, 0, 1, 1], [a.width, 0, -1, 1], [0, a.height, 1, -1], [a.width, a.height, -1, -1]]) {
    const arm = Math.min(t * 2, a.width * 0.3, a.height * 0.3);
    const at = (/** @type {number} */ dx, /** @type {number} */ dy) => /** @type {Point} */ ([x + sx * dx, y + sy * dy]);
    brackets += polyPath([at(0, 0), at(arm, 0), at(arm - t * 0.3, t), at(t, t), at(t, arm - t * 0.3), at(0, arm)]);
    for (const [dx, dy] of [[t * 0.5, t * 0.5], [arm - t * 0.6, t * 0.46], [t * 0.46, arm - t * 0.6]]) {
      const [bx, by] = at(dx, dy);
      const hex = Array.from({ length: 6 }, (_, i) => /** @type {Point} */ ([bx + Math.cos((i * Math.PI) / 3 + 0.3) * t * 0.19, by + Math.sin((i * Math.PI) / 3 + 0.3) * t * 0.19]));
      bolts += polyPath(hex);
      sockets += circle(bx, by, t * 0.08);
    }
  }
  const label =
    a.w > t * 8
      ? `<path class="dpa-hz-plate" d="${roundRect(a.width / 2 - t * 1.6, a.height - t * 0.8, t * 3.2, t * 0.6, t * 0.06)}"/>` +
        `<text class="dpa-hz-type" x="${f(a.width / 2)}" y="${f(a.height - t * 0.34)}" font-size="${f(t * 0.46)}" text-anchor="middle">ZONE 4 / C</text>`
      : "";
  layer.append(
    sheet(
      "dpa-hz",
      a.width,
      a.height,
      `<defs><pattern id="${p}stripe" width="${f(pitch)}" height="${f(pitch)}" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">` +
        `<rect class="dpa-hz-yellow" width="${f(pitch)}" height="${f(pitch)}"/><rect class="dpa-hz-black" width="${f(pitch / 2)}" height="${f(pitch)}"/></pattern>` +
        `<linearGradient id="${p}steel" x1="0" y1="0" x2="1" y2="1"><stop offset="0" class="dpa-hz-steel-light"/><stop offset="1" class="dpa-hz-steel-dark"/></linearGradient></defs>` +
        `<path fill="url(#${p}steel)" fill-rule="evenodd" d="${ring}"/>` +
        `<path fill="url(#${p}stripe)" fill-rule="evenodd" d="${band}"/>` +
        `<path class="dpa-hz-chip" d="${chips}"/><path class="dpa-hz-scratch" stroke-width="${f(Math.max(0.4, t * 0.025))}" d="${scratches}"/>` +
        `<path class="dpa-hz-edge" stroke-width="${f(t * 0.05)}" d="${roundRect(t * 0.025, t * 0.025, a.width - t * 0.05, a.height - t * 0.05, t * 0.15)}${rectPath(a.x, a.y, a.w, a.h)}"/>` +
        `<path class="dpa-hz-bracket-shadow" transform="translate(${f(t * 0.05)} ${f(t * 0.08)})" d="${brackets}"/>` +
        `<path class="dpa-hz-bracket" fill="url(#${p}steel)" stroke-width="${f(t * 0.04)}" d="${brackets}"/>` +
        label +
        `<path class="dpa-hz-bolt" stroke-width="${f(t * 0.03)}" d="${bolts}"/><path class="dpa-hz-socket" d="${sockets}"/>`,
    ),
  );
}

// ---- Glitch --------------------------------------------------------------------------------

/**
 * A signal that doesn't hold: the image's outline falls apart into its colour channels, whole
 * strips of it slip sideways, and blocks of dead data hang at its edge. The channels move by a few
 * px about once a second.
 * @param {HTMLElement} layer
 * @param {FrameBox} box
 */
function renderGlitch(layer, box) {
  const a = area(box, "outer");
  const { t } = a;
  const rand = seeded("dystopia-glitch", box);
  // Horizontal strips, each with its own slip; most stay put.
  /** @type {{y: number, h: number, slip: number}[]} */
  const strips = [];
  for (let y = 0; y < a.height; ) {
    const h = Math.min(a.height - y, t * (0.35 + rand() ** 2 * 2.4));
    strips.push({ y, h, slip: rand() < 0.55 ? 0 : (rand() - 0.5) * 1.1 * t });
    y += h;
  }
  const inset = t * 0.42;
  const bar = t * 0.2;
  /**
   * The outline's bars, cut into the strips.
   * @param {number} dx
   * @param {number} dy
   */
  const outline = (dx, dy) => {
    let d = rectPath(inset + dx, inset + dy, a.width - 2 * inset, bar) + rectPath(inset + dx, a.height - inset - bar + dy, a.width - 2 * inset, bar);
    for (const { y, h, slip } of strips) {
      const top = Math.max(y, inset + bar);
      const bottom = Math.min(y + h, a.height - inset - bar);
      if (bottom <= top) continue;
      for (const x of [inset, a.width - inset - bar]) d += rectPath(x + slip * 0.5 + dx, top + dy, bar, bottom - top);
    }
    return d;
  };
  // Data blocks at the slipped strips, and runs of them along the top and the bottom.
  const blocks = { a: "", b: "", c: "" };
  const put = (/** @type {number} */ x, /** @type {number} */ y, /** @type {number} */ w, /** @type {number} */ h) => {
    const roll = rand();
    blocks[roll < 0.4 ? "a" : roll < 0.75 ? "b" : "c"] += rectPath(x, y, w, h);
  };
  for (const { y, h, slip } of strips) {
    if (!slip) continue;
    const side = slip > 0 ? a.width - t : 0;
    for (let i = 0; i < 3; i++) put(side + rand() * t * 0.6, y + rand() * h * 0.7, t * (0.15 + rand() * 0.5), Math.min(h, t * (0.06 + rand() * 0.16)));
  }
  for (const y of [t * 0.08, a.height - t * 0.28]) {
    let x = a.width * (0.08 + rand() * 0.5);
    for (let i = 0; i < 9; i++) {
      const w = t * (0.12 + rand() * 0.7);
      put(x, y + rand() * t * 0.1, w, t * (0.06 + rand() * 0.12));
      x += w + t * rand() * 0.4;
    }
  }
  let lines = "";
  for (let y = t * 0.06; y < a.height; y += t * 0.16) lines += `M0 ${f(y)}H${f(a.x)}M${f(a.x + a.w)} ${f(y)}H${f(a.width)}`;
  const shift = t * 0.16;
  layer.append(
    sheet("dpa-gl", a.width, a.height, `<path class="dpa-gl-back" fill-rule="evenodd" d="${rectPath(t * 0.2, t * 0.2, a.width - t * 0.4, a.height - t * 0.4)}${rectPath(a.x, a.y, a.w, a.h)}"/>`),
    sheet("dpa-gl dpa-gl-red", a.width, a.height, `<path d="${outline(-shift, shift * 0.3)}${blocks.a}"/>`),
    sheet("dpa-gl dpa-gl-cyan", a.width, a.height, `<path d="${outline(shift, -shift * 0.3)}${blocks.b}"/>`),
    sheet(
      "dpa-gl dpa-gl-white",
      a.width,
      a.height,
      `<path d="${outline(0, 0)}${blocks.c}"/><path class="dpa-gl-lines" stroke-width="${f(Math.max(0.4, t * 0.05))}" d="${lines}"/>` +
        `<path class="dpa-gl-dots" stroke-width="${f(t * 0.1)}" d="${dot(t * 0.2, t * 0.7)}${dot(t * 0.2, t * 1)}${dot(a.width - t * 0.2, a.height - t * 0.7)}"/>`,
    ),
  );
}

/**
 * The frames by name; `main.js` adds the label and, for an animated one, the Performance switch.
 * @type {Record<string, {placement: "inner" | "outer", animated: boolean, render: (layer: HTMLElement, box: FrameBox) => void}>}
 */
export const IMAGE_FRAMES = {
  neontube: { placement: "outer", animated: true, render: fresh(renderNeontube) },
  wallscreen: { placement: "outer", animated: true, render: fresh(renderWallscreen) },
  charred: { placement: "outer", animated: true, render: fresh(renderCharred) },
  hazard: { placement: "outer", animated: false, render: fresh(renderHazard) },
  glitch: { placement: "outer", animated: true, render: fresh(renderGlitch) },
};
