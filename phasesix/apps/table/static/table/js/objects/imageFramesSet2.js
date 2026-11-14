// @ts-check
import { seededRandom } from "../math.js";
import { SVG_NS } from "../svg.js";
import { div } from "../ui.js";
import { frameIdPrefix } from "./imageFrames.js";

/**
 * Image frames 6–15; the registry, the frame layer and the rendering contract are in
 * imageFrames.js. A frame draws in world px: an inner frame over the image (0…width ×
 * 0…height), an outer one around it, on a layer reaching `thickness` past every edge with the
 * image at (t, t). Static parts are `.if-sheet` SVGs over the layer. What moves is a whole sheet,
 * an edge strip (`.if-edge`, one side of an outer frame, scaled from the image's edge) or a plain
 * element; table.css animates them, transform and opacity only. Shapes are seeded by the box
 * size, so rendering the same box again draws the same frame. Colours are classes whose custom
 * properties each frame sets on `.if-<name>`; SVG ids carry the layer's prefix. Set 4
 * (imageFramesSet4.js) draws with the helpers exported here: function declarations, so they
 * can be called whichever of the frame modules loads first.
 */

/** @typedef {import("./imageFrames.js").FrameBox} FrameBox */
/** @typedef {import("./imageFrames.js").ImageFrame} ImageFrame */
/** @typedef {[number, number]} Point */
/** @typedef {"top" | "right" | "bottom" | "left"} Side */
/** @typedef {{w: number, h: number, t: number, x: number, y: number, width: number, height: number}} Area
 *  the image (x, y, w, h) on the layer's sheet (width × height), frame thickness t */

const SIDES = /** @type {const} */ (["top", "right", "bottom", "left"]);

/** World px with one decimal: plenty, and keeps the markup short. */
export function f(/** @type {number} */ n) {
  return String(Math.round(n * 10) / 10);
}

/**
 * A small seeded generator, seeded by the frame and the box size.
 * @param {string} name
 * @param {FrameBox} box
 * @returns {() => number}  numbers in [0, 1)
 */
export function seeded(name, box) {
  return seededRandom(`${name}/${Math.round(box.width)}x${Math.round(box.height)}`);
}

/**
 * Where the image sits on the frame's sheet: inner frames draw over the image, outer ones on a
 * sheet `t` larger on every side.
 * @param {FrameBox} box
 * @param {"inner" | "outer"} placement
 * @returns {Area}
 */
export function area(box, placement) {
  const { width: w, height: h, thickness: t } = box;
  return placement === "outer"
    ? { w, h, t, x: t, y: t, width: w + 2 * t, height: h + 2 * t }
    : { w, h, t, x: 0, y: 0, width: w, height: h };
}

/**
 * An SVG over the frame layer, or with `at` over that part of it, in world px.
 * @param {string} className
 * @param {number} width
 * @param {number} height
 * @param {string} markup
 * @param {{left: number, top: number} | null} [at]
 */
export function sheet(className, width, height, markup, at = null) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", `if-sheet ${className}`);
  svg.setAttribute("viewBox", `0 0 ${f(width)} ${f(height)}`);
  svg.setAttribute("preserveAspectRatio", "none");
  if (at) {
    svg.style.left = `${f(at.left)}px`;
    svg.style.top = `${f(at.top)}px`;
    svg.style.width = `${f(width)}px`;
    svg.style.height = `${f(height)}px`;
  }
  svg.innerHTML = markup;
  return svg;
}

/** @param {number} x @param {number} y @param {number} w @param {number} h */
export function rectPath(x, y, w, h) {
  return `M${f(x)} ${f(y)}H${f(x + w)}V${f(y + h)}H${f(x)}Z`;
}

/**
 * A rectangle with round corners.
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 * @param {number} r
 */
export function roundRect(x, y, w, h, r) {
  r = Math.max(0, Math.min(r, w / 2, h / 2));
  const arc = (/** @type {number} */ ex, /** @type {number} */ ey) => `A${f(r)} ${f(r)} 0 0 1 ${f(ex)} ${f(ey)}`;
  return (
    `M${f(x + r)} ${f(y)}H${f(x + w - r)}${arc(x + w, y + r)}V${f(y + h - r)}${arc(x + w - r, y + h)}` +
    `H${f(x + r)}${arc(x, y + h - r)}V${f(y + r)}${arc(x + r, y)}Z`
  );
}

/** @param {Point[]} points @param {boolean} [close] */
export function polyPath(points, close = true) {
  return points.map(([x, y], i) => `${i ? "L" : "M"}${f(x)} ${f(y)}`).join("") + (close ? "Z" : "");
}

/** A dot for a path with round caps: a zero-length line. @param {number} x @param {number} y */
export function dot(x, y) {
  return `M${f(x)} ${f(y)}h0`;
}

/** A circle, left open (close it with "Z"). @param {number} x @param {number} y @param {number} r */
export function circlePath(x, y, r) {
  return `M${f(x - r)} ${f(y)}a${f(r)} ${f(r)} 0 1 0 ${f(2 * r)} 0a${f(r)} ${f(r)} 0 1 0 ${f(-2 * r)} 0`;
}

/**
 * The rectangle around the image at distance d, with round corners.
 * @param {Area} a
 * @param {number} d
 */
function roundRectPath(a, d) {
  const { x, y, w, h } = a;
  const r = f(d);
  return (
    `M${f(x)} ${f(y - d)}H${f(x + w)}A${r} ${r} 0 0 1 ${f(x + w + d)} ${f(y)}V${f(y + h)}` +
    `A${r} ${r} 0 0 1 ${f(x + w)} ${f(y + h + d)}H${f(x)}A${r} ${r} 0 0 1 ${f(x - d)} ${f(y + h)}` +
    `V${f(y)}A${r} ${r} 0 0 1 ${f(x)} ${f(y - d)}Z`
  );
}

/**
 * A point on `roundRectPath(a, d)`, `s` px clockwise from the top left end of its top side,
 * with the direction of travel `angle` (radians, 0 along the top side).
 * @param {Area} a
 * @param {number} d
 * @param {number} s
 * @returns {{x: number, y: number, angle: number}}
 */
function roundRectPoint(a, d, s) {
  const { x, y, w, h } = a;
  const arc = (Math.PI / 2) * d;
  const length = 2 * (w + h) + 4 * arc;
  s = ((s % length) + length) % length;
  /** @type {[number, number, number, number, number][]} straight run: length, x, y, angle; then an arc around (cx, cy) */
  const parts = [
    [w, x, y - d, 0, 0],
    [h, x + w + d, y, Math.PI / 2, 0],
    [w, x + w, y + h + d, Math.PI, 0],
    [h, x - d, y + h, -Math.PI / 2, 0],
  ];
  const corners = [
    [x + w, y],
    [x + w, y + h],
    [x, y + h],
    [x, y],
  ];
  for (let i = 0; i < 4; i++) {
    const [run, sx, sy, angle] = parts[i];
    if (s <= run) return { x: sx + Math.cos(angle) * s, y: sy + Math.sin(angle) * s, angle };
    s -= run;
    if (s <= arc) {
      const turn = angle + s / Math.max(d, 1e-6);
      const [cx, cy] = corners[i];
      return { x: cx + Math.sin(turn) * d, y: cy - Math.cos(turn) * d, angle: turn };
    }
    s -= arc;
  }
  return { x, y: y - d, angle: 0 };
}

