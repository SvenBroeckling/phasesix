// @ts-check
import { SVG_NS } from "../svg.js";

/** Small inline SVG icons for the media controls and menus (24×24 viewBox, `currentColor`). */

const PATHS = {
  play: "M8 5.5v13l10.5-6.5z",
  pause: "M7 5h3.5v14H7zM13.5 5H17v14h-3.5z",
  stop: "M6.5 6.5h11v11h-11z",
  loop: "M17 4l3 3-3 3V8H8a3 3 0 0 0-3 3v1H3v-1a5 5 0 0 1 5-5h9zM7 20l-3-3 3-3v2h9a3 3 0 0 0 3-3v-1h2v1a5 5 0 0 1-5 5H7z",
  volume: "M4 9h4l5-4v14l-5-4H4zM16 8.5a5 5 0 0 1 0 7l-1.4-1.4a3 3 0 0 0 0-4.2zM18.5 6a8.5 8.5 0 0 1 0 12l-1.4-1.4a6.5 6.5 0 0 0 0-9.2z",
  mute: "M4 9h4l5-4v14l-5-4H4zM15.3 9.7l1.4-1.4L19 10.6l2.3-2.3 1.4 1.4-2.3 2.3 2.3 2.3-1.4 1.4-2.3-2.3-2.3 2.3-1.4-1.4 2.3-2.3z",
  eyeSlash: "M2.8 4.2l1.4-1.4 17 17-1.4 1.4-3.1-3.1A10.6 10.6 0 0 1 12 19c-5 0-8.7-3.4-10-7a11.8 11.8 0 0 1 3.7-4.9zM12 5c5 0 8.7 3.4 10 7a11.7 11.7 0 0 1-2.6 4.1l-3-3A4 4 0 0 0 11 8.2L8.7 5.8A10.6 10.6 0 0 1 12 5zM8.2 9.6l6.2 6.2A4 4 0 0 1 8.2 9.6z",
  lock: "M7 10V8a5 5 0 0 1 10 0v2h1.5v11h-13V10zm2 0h6V8a3 3 0 0 0-6 0z",
  // The same lock with its shackle swung open.
  unlock: "M7 10V8a5 5 0 0 1 9.8-1.4l-1.9.6A3 3 0 0 0 9 8v2h9.5v11h-13V10z",
  // A cloud over two drifting bands: fog of war.
  fog: "M6.5 13.5a3.75 3.75 0 0 1-.3-7.49 5.5 5.5 0 0 1 10.4-1.2 4.35 4.35 0 0 1 .9 8.69zM3 15.6h18v1.8H3zM5.5 19h13v1.8h-13z",
  image: "M3 5h18v14H3zM5 7v10h14V7zM6 16l4-5 3 3.5 2-2 3 3.5zM15.5 8.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3z",
  music: "M9 17.5a2.5 2.5 0 1 1-2-2.45V5l11-2v11.5a2.5 2.5 0 1 1-2-2.45V6.4L9 7.8z",
  note: "M5 3h14v18H5zM7 5v14h10V5zM9 8h6v1.5H9zM9 11.5h6V13H9zM9 15h4v1.5H9z",
  // A serifed capital T: a text label.
  label: "M4.5 4h15v4.5h-2V6.5h-4.25V18H15v2H9v-2h2.25V6.5H6.5v2h-2z",
  gear: "M10.6 4h2.8l.5 2.6a7.6 7.6 0 0 1 1.9 1.1l2.5-.9 1.4 2.4-2 1.7a7.7 7.7 0 0 1 0 2.2l2 1.7-1.4 2.4-2.5-.9a7.6 7.6 0 0 1-1.9 1.1l-.5 2.6h-2.8l-.5-2.6a7.6 7.6 0 0 1-1.9-1.1l-2.5.9-1.4-2.4 2-1.7a7.7 7.7 0 0 1 0-2.2l-2-1.7 1.4-2.4 2.5.9a7.6 7.6 0 0 1 1.9-1.1zM12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z",
  measureLine: "M4.6 17.9L17.9 4.6l1.5 1.5L6.1 19.4zM5.3 15.5a2.6 2.6 0 1 1 0 5.2 2.6 2.6 0 0 1 0-5.2zM18.7 2.3a2.6 2.6 0 1 1 0 5.2 2.6 2.6 0 0 1 0-5.2z",
  measureCircle: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zm0 2a7 7 0 1 1 0 14 7 7 0 0 1 0-14zM12 10.5a1.5 1.5 0 1 1 0 3 1.5 1.5 0 0 1 0-3z",
  measureCone: "M3 12L19.5 5.2a17.5 17.5 0 0 1 0 13.6zm3.6 0l11.4 4.4a15.5 15.5 0 0 0 0-8.8z",
  measureRect: "M4 6h16v12H4zm2 2v8h12V8z",
  // A slanted ruler; its ticks are cut out (even-odd fill).
  ruler:
    "M2.5 16.7L16.7 2.5L21.5 7.3L7.3 21.5ZM4.9 14.3L5.7 13.5L8.1 15.9L7.3 16.7ZM6.8 12.4L7.6 11.6L9.1 13.2L8.3 14.0ZM8.6 10.6L9.4 9.8L11.8 12.2L11.0 13.0ZM10.5 8.7L11.2 8.0L12.8 9.5L12.0 10.3ZM12.3 6.9L13.1 6.1L15.5 8.5L14.7 9.3Z",
  trash: "M9 3h6l1 2h4v2H4V5h4zM6 9h12l-1 12H7zm3 2v8h1.5v-8zm4.5 0v8H15v-8z",
  // A d6 showing five; the pips are holes (even-odd fill).
  dice:
    "M5.5 3h13A2.5 2.5 0 0 1 21 5.5v13a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 18.5v-13A2.5 2.5 0 0 1 5.5 3zM8 6.4a1.6 1.6 0 1 0 0 3.2 1.6 1.6 0 0 0 0-3.2zM16 6.4a1.6 1.6 0 1 0 0 3.2 1.6 1.6 0 0 0 0-3.2zM12 10.4a1.6 1.6 0 1 0 0 3.2 1.6 1.6 0 0 0 0-3.2zM8 14.4a1.6 1.6 0 1 0 0 3.2 1.6 1.6 0 0 0 0-3.2zM16 14.4a1.6 1.6 0 1 0 0 3.2 1.6 1.6 0 0 0 0-3.2z",
  // An isometric cube: 3D objects.
  cube: "M12 2.5l8.5 4.75v9.5L12 21.5l-8.5-4.75v-9.5zM6 8.3v7.3l5 2.8v-7.3zm12 0l-5 2.8v7.3l5-2.8zM7.1 6.6L12 9.3l4.9-2.7L12 3.9z",
  // A game piece (pawn): campaign tokens.
  pawn: "M12 2.5a3.6 3.6 0 1 1 0 7.2 3.6 3.6 0 0 1 0-7.2zM9.1 10.8h5.8l1.8 6.7H7.3zM5.5 18.5h13v3h-13z",
  // A camera: saving the current view.
  camera:
    "M9 4h6l1.5 2H20a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h3.5zM12 8.5a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 10.5a2 2 0 1 1 0 4 2 2 0 0 1 0-4z",
  // A viewfinder: the saved views and the start view.
  viewfinder: "M4 4h5v2H6v3H4zM15 4h5v5h-2V6h-3zM4 15h2v3h3v2H4zM18 15h2v5h-5v-2h3zM12 9.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5z",
  // Stars: the start view among the saved views (filled) and "make this the start view" (outline).
  star: "M12 3l2.41 6.28 6.72.35-5.23 4.24 1.74 6.5L12 16.7l-5.64 3.67 1.74-6.5-5.23-4.24 6.72-.35z",
  starOutline:
    "M12 3l2.41 6.28 6.72.35-5.23 4.24 1.74 6.5L12 16.7l-5.64 3.67 1.74-6.5-5.23-4.24 6.72-.35zM12 7.5l-1.24 3.24-3.46.18 2.69 2.18-.9 3.35L12 14.56l2.91 1.89-.9-3.35 2.69-2.18-3.46-.18z",
  // A pencil: rename.
  pencil: "M15.6 3.6l4.8 4.8L9.2 19.6 3.5 20.5l.9-5.7zM14.2 7.8L6.2 15.8l-.4 2.4 2.4-.4 8-8z",
  // A cross: remove (smaller than a trash can, for list rows).
  cross: "M6.3 5l5.7 5.7L17.7 5 19 6.3 13.3 12l5.7 5.7-1.3 1.3-5.7-5.7L6.3 19 5 17.7l5.7-5.7L5 6.3z",
  book: "M3 4h6.5A2.5 2.5 0 0 1 12 6a2.5 2.5 0 0 1 2.5-2H21v15h-6.5a2.5 2.5 0 0 0-2.5 2 2.5 2.5 0 0 0-2.5-2H3zM11.25 7v12h1.5V7z",
  // A curve between two anchors: path objects.
  path: "M3 16h4v4H3zM17 4h4v4h-4zM6.4 15.2C8 8.6 12.3 12.6 13.7 9.3 14.6 7.2 15.7 6 17 5.7l.4 1.5c-.9.2-1.7 1.1-2.3 2.6-2 4.8-6.4.7-7.3 5.8z",
  // A wave: a smooth path.
  pathSmooth: "M2 15.6C5.2 5.4 9.4 6.6 12.2 12c2.6 5 6.3 5.4 8.4-2.9l1.5.4c-2.5 10-8 9.5-11.2 3.3C8.4 8 5.8 8.2 3.4 16z",
  // A zigzag: a path with straight corners.
  pathCorner: "M2.4 16.6L8 8.2l5 7.2 4.6-9.4 4.2 5.4-1.2.9-2.7-3.5-4.7 9.6-5.1-7.3-4.4 6.4z",
  // Anchors with handles: edit a path's nodes.
  pathNodes: "M10 10h4v4h-4zM2 11.25h6v1.5H2zM16 11.25h6v1.5h-6zM1 10.5h3v3H1zM20 10.5h3v3h-3z",
  // A smooth node: a round anchor on its tangent.
  nodeSmooth: "M2 11.25h20v1.5H2zM12 8.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7z",
  // A corner node: a square anchor at a bend.
  nodeCorner: "M4.2 20.6L2.9 19.8 10.4 8.5h3.2l7.5 11.3-1.3.8L12.7 10h-1.4zM10 5h4v4h-4z",
  // An anchor with a minus: delete the selected node.
  nodeDelete: "M3 9h6v6H3zM12 11.25h9v1.5h-9z",
  // An arrow pointing up; the step arrows rotate it for the other directions.
  arrowUp: "M12 3.5l7.5 7.5-1.6 1.6-4.8-4.8V20.5h-2.2V7.8l-4.8 4.8L4.5 11z",
  // An arrow out of a box: a link that opens in a new tab.
  external: "M13.5 3.5h7v7h-2V6.9l-7.3 7.3-1.4-1.4 7.3-7.3h-3.6zM4 6.5h7v2H6v9.5h9.5v-5h2V20H4z",
  // A globe: the campaign world (its wiki and foes).
  globe: "M12 3a9 9 0 1 1 0 18a9 9 0 1 1 0-18zM12 4.6a7.4 7.4 0 1 0 0 14.8a7.4 7.4 0 1 0 0-14.8zM4 11.25h16v1.5H4zM12 3.5c2.2 2.3 3.4 5.3 3.4 8.5s-1.2 6.2-3.4 8.5c-2.2-2.3-3.4-5.3-3.4-8.5s1.2-6.2 3.4-8.5zM12 5.9c-1.2 1.8-1.8 3.9-1.8 6.1s.6 4.3 1.8 6.1c1.2-1.8 1.8-3.9 1.8-6.1s-.6-4.3-1.8-6.1z",
  // A chevron pointing right; turned down when what it opens is open.
  chevron: "M8.6 5.6L10 4.2l7.8 7.8-7.8 7.8-1.4-1.4 6.4-6.4z",
  // Two arrows apart along the diagonal: resize and rotate handles.
  resize: "M13 3h8v8h-2V6.4l-4.3 4.3-1.4-1.4L17.6 5H13zM3 13h2v4.6l4.3-4.3 1.4 1.4L6.4 19H11v2H3z",
  // Four tiles: every kind of object (the marquee's "all objects" mode).
  objects: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  // GM info (`gmInfoIcon`): a page of text (info), a key (clue), a person, an eye (secret), a paw
  // (creature), a warning triangle (danger) and a bookmark (a section).
  gmInfo: "M6 2.5h12a2 2 0 0 1 2 2v15a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2zm1.8 4.2v1.7h8.4V6.7zm0 3.8v1.7h8.4v-1.7zm0 3.8V16h5.6v-1.7z",
  clue: "M15 2.5a6.5 6.5 0 1 1-2.3 12.6L10.8 17H8.5v2.3H6.2v2.2H2.5v-3.7l7.4-7.4A6.5 6.5 0 0 1 15 2.5zm1.5 3.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6z",
  person: "M12 3a4.2 4.2 0 1 1 0 8.4A4.2 4.2 0 0 1 12 3zM3.8 21a8.2 8.2 0 0 1 16.4 0z",
  secret: "M12 5c5 0 8.7 3.4 10 7-1.3 3.6-5 7-10 7S3.3 15.6 2 12c1.3-3.6 5-7 10-7zm0 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8zm0 2.2a1.8 1.8 0 1 1 0 3.6 1.8 1.8 0 0 1 0-3.6z",
  creature:
    "M4.1 10a2.1 2.7 0 1 0 4.2 0a2.1 2.7 0 1 0-4.2 0zM7.9 5.8a2.1 2.8 0 1 0 4.2 0a2.1 2.8 0 1 0-4.2 0zM12.3 5.8a2.1 2.8 0 1 0 4.2 0a2.1 2.8 0 1 0-4.2 0zM16 10a2.1 2.7 0 1 0 4.2 0a2.1 2.7 0 1 0-4.2 0zM12.2 11.2c2.6 0 5.6 4.3 5.6 6.6 0 2.4-2.2 2.6-3.4 2.2-.9-.3-1.4-.6-2.2-.6s-1.3.3-2.2.6c-1.2.4-3.4.2-3.4-2.2 0-2.3 3-6.6 5.6-6.6z",
  danger: "M12 2.6l10.4 18.4H1.6zM10.9 9v6.2h2.2V9zm0 7.6V19h2.2v-2.4z",
  section: "M5.5 2.5h13v19L12 17.2l-6.5 4.3z",
  // A magnifier over lines of text: search the GM info.
  search: "M10.5 3a7.5 7.5 0 0 1 6 12l4.7 4.7-1.5 1.5-4.7-4.7A7.5 7.5 0 1 1 10.5 3zm0 2a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM8 8h5v1.5H8zm0 3h3.5v1.5H8z",
  // A map pin with a hole: place a marker.
  marker: "M12 2a7 7 0 0 1 7 7c0 4.8-5 10.2-7 12.6C10 19.2 5 13.8 5 9a7 7 0 0 1 7-7zm0 4.2a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6z",
  // A paper plane: fly the camera there.
  fly: "M21.5 2.5L2.5 10.4l7.7 3.4 3.4 7.7z",
  /** "Go to my token": a crosshair. */
  crosshair: "M12 5a7 7 0 1 1 0 14a7 7 0 1 1 0-14zm0 1.6a5.4 5.4 0 1 0 0 10.8a5.4 5.4 0 1 0 0-10.8zM12 10.4a1.6 1.6 0 1 1 0 3.2a1.6 1.6 0 1 1 0-3.2zM11.2 1.5h1.6v3.5h-1.6zM11.2 19h1.6v3.5h-1.6zM1.5 11.2h3.5v1.6H1.5zM19 11.2h3.5v1.6H19z",
};

