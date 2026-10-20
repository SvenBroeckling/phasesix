// @ts-check
import { frameIdPrefix } from "./imageFrames.js";
import { area, div, dot, f, fresh, polyPath, rectPath, seeded, sheet } from "./imageFramesSet2.js";

/**
 * Image frames 21–25, the quiet ones: old film, candlelight, mist, an old screen and tape. Drawn
 * like set 2 (imageFramesSet2.js, whose helpers they share): SVG sheets in world px and plain
 * elements, moved by table.css on transform and opacity only, slowly and by little, so that a
 * frame paused at any moment still looks calm.
 */

/** @typedef {import("./imageFrames.js").FrameBox} FrameBox */
/** @typedef {import("./imageFrames.js").ImageFrame} ImageFrame */
/** @typedef {[number, number]} Point */

/**
 * A rectangle with round corners.
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 * @param {number} r
 */
function roundRectPath(x, y, w, h, r) {
  r = Math.max(0, Math.min(r, w / 2, h / 2));
  const a = (/** @type {number} */ ex, /** @type {number} */ ey) => `A${f(r)} ${f(r)} 0 0 1 ${f(ex)} ${f(ey)}`;
  return (
    `M${f(x + r)} ${f(y)}H${f(x + w - r)}${a(x + w, y + r)}V${f(y + h - r)}${a(x + w - r, y + h)}` +
    `H${f(x + r)}${a(x, y + h - r)}V${f(y + r)}${a(x + r, y)}Z`
  );
}

/** An ellipse as path data. @param {number} cx @param {number} cy @param {number} rx @param {number} ry */
const ellipsePath = (cx, cy, rx, ry) =>
  `M${f(cx - rx)} ${f(cy)}a${f(rx)} ${f(ry)} 0 1 0 ${f(2 * rx)} 0a${f(rx)} ${f(ry)} 0 1 0 ${f(-2 * rx)} 0`;

// ---- 21 old film --------------------------------------------------------------------------

/** Grain towards the edges, a film gate's round corners, a rare scratch, a gentle flicker. */
function renderOldFilm(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const { w, h, t } = area(box, "inner");
  const rand = seeded("oldfilm", box);
  const p = frameIdPrefix(layer);
  const tile = Math.max(8, t * 1.3);
  let light = "";
  let dark = "";
  for (let i = 0; i < 40; i++) {
    const grain = dot(rand() * tile, rand() * tile);
    if (rand() < 0.45) light += grain;
    else dark += grain;
  }
  const speck = f(Math.max(0.6, t * 0.022));
  // A scratch runs the film's length, wavering a little.
  const scratch = () => {
    const x = w * (0.08 + rand() * 0.84);
    const drift = (rand() - 0.5) * t * 0.6;
    /** @type {Point[]} */
    const points = [];
    for (let i = 0; i <= 8; i++) points.push([x + (drift * i) / 8 + (rand() - 0.5) * t * 0.06, (h * i) / 8]);
    return polyPath(points, false);
  };
  const scratchWidth = f(Math.max(0.5, t * 0.014));
  const scratches = [0, 1].map((set) =>
    sheet(
      `if-of-scratches if-of-scratches--${set}`,
      w,
      h,
      `<g fill="none" stroke-linecap="round" stroke-width="${scratchWidth}">` +
        `<path class="if-of-scratch" d="${scratch()}"/>` +
        `<path class="if-of-scratch if-of-scratch--dark" d="${scratch()}"/>` +
        `</g>`,
    ),
  );
  const inner = t * 0.45;
  layer.append(
    sheet(
      "if-of",
      w,
      h,
      `<defs><pattern id="${p}grain" width="${f(tile)}" height="${f(tile)}" patternUnits="userSpaceOnUse">` +
        `<g fill="none" stroke-linecap="round" stroke-width="${speck}">` +
        `<path class="if-of-grain-light" d="${light}"/><path class="if-of-grain-dark" d="${dark}"/>` +
        `</g></pattern></defs>` +
        `<path class="if-of-grain" fill="url(#${p}grain)" fill-rule="evenodd" d="${rectPath(0, 0, w, h)}${rectPath(inner, inner, w - 2 * inner, h - 2 * inner)}"/>` +
        `<path class="if-of-grain if-of-grain--inner" fill="url(#${p}grain)" fill-rule="evenodd" d="${rectPath(inner, inner, w - 2 * inner, h - 2 * inner)}${rectPath(t, t, w - 2 * t, h - 2 * t)}"/>` +
        `<path class="if-of-gate" fill-rule="evenodd" d="${rectPath(0, 0, w, h)}${roundRectPath(0, 0, w, h, t * 0.8)}"/>`,
    ),
    ...scratches,
    div("if-of-flicker"),
  );
}