/**
 * A smooth wobble around the perimeter (roughly −1…1): sine waves with whole cycles, so it
 * closes up where it started.
 * @param {() => number} rand
 * @param {number} length
 * @param {[number, number][]} waves  wavelength (px) and weight
 * @returns {(s: number) => number}
 */
function wobble(rand, length, waves) {
  const parts = waves.map(([wavelength, weight]) => ({
    k: Math.max(1, Math.round(length / wavelength)),
    weight,
    phase: rand() * Math.PI * 2,
  }));
  return (s) => parts.reduce((sum, part) => sum + part.weight * Math.sin((2 * Math.PI * part.k * s) / length + part.phase), 0);
}

/**
 * A closed outline `depth(s)` px inside the rectangle 0…w × 0…h, about `step` px between points,
 * clockwise from the top left; `s` runs along the rectangle's perimeter.
 * @param {number} w
 * @param {number} h
 * @param {number} step
 * @param {(s: number) => number} depth
 * @returns {Point[]}
 */
function insetOutline(w, h, step, depth) {
  /** @type {Point[]} */
  const points = [];
  /** @type {[number, number, number, number, number][]} start, direction, length */
  const edges = [
    [0, 0, 1, 0, w],
    [w, 0, 0, 1, h],
    [w, h, -1, 0, w],
    [0, h, 0, -1, h],
  ];
  let s = 0;
  for (const [x0, y0, dx, dy, length] of edges) {
    const n = Math.max(2, Math.round(length / step));
    for (let i = 0; i < n; i++) {
      const u = (length * i) / n;
      const d = depth(s + u);
      // Inside is the direction of travel turned clockwise; corners are clamped to the inset.
      const x = Math.min(Math.max(x0 + dx * u - dy * d, d), w - d);
      const y = Math.min(Math.max(y0 + dy * u + dx * d, d), h - d);
      points.push([x, y]);
    }
    s += length;
  }
  return points;
}

/**
 * A point `v` px outside the image's `side`, `u` px along it (left to right, top to bottom).
 * @param {Area} a
 * @param {Side} side
 * @param {number} u
 * @param {number} v
 * @returns {Point}
 */
function besideEdge(a, side, u, v) {
  if (side === "top") return [a.x + u, a.y - v];
  if (side === "bottom") return [a.x + u, a.y + a.h + v];
  if (side === "left") return [a.x - v, a.y + u];
  return [a.x + a.w + v, a.y + u];
}

/**
 * The four edge strips of an outer frame, from `inside` px over the image's edge to `reach` px
 * beyond it. `draw(side, length)` returns markup in the strip's own frame: u along the side
 * (0…length; the top and bottom strips run across the corners, the image starts at u = t), v
 * outward from the image's edge. The strip scales from that edge (`transform-origin`), so
 * table.css can make what it holds grow and shrink.
 * @param {Area} a
 * @param {number} reach
 * @param {number} inside
 * @param {string} className
 * @param {(side: Side, length: number) => string} draw
 */
function edgeSheets(a, reach, inside, className, draw) {
  const depth = reach + inside;
  return SIDES.map((side) => {
    const across = side === "top" || side === "bottom";
    const length = across ? a.width : a.h;
    // Local (u, v) to the strip's SVG: matrix(a b c d e f) maps to (a·u + c·v + e, b·u + d·v + f).
    const matrix = {
      top: [1, 0, 0, -1, 0, reach],
      bottom: [1, 0, 0, 1, 0, inside],
      left: [0, 1, -1, 0, reach, 0],
      right: [0, 1, 1, 0, inside, 0],
    }[side];
    const at = {
      top: { left: 0, top: a.y - reach },
      bottom: { left: 0, top: a.y + a.h - inside },
      left: { left: a.x - reach, top: a.y },
      right: { left: a.x + a.w - inside, top: a.y },
    }[side];
    const markup = `<g transform="matrix(${matrix.join(" ")})">${draw(side, length)}</g>`;
    const svg = across
      ? sheet(`if-edge if-edge--y ${className}`, length, depth, markup, at)
      : sheet(`if-edge if-edge--x ${className}`, depth, length, markup, at);
    const edge = side === "top" || side === "left" ? reach : inside;
    svg.style.transformOrigin = across ? `50% ${f(edge)}px` : `${f(edge)}px 50%`;
    svg.dataset.side = side;
    return svg;
  });
}

/**
 * Rune-like glyphs as polylines in a unit box around (0, 0), up is −y.
 * @type {Point[][][]}
 */
const RUNES = [
  [[[-0.15, -0.5], [-0.15, 0.5]], [[-0.15, -0.15], [0.25, -0.45]], [[-0.15, 0.1], [0.25, -0.2]]],
  [[[-0.2, 0.5], [-0.2, -0.5], [0.2, -0.25], [-0.2, 0], [0.22, 0.5]]],
  [[[0, -0.5], [0, 0.5]], [[0, -0.05], [-0.35, -0.45]], [[0, -0.05], [0.35, -0.45]]],
  [[[-0.25, 0.5], [0.3, -0.15], [0, -0.5], [-0.3, -0.15], [0.25, 0.5]]],
  [[[-0.15, -0.5], [-0.15, 0.5]], [[-0.15, -0.25], [0.2, 0], [-0.15, 0.25]]],
  [[[-0.25, 0.5], [-0.25, -0.5], [0.25, 0.05]], [[0.25, 0.5], [0.25, -0.5], [-0.25, 0.05]]],
  [[[-0.3, -0.4], [-0.3, 0.4], [0.3, -0.4], [0.3, 0.4], [-0.3, -0.4]]],
  [[[0, -0.5], [0, 0.5]], [[-0.3, -0.2], [0.3, 0.2]], [[0.3, -0.2], [-0.3, 0.2]]],
];

/**
 * Arcane signs for the aura: a few runes and some geometry.
 * @type {Point[][][]}
 */
const SIGILS = [
  ...RUNES.slice(0, 4),
  [[[-0.4, 0.35], [0, -0.4], [0.4, 0.35], [-0.4, 0.35]], [[0, -0.05], [0, 0.2]]],
  [
    Array.from({ length: 9 }, (_, i) => /** @type {Point} */ ([Math.cos((i * Math.PI) / 4) * 0.38, Math.sin((i * Math.PI) / 4) * 0.38])),
    [[0, -0.5], [0, 0.5]],
  ],
  [[[-0.35, 0], [0, -0.45], [0.35, 0], [0, 0.45], [-0.35, 0]], [[-0.12, 0], [0.12, 0]]],
];

/**
 * A glyph's strokes as path data, `size` px high, at (x, y), turned by `angle` (radians).
 * @param {Point[][]} glyph
 * @param {number} x
 * @param {number} y
 * @param {number} size
 * @param {number} [angle]
 */
