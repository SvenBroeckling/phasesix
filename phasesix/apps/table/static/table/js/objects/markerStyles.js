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
/** Every glyph is a small, visible outline even when animations are disabled. */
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
  fire: "M33 4c3 12-3 15-4 22 9-3 13-10 13-17 10 11 17 23 13 36-3 10-12 15-23 15S10 52 9 41c-1-10 6-20 16-27-1 10 2 13 8 16-1-8 3-16 0-26Zm-2 33c-5 5-7 10-6 14 1 4 4 6 8 6 6 0 9-4 8-9-1-4-4-7-10-11Z",
  light: "M32 5a18 18 0 0 0-11 32c3 2 4 5 4 8h14c0-3 1-6 4-8A18 18 0 0 0 32 5Zm-8 44h16v5H24zm3 8h10v4H27z",
  smoke: "M17 56c-8-9-4-15 2-20 7-6 6-10 1-15 9 1 13 7 10 14 8-6 10-12 5-22 14 5 18 15 11 26-3 5-10 8-10 17H17Z",
  sparks: "M32 4 36 24 55 16 43 32l17 8-21 1-7 19-7-19-21-1 17-8L9 16l19 8 4-20Z",
  "magic-circle": "M32 5a27 27 0 1 0 0 54 27 27 0 0 0 0-54Zm0 6a21 21 0 1 1 0 42 21 21 0 0 1 0-42Zm0 3 18 31H14l18-31Zm0 36L14 19h36L32 50Z",
  mist: "M7 21c9-7 16 7 25 0s16-7 25 0v8c-9-7-16 7-25 0S16 22 7 29v-8Zm0 19c9-7 16 7 25 0s16-7 25 0v8c-9-7-16 7-25 0S16 41 7 48v-8Z",
  poison: "M23 6h18v5l-4 4v10l16 22c4 6 0 11-7 11H18c-7 0-11-5-7-11l16-22V15l-4-4V6Zm5 31-9 14h26l-9-14H28Z",
  frost: "M29 3h6v23l17-17 4 4-17 17h22v6H39l17 17-4 4-17-17v21h-6V40L12 57l-4-4 17-17H3v-6h22L8 13l4-4 17 17V3Z",
  lightning: "M36 3 12 34h17l-5 27 28-35H35l1-23Z",
  clouds: "M18 46a10 10 0 0 1 1-20 14 14 0 0 1 26-4 11 11 0 0 1 3 24H18Zm-6 10h40v4H12z",
  portal: "M32 4c18 0 27 12 27 28S50 60 32 60 5 48 5 32 14 4 32 4Zm0 8c-12 0-19 9-19 20s7 20 19 20 19-9 19-20-7-20-19-20Zm0 9c7 0 11 4 11 11s-4 11-11 11-11-4-11-11 4-11 11-11Z",
};

const templates = new Map();

/** @param {string} group @param {string} style */
export function markerArt(group, style) {
  const valid = MARKER_STYLES[group]?.includes(style);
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
