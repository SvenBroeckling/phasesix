// @ts-check
import { bandSides, frameIdPrefix, frameSvg, svgElement } from "./imageFrames.js";

/**
 * Image frames 16–20, the quiet ones: TV backlight, cracked glass, vignette, mat board and a
 * floating lift. The registry, the frame layer and the rendering contract are in imageFrames.js;
 * colours are custom properties on `.if-<name>` (table.css). Only the backlight moves (it
 * breathes, opacity only) and only it reads the image (`source.url`).
 */

/** @typedef {import("./imageFrames.js").FrameBox} FrameBox */
/** @typedef {import("./imageFrames.js").FrameSource} FrameSource */
/** @typedef {import("./imageFrames.js").ImageFrame} ImageFrame */

/** @param {number} value */
const r2 = (value) => Math.round(value * 100) / 100;

/** @param {string} className */
function div(className) {
  const element = document.createElement("div");
  element.className = className;
  return element;
}

// ---- 16 TV backlight -------------------------------------------------------------------------

/**
 * The backlight is a small canvas, stretched over the image and a glow reaching twice the frame
 * thickness past each edge. It holds the image's edge colours (from a 12 × 12 sample of the
 * image, its edge rows and columns drawn outwards) fading out, so it costs the same on a token-
 * sized image and a 5000 px battlemap and only scales during a zoom. The image is never read
 * back, so a cross-origin image works too (the canvas is merely tainted). Until the image has
 * loaded, or when it fails, the glow is a neutral colour.
 */
const GLOW_REACH = 2;
/** Canvas px across the glow's reach at least, and the canvas's longer side at most. */
const GLOW_STEPS = 8;
const GLOW_MAX_SIDE = 256;
const SAMPLE_SIZE = 12;
const NEUTRAL_GLOW = "#8fa6c4";
/** Opacity from the image's edge (0) to the glow's reach (1). */
const GLOW_FALLOFF = [
  [0, 0.85],
  [0.2, 0.55],
  [0.45, 0.25],
  [0.7, 0.08],
  [1, 0],
];
/** Recently used image samples by URL (a sample is 12 × 12 px). */
const samples = new Map();
const MAX_SAMPLES = 48;
/** A sample that failed is forgotten after this long, so a later render tries again. */
const SAMPLE_RETRY_MS = 30000;
let lastGlow = 0;

/**
 * A 12 × 12 sample of the image at `url`, or null if it does not load (asked again after
 * SAMPLE_RETRY_MS, the next render loads it anew).
 * @param {string} url
 * @returns {Promise<HTMLCanvasElement | null>}
 */
function sampleImage(url) {
  let sample = samples.get(url);
  if (sample) {
    samples.delete(url);
  } else {
    const image = new Image();
    image.decoding = "async";
    image.src = url;
    sample = image
      .decode()
      .then(() => {
        const canvas = document.createElement("canvas");
        canvas.width = SAMPLE_SIZE;
        canvas.height = SAMPLE_SIZE;
        const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
        ctx.imageSmoothingQuality = "high";
        ctx.drawImage(image, 0, 0, SAMPLE_SIZE, SAMPLE_SIZE);
        return canvas;
      })
      .catch(() => {
        window.setTimeout(() => {
          if (samples.get(url) === failed) samples.delete(url);
        }, SAMPLE_RETRY_MS);
        return null;
      });
    const failed = sample;
    if (samples.size >= MAX_SAMPLES) samples.delete(samples.keys().next().value);
  }
  samples.set(url, sample);
  return sample;
}

/**
 * Paint the glow: the image's colours (or the neutral one) inside the image and drawn outwards
 * from its edges, then faded out with the falloff.
 * @param {HTMLCanvasElement} canvas
 * @param {{x: number, y: number, w: number, h: number}} image  the image on the canvas, canvas px
 * @param {HTMLCanvasElement | null} sample
 */
function paintGlow(canvas, image, sample) {
  const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  const { width, height } = canvas;
  const { x, y, w, h } = image;
  ctx.globalCompositeOperation = "source-over";
  ctx.clearRect(0, 0, width, height);
  if (sample) {
    const s = SAMPLE_SIZE;
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(sample, x, y, w, h);
    // The edge rows and columns stretched outwards, the corner pixels into the corners.
    ctx.drawImage(sample, 0, 0, s, 1, x, 0, w, y);
    ctx.drawImage(sample, 0, s - 1, s, 1, x, y + h, w, height - y - h);
    ctx.drawImage(sample, 0, 0, 1, s, 0, y, x, h);
    ctx.drawImage(sample, s - 1, 0, 1, s, x + w, y, width - x - w, h);
    ctx.drawImage(sample, 0, 0, 1, 1, 0, 0, x, y);
    ctx.drawImage(sample, s - 1, 0, 1, 1, x + w, 0, width - x - w, y);
    ctx.drawImage(sample, 0, s - 1, 1, 1, 0, y + h, x, height - y - h);
    ctx.drawImage(sample, s - 1, s - 1, 1, 1, x + w, y + h, width - x - w, height - y - h);
  } else {
    ctx.fillStyle = NEUTRAL_GLOW;
    ctx.fillRect(0, 0, width, height);
  }
  ctx.globalCompositeOperation = "destination-in";
  ctx.drawImage(glowMask(width, height, image), 0, 0);
  ctx.globalCompositeOperation = "source-over";
}