function glyphPath(glyph, x, y, size, angle = 0) {
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  return glyph
    .map((line) =>
      polyPath(
        line.map(([gx, gy]) => /** @type {Point} */ ([x + (gx * cos - gy * sin) * size, y + (gx * sin + gy * cos) * size])),
        false,
      ),
    )
    .join("");
}

/**
 * A leaf from (x, y) pointing at `angle`, `length` px long, and its midrib.
 * @param {number} x
 * @param {number} y
 * @param {number} angle
 * @param {number} length
 * @returns {[string, string]}
 */
function leaf(x, y, angle, length) {
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  const at = (/** @type {number} */ u, /** @type {number} */ v) => `${f(x + (u * cos - v * sin) * length)} ${f(y + (u * sin + v * cos) * length)}`;
  return [
    `M${at(0, 0)}C${at(0.25, -0.3)} ${at(0.7, -0.26)} ${at(1, 0)}C${at(0.7, 0.26)} ${at(0.25, 0.3)} ${at(0, 0)}Z`,
    `M${at(0.05, 0)}L${at(0.85, 0)}`,
  ];
}

/** A four-pointed sparkle. @param {number} x @param {number} y @param {number} r */
function sparkle(x, y, r) {
  const q = r * 0.22;
  return polyPath([
    [x, y - r],
    [x + q, y - q],
    [x + r, y],
    [x + q, y + q],
    [x, y + r],
    [x - q, y + q],
    [x - r, y],
    [x - q, y - q],
  ]);
}

/**
 * A jagged line from `from` to `to` by midpoint displacement, `rough` px at the first split.
 * @param {() => number} rand
 * @param {Point} from
 * @param {Point} to
 * @param {number} rough
 * @param {number} [splits]
 * @returns {Point[]}
 */
function jagged(rand, from, to, rough, splits = 4) {
  /** @type {Point[]} */
  let points = [from, to];
  for (let level = 0; level < splits; level++) {
    /** @type {Point[]} */
    const next = [points[0]];
    for (let i = 1; i < points.length; i++) {
      const [ax, ay] = points[i - 1];
      const [bx, by] = points[i];
      const length = Math.hypot(bx - ax, by - ay) || 1;
      const offset = (rand() - 0.5) * 2 * rough;
      next.push([(ax + bx) / 2 + (-(by - ay) / length) * offset, (ay + by) / 2 + ((bx - ax) / length) * offset], points[i]);
    }
    points = next;
    rough *= 0.55;
  }
  return points;
}

// ---- 6 parchment ---------------------------------------------------------------------------

/** Burnt, torn parchment: a charred rim with a torn inner edge, a scorched band, an ember line. */
function renderParchment(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const { w, h, t } = area(box, "inner");
  const rand = seeded("parchment", box);
  const perimeter = 2 * (w + h);
  const torn = wobble(rand, perimeter, [
    [t * 5, 0.5],
    [t * 1.7, 0.3],
    [t * 0.6, 0.2],
    [t * 0.22, 0.12],
  ]);
  const scorch = wobble(rand, perimeter, [
    [t * 4, 0.6],
    [t * 1.2, 0.4],
  ]);
  const tornDepth = (/** @type {number} */ s) => t * (0.26 + 0.16 * torn(s));
  const step = Math.max(1.5, t * 0.1);
  const edge = polyPath(insetOutline(w, h, step, tornDepth));
  const scorched = polyPath(insetOutline(w, h, step, (s) => tornDepth(s) + t * (0.32 + 0.14 * scorch(s))));
  layer.append(
    sheet(
      "if-pa",
      w,
      h,
      `<path class="if-pa-scorch" fill-rule="evenodd" d="${edge}${scorched}"/>` +
        `<path class="if-pa-char" fill-rule="evenodd" d="${rectPath(0, 0, w, h)}${edge}"/>` +
        `<path class="if-pa-ember" fill="none" stroke-width="${f(Math.max(0.6, t * 0.04))}" stroke-linejoin="round" d="${edge}"/>`,
    ),
  );
}

// ---- 7 stone -------------------------------------------------------------------------------

/**
 * Split `length` px into blocks of about `size` px.
 * @param {() => number} rand
 * @param {number} length
 * @param {number} size
 */
function blocks(rand, length, size) {
  if (length <= 0) return [];
  const weights = Array.from({ length: Math.max(1, Math.round(length / size)) }, () => 0.75 + rand() * 0.5);
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  return weights.map((weight) => (weight / total) * length);
}

