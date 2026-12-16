// @ts-check
import { pings } from "@taflor/api";

const { box, spread, svg } = pings;

/**
 * The pack's ping styles: a target lock, a drone, an alarm light, a glitch and a struck match.
 * Their motion is in `dystopia-b.css` (`dp-ping-*`), within the core's 2.6 s of a ping; the core
 * draws the still ping of reduced motion.
 */

/** Inline SVG shapes, centred on the spot (0 0). */
const SVG = {
  // Four corner brackets.
  brackets: '<path fill="none" stroke-width="3.4" d="M-27-15V-27H-15M27-15V-27H15M-27 15V27H-15M27 15V27H15"/>',
  // A turned square with ticks, and the cross hair in it.
  diamond:
    '<path fill="none" stroke-width="1.8" d="M0-19L19 0L0 19L-19 0Z"/>' +
    '<path fill="none" stroke-width="1.8" d="M0-25V-15M0 25V15M-25 0H-15M25 0H15"/>',
  spot: '<path stroke="none" d="M-3-3H3V3H-3Z"/><path fill="none" stroke-width="1.2" d="M31-27H39M31-23.4H36.4M31-19.8H38"/>',
  // A drone from the front: hull with its eye, two arms, rotors and skids.
  drone:
    '<g transform="translate(0 -52)"><path stroke="none" d="M-10-5H10L13 1L8 7H-8L-13 1Z"/>' +
    '<path fill="none" stroke-width="2.4" d="M-12-1L-24-6M12-1L24-6"/>' +
    '<path stroke="none" d="M-26-10H-22V-4H-26ZM22-10H26V-4H22Z"/>' +
    '<path fill="none" stroke-width="1.6" d="M-7 7L-11 13H-15M7 7L11 13H15"/>' +
    '<circle cy="1.4" r="3.4" class="table-ping__north" stroke="none"/></g>',
  rotors:
    '<g transform="translate(0 -62)" stroke="none" opacity="0.8"><ellipse cx="-24" rx="13" ry="1.8"/><ellipse cx="24" rx="13" ry="1.8"/></g>',
  cone: '<path stroke="none" opacity="0.34" d="M-2.4-48H2.4L25 1C16 7-16 7-25 1Z"/><ellipse cy="1" rx="25" ry="6" fill="none" stroke-width="1.8"/>',
  // The alarm: a warning triangle with its mark cut out.
  triangle:
    '<path stroke="none" fill-rule="evenodd" d="M0-17L17.5 13H-17.5ZM-2-6L-1.2 4H1.2L2-6ZM-1.9 6.2V9.8H1.9V6.2Z"/>',
  // A map pin cut into slices that don't line up any more.
  slices: [
    '<path stroke="none" d="M-10.6-36C-7-43 7-43 10.6-36Z" transform="translate(-4 0)"/>',
    '<path stroke="none" fill-rule="evenodd" d="M-11-35H11C13.4-31 13.8-28 13.6-25H-13.6C-13.8-28-13.4-31-11-35ZM-5-25C-5-31.6 5-31.6 5-25Z" transform="translate(5 0)"/>',
    '<path stroke="none" fill-rule="evenodd" d="M-13.5-24H13.5C13-20 11-16.6 9-13.6H-9C-11-16.6-13-20-13.5-24ZM-5-24C-5-18.4 5-18.4 5-24Z" transform="translate(-3 0)"/>',
    '<path stroke="none" d="M-8.4-12.6H8.4L3.4-5H-3.4Z" transform="translate(4 0)"/>',
    '<path stroke="none" d="M-2.8-4H2.8L0 0Z"/>',
  ].join(""),
  noise: '<path stroke="none" d="M-30-31H-19V-28H-30ZM18-38H27V-35H18ZM20-17H33V-14.6H20ZM-26-12H-17V-9.6H-26ZM-12 5H-3V7H-12ZM5 8H19V10H5Z"/>',
  // A match, its head on the spot, held from the lower right.
  stick:
    '<path fill="none" class="dp-ping-wood" stroke-width="4" stroke-linecap="butt" d="M2 0L36 29"/>' +
    '<path fill="none" class="dp-ping-char" stroke-width="4" stroke-linecap="butt" d="M2 0L12 8.5"/><circle r="4.6" class="dp-ping-char" stroke="none"/>',
  flame: '<g class="dp-ping-flame"><path stroke="none" d="M0 4C-10 4-14-6-9.5-15C-7-20-1.5-24-2-37C8-30 15-18 13-8C12-1 7 4 0 4Z"/>' +
    '<path stroke="none" class="dp-ping-core" d="M0 2.4C-5.4 2.4-7.6-3-5-8.6C-3.6-12-0.4-14 0-20.4C5-15.6 8-9.6 7-4.4C6.4-0.6 3.8 2.4 0 2.4Z"/></g>',
  scratch: '<path fill="none" stroke-width="2.2" stroke-linecap="round" stroke-dasharray="9 3 5 4" d="M-36 1.5C-24-1-12 2 0 0"/>',
};

/** Each style's markup (`pingStyles` `markup()`). @type {Record<string, () => string>} */
export const PINGS = {
  lockon: () =>
    `${svg(SVG.brackets, "table-ping__circle dp-ping-lock")}${svg(SVG.diamond, "table-ping__circle dp-ping-seek")}` +
    `${svg(SVG.spot, "table-ping__circle dp-ping-spot")}`,
  drone: () =>
    `${svg(SVG.cone, "table-ping__circle dp-ping-cone")}` +
    `${box("dp-ping-flight", svg(SVG.drone, "table-ping__circle") + svg(SVG.rotors, "table-ping__circle dp-ping-rotors"))}`,
  alarm: () =>
    '<span class="dp-ping-beam"></span><span class="dp-ping-halo"></span>' + `${svg(SVG.triangle, "table-ping__circle dp-ping-sign")}`,
  glitch: () =>
    `${svg(SVG.slices, "table-ping__circle dp-ping-ghost dp-ping-ghost--a")}${svg(SVG.slices, "table-ping__circle dp-ping-ghost dp-ping-ghost--b")}` +
    `${svg(SVG.slices, "table-ping__circle dp-ping-pin")}${svg(SVG.noise, "table-ping__circle dp-ping-noise")}<span class="table-ping__ground"></span>`,
  match: () =>
    `${svg(SVG.scratch, "table-ping__circle dp-ping-scratch")}${spread(7, "dp-ping-spark")}` +
    `${box("dp-ping-strike", svg(SVG.stick, "table-ping__circle") + svg(SVG.flame, "table-ping__circle dp-ping-flare"))}`,
};
