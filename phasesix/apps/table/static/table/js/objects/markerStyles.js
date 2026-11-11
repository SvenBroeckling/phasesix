// @ts-check
import { isTrailPlayerColor } from "../trailColors.js";
import { userColor } from "../userColors.js";

/** Marker IDs mirror protocol.MARKER_STYLES; the server owns validation. */
export const MARKER_STYLES = Object.freeze({
  position: Object.freeze(["pin", "bone", "ground-arrow", "banner", "footprint", "target", "exclamation", "treasure", "waypoint", "warning"]),
  effect: Object.freeze(["fire", "light", "smoke", "sparks", "magic-circle", "mist", "poison", "frost", "lightning", "portal", "clouds"]),
});

/**
 * A marker's colour: the one it keeps (strict hex or automatic HSL, as for trails), else, when it
 * keeps none (`null`: its creator had no colour of their own), the creator's colour now, like the
 * dice tint. Anything else falls back to the accent.
 * @param {unknown} value
 * @param {number | null} [createdById]
 */
export function markerColor(value, createdById = null) {
  if (isTrailPlayerColor(value)) return value;
  return value == null && createdById != null ? userColor(createdById) : "var(--table-accent)";
}

/**
 * The colour of a marker as the server sends it. A copy from another table (a plot's or a
 * campaign's) names whose colour it shows in `data.color_user_id`, since its creator is the copier.
 * @param {{data?: Record<string, any>, created_by_id?: number | null}} object
 */
export function objectMarkerColor(object) {
  const data = object.data || {};
  const userId = Object.hasOwn(data, "color_user_id") ? data.color_user_id : object.created_by_id;
  return markerColor(data.color, typeof userId === "number" ? userId : null);
}

const SVG = "http://www.w3.org/2000/svg";

/** @param {number} cx @param {number} cy @param {number} r */
const circ = (cx, cy, r) => ell(cx, cy, r, r);
/** @param {number} cx @param {number} cy @param {number} rx @param {number} ry */
const ell = (cx, cy, rx, ry) => `M${cx - rx} ${cy}a${rx} ${ry} 0 1 0 ${rx * 2} 0a${rx} ${ry} 0 1 0 ${-rx * 2} 0Z`;
/** A foot: sole and four toes, its heel at (x, y). @param {number} x @param {number} y */
const foot = (x, y) => [ell(x, y - 10, 7.5, 11.5), ell(x - 6, y - 26, 2.8, 3.6), ell(x - 1.4, y - 29.5, 3, 3.8),
  ell(x + 3.8, y - 28.8, 2.7, 3.5), ell(x + 7.8, y - 25.2, 2.4, 3.1)].join("");

/** Lying on the ground: the shape seen from a little above, squashed into the lower part. */
const GROUND = "matrix(1 0 0 0.62 0 21)";
/** The side of an extruded shape, a little lower and to the right of its face. */
const DEPTH = "translate(1.6 2.6)";

/**
 * The position markers, drawn as small pseudo-3D objects in a 64×64 box: a side or a darker
 * facet in the shade of the marker colour, the face in the colour itself, light facets and a
 * shine on top, an outline that reads on light and dark maps. `--marker-color` tints every part
 * through the `mk-*` classes (markers.css), so a colour change needs no redraw. The ground shadow
 * and the idle motion (`motion`: bob, sway or breathe) come from the stylesheet. Effects are area
 * art (`effectArt.js`).
 * @type {Record<string, {motion: "bob" | "sway" | "breathe", parts: [string, string, string?][]}>}
 */