/** Weathered stone blocks with carved runes; two sets of runes glow in turn. */
function renderStone(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const { w, h, t } = area(box, "inner");
  const rand = seeded("stone", box);
  const p = frameIdPrefix(layer);
  /** @type {{x: number, y: number, w: number, h: number}[]} */
  const stones = [
    { x: 0, y: 0, w: t, h: t },
    { x: w - t, y: 0, w: t, h: t },
    { x: w - t, y: h - t, w: t, h: t },
    { x: 0, y: h - t, w: t, h: t },
  ];
  /** @type {{x: number, y: number}[]} */
  const runeSpots = [];
  for (const [horizontal, fixed] of /** @type {const} */ ([
    [true, 0],
    [true, h - t],
    [false, 0],
    [false, w - t],
  ])) {
    let at = t;
    for (const length of blocks(rand, (horizontal ? w : h) - 2 * t, t * 1.9)) {
      const stone = horizontal ? { x: at, y: fixed, w: length, h: t } : { x: fixed, y: at, w: t, h: length };
      stones.push(stone);
      if (length > t * 1.2 && rand() < 0.7) runeSpots.push({ x: stone.x + stone.w / 2, y: stone.y + stone.h / 2 });
      at += length;
    }
  }
  const faces = ["", "", ""];
  let light = "";
  let shade = "";
  let cracks = "";
  let specks = "";
  const bevel = t * 0.07;
  for (const stone of stones) {
    const { x, y } = stone;
    const x2 = x + stone.w;
    const y2 = y + stone.h;
    faces[Math.floor(rand() * 3)] += rectPath(x, y, stone.w, stone.h);
    light += polyPath(
      [
        [x + bevel, y2 - bevel],
        [x + bevel, y + bevel],
        [x2 - bevel, y + bevel],
      ],
      false,
    );
    shade += polyPath(
      [
        [x2 - bevel, y + bevel],
        [x2 - bevel, y2 - bevel],
        [x + bevel, y2 - bevel],
      ],
      false,
    );
    if (rand() < 0.45) {
      const sx = x + stone.w * (0.15 + rand() * 0.3);
      const sy = y + stone.h * (0.15 + rand() * 0.7);
      cracks += polyPath(
        [
          [sx, sy],
          [sx + stone.w * (0.1 + rand() * 0.15), sy + (rand() - 0.5) * t * 0.3],
          [sx + stone.w * (0.25 + rand() * 0.2), sy + (rand() - 0.5) * t * 0.4],
        ],
        false,
      );
    }
    for (let i = 0; i < 3; i++) specks += dot(x + rand() * stone.w, y + rand() * stone.h);
  }
  const band = rectPath(0, 0, w, h) + rectPath(t, t, w - 2 * t, h - 2 * t);
  const carve = Math.max(0.6, t * 0.08);
  const runes = ["", ""];
  let carved = "";
  runeSpots.forEach((spot, i) => {
    const path = glyphPath(RUNES[Math.floor(rand() * RUNES.length)], spot.x, spot.y, t * 0.5);
    carved += path;
    runes[i % 2] += path;
  });
  layer.append(
    sheet(
      "if-st",
      w,
      h,
      `<defs><linearGradient id="${p}sheen" x1="0" y1="0" x2="1" y2="1">` +
        `<stop offset="0" class="if-st-sheen-hi"/><stop offset="0.5" class="if-st-sheen-mid"/><stop offset="1" class="if-st-sheen-lo"/>` +
        `</linearGradient></defs>` +
        `<path class="if-st-cast" fill="none" stroke-width="${f(t * 0.14)}" d="${rectPath(t + t * 0.07, t + t * 0.07, w - 2.14 * t, h - 2.14 * t)}"/>` +
        faces.map((d, i) => `<path class="if-st-face if-st-face--${i}" stroke-width="${f(Math.max(0.6, t * 0.05))}" d="${d}"/>`).join("") +
        `<path fill="url(#${p}sheen)" fill-rule="evenodd" d="${band}"/>` +
        `<g fill="none" stroke-linecap="round" stroke-linejoin="round">` +
        `<path class="if-st-light" stroke-width="${f(Math.max(0.5, t * 0.05))}" d="${light}"/>` +
        `<path class="if-st-shade" stroke-width="${f(Math.max(0.5, t * 0.06))}" d="${shade}"/>` +
        `<path class="if-st-crack" stroke-width="${f(Math.max(0.4, t * 0.025))}" d="${cracks}"/>` +
        `<path class="if-st-speck" stroke-width="${f(Math.max(0.6, t * 0.05))}" d="${specks}"/>` +
        `<path class="if-st-carve" stroke-width="${f(carve)}" d="${carved}"/>` +
        `</g>`,
    ),
    ...runes.map((d, i) =>
      sheet(
        `if-st-runes if-st-runes--${i}`,
        w,
        h,
        `<g fill="none" stroke-linecap="round" stroke-linejoin="round">` +
          `<path class="if-st-halo" stroke-width="${f(carve * 3.2)}" d="${d}"/>` +
          `<path class="if-st-glow" stroke-width="${f(carve * 0.8)}" d="${d}"/>` +
          `</g>`,
      ),
    ),
  );
}

// ---- 8 vines -------------------------------------------------------------------------------

/** Twisted vines along the edges, leaves in two sets that sway against each other. */
function renderVines(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const { w, h, t } = area(box, "inner");
  const rand = seeded("vines", box);
  const inset = t * 0.42;
  const amp = t * 0.2;
  const step = Math.max(1.5, t * 0.15);
  const stems = ["", ""];
  const leaves = ["", ""];
  const veins = ["", ""];
  let blossoms = "";
  let hearts = "";
  // Each side of the inset rectangle, clockwise: start, direction, inward normal, length.
  /** @type {[number, number, number, number, number, number, number][]} */
  const sides = [
    [inset, inset, 1, 0, 0, 1, w - 2 * inset],
    [w - inset, inset, 0, 1, -1, 0, h - 2 * inset],
    [w - inset, h - inset, -1, 0, 0, -1, w - 2 * inset],
    [inset, h - inset, 0, -1, 1, 0, h - 2 * inset],
  ];
  const stemPoints = /** @type {Point[][]} */ ([[], []]);
  let crest = 0;
  for (const [x0, y0, dx, dy, nx, ny, length] of sides) {
    if (length <= 0) continue;
    // Whole half waves per side, so the stems cross at the corners.
    const halves = Math.max(1, Math.round(length / (t * 1.5)));
    const n = Math.max(4, Math.round(length / step));
    for (let i = 0; i < n; i++) {
      const u = (length * i) / n;
      const wave = Math.sin((Math.PI * halves * u) / length);
      stemPoints[0].push([x0 + dx * u + nx * amp * wave, y0 + dy * u + ny * amp * wave]);
      stemPoints[1].push([x0 + dx * u - nx * amp * wave * 0.8, y0 + dy * u - ny * amp * wave * 0.8]);
    }
    const along = Math.atan2(dy, dx);
    for (let j = 0; j < halves; j++) {
      const u = ((j + 0.5) * length) / halves;
      const side = j % 2 ? -1 : 1;
      const x = x0 + dx * u + nx * amp * side;
      const y = y0 + dy * u + ny * amp * side;
      // A crest's leaf leans forward or back, away from the stem; a small one sits where they cross.
      const forward = crest++ % 4 < 2 ? 0 : Math.PI;
      const [blade, vein] = leaf(x, y, along + forward + side * (forward ? -1 : 1) * 0.75, t * (0.55 + rand() * 0.2));
      leaves[0] += blade;
      veins[0] += vein;
      const cu = (j * length) / halves;
      const [small, smallVein] = leaf(x0 + dx * cu, y0 + dy * cu, along + Math.PI + side * 0.9, t * (0.38 + rand() * 0.12));
      leaves[1] += small;
      veins[1] += smallVein;
      if (rand() < 0.18) {
        const bx = x + nx * t * 0.12 * side;
        const by = y + ny * t * 0.12 * side;
        const r = t * 0.09;
        for (let k = 0; k < 5; k++) {
          const a = (k * 2 * Math.PI) / 5 + rand();
          blossoms += circlePath(bx + Math.cos(a) * r, by + Math.sin(a) * r, r * 0.8);
        }
        hearts += dot(bx, by);
      }
    }
  }
  stems[0] = polyPath(stemPoints[0]);
  stems[1] = polyPath(stemPoints[1]);
  // A cluster of leaves over every corner, where the stems turn.
  let cluster = "";
  let clusterVeins = "";
  for (const [cx, cy, a] of /** @type {const} */ ([
    [inset, inset, Math.PI / 4],
    [w - inset, inset, (3 * Math.PI) / 4],
    [w - inset, h - inset, (-3 * Math.PI) / 4],
    [inset, h - inset, -Math.PI / 4],
  ])) {
    for (const turn of [-0.9, 0, 0.9]) {
      const [blade, vein] = leaf(cx, cy, a + Math.PI + turn, t * (turn ? 0.6 : 0.75));
      cluster += blade;
      clusterVeins += vein;
    }
  }
  const shadow = Math.max(0.5, t * 0.05);
  const leafSheet = (/** @type {number} */ i, /** @type {string} */ blades, /** @type {string} */ ribs) =>
    sheet(
      `if-vi-leaves if-vi-leaves--${i}`,
      w,
      h,
      `<path class="if-vi-shadow" transform="translate(${f(shadow)} ${f(shadow)})" d="${blades}"/>` +
        `<path class="if-vi-leaf if-vi-leaf--${i}" d="${blades}"/>` +
        `<path class="if-vi-vein" fill="none" stroke-linecap="round" stroke-width="${f(Math.max(0.4, t * 0.03))}" d="${ribs}"/>`,
    );
  layer.append(
    sheet(
      "if-vi",
      w,
      h,
      `<g fill="none" stroke-linecap="round" stroke-linejoin="round">` +
        `<path class="if-vi-shadow-line" stroke-width="${f(t * 0.11)}" transform="translate(${f(shadow)} ${f(shadow)})" d="${stems[0]}"/>` +
        `<path class="if-vi-stem2" stroke-width="${f(Math.max(0.6, t * 0.06))}" d="${stems[1]}"/>` +
        `<path class="if-vi-stem" stroke-width="${f(Math.max(0.8, t * 0.09))}" d="${stems[0]}"/>` +
        `</g>`,
    ),
    leafSheet(0, leaves[0], veins[0]),
    leafSheet(1, leaves[1], veins[1]),
    sheet(
      "if-vi-corners",
      w,
      h,
      `<path class="if-vi-shadow" transform="translate(${f(shadow)} ${f(shadow)})" d="${cluster}"/>` +
        `<path class="if-vi-leaf if-vi-leaf--0" d="${cluster}"/>` +
        `<path class="if-vi-vein" fill="none" stroke-linecap="round" stroke-width="${f(Math.max(0.4, t * 0.03))}" d="${clusterVeins}"/>` +
        `<path class="if-vi-blossom" d="${blossoms}"/>` +
        `<path class="if-vi-heart" fill="none" stroke-linecap="round" stroke-width="${f(t * 0.09)}" d="${hearts}"/>`,
    ),
  );
}

