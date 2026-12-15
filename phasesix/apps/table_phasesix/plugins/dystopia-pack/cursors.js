// @ts-check
/**
 * The pack's ghost cursors, on the core's 32 × 32 grid: a smart sight, a chrome hand, a rubber
 * stamp, a lit match and a data plug. The `c-*` paints are the core's and follow the user's colour,
 * the `dp-cursor-*` parts are in `dystopia-b.css`.
 */

/** The sight's corner brackets. */
const SIGHT = "M9.5 4.5H4.5V9.5M22.5 4.5H27.5V9.5M4.5 22.5V27.5H9.5M27.5 22.5V27.5H22.5";

/** @type {Record<string, {svg: string, hotspot: [number, number]}>} */
export const CURSORS = {
  smartgun: {
    hotspot: [16, 16],
    // Brackets round the spot, a chevron that points up to it and the rounds left beside it.
    svg:
      `<path class="c-outline" d="${SIGHT}M10.5 22.5L16 17.5L21.5 22.5"/><path class="c-stroke" d="${SIGHT}"/>` +
      '<path class="c-stroke" d="M10.5 22.5L16 17.5L21.5 22.5"/>' +
      '<g class="dp-cursor-seek"><path class="c-outline" d="M16 6.5V9.5"/><path class="c-stroke" d="M16 6.5V9.5"/></g>' +
      '<circle class="c-light c-dark-edge" cx="16" cy="16" r="1.5"/>' +
      '<path class="c-fill c-edge" d="M29.4 12H31.6V13.6H29.4ZM29.4 15.2H31.6V16.8H29.4ZM29.4 18.4H31.6V20H29.4Z"/>',
  },
  chromehand: {
    hotspot: [11, 2],
    // A pointing hand of chrome segments: knuckles in the user's colour, a cuff with a cable port.
    svg:
      '<path class="dp-cursor-chrome" d="M9 4.2C9 2.9 9.9 2 11 2S13 2.9 13 4.2V8H9Z"/>' +
      '<path class="dp-cursor-chrome" d="M8.6 9.6H13.4V14.6H8.6Z"/>' +
      '<path class="dp-cursor-chrome" d="M14.6 12H18V16H14.6ZM19 13H22.2V16.6H19ZM23.2 14.4H25.8V18H23.2Z"/>' +
      '<path class="dp-cursor-chrome" d="M3.2 15.4C4.2 14.4 5.8 14.6 6.6 15.7L8.6 18V16.4H13.4L14.6 17.4H25.8V20.6L23.4 25.4H11.4L3 17.8C2.5 17 2.5 16.1 3.2 15.4Z"/>' +
      '<path class="c-fill" d="M8.8 8.1H13.2V9.4H8.8ZM8.8 14.9H13.2V16.1H8.8ZM14.8 16.2H17.8V17.2H14.8ZM19.2 16.8H22V17.4H19.2Z"/>' +
      '<path class="c-ink-line" d="M11.6 21H22.6"/><circle class="c-fill c-dark-edge" cx="19.6" cy="21" r="1.5"/>' +
      '<path class="c-fill c-edge" d="M11.6 26.6H23V30.4H11.6Z"/><path class="c-ink-line" d="M14.4 28.5H20.2"/>',
  },
  stamp: {
    hotspot: [16, 29],
    // A rubber stamp coming down on the spot, wet ink under its plate.
    svg:
      '<path class="dp-cursor-wood" d="M16 2C19.4 2 21.4 4.2 21.4 6.9C21.4 9.8 18.9 11 18.5 13.6L18.9 17.4H13.1L13.5 13.6C13.1 11 10.6 9.8 10.6 6.9C10.6 4.2 12.6 2 16 2Z"/>' +
      '<path class="c-light-line" d="M13.2 5.8C13.6 4.8 14.4 4.3 15.4 4.2"/>' +
      '<path class="c-light c-dark-edge" d="M6 17.6H26C27 17.6 27.6 18.2 27.6 19.2V23.6H4.4V19.2C4.4 18.2 5 17.6 6 17.6Z"/>' +
      '<path class="c-ink-line" d="M8 20.6H24"/>' +
      '<path class="c-fill c-edge" d="M5.6 24H26.4V27H5.6Z"/>' +
      '<path class="c-stroke" d="M4.6 29.6H10M13 29.6H15.4M18.6 29.6H27.4"/>',
  },
  match: {
    hotspot: [8, 9],
    // A lit match held up from the lower right: its flame in the user's colour on the spot.
    svg:
      '<path class="c-outline-wide" d="M10.6 12.4L28 29.6"/><path class="dp-cursor-stick" d="M10.6 12.4L28 29.6"/>' +
      '<path class="dp-cursor-burnt" d="M10.4 12.2L15.4 17.2"/>' +
      '<g class="dp-cursor-flame"><path class="c-fill c-edge" d="M8.6 15.6C4.4 15.4 2.2 12.2 3.2 8.8C3.9 6.4 6 5.4 6.4 1.6C10.2 3.4 13.4 7 13 11C12.8 13.8 11.2 15.7 8.6 15.6Z"/>' +
      '<path class="dp-cursor-core" d="M8.5 14.2C6.3 14.1 5.4 12.3 6 10.5C6.4 9.3 7.6 8.6 7.8 6.8C9.8 8.2 11 10 10.8 11.8C10.6 13.4 9.8 14.3 8.5 14.2Z"/></g>',
  },
  jack: {
    hotspot: [3, 3],
    // A data plug, its tip on the spot, the cable curling off behind it.
    svg:
      '<path class="c-outline-wide" d="M22.6 22.6C26.6 26.6 29.6 24 28.4 21C27 17.6 22.4 20 24.4 24.4C25.6 27.2 28 28.8 30 30"/>' +
      '<path class="c-ink-line-wide" d="M22.6 22.6C26.6 26.6 29.6 24 28.4 21C27 17.6 22.4 20 24.4 24.4C25.6 27.2 28 28.8 30 30"/>' +
      '<g transform="translate(3 3) rotate(45)">' +
      '<path class="dp-cursor-chrome" d="M0 0L2.6-1.6H4V1.6H2.6ZM4.8-1.6H8V1.6H4.8ZM8.8-1.6H12V1.6H8.8Z"/>' +
      '<path class="c-ink-line" d="M4.4-1.6V1.6M8.4-1.6V1.6"/>' +
      '<path class="dp-cursor-chrome" d="M12-3H14.4V3H12Z"/>' +
      '<path class="c-fill c-edge" d="M14.4-4H24.6L27.4-2V2L24.6 4H14.4Z"/>' +
      '<path class="c-ink-line" d="M17-2.4V2.4M19.4-2.4V2.4M21.8-2.4V2.4"/></g>' +
      '<circle class="dp-cursor-link" cx="3.2" cy="3.2" r="1.7"/>',
  },
};