/**
 * The falloff as an alpha mask: opaque over the image, fading out along the sides and around
 * the corners.
 * @param {number} width
 * @param {number} height
 * @param {{x: number, y: number, w: number, h: number}} image
 */
function glowMask(width, height, { x, y, w, h }) {
  const mask = document.createElement("canvas");
  mask.width = width;
  mask.height = height;
  const ctx = /** @type {CanvasRenderingContext2D} */ (mask.getContext("2d"));
  /** @param {CanvasGradient} gradient */
  const stops = (gradient) => {
    for (const [offset, alpha] of GLOW_FALLOFF) gradient.addColorStop(offset, `rgba(0, 0, 0, ${alpha})`);
    return gradient;
  };
  ctx.fillStyle = "#000";
  ctx.fillRect(x, y, w, h);
  /** @type {[number, number, number, number, number, number, number, number][]} */
  const sides = [
    [x, y, x, 0, x, 0, w, y],
    [x, y + h, x, height, x, y + h, w, height - y - h],
    [x, y, 0, y, 0, y, x, h],
    [x + w, y, width, y, x + w, y, width - x - w, h],
  ];
  for (const [x0, y0, x1, y1, rx, ry, rw, rh] of sides) {
    ctx.fillStyle = stops(ctx.createLinearGradient(x0, y0, x1, y1));
    ctx.fillRect(rx, ry, rw, rh);
  }
  /** @type {[number, number, number, number, number, number, number][]} */
  const corners = [
    [x, y, 0, 0, x, y, Math.max(x, y)],
    [x + w, y, x + w, 0, width - x - w, y, Math.max(width - x - w, y)],
    [x, y + h, 0, y + h, x, height - y - h, Math.max(x, height - y - h)],
    [x + w, y + h, x + w, y + h, width - x - w, height - y - h, Math.max(width - x - w, height - y - h)],
  ];
  for (const [cx, cy, rx, ry, rw, rh, reach] of corners) {
    ctx.fillStyle = stops(ctx.createRadialGradient(cx, cy, 0, cx, cy, reach));
    ctx.fillRect(rx, ry, rw, rh);
  }
  return mask;
}

/**
 * @param {HTMLElement} layer
 * @param {FrameBox} box
 * @param {FrameSource} [source]
 */
function renderAmbilight(layer, { width, height, thickness: t }, source = { url: null }) {
  const reach = GLOW_REACH * t;
  const [outerWidth, outerHeight] = [width + 2 * reach, height + 2 * reach];
  // World px per canvas px: the reach gets GLOW_STEPS px, the longer side at most GLOW_MAX_SIDE.
  const step = Math.max(reach / GLOW_STEPS, Math.max(outerWidth, outerHeight) / GLOW_MAX_SIDE);
  const canvas = document.createElement("canvas");
  canvas.className = "if-ambilight__glow";
  canvas.width = Math.max(1, Math.round(outerWidth / step));
  canvas.height = Math.max(1, Math.round(outerHeight / step));
  // The glow lies around the image only: the clip leaves the image's rectangle out exactly.
  const [l, tp, r, b] = [reach, reach, reach + width, reach + height].map((value) => `${r2(value)}px`);
  Object.assign(canvas.style, {
    left: `${r2(t - reach)}px`,
    top: `${r2(t - reach)}px`,
    width: `${r2(outerWidth)}px`,
    height: `${r2(outerHeight)}px`,
    clipPath: `polygon(evenodd, 0 0, 100% 0, 100% 100%, 0 100%, 0 0, ${l} ${tp}, ${l} ${b}, ${r} ${b}, ${r} ${tp}, ${l} ${tp})`,
  });
  const image = {
    x: reach / step,
    y: reach / step,
    w: Math.max(1, (outerWidth - 2 * reach) / step),
    h: Math.max(1, (outerHeight - 2 * reach) / step),
  };
  paintGlow(canvas, image, null);
  layer.replaceChildren(canvas);
  if (!source.url) return;
  const token = String(++lastGlow);
  layer.dataset.ifGlow = token;
  sampleImage(source.url).then((sample) => {
    if (sample && layer.dataset.ifGlow === token) paintGlow(canvas, image, sample);
  });
}