// ---- 9 frost -------------------------------------------------------------------------------

/** Ice crystals growing in from the corners and along the edges; they shimmer and sparkle. */
function renderFrost(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const { w, h, t } = area(box, "inner");
  const rand = seeded("frost", box);
  const levels = ["", "", "", ""];
  /** @type {Point[]} */
  const tips = [];
  const grow = (/** @type {number} */ x, /** @type {number} */ y, /** @type {number} */ angle, /** @type {number} */ length, /** @type {number} */ depth) => {
    const x2 = x + Math.cos(angle) * length;
    const y2 = y + Math.sin(angle) * length;
    levels[depth] += `M${f(x)} ${f(y)}L${f(x2)} ${f(y2)}`;
    if (depth >= 3 || length < 3) {
      tips.push([x2, y2]);
      return;
    }
    for (const at of [0.35, 0.7]) {
      const bx = x + Math.cos(angle) * length * at;
      const by = y + Math.sin(angle) * length * at;
      for (const side of [-1, 1]) grow(bx, by, angle + (side * Math.PI) / 3, length * (0.42 - at * 0.18) * (0.8 + rand() * 0.4), depth + 1);
    }
    if (depth < 2) grow(x2, y2, angle + (rand() - 0.5) * 0.4, length * 0.4, depth + 1);
  };
  const reach = Math.min(t * 2.4, Math.min(w, h) * 0.45);
  for (const [cx, cy, a] of /** @type {const} */ ([
    [0, 0, 0],
    [w, 0, Math.PI / 2],
    [w, h, Math.PI],
    [0, h, (3 * Math.PI) / 2],
  ])) {
    grow(cx, cy, a + Math.PI / 4, reach * 0.8, 0);
    grow(cx, cy, a + 0.12, reach, 0);
    grow(cx, cy, a + Math.PI / 2 - 0.12, reach, 0);
  }
  // Smaller crystals along the edges, growing inward.
  for (const [x0, y0, dx, dy, inward, length] of /** @type {const} */ ([
    [0, 0, 1, 0, Math.PI / 2, w],
    [w, 0, 0, 1, Math.PI, h],
    [w, h, -1, 0, -Math.PI / 2, w],
    [0, h, 0, -1, 0, h],
  ])) {
    const n = Math.floor(length / (t * 2.6));
    for (let i = 1; i < n; i++) {
      const u = (length * i) / n + (rand() - 0.5) * t;
      if (u < reach || u > length - reach) continue;
      grow(x0 + dx * u, y0 + dy * u, inward + (rand() - 0.5) * 0.5, t * (0.5 + rand() * 0.35), 1);
    }
  }
  const widths = [0.06, 0.04, 0.028, 0.02].map((k) => f(Math.max(0.5, t * k)));
  const lines = levels.map((d, i) => `<path class="if-fr-line" stroke-width="${widths[i]}" d="${d}"/>`).join("");
  const sparkles = ["", ""];
  tips.forEach(([x, y], i) => {
    if (rand() < 0.12) sparkles[i % 2] += sparkle(x, y, t * (0.1 + rand() * 0.08));
  });
  layer.append(
    sheet(
      "if-fr",
      w,
      h,
      `<g fill="none" stroke-linecap="round">` +
        `<path class="if-fr-haze" stroke-width="${f(t * 0.2)}" d="${levels[0]}"/>` +
        lines +
        `</g>`,
    ),
    sheet(
      "if-fr-shimmer",
      w,
      h,
      `<g fill="none" stroke-linecap="round">` +
        `<path class="if-fr-bright" stroke-width="${widths[0]}" d="${levels[0]}"/>` +
        `<path class="if-fr-bright" stroke-width="${widths[1]}" d="${levels[1]}"/>` +
        `</g>`,
    ),
    ...sparkles.map((d, i) => sheet(`if-fr-sparkles if-fr-sparkles--${i}`, w, h, `<path class="if-fr-sparkle" d="${d}"/>`)),
  );
}

// ---- 10 hud --------------------------------------------------------------------------------