/** Icons whose inner shapes are holes. */
const EVEN_ODD = new Set(["ruler", "dice", "camera", "starOutline", "pencil", "gmInfo", "clue", "secret", "danger", "search", "marker", "crosshair"]);

/** The icon of each GM info `data.icon` (protocol.GMINFO_ICONS). */
const GM_INFO_ICONS = /** @type {const} */ ({
  info: "gmInfo",
  clue: "clue",
  person: "person",
  secret: "secret",
  creature: "creature",
  danger: "danger",
});

/**
 * The icon of a GM info: a bookmark for a section, else its `icon`'s (an unknown one shows `gmInfo`).
 * @param {{icon?: unknown, section?: unknown} | null | undefined} data  the object's `data`
 * @returns {IconName}
 */
export function gmInfoIcon(data) {
  if (data?.section === true) return "section";
  const name = typeof data?.icon === "string" ? data.icon : "";
  return Object.hasOwn(GM_INFO_ICONS, name) ? GM_INFO_ICONS[/** @type {keyof typeof GM_INFO_ICONS} */ (name)] : "gmInfo";
}

/** @typedef {keyof typeof PATHS} IconName */

/**
 * @param {IconName} name
 * @returns {SVGSVGElement}
 */
export function icon(name) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add("table-icon");
  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute("d", PATHS[name]);
  path.setAttribute("fill", "currentColor");
  if (EVEN_ODD.has(name)) path.setAttribute("fill-rule", "evenodd");
  svg.append(path);
  return svg;
}