// ---- 22 candlelight -----------------------------------------------------------------------

/** Warm light from the corners, as if candles stood around the image, flickering softly. */
function renderCandlelight(/** @type {HTMLElement} */ layer) {
  layer.append(div("if-cl-glow if-cl-glow--a"), div("if-cl-glow if-cl-glow--b"), div("if-cl-glow if-cl-glow--rim"));
}

// ---- 23 mist -------------------------------------------------------------------------------

/** Soft banks of mist along the edges; those along the top and bottom drift sideways, the
 *  others up and down, a third set thickens and thins. */
function renderMist(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const { w, h, t } = area(box, "inner");
  const rand = seeded("mist", box);
  const p = frameIdPrefix(layer);
  /**
   * Puffs along the sides, reaching past the corners so that drifting leaves no gap.
   * @param {boolean} across  top and bottom (else left and right)
   * @param {number} spacing
   */
  const puffs = (across, spacing) => {
    let d = "";
    const length = across ? w : h;
    for (const far of [false, true]) {
      for (let u = -t * 1.5; u < length + t * 1.5; u += spacing * (0.7 + rand() * 0.6)) {
        const v = t * (0.1 + rand() * 0.55);
        const rx = t * (0.7 + rand() * 0.6);
        const ry = t * (0.3 + rand() * 0.25);
        const depth = far ? (across ? h : w) - v : v;
        d += across ? ellipsePath(u, depth, rx, ry) : ellipsePath(depth, u, ry, rx);
      }
    }
    return d;
  };
  const blur = f(Math.max(1, t * 0.36));
  const filter =
    `<defs><filter id="${p}soft" x="-20%" y="-20%" width="140%" height="140%">` + `<feGaussianBlur stdDeviation="${blur}"/></filter></defs>`;
  const clip = div("if-mi-clip");
  clip.append(
    sheet("if-mi-bank if-mi-bank--across", w, h, `${filter}<path class="if-mi-fog" filter="url(#${p}soft)" d="${puffs(true, t * 0.9)}"/>`),
    sheet("if-mi-bank if-mi-bank--along", w, h, `<path class="if-mi-fog" filter="url(#${p}soft)" d="${puffs(false, t * 0.9)}"/>`),
    sheet(
      "if-mi-bank if-mi-bank--breath",
      w,
      h,
      `<path class="if-mi-fog if-mi-fog--thin" filter="url(#${p}soft)" d="${puffs(true, t * 1.6)}${puffs(false, t * 1.6)}"/>`,
    ),
  );
  layer.append(clip);
}

// ---- 24 crt --------------------------------------------------------------------------------