/** Sci-fi corner brackets, tick marks and readouts; a scan line passes now and then. */
function renderHud(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const { w, h, t } = area(box, "inner");
  const m = t * 0.28;
  const arm = Math.min(t * 1.8, Math.min(w, h) * 0.3);
  let brackets = "";
  let thin = "";
  for (const [x, y, sx, sy] of /** @type {const} */ ([
    [m, m, 1, 1],
    [w - m, m, -1, 1],
    [w - m, h - m, -1, -1],
    [m, h - m, 1, -1],
  ])) {
    brackets += polyPath(
      [
        [x, y + sy * arm],
        [x, y],
        [x + sx * arm, y],
      ],
      false,
    );
    const o = t * 0.22;
    thin += polyPath(
      [
        [x + sx * o, y + sy * (arm * 0.55)],
        [x + sx * o, y + sy * o],
        [x + sx * (arm * 0.55), y + sy * o],
      ],
      false,
    );
  }
  let ticks = "";
  let majors = "";
  const gap = Math.max(3, t * 0.45);
  for (const [x0, y0, dx, dy, nx, ny, length] of /** @type {const} */ ([
    [m, m, 1, 0, 0, 1, w - 2 * m],
    [m, h - m, 1, 0, 0, -1, w - 2 * m],
    [m, m, 0, 1, 1, 0, h - 2 * m],
    [w - m, m, 0, 1, -1, 0, h - 2 * m],
  ])) {
    const n = Math.floor(length / gap);
    for (let i = 1; i < n; i++) {
      const u = (length * i) / n;
      if (u < arm + gap || u > length - arm - gap) continue;
      const x = x0 + dx * u;
      const y = y0 + dy * u;
      const major = i % 5 === 0;
      const tick = `M${f(x)} ${f(y)}l${f(nx * t * (major ? 0.32 : 0.16))} ${f(ny * t * (major ? 0.32 : 0.16))}`;
      if (major) majors += tick;
      else ticks += tick;
    }
  }
  // A small marker in the middle of each side.
  let markers = "";
  const k = t * 0.18;
  for (const [x, y, nx, ny] of /** @type {const} */ ([
    [w / 2, m, 0, 1],
    [w / 2, h - m, 0, -1],
    [m, h / 2, 1, 0],
    [w - m, h / 2, -1, 0],
  ])) {
    markers += polyPath([
      [x - ny * k, y - nx * k],
      [x + ny * k, y + nx * k],
      [x + nx * k * 1.4, y + ny * k * 1.4],
    ]);
  }
  const font = t * 0.26;
  const text = (/** @type {number} */ x, /** @type {number} */ y, /** @type {string} */ anchor, /** @type {string} */ content) =>
    `<text class="if-hud-text" x="${f(x)}" y="${f(y)}" text-anchor="${anchor}" font-size="${f(font)}">${content}</text>`;
  const readouts =
    arm > t * 1.2
      ? text(m + t * 0.5, m + t * 0.62, "start", "TRK 04") +
        text(w - m - t * 0.5, h - m - t * 0.42, "end", `${Math.round(w)}×${Math.round(h)}`)
      : "";
  const scanBox = div("if-hud-scanbox");
  scanBox.append(div("if-hud-scan"));
  layer.append(
    sheet(
      "if-hud",
      w,
      h,
      `<g fill="none" stroke-linecap="square">` +
        `<path class="if-hud-rim" stroke-width="${f(Math.max(0.5, t * 0.025))}" d="${rectPath(m, m, w - 2 * m, h - 2 * m)}"/>` +
        `<path class="if-hud-tick" stroke-width="${f(Math.max(0.5, t * 0.035))}" d="${ticks}"/>` +
        `<path class="if-hud-line" stroke-width="${f(Math.max(0.5, t * 0.045))}" d="${majors}"/>` +
        `<path class="if-hud-glow" stroke-width="${f(Math.max(1.5, t * 0.22))}" d="${brackets}"/>` +
        `<path class="if-hud-line" stroke-width="${f(Math.max(1, t * 0.08))}" d="${brackets}"/>` +
        `<path class="if-hud-tick" stroke-width="${f(Math.max(0.5, t * 0.035))}" d="${thin}"/>` +
        `</g>` +
        `<path class="if-hud-marker" d="${markers}"/>` +
        readouts,
    ),
    scanBox,
    div("if-hud-blink"),
  );
}

// ---- 11 arcane -----------------------------------------------------------------------------

/** A violet aura with two rings; a band of sigils creeps around the image in three steps. */
function renderArcane(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const a = area(box, "outer");
  const { t } = a;
  const rand = seeded("arcane", box);
  const d = t * 0.55;
  const length = 2 * (a.w + a.h) + 2 * Math.PI * d;
  const count = Math.max(8, Math.round(length / (t * 0.95)));
  const spacing = length / count;
  const glyphs = Array.from({ length: count }, () => SIGILS[Math.floor(rand() * SIGILS.length)]);
  const stroke = Math.max(0.5, t * 0.045);
  // The same sigils a third of a step further on in each set: shown in turn, they creep forward.
  const bands = [0, 1, 2].map((step) => {
    let path = "";
    glyphs.forEach((glyph, i) => {
      const at = roundRectPoint(a, d, (i + step / 3) * spacing);
      path += glyphPath(glyph, at.x, at.y, t * 0.36, at.angle);
    });
    return sheet(
      `if-ar-band if-ar-band--${step}`,
      a.width,
      a.height,
      `<g fill="none" stroke-linecap="round" stroke-linejoin="round">` +
        `<path class="if-ar-halo" stroke-width="${f(stroke * 3.5)}" d="${path}"/>` +
        `<path class="if-ar-sigil" stroke-width="${f(stroke)}" d="${path}"/>` +
        `</g>`,
    );
  });
  let diamonds = "";
  for (const [cx, cy, sx, sy] of /** @type {const} */ ([
    [a.x, a.y, -1, -1],
    [a.x + a.w, a.y, 1, -1],
    [a.x + a.w, a.y + a.h, 1, 1],
    [a.x, a.y + a.h, -1, 1],
  ])) {
    const r = t * 0.9 * Math.SQRT1_2;
    const x = cx + sx * r;
    const y = cy + sy * r;
    const s = t * 0.13;
    diamonds += polyPath([
      [x, y - s],
      [x + s, y],
      [x, y + s],
      [x - s, y],
    ]);
  }
  layer.append(
    div("if-ar-aura"),
    sheet(
      "if-ar",
      a.width,
      a.height,
      `<g fill="none">` +
        `<path class="if-ar-ring" stroke-width="${f(Math.max(0.5, t * 0.04))}" d="${roundRectPath(a, t * 0.18)}"/>` +
        `<path class="if-ar-ring if-ar-ring--outer" stroke-width="${f(Math.max(0.5, t * 0.03))}" stroke-dasharray="${f(t * 0.06)} ${f(t * 0.12)}" d="${roundRectPath(a, t * 0.9)}"/>` +
        `</g>` +
        `<path class="if-ar-diamond" d="${diamonds}"/>`,
    ),
    sheet(
      "if-ar-pulse",
      a.width,
      a.height,
      `<path class="if-ar-halo" fill="none" stroke-width="${f(t * 0.12)}" d="${roundRectPath(a, t * 0.18)}"/>`,
    ),
    ...bands,
  );
}

// ---- 12 flames -----------------------------------------------------------------------------

