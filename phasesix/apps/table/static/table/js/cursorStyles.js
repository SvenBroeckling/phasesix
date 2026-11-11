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
  "sword",
  "magnifier",
  "lantern",
  "wisp",
  "eye",
  "cutlass",
  "spyglass",
  "hook",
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
  sword: {
    hotspot: [3, 3],
    svg:
      '<path class="c-light c-dark-edge" d="M3 3L8.6 4.6L21.4 17.4L17.4 21.4L4.6 8.6Z"/>' +
      '<path class="c-ink-line" d="M6 6L18.6 18.6"/>' +
      '<path class="c-outline-wide" d="M15.2 24.8L24.8 15.2M21.4 21.4L25.6 25.6"/>' +
      '<path class="c-ink-line-wide" d="M21.4 21.4L25.6 25.6"/>' +
      '<path class="c-stroke-wide" d="M15.2 24.8L24.8 15.2"/>' +
      '<circle class="c-fill c-edge" cx="27.2" cy="27.2" r="2.4"/>',
  },
  magnifier: {
    hotspot: [13, 13],
    svg:
      '<path class="c-outline-wide" d="M19.6 19.6L28 28"/><path class="c-ink-line-wide" d="M19.6 19.6L28 28"/>' +
      '<path class="c-stroke-wide" d="M19.6 19.6L22.2 22.2"/>' +
      '<circle class="c-glass" cx="13" cy="13" r="8.4"/>' +
      '<g class="c-outline"><circle cx="13" cy="13" r="8.4"/></g><g class="c-stroke"><circle cx="13" cy="13" r="8.4"/></g>' +
      '<path class="c-light-line" d="M8.4 11.2A5 5 0 0 1 11.2 8.4"/>',
  },
  lantern: {
    hotspot: [16, 17],
    svg:
      '<circle class="c-glow" cx="16" cy="17" r="9.5"/>' +
      '<g class="c-outline"><circle cx="16" cy="4.6" r="2.2"/></g><g class="c-stroke"><circle cx="16" cy="4.6" r="2.2"/></g>' +
      '<path class="c-glass-dark" d="M12 10.5H20V23H12Z"/>' +
      '<path class="c-flame table-cursor__flicker" d="M16 12.6C17.9 15 18.3 17 16 20.6C13.7 17 14.1 15 16 12.6Z"/>' +
      '<path class="c-ink-line" d="M12 10.5V23M20 10.5V23M14.6 10.5V23M17.4 10.5V23"/>' +
      '<path class="c-fill c-edge" d="M10.6 7.6H21.4L19.8 10.6H12.2Z"/>' +
      '<path class="c-fill c-edge" d="M11 23H21L19.8 26.4H12.2Z"/>',
  },
  wisp: {
    hotspot: [16, 12],
    svg:
      '<g class="table-cursor__bob">' +
      '<circle class="c-glow" cx="16" cy="12" r="8"/>' +
      '<path class="c-fill c-edge c-soft" d="M16 5C20.2 5 22.5 8.4 22 12.2C21.5 16.4 18.6 18.6 20.4 22.6C21.3 24.6 23.5 25.6 25.5 25.2C22.8 27.8 17.6 27.4 15 24C12.6 20.9 9.6 18.8 9.8 13C10 8.4 12.4 5 16 5Z"/>' +
      '<ellipse class="c-ink" cx="13.9" cy="11.6" rx="1.1" ry="1.6"/><ellipse class="c-ink" cx="18.1" cy="11.6" rx="1.1" ry="1.6"/>' +
      '<circle class="c-light" cx="13.2" cy="8.2" r="1.1"/>' +
      "</g>",
  },
  eye: {
    hotspot: [16, 16],
    // The lids close for a moment now and then: the whole eye squeezes about its middle.
    svg:
      '<g class="table-cursor__blink">' +
      '<path class="c-light c-dark-edge" d="M3 16C7 9.6 11.4 7.2 16 7.2C20.6 7.2 25 9.6 29 16C25 22.4 20.6 24.8 16 24.8C11.4 24.8 7 22.4 3 16Z"/>' +
      '<circle class="c-fill" cx="16" cy="16" r="5.6"/>' +
      '<circle class="c-ink" cx="16" cy="16" r="2.4"/>' +
      '<circle class="c-light" cx="14.4" cy="14.2" r="1.1"/>' +
      "</g>",
  },
  cutlass: {
    hotspot: [3, 3],
    // A curved blade with its fuller, a basket guard and knuckle bow in the user's colour.
    svg:
      '<path class="c-light c-dark-edge" d="M3 3C9.2 4.4 15.2 9.4 20.4 16.2L17.4 19.2C10.4 14.8 4.8 9.6 3 3Z"/>' +
      '<path class="c-ink-line" d="M5.6 5.6C10.2 8.2 14.4 11.8 18.2 16.8"/>' +
      '<path class="c-outline-wide" d="M20 24L26.4 30.4"/><path class="c-ink-line-wide" d="M20 24L26.4 30.4"/>' +
      '<path class="c-outline" d="M14.6 22.4L22.4 14.6M15.4 22C15.6 27.4 21.4 30.6 27.4 29.4"/>' +
      '<path class="c-stroke" d="M15.4 22C15.6 27.4 21.4 30.6 27.4 29.4"/>' +
      '<path class="c-stroke-wide" d="M14.6 22.4L22.4 14.6"/>' +
      '<circle class="c-fill c-edge" cx="27.6" cy="29.4" r="2"/>',
  },
  spyglass: {
    hotspot: [4, 4],
    // A brass-banded telescope, its lens on the pointer.
    svg:
      '<g transform="translate(4 4) rotate(45)">' +
      '<path class="c-fill c-edge" d="M19.6-2.6H30.4V2.6H19.6Z"/>' +
      '<path class="c-fill c-edge" d="M9.6-3.4H20.4V3.4H9.6Z"/>' +
      '<path class="c-fill c-edge" d="M0.4-4.2H10.4V4.2H0.4Z"/>' +
      '<path class="c-ink-line" d="M10.2-3.2V3.2M20.2-2.4V2.4M3-4V4"/>' +
      '<path class="c-light-line" d="M1.6-2.8H9M10.8-2.2H19M20.8-1.6H29.4"/>' +
      '<ellipse class="c-glass c-dark-edge" cx="0.4" rx="1.3" ry="4.2"/>' +
      "</g>" +
      '<circle class="c-light table-cursor__glint" cx="3.2" cy="5.6" r="1.1"/>',
  },
  hook: {
    hotspot: [12, 3],
    // A captain's steel hook out of a cuff in the user's colour.
    svg:
      '<path class="c-outline" d="M21 21L12.6 12.6C9.6 9.6 9.4 4.6 12.8 3.4C16 2.4 18.8 5 17.6 8.2"/>' +
      '<path class="c-steel" d="M21 21L12.6 12.6C9.6 9.6 9.4 4.6 12.8 3.4C16 2.4 18.8 5 17.6 8.2"/>' +
      '<path class="c-light c-dark-edge" d="M16.4 7.6L18.8 8.6L16.6 11.2Z"/>' +
      '<path class="c-light-line" d="M18.6 17.4L13.6 12.4"/>' +
      '<path class="c-fill c-edge" d="M19.2 23.6L23.6 19.2L30.2 25.8C31 26.6 31 27.8 30.2 28.6L28.6 30.2C27.8 31 26.6 31 25.8 30.2Z"/>' +
      '<path class="c-ink-line" d="M21.6 21.6L25.8 25.8M24 19.6L21.2 22.4"/>',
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
