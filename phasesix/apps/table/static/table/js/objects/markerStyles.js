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
/** The position markers' glyphs: small, visible outlines even when animations are disabled.
 * Effects are area art (`effectArt.js`). */
const GLYPHS = {
  pin: "M32 58C26 47 15 35 15 25a17 17 0 0 1 34 0c0 10-11 22-17 33ZM32 17a8 8 0 1 0 0 16 8 8 0 0 0 0-16Z",
  bone: "M15 19a7 7 0 1 1 6-10l22 22a7 7 0 1 1 10 6 7 7 0 1 1-10 9L21 24a7 7 0 1 1-6-5Z",
  "ground-arrow": "M31 5 14 27h10v14h14V27h10L31 5ZM13 51h38v7H13z",
  banner: "M17 6h5v52h-5zM22 9h30l-8 12 8 12H22z",
  footprint: "M23 39c-7 1-11 6-10 12 1 5 5 7 10 6 7-2 10-7 9-12-1-4-4-7-9-6ZM12 25a4 5 0 1 0 0 10 4 5 0 0 0 0-10Zm9-8a4 6 0 1 0 0 12 4 6 0 0 0 0-12Zm10-3a4 6 0 1 0 0 12 4 6 0 0 0 0-12Zm9 2a4 6 0 1 0 0 12 4 6 0 0 0 0-12Z",
  target: "M32 5a27 27 0 1 0 0 54 27 27 0 0 0 0-54Zm0 8a19 19 0 1 1 0 38 19 19 0 0 1 0-38Zm0 9a10 10 0 1 0 0 20 10 10 0 0 0 0-20Z",
  exclamation: "M26 7h12l-2 34h-8L26 7Zm6 40a6 6 0 1 1 0 12 6 6 0 0 1 0-12Z",
  treasure: "M8 23h48v31H8V23Zm6-12h36l6 12H8l6-12Zm14 12v31h8V23h-8Zm-6 10h20v8H22v-8Z",
  waypoint: "M32 4 9 31l23 29 23-29L32 4Zm0 11 13 16-13 17-13-17 13-16Z",
  warning: "M32 5 60 57H4L32 5Zm-4 18 1 18h6l1-18h-8Zm4 23a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z",
};

const templates = new Map();

/** A position marker's glyph; anything else shows the pin. @param {string} group @param {string} style */
export function markerArt(group, style) {
  const valid = group === "position" && MARKER_STYLES.position.includes(style);
  const id = valid ? style : "pin";
  let template = templates.get(id);
  if (!template) {
    template = document.createElementNS(SVG, "svg");
    template.setAttribute("viewBox", "0 0 64 64");
    template.setAttribute("aria-hidden", "true");
    template.classList.add("table-marker__glyph");
    const shape = document.createElementNS(SVG, "path");
    shape.setAttribute("d", GLYPHS[id]);
    template.append(shape);
    templates.set(id, template);
  }
  return template.cloneNode(true);
}