/** Flame tongues on every side in two flickering sets, a glow and rising embers. */
function renderFlames(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const a = area(box, "outer");
  const { t } = a;
  const rand = seeded("flames", box);
  const reach = t * 1.6;
  const tongue = (/** @type {number} */ u, /** @type {number} */ width, /** @type {number} */ height, /** @type {number} */ lean) => {
    const half = width / 2;
    return (
      `M${f(u - half)} 0C${f(u - half)} ${f(height * 0.45)} ${f(u + lean - width * 0.12)} ${f(height * 0.62)} ${f(u + lean)} ${f(height)}` +
      `C${f(u + lean + width * 0.08)} ${f(height * 0.58)} ${f(u + half)} ${f(height * 0.42)} ${f(u + half)} 0Z`
    );
  };
  const strips = (/** @type {number} */ set) =>
    edgeSheets(a, reach, t * 0.1, `if-fl-tongues if-fl-tongues--${set}`, (side, length) => {
      const across = side === "top" || side === "bottom";
      const rise = side === "top" ? 1.2 : side === "bottom" ? 0.6 : 0.9;
      const spacing = t * 0.42;
      const paths = ["", "", ""];
      const from = across ? t * 0.55 : 0;
      const to = across ? length - t * 0.55 : length;
      const n = Math.max(2, Math.round((to - from) / spacing));
      for (let i = 0; i <= n; i++) {
        const u = from + ((to - from) * (i + (set ? 0.5 : 0) + (rand() - 0.5) * 0.4)) / n;
        if (u < from || u > to) continue;
        // Shorter towards the ends of the top and bottom strips, where they wrap the corners.
        const end = across ? Math.min(1, (u - from) / t, (to - u) / t) : 1;
        const height = t * rise * (0.55 + rand() * 0.6) * (0.45 + 0.55 * end);
        const width = t * (0.4 + rand() * 0.25);
        // Flames on the sides rise: their u runs downward.
        const lean = across ? (rand() - 0.5) * width : -height * (0.25 + rand() * 0.2);
        paths[0] += tongue(u, width, height, lean);
        paths[1] += tongue(u + lean * 0.05, width * 0.7, height * 0.72, lean * 0.7);
        paths[2] += tongue(u, width * 0.4, height * 0.42, lean * 0.4);
      }
      return paths.map((d, i) => `<path class="if-fl-${["outer", "middle", "core"][i]}" d="${d}"/>`).join("");
    });
  const embers = [0, 1, 2].map((set) => {
    let small = "";
    let large = "";
    const count = Math.max(6, Math.round((2 * (a.w + a.h)) / (t * 1.4)));
    for (let i = 0; i < count; i++) {
      // Not below the image: rising, they would drift over it.
      const side = /** @type {const} */ (["top", "left", "right"])[Math.floor(rand() * 3)];
      const length = side === "top" ? a.w : a.h;
      const [x, y] = besideEdge(a, side, rand() * length, t * (0.1 + rand() * 0.8));
      if (rand() < 0.3) large += dot(x, y);
      else small += dot(x, y);
    }
    return sheet(
      `if-fl-embers if-fl-embers--${set}`,
      a.width,
      a.height,
      `<g fill="none" stroke-linecap="round">` +
        `<path class="if-fl-ember" stroke-width="${f(Math.max(0.8, t * 0.06))}" d="${small}"/>` +
        `<path class="if-fl-ember if-fl-ember--hot" stroke-width="${f(Math.max(1.2, t * 0.1))}" d="${large}"/>` +
        `</g>`,
    );
  });
  layer.append(div("if-fl-glow"), ...strips(0), ...strips(1), ...embers);
}

// ---- 13 shadow -----------------------------------------------------------------------------

/** A dark pool under the image with smoky tendrils that breathe outward in two sets. */
function renderShadow(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const a = area(box, "outer");
  const { t } = a;
  const rand = seeded("shadow", box);
  const p = frameIdPrefix(layer);
  const reach = t * 1.5;
  const wisp = (/** @type {number} */ u, /** @type {number} */ width, /** @type {number} */ height, /** @type {number} */ bend) => {
    const half = width / 2;
    return (
      `M${f(u - half)} ${f(-t * 0.1)}C${f(u - half)} ${f(height * 0.4)} ${f(u + bend - width * 0.5)} ${f(height * 0.55)} ${f(u + bend * 1.4)} ${f(height)}` +
      `C${f(u + bend + width * 0.15)} ${f(height * 0.6)} ${f(u + half)} ${f(height * 0.35)} ${f(u + half)} ${f(-t * 0.1)}Z`
    );
  };
  const strips = (/** @type {number} */ set) =>
    edgeSheets(a, reach, t * 0.1, `if-sh-tendrils if-sh-tendrils--${set}`, (side, length) => {
      const across = side === "top" || side === "bottom";
      const from = across ? t * 0.6 : 0;
      const to = across ? length - t * 0.6 : length;
      const n = Math.max(2, Math.round((to - from) / (t * 1.3)));
      let d = "";
      for (let i = 0; i <= n; i++) {
        const u = from + ((to - from) * (i + (set ? 0.5 : 0) + (rand() - 0.5) * 0.5)) / n;
        if (u < from || u > to) continue;
        const end = across ? Math.min(1, (u - from) / t, (to - u) / t) : 1;
        const width = t * (0.6 + rand() * 0.4);
        d += wisp(u, width, t * (0.7 + rand() * 0.7) * (0.5 + 0.5 * end), (rand() - 0.5) * t * 0.9);
      }
      return `<path class="if-sh-wisp if-sh-wisp--${set}" filter="url(#${p}soft)" d="${d}"/>`;
    });
  let puffs = "";
  const count = Math.max(8, Math.round((2 * (a.w + a.h)) / (t * 0.9)));
  for (let i = 0; i < count; i++) {
    const side = SIDES[i % 4];
    const length = side === "top" || side === "bottom" ? a.w : a.h;
    const [x, y] = besideEdge(a, side, rand() * length, t * (0.05 + rand() * 0.3));
    puffs += circlePath(x, y, t * (0.25 + rand() * 0.25));
  }
  layer.append(
    div("if-sh-pool"),
    sheet(
      "if-sh",
      a.width,
      a.height,
      `<defs><filter id="${p}soft" x="-50%" y="-50%" width="200%" height="200%">` +
        `<feGaussianBlur stdDeviation="${f(Math.max(1, t * 0.15))}"/></filter>` +
        `<filter id="${p}haze" x="-50%" y="-50%" width="200%" height="200%">` +
        `<feGaussianBlur stdDeviation="${f(Math.max(1, t * 0.18))}"/></filter></defs>` +
        `<path class="if-sh-puff" filter="url(#${p}haze)" d="${puffs}"/>`,
    ),
    ...strips(0),
    ...strips(1),
  );
}

// ---- 14 lightning --------------------------------------------------------------------------