/** @type {ImageFrame} */
const AMBILIGHT = {
  name: "ambilight",
  placement: "outer",
  animated: true,
  render: renderAmbilight,
};

// ---- 17 Cracked glass ----------------------------------------------------------------------

/**
 * A small seeded random generator (mulberry32), so every render draws the same cracks.
 * @param {number} seed
 */
function random(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let value = state;
    value = Math.imul(value ^ (value >>> 15), value | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * A seed from a text (FNV-1a), the same in every browser.
 * @param {string} text
 */
function hash(text) {
  let value = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) value = Math.imul(value ^ text.charCodeAt(i), 0x01000193);
  return value >>> 0;
}

/** Where the cracks start, by corner (clockwise from the top left) as a fraction of the box. */
const IMPACTS = [
  [0.1, 0.12],
  [0.9, 0.12],
  [0.9, 0.88],
  [0.1, 0.88],
];

/**
 * Cracks from an impact near one corner: rays with small kinks and branches, rings between
 * neighbouring rays close to the impact, in a box of width × height world px. The seed picks
 * the corner and the shapes.
 * @param {number} width
 * @param {number} height
 * @param {number} seed
 */
function cracks(width, height, seed) {
  const rand = random(seed);
  const side = Math.min(width, height);
  const corner = Math.floor(rand() * 4);
  const [ox, oy] = [width * IMPACTS[corner][0], height * IMPACTS[corner][1]];
  /** @type {string[]} */
  const main = [];
  /** @type {string[]} */
  const fine = [];
  /** @type {[number, number][][]} */
  const rays = [];
  const count = 9;
  for (let i = 0; i < count; i++) {
    let angle = (corner * 90 - 12 + (i * 114) / (count - 1) + (rand() - 0.5) * 8) * (Math.PI / 180);
    const length = side * (0.3 + rand() * 0.55) * (i % 3 === 1 ? 1.35 : 1);
    /** @type {[number, number][]} */
    const points = [[ox, oy]];
    let [x, y] = [ox, oy];
    let walked = 0;
    while (walked < length) {
      const segment = side * (0.04 + rand() * 0.07);
      angle += (rand() - 0.5) * 0.35;
      x += Math.cos(angle) * segment;
      y += Math.sin(angle) * segment;
      walked += segment;
      points.push([x, y]);
      // Now and then a short branch splits off.
      if (rand() < 0.22 && walked > side * 0.1) {
        const turn = angle + (rand() < 0.5 ? -1 : 1) * (0.4 + rand() * 0.4);
        const reach = side * (0.05 + rand() * 0.12);
        fine.push(`M${r2(x)} ${r2(y)}L${r2(x + Math.cos(turn) * reach * 0.5 + (rand() - 0.5) * reach * 0.2)} ${r2(y + Math.sin(turn) * reach * 0.5)}L${r2(x + Math.cos(turn) * reach)} ${r2(y + Math.sin(turn) * reach)}`);
      }
    }
    rays.push(points);
    main.push(`M${points.map(([px, py]) => `${r2(px)} ${r2(py)}`).join("L")}`);
  }
  // Rings: short jagged links between neighbouring rays at a few distances from the impact.
  for (const ring of [1, 2, 3]) {
    for (let i = 0; i < rays.length - 1; i++) {
      const [a, b] = [rays[i][ring * 2], rays[i + 1][ring * 2]];
      if (!a || !b || rand() < 0.25) continue;
      const mid = [(a[0] + b[0]) / 2 + (rand() - 0.5) * side * 0.02, (a[1] + b[1]) / 2 + (rand() - 0.5) * side * 0.02];
      fine.push(`M${r2(a[0])} ${r2(a[1])}L${r2(mid[0])} ${r2(mid[1])}L${r2(b[0])} ${r2(b[1])}`);
    }
  }
  return { main: main.join(""), fine: fine.join(""), impact: [ox, oy] };
}

/** @type {ImageFrame} */
const CRACKED_GLASS = {
  name: "crackedglass",
  placement: "inner",
  animated: false,
  render(layer, { width, height, thickness: t }, source = { url: null }) {
    const p = frameIdPrefix(layer);
    // Every image breaks its own way, the same on every client and render: seeded by its file.
    const { main, fine, impact } = cracks(width, height, hash(source.url || `${width}x${height}`));
    const line = Math.max(0.6, t * 0.05);
    const shade = r2(line * 0.6);
    const svg = frameSvg(width, height, "if-crackedglass__pane");
    /**
     * @param {string} d
     * @param {number} strokeWidth
     */
    const crack = (d, strokeWidth) => [
      svgElement("path", { d, class: "if-crack-shade", transform: `translate(${shade} ${shade})`, "stroke-width": r2(strokeWidth) }),
      svgElement("path", { d, class: "if-crack", "stroke-width": r2(strokeWidth) }),
    ];
    svg.append(
      svgElement("defs", {}, [
        svgElement("linearGradient", { id: `${p}glare`, x1: 0, y1: 0, x2: 1, y2: 1 }, [
          svgElement("stop", { offset: 0.2, style: "stop-color: var(--if-glare); stop-opacity: 0" }),
          svgElement("stop", { offset: 0.38, style: "stop-color: var(--if-glare); stop-opacity: 1" }),
          svgElement("stop", { offset: 0.52, style: "stop-color: var(--if-glare); stop-opacity: 0" }),
        ]),
      ]),
      svgElement("rect", { width: r2(width), height: r2(height), fill: `url(#${p}glare)`, class: "if-glare" }),
      ...crack(fine, line * 0.6),
      ...crack(main, line),
      svgElement("circle", { cx: r2(impact[0]), cy: r2(impact[1]), r: r2(Math.max(0.8, t * 0.18)), class: "if-crack-impact" }),
    );
    layer.replaceChildren(svg);
  },
};

// ---- 18 Vignette ---------------------------------------------------------------------------

/** @type {ImageFrame} */
const VIGNETTE = {
  name: "vignette",
  placement: "inner",
  animated: false,
  render(layer) {
    // Pure CSS: a radial falloff over the image (table.css).
    layer.replaceChildren(div("if-vignette__shade"));
  },
};

// ---- 19 Mat board --------------------------------------------------------------------------

/** The mat reaches this many thicknesses past the image; its bevelled cut is this deep. */
const MAT_WIDTH = 1.8;
const MAT_BEVEL = 0.12;

/** @type {ImageFrame} */
const PASSEPARTOUT = {
  name: "passepartout",
  placement: "outer",
  animated: false,
  render(layer, { width, height, thickness: t }) {
    const p = frameIdPrefix(layer);
    const mat = MAT_WIDTH * t;
    const bevel = Math.max(1, MAT_BEVEL * t);
    const [outerWidth, outerHeight] = [width + 2 * mat, height + 2 * mat];
    const place = {
      left: `${r2(t - mat)}px`,
      top: `${r2(t - mat)}px`,
      width: `${r2(outerWidth)}px`,
      height: `${r2(outerHeight)}px`,
    };
    const shadow = div("if-passepartout__shadow");
    Object.assign(shadow.style, place);
    const svg = frameSvg(outerWidth, outerHeight);
    Object.assign(svg.style, place);
    const board = bandSides(outerWidth, outerHeight, 0, mat - bevel);
    const cut = bandSides(outerWidth, outerHeight, mat - bevel, mat);
    svg.append(
      svgElement("defs", {}, [
        // One gradient over the whole board, so its sides meet without seams.
        svgElement("linearGradient", { id: `${p}board`, gradientUnits: "userSpaceOnUse", x1: 0, y1: 0, x2: r2(outerWidth), y2: r2(outerHeight) }, [
          svgElement("stop", { offset: 0, style: "stop-color: var(--if-b)" }),
          svgElement("stop", { offset: 1, style: "stop-color: var(--if-a)" }),
        ]),
      ]),
      ...Object.values(board).map((points) => svgElement("polygon", { points, fill: `url(#${p}board)` })),
      // The bevel faces the light on the bottom and right edges of the opening.
      ...Object.entries(cut).map(([side, points]) =>
        svgElement("polygon", { points, class: side === "bottom" || side === "right" ? "if-bevel-lit" : "if-bevel-shade" }),
      ),
      svgElement("rect", {
        x: r2(mat),
        y: r2(mat),
        width: r2(width),
        height: r2(height),
        fill: "none",
        class: "if-mat-edge",
        "stroke-width": r2(Math.max(0.5, t * 0.03)),
      }),
    );
    layer.replaceChildren(shadow, svg);
  },
};

// ---- 20 Floating ---------------------------------------------------------------------------

/** @type {ImageFrame} */
const FLOATING = {
  name: "floating",
  placement: "outer",
  animated: false,
  render(layer) {
    // Pure CSS: layered shadows under the image and a faint light rim on its edge (table.css).
    layer.replaceChildren(div("if-floating__lift"));
  },
};

export const IMAGE_FRAMES_SET3 = [AMBILIGHT, CRACKED_GLASS, VIGNETTE, PASSEPARTOUT, FLOATING];
