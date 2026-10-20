// @ts-check

/**
 * How a ghost cursor looks: the user's cursor style (`preferences.CURSOR_STYLES` on the server,
 * which sends the sender's style with every cursor), drawn in the user's colour. Shapes are
 * inline SVG on a 32 × 32 grid; `hotspot` is the point of the shape that sits on the pointer's
 * position. Styles with a `trail` leave sparkles or a comet tail behind (GhostCursors.js draws
 * those, and not with reduced motion or "reduce effects").
 */

/** Rendered size of a cursor shape, CSS px (the 32-unit grid is scaled to it). */
export const CURSOR_SIZE = 28;

export const CURSOR_STYLES = /** @type {const} */ ([
  "arrow",
  "hand",
  "crosshair",
  "orb",
  "quill",
  "wand",
  "comet",
  "rune",
  "compass",
  "pixel",
]);
/** @typedef {typeof CURSOR_STYLES[number]} CursorStyle */

/** @typedef {"sparkle" | "comet" | null} CursorTrail */

/**
 * @param {unknown} style
 * @returns {CursorStyle}  unknown names show as the arrow
 */
export function readCursorStyle(style) {
  return CURSOR_STYLES.includes(/** @type {any} */ (style)) ? /** @type {CursorStyle} */ (style) : "arrow";
}

/** A pixel arrow, one row per string: `#` fill, `o` outline. */
const PIXEL_ARROW = [
  "o",
  "oo",
  "o#o",
  "o##o",
  "o###o",
  "o####o",
  "o#####o",
  "o######o",
  "o#######o",
  "o####oooo",
  "o#o##o",
  "oo o##o",
  "o  o##o",
  "    o##o",
  "    o##o",
  "     oo",
];

/** @param {string} mark */
function pixels(mark) {
  let rects = "";
  PIXEL_ARROW.forEach((row, y) => {
    [...row].forEach((cell, x) => {
      if (cell === mark) rects += `M${x * 2 + 1} ${y * 2 + 1}h2v2h-2z`;
    });
  });
  return rects;
}

/** Eight short rune strokes round a ring of radius 11, centred on 0 0. */
const RUNES = Array.from({ length: 8 }, (_, index) => {
  const marks = ["M0-2V2", "M-1.5-2L1.5 2", "M-1.5-2H1.5L0 2", "M-1.5 2L0-2L1.5 2"];
  return `<path transform="rotate(${index * 45}) translate(0 -11)" d="${marks[index % marks.length]}"/>`;
}).join("");

/**
 * The shape of each style. `fill` parts take the user's colour, `ink` parts a dark outline
 * colour, `light` parts a pale one; every outline is drawn under the fill for contrast.
 * @type {Record<CursorStyle, {svg: string, hotspot: [number, number], trail?: CursorTrail}>}
 */