/** A faint electric rim; arcs crackle along the edges in three sets that flash at intervals. */
function renderLightning(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const a = area(box, "outer");
  const { t } = a;
  const rand = seeded("lightning", box);
  const count = Math.max(2, Math.round((2 * (a.w + a.h)) / (t * 11)));
  const sets = [0, 1, 2].map((set) => {
    let bolts = "";
    let sparks = "";
    for (let i = 0; i < count; i++) {
      const side = SIDES[(i + set) % 4];
      const edge = side === "top" || side === "bottom" ? a.w : a.h;
      const span = Math.min(edge, t * (2 + rand() * 3));
      const u0 = rand() * (edge - span);
      const v0 = t * (0.15 + rand() * 0.35);
      const v1 = t * (0.15 + rand() * 0.35);
      const local = jagged(rand, [u0, v0], [u0 + span, v1], t * 0.35);
      const points = local.map(([u, v]) => besideEdge(a, side, u, Math.max(t * 0.05, v)));
      bolts += polyPath(points, false);
      // A short branch reaching outward.
      const [bu, bv] = local[Math.floor(local.length * (0.3 + rand() * 0.4))];
      const branch = jagged(rand, [bu, bv], [bu + (rand() - 0.5) * t, bv + t * (0.3 + rand() * 0.4)], t * 0.15, 3);
      bolts += polyPath(
        branch.map(([u, v]) => besideEdge(a, side, u, Math.max(t * 0.05, v))),
        false,
      );
      sparks += dot(...points[0]) + dot(...points[points.length - 1]);
    }
    return sheet(
      `if-li-arcs if-li-arcs--${set}`,
      a.width,
      a.height,
      `<g fill="none" stroke-linecap="round" stroke-linejoin="round">` +
        `<path class="if-li-glow" stroke-width="${f(Math.max(2, t * 0.28))}" d="${bolts}"/>` +
        `<path class="if-li-core" stroke-width="${f(Math.max(0.8, t * 0.07))}" d="${bolts}"/>` +
        `<path class="if-li-core" stroke-width="${f(Math.max(1.2, t * 0.12))}" d="${sparks}"/>` +
        `</g>`,
    );
  });
  layer.append(
    div("if-li-glow-rim"),
    sheet(
      "if-li",
      a.width,
      a.height,
      `<path class="if-li-rim" fill="none" stroke-width="${f(Math.max(0.5, t * 0.035))}" d="${roundRectPath(a, t * 0.06)}"/>`,
    ),
    ...sets,
  );
}

// ---- 15 stained glass ----------------------------------------------------------------------

/** Lead-glass panes along the border: triangles in jewel colours, rose windows in the corners. */
function renderStainedGlass(/** @type {HTMLElement} */ layer, /** @type {FrameBox} */ box) {
  const { w, h, t } = area(box, "inner");
  const rand = seeded("stainedglass", box);
  const p = frameIdPrefix(layer);
  const colours = 6;
  const panes = Array.from({ length: colours }, () => "");
  let lead = "";
  let last = -1;
  const pane = (/** @type {Point[]} */ points) => {
    let colour = Math.floor(rand() * (colours - 1));
    if (colour >= last) colour++;
    last = colour;
    const d = polyPath(points);
    panes[colour] += d;
    lead += d;
  };
  // Each side between the corners, in its own (u along, v inward) frame.
  for (const [length, map] of /** @type {[number, (u: number, v: number) => Point][]} */ ([
    [w, (u, v) => [u, v]],
    [h, (u, v) => [w - v, u]],
    [w, (u, v) => [u, h - v]],
    [h, (u, v) => [v, u]],
  ])) {
    const inner = length - 2 * t;
    if (inner <= 0) continue;
    const n = Math.max(1, Math.round(inner / (t * 1.1)));
    for (let i = 0; i < n; i++) {
      const u0 = t + (inner * i) / n;
      const u1 = t + (inner * (i + 1)) / n;
      if (i % 2) {
        pane([map(u0, 0), map(u1, 0), map(u0, t)]);
        pane([map(u1, 0), map(u1, t), map(u0, t)]);
      } else {
        pane([map(u0, 0), map(u1, 0), map(u1, t)]);
        pane([map(u0, 0), map(u1, t), map(u0, t)]);
      }
    }
  }
  let roses = "";
  for (const [x, y] of /** @type {const} */ ([
    [0, 0],
    [w - t, 0],
    [w - t, h - t],
    [0, h - t],
  ])) {
    pane([
      [x, y],
      [x + t, y],
      [x + t, y + t],
      [x, y + t],
    ]);
    const rose = circlePath(x + t / 2, y + t / 2, t * 0.32);
    roses += rose;
    lead += rose;
  }
  const gradients = panes
    .map(
      (_, i) =>
        `<linearGradient id="${p}g${i}" gradientUnits="userSpaceOnUse" spreadMethod="reflect" x1="0" y1="0" x2="${f(t * 0.9)}" y2="${f(t * 1.3)}" style="--if-sg: var(--if-sg-${i})">` +
        `<stop offset="0" class="if-sg-stop-hi"/><stop offset="0.6" class="if-sg-stop"/><stop offset="1" class="if-sg-stop-lo"/></linearGradient>`,
    )
    .join("");
  const band = rectPath(0, 0, w, h) + rectPath(t, t, w - 2 * t, h - 2 * t);
  layer.append(
    sheet(
      "if-sg",
      w,
      h,
      `<defs>${gradients}<linearGradient id="${p}sheen" x1="0" y1="0" x2="1" y2="1">` +
        `<stop offset="0" class="if-sg-sheen"/><stop offset="0.45" class="if-sg-sheen if-sg-sheen--clear"/>` +
        `<stop offset="0.7" class="if-sg-sheen"/><stop offset="1" class="if-sg-sheen if-sg-sheen--clear"/></linearGradient></defs>` +
        panes.map((d, i) => `<path class="if-sg-pane" fill="url(#${p}g${i})" d="${d}"/>`).join("") +
        `<path class="if-sg-rose" fill="url(#${p}g${Math.floor(rand() * colours)})" d="${roses}"/>` +
        `<path fill="url(#${p}sheen)" fill-rule="evenodd" d="${band}"/>` +
        `<g class="if-sg-lead" fill="none" stroke-linejoin="round">` +
        `<path stroke-width="${f(Math.max(0.6, t * 0.07))}" d="${lead}"/>` +
        `<path stroke-width="${f(Math.max(1, t * 0.14))}" d="${rectPath(0, 0, w, h)}${rectPath(t, t, w - 2 * t, h - 2 * t)}"/>` +
        `</g>`,
    ),
  );
}

/**
 * Wrap a drawing function: every render starts from an empty layer. Set 4 calls it while it
 * loads, possibly before this module has run.
 * @param {(layer: HTMLElement, box: FrameBox) => void} draw
 * @returns {(layer: HTMLElement, box: FrameBox) => void}
 */
export function fresh(draw) {
  return (layer, box) => {
    layer.replaceChildren();
    draw(layer, box);
  };
}

/** @type {ImageFrame[]} */
export const IMAGE_FRAMES_SET2 = [
  {
    name: "parchment",
    placement: "inner",
    animated: false,
    render: fresh(renderParchment),
  },
  {
    name: "stone",
    placement: "inner",
    animated: true,
    render: fresh(renderStone),
  },
  {
    name: "vines",
    placement: "inner",
    animated: true,
    render: fresh(renderVines),
  },
  {
    name: "frost",
    placement: "inner",
    animated: true,
    render: fresh(renderFrost),
  },
  {
    name: "hud",
    placement: "inner",
    animated: true,
    render: fresh(renderHud),
  },
  {
    name: "arcane",
    placement: "outer",
    animated: true,
    render: fresh(renderArcane),
  },
  {
    name: "flames",
    placement: "outer",
    animated: true,
    render: fresh(renderFlames),
  },
  {
    name: "shadow",
    placement: "outer",
    animated: true,
    render: fresh(renderShadow),
  },
  {
    name: "lightning",
    placement: "outer",
    animated: true,
    render: fresh(renderLightning),
  },
  {
    name: "stainedglass",
    placement: "inner",
    animated: false,
    render: fresh(renderStainedGlass),
  },
];