/** An old screen: faint scanlines, round dark corners, a glare, a slow refresh band. */
function renderCrt(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const { w, h, t } = area(box, "inner");
  const p = frameIdPrefix(layer);
  const radius = Math.min(t * 1.1, Math.min(w, h) * 0.2);
  const refresh = div("if-crt-refreshbox");
  refresh.append(div("if-crt-refresh"));
  layer.append(
    div("if-crt-lines"),
    sheet(
      "if-crt",
      w,
      h,
      `<defs><radialGradient id="${p}glare" cx="0.3" cy="0.22" r="0.5">` +
        `<stop offset="0" class="if-crt-glare"/><stop offset="1" class="if-crt-glare if-crt-glare--clear"/></radialGradient></defs>` +
        `<path fill="url(#${p}glare)" d="${rectPath(0, 0, w, h)}"/>` +
        `<path class="if-crt-bezel" fill-rule="evenodd" d="${rectPath(0, 0, w, h)}${roundRectPath(0, 0, w, h, radius)}"/>` +
        `<path class="if-crt-glass" fill="none" stroke-width="${f(Math.max(0.5, t * 0.03))}" d="${roundRectPath(t * 0.12, t * 0.12, w - t * 0.24, h - t * 0.24, radius * 0.9)}"/>`,
    ),
    refresh,
  );
}

// ---- 25 tape -------------------------------------------------------------------------------

/** Translucent tape across each corner, with torn ends and a faint shadow. */
function renderTape(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const a = area(box, "outer");
  const { t } = a;
  const rand = seeded("tape", box);
  const p = frameIdPrefix(layer);
  const length = t * 3.2;
  const width = t * 1.15;
  let strips = "";
  let shine = "";
  for (const [cx, cy, turn] of /** @type {const} */ ([
    [a.x, a.y, -1],
    [a.x + a.w, a.y, 1],
    [a.x + a.w, a.y + a.h, -1],
    [a.x, a.y + a.h, 1],
  ])) {
    const angle = turn * (Math.PI / 4 + (rand() - 0.5) * 0.35);
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    // Along the tape (u) and across it (v), centred on the corner.
    const at = (/** @type {number} */ u, /** @type {number} */ v) => /** @type {Point} */ ([cx + u * cos - v * sin, cy + u * sin + v * cos]);
    const half = (length * (0.85 + rand() * 0.3)) / 2;
    const teeth = 5;
    /** @type {Point[]} */
    const outline = [];
    for (let i = 0; i <= teeth; i++) {
      const v = -width / 2 + (width * i) / teeth;
      outline.push(at(half + (i % 2 ? 0.08 : -0.02) * width + (rand() - 0.5) * width * 0.08, v));
    }
    for (let i = teeth; i >= 0; i--) {
      const v = -width / 2 + (width * i) / teeth;
      outline.push(at(-half - (i % 2 ? 0.08 : -0.02) * width - (rand() - 0.5) * width * 0.08, v));
    }
    strips += polyPath(outline);
    shine += polyPath([at(-half * 0.92, -width * 0.18), at(half * 0.92, -width * 0.18)], false);
  }
  const offset = Math.max(0.6, t * 0.06);
  layer.append(
    sheet(
      "if-tp",
      a.width,
      a.height,
      `<defs><filter id="${p}soft" x="-20%" y="-20%" width="140%" height="140%">` +
        `<feGaussianBlur stdDeviation="${f(Math.max(0.5, t * 0.06))}"/></filter></defs>` +
        `<path class="if-tp-shadow" filter="url(#${p}soft)" transform="translate(${f(offset * 0.5)} ${f(offset)})" d="${strips}"/>` +
        `<path class="if-tp-strip" stroke-width="${f(Math.max(0.4, t * 0.02))}" stroke-linejoin="round" d="${strips}"/>` +
        `<path class="if-tp-shine" fill="none" stroke-linecap="round" stroke-width="${f(width * 0.1)}" d="${shine}"/>`,
    ),
  );
}

/** @type {ImageFrame[]} */
export const IMAGE_FRAMES_SET4 = [
  {
    name: "oldfilm",
    placement: "inner",
    animated: true,
    render: fresh(renderOldFilm),
  },
  {
    name: "candlelight",
    placement: "inner",
    animated: true,
    render: fresh(renderCandlelight),
  },
  {
    name: "mist",
    placement: "inner",
    animated: true,
    render: fresh(renderMist),
  },
  {
    name: "crt",
    placement: "inner",
    animated: true,
    render: fresh(renderCrt),
  },
  {
    name: "tape",
    placement: "outer",
    animated: false,
    render: fresh(renderTape),
  },
];