const SHAPES = {
  arrow: {
    hotspot: [4, 3],
    svg: '<path class="c-fill c-edge" d="M4 3V26L10 20.4L14 29.5L18.2 27.7L14.4 18.8H22.4Z"/>',
  },
  hand: {
    hotspot: [12, 3],
    svg:
      '<path class="c-fill c-edge" d="M12 3C13.4 3 14.5 4.1 14.5 5.5V13.8L15.6 13.6C16.8 13.4 17.9 14.2 18.1 15.4C19.2 14.8 20.6 15.2 21.2 16.3C22.3 15.9 23.6 16.4 24 17.5L24.6 19.3C25.5 21.9 25.2 24.7 23.8 27.1L22.6 29.5H13L8.2 23L5.2 18.7C4.5 17.7 4.7 16.3 5.7 15.6C6.7 14.9 8 15.1 8.7 16L9.5 17.1V5.5C9.5 4.1 10.6 3 12 3Z"/>' +
      '<path class="c-ink-line" d="M14.5 14V19M18.1 15.4V19.5M21.2 16.3V20"/>',
  },
  crosshair: {
    hotspot: [16, 16],
    svg:
      '<g class="c-outline"><circle cx="16" cy="16" r="8.5"/><path d="M16 2V10M16 22V30M2 16H10M22 16H30"/></g>' +
      '<g class="c-stroke"><circle cx="16" cy="16" r="8.5"/><path d="M16 2V10M16 22V30M2 16H10M22 16H30"/></g>' +
      '<circle class="c-fill" cx="16" cy="16" r="1.8"/>',
  },
  orb: {
    hotspot: [16, 16],
    svg: '<circle class="c-glow" cx="16" cy="16" r="9"/><circle class="c-fill c-edge" cx="16" cy="16" r="5.5"/><circle class="c-light" cx="14.2" cy="14" r="1.8"/>',
  },
  quill: {
    hotspot: [3, 29],
    svg:
      '<path class="c-fill c-edge" d="M3.5 28.5L6.5 21C9.5 13 16.5 6 28.5 3C26.5 12 20.5 19.5 11.5 23Z"/>' +
      '<path class="c-ink-line" d="M4 28L22 9M10 21.5L8 18.5M13.5 18.5L12.5 14.5M17 15L17 11"/>' +
      '<path class="c-ink" d="M3 29L4.6 24.4L7.4 27Z"/>',
  },
  wand: {
    hotspot: [7, 7],
    trail: "sparkle",
    svg:
      '<path class="c-outline-wide" d="M10 10L28 28"/><path class="c-ink-line-wide" d="M10 10L28 28"/>' +
      '<path class="c-stroke-wide" d="M10 10L13.5 13.5"/>' +
      '<path class="c-fill c-edge" d="M7 1.5L8.6 5.4L12.5 7L8.6 8.6L7 12.5L5.4 8.6L1.5 7L5.4 5.4Z"/>',
  },
  comet: {
    hotspot: [16, 16],
    trail: "comet",
    svg: '<circle class="c-glow" cx="16" cy="16" r="8"/><circle class="c-fill c-edge" cx="16" cy="16" r="4.5"/><circle class="c-light" cx="16" cy="16" r="2"/>',
  },
  rune: {
    hotspot: [16, 16],
    // The ring turns about the centre: the outer group moves the origin there.
    svg:
      '<g transform="translate(16 16)"><g class="table-cursor__spin">' +
      `<g class="c-outline">${RUNES}<circle r="14"/></g><g class="c-stroke">${RUNES}<circle r="14"/></g>` +
      '</g></g><circle class="c-fill c-edge" cx="16" cy="16" r="2.5"/>',
  },
  compass: {
    hotspot: [4, 4],
    svg:
      '<path class="c-fill c-edge" d="M4 4L19.5 13L13 19.5Z"/>' +
      '<path class="c-light c-edge" d="M19.5 13L29 29L13 19.5Z"/>' +
      '<circle class="c-ink" cx="16.2" cy="16.2" r="2.2"/>',
  },
  pixel: {
    hotspot: [1, 1],
    svg: `<g shape-rendering="crispEdges"><path class="c-ink" d="${pixels("o")}"/><path class="c-fill" d="${pixels("#")}"/></g>`,
  },
};

/**
 * The trail a style leaves (null for none).
 * @param {CursorStyle} style
 * @returns {CursorTrail}
 */
export function cursorTrail(style) {
  return SHAPES[style].trail || null;
}

/**
 * A cursor: the style's shape in `color` with its hotspot on the element's origin, and a name chip.
 * Place it with a `translate` to the pointer's screen position.
 * @param {CursorStyle} style
 * @param {string} color  any CSS colour
 * @param {string} [name]  the chip's text; none without it
 */
export function cursorElement(style, color, name) {
  const { svg, hotspot } = SHAPES[style];
  const element = document.createElement("div");
  element.className = `table-cursor table-cursor--${style}`;
  element.style.setProperty("--cursor-color", color);
  element.style.setProperty("--cursor-ink", inkFor(color));
  const scale = CURSOR_SIZE / 32;
  element.innerHTML =
    `<svg class="table-cursor__shape" width="${CURSOR_SIZE}" height="${CURSOR_SIZE}" viewBox="0 0 32 32" ` +
    `style="left:${-hotspot[0] * scale}px;top:${-hotspot[1] * scale}px" aria-hidden="true">${svg}</svg>`;
  if (name) {
    const chip = document.createElement("span");
    chip.className = "table-cursor__name";
    chip.textContent = name;
    element.append(chip);
  }
  return element;
}

/**
 * A dark or a light text colour, whichever reads better on `color` (`#rrggbb` or `hsl()`; other
 * colours count as light, like the automatic ones).
 * @param {string} color
 */
export function inkFor(color) {
  let luminance = 0.6;
  const hex = /^#([0-9a-f]{6})$/i.exec(color);
  const hsl = /^hsl\(\s*[\d.]+(?:deg)?[\s,]+([\d.]+)%[\s,]+([\d.]+)%/i.exec(color);
  if (hex) {
    const value = parseInt(hex[1], 16);
    const [r, g, b] = [value >> 16, (value >> 8) & 255, value & 255].map((channel) => {
      const c = channel / 255;
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  } else if (hsl) {
    luminance = Number(hsl[2]) / 100 - 0.2;
  }
  return luminance > 0.25 ? "#10131a" : "#f7f8fb";
}