const POSITION_ART = {
  pin: {
    motion: "sway",
    parts: [
      ["mk-metal-d", "M30.9 30h2.6l-1.1 26h-.5Z"],
      ["mk-metal", "M30.9 30h1.4l-.6 26Z"],
      ["mk-d mk-o", circ(32, 21, 13)],
      ["mk-m", circ(30.6, 19.6, 11)],
      ["mk-l mk-soft", circ(27.6, 16.4, 5.4)],
      ["mk-s", ell(26.6, 14.4, 2.6, 1.8)],
    ],
  },
  bone: {
    motion: "breathe",
    parts: [
      ["mk-bone-d mk-o", "M15 19a7 7 0 1 1 6-10l22 22a7 7 0 1 1 10 6 7 7 0 1 1-10 9L21 24a7 7 0 1 1-6-5Z", `${GROUND} ${DEPTH}`],
      ["mk-bone", "M15 19a7 7 0 1 1 6-10l22 22a7 7 0 1 1 10 6 7 7 0 1 1-10 9L21 24a7 7 0 1 1-6-5Z", GROUND],
      ["mk-rim", "M14 13a5 5 0 0 1 7-3l22 22", GROUND],
      ["mk-s mk-soft", ell(13.5, 13, 2.4, 1.6), GROUND],
    ],
  },
  "ground-arrow": {
    motion: "breathe",
    parts: [
      ["mk-d mk-o", "M32 6 13 29h10v23h18V29h10Z", `${GROUND} ${DEPTH}`],
      ["mk-m", "M32 6 13 29h10v23h18V29h10Z", GROUND],
      ["mk-l", "M32 9 17 27h8v23h7Z", GROUND],
      ["mk-rim", "M32 6 13 29h10v23", GROUND],
    ],
  },
  banner: {
    motion: "sway",
    parts: [
      ["mk-metal-d mk-o", "M23 8h4v48h-4Z"],
      ["mk-metal", "M23 8h1.5v48H23Z"],
      ["mk-metal mk-o", circ(25, 7, 3)],
      ["mk-d mk-o", "M27 11c9-3 18 3 27 0l-6 11 6 10c-9 3-18-3-27 0Z", DEPTH],
      ["mk-m", "M27 11c9-3 18 3 27 0l-6 11 6 10c-9 3-18-3-27 0Z"],
      ["mk-d mk-soft", "M38 11.6c3 .6 6 .8 9 .4v20c-3 .6-6 .2-9-.4Z"],
      ["mk-l", "M27 11c5-1.6 8-1.2 11 .6v4c-3-1.4-6-1.8-11-.4Z"],
    ],
  },
  footprint: {
    motion: "breathe",
    parts: [
      ["mk-d mk-o", foot(19, 62), `${GROUND} ${DEPTH}`],
      ["mk-d mk-o", foot(45, 42), `${GROUND} ${DEPTH}`],
      ["mk-m", foot(19, 62), GROUND],
      ["mk-m", foot(45, 42), GROUND],
      ["mk-l mk-soft", ell(17, 49, 3, 5.5), GROUND],
      ["mk-l mk-soft", ell(43, 29, 3, 5.5), GROUND],
    ],
  },
  target: {
    motion: "breathe",
    parts: [
      ["mk-d mk-o", circ(32, 32, 26), `${GROUND} ${DEPTH}`],
      ["mk-m", circ(32, 32, 26), GROUND],
      ["mk-l", circ(32, 32, 19), GROUND],
      ["mk-m", circ(32, 32, 12), GROUND],
      ["mk-l", circ(32, 32, 5), GROUND],
      ["mk-metal-d", "M31.4 41.4 41 20.6l1.4.6-9.6 20.8Z"],
      ["mk-d mk-o", "M41.4 20.8 40 14l4.6 3.2Zm0 0 6.4-2-3.6 4.6Z"],
    ],
  },
  exclamation: {
    motion: "bob",
    parts: [
      ["mk-d mk-o", "M25 6h13l-2 33h-9ZM31.5 43a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13Z", DEPTH],
      ["mk-m", "M25 6h13l-2 33h-9ZM31.5 43a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13Z"],
      ["mk-l", "M25 6h5l-.8 33H27Z"],
      ["mk-s mk-soft", ell(29, 47, 2, 1.4)],
    ],
  },
  treasure: {
    motion: "breathe",
    parts: [
      ["mk-d mk-o", "M42 32l10-6v20l-10 6Z"],
      ["mk-m mk-o", "M12 32h30v20H12Z"],
      ["mk-m mk-o", "M42 32c0-8-6-13-15-13h10c9 0 15 4 15 7Z"],
      ["mk-l mk-o", "M12 32c0-8 6-13 15-13s15 5 15 13Z"],
      ["mk-dd", "M18 32h3v20h-3Zm15 0h3v20h-3ZM18 32c0-5 1.4-8.4 3-10.4V32Zm15 0V21.6c1.6 2 3 5.4 3 10.4Z"],
      ["mk-gold mk-o", "M24.5 29h6v8h-6Z"],
      ["mk-ink", circ(27.5, 32.4, 1.2)],
      ["mk-s", "M48 13l1 3 3 1-3 1-1 3-1-3-3-1 3-1Z"],
    ],
  },
  waypoint: {
    motion: "bob",
    parts: [
      ["mk-l", "M32 4 15 26h17Z"],
      ["mk-m", "M32 4 49 26H32Z"],
      ["mk-d", "M15 26h17v28Z"],
      ["mk-dd", "M32 26h17L32 54Z"],
      ["mk-outline", "M32 4 49 26 32 54 15 26Z"],
      ["mk-s mk-soft", "M29 9 20 22h5Z"],
    ],
  },
  warning: {
    motion: "bob",
    parts: [
      ["mk-d mk-o", "M32 7 56 49H8Z", DEPTH],
      ["mk-m", "M32 7 56 49H8Z"],
      ["mk-l mk-soft", "M32 13 13.5 45h37Z"],
      ["mk-ink", "M29.5 21h5l-1 14h-3ZM32 37.5a2.6 2.6 0 1 1 0 5.2 2.6 2.6 0 0 1 0-5.2Z"],
    ],
  },
};

const templates = new Map();

/**
 * A position marker's art as one SVG (anything else shows the pin). On the table and in the
 * picker it moves a little (markers.css); elsewhere, e.g. as a list icon, it stays still.
 * @param {string} group @param {string} style
 */
export function markerArt(group, style) {
  const valid = group === "position" && MARKER_STYLES.position.includes(style);
  const id = valid ? style : "pin";
  let template = templates.get(id);
  if (!template) {
    const art = POSITION_ART[id];
    template = document.createElementNS(SVG, "svg");
    template.setAttribute("viewBox", "0 0 64 64");
    template.setAttribute("aria-hidden", "true");
    template.classList.add("table-marker__glyph", `table-marker__glyph--${art.motion}`);
    for (const [className, d, transform] of art.parts) {
      const part = document.createElementNS(SVG, "path");
      part.setAttribute("d", d);
      part.setAttribute("class", className);
      if (transform) part.setAttribute("transform", transform);
      template.append(part);
    }
    templates.set(id, template);
  }
  const clone = template.cloneNode(true);
  // Each marker moves in its own phase, so a row of markers doesn't bob in step.
  clone.style?.setProperty?.("--marker-phase", `${(-Math.random() * 4).toFixed(2)}s`);
  return clone;
}
