// @ts-check
import { effectEnabled } from "./effectSettings.js";
import { userColor } from "./userColors.js";

/** @typedef {import("./Camera.js").Camera} Camera */

/** As the server (consumers.PING_LIMIT / PING_WINDOW): more pings are dropped there. */
const PING_LIMIT = 3;
const PING_WINDOW_MS = 2000;
/** How long a ping (ripple or edge arrow) stays; the CSS animations fit into it. */
export const PING_MS = 2600;
/** Distance of an edge arrow from the viewport border, in px. */
const EDGE_MARGIN = 28;

/**
 * @typedef {Object} Ping
 * @property {number} x  world coordinates
 * @property {number} y
 * @property {HTMLElement} ripple
 * @property {HTMLElement} arrow
 * @property {boolean | null} inside  where it was placed last; null before the first placement
 */

/**
 * How a user's pings look (their table preferences, `preferences.PING_STYLES`); everyone sees the
 * sender's style. Unknown names show as ripple.
 */
export const PING_STYLES = /** @type {const} */ ([
  "ripple",
  "beacon",
  "starburst",
  "crosshair",
  "heart",
  "runes",
  "splash",
  "lightning",
  "arrow",
  "flame",
  "compass",
  "portal",
  "bell",
  "eye",
  "feather",
  "anchor",
  "cannonball",
  "spyglass",
]);
/** @typedef {typeof PING_STYLES[number]} PingStyle */

/**
 * @param {unknown} style
 * @returns {PingStyle}
 */
export function readPingStyle(style) {
  return PING_STYLES.includes(/** @type {any} */ (style)) ? /** @type {PingStyle} */ (style) : "ripple";
}

/** Inline SVG shapes of the styles that need more than boxes, centred on the spot (0 0). */
const SVG = {
  heart: '<path d="M0 9C-9 3-13-2-13-6.5C-13-10.5-10-13-6.6-13C-3.8-13-1.6-11.3 0-8.8C1.6-11.3 3.8-13 6.6-13C10-13 13-10.5 13-6.5C13-2 9 3 0 9Z"/>',
  runes:
    '<circle r="30" fill="none" stroke-width="1.6"/><circle r="22" fill="none" stroke-width="1" stroke-dasharray="2 4"/>' +
    '<path fill="none" stroke-width="1.6" stroke-linejoin="round" d="M0-22L19 11H-19Z M0 22L-19-11H19Z"/>' +
    [0, 60, 120, 180, 240, 300]
      .map((angle) => `<path transform="rotate(${angle}) translate(0 -26)" fill="none" stroke-width="1.3" stroke-linecap="round" d="M-2-2.5V2.5M-2-2.5L2 0L-2 2.5"/>`)
      .join(""),
  lightning: '<path d="M4-70L-10-30H0L-8 0L10-38H0L8-70Z"/>',
  arrow: '<path d="M0 0L-9-14H-3.5V-40H3.5V-14H9Z"/>',
  flame:
    '<g transform="scale(1.5)"><path d="M0 6C-10 4-13-6-6-14C-6-8-3-7-2-9C-4-16 0-24 6-28C4-20 12-16 12-6C12 2 7 6 0 6Z"/>' +
    '<path class="table-ping__core" d="M0 5C-5 4-6-1-3-5C-2-2 0-2 1-4C1-8 3-11 5-12C4-8 7-5 7-1C7 3 4 5 0 5Z"/></g>',
  // An eight-pointed rose: each point in a lit and a shaded half, north lit brightest.
  compass:
    '<circle r="28" fill="none" stroke-width="1.6"/><circle r="21" fill="none" stroke-width="0.8" stroke-dasharray="1.5 3"/>' +
    [0, 90, 180, 270, 45, 135, 225, 315]
      .map((angle, index) => {
        const reach = index < 4 ? 31 : 17;
        const half = index < 4 ? 5.5 : 3.5;
        const lit = index === 0 ? ' class="table-ping__north"' : "";
        return (
          `<g transform="rotate(${angle})" stroke="none"><path${lit} d="M0-${reach}L${half}-${half}L0 0Z"/>` +
          `<path opacity="0.55" d="M0-${reach}L-${half}-${half}L0 0Z"/></g>`
        );
      })
      .join("") +
    '<circle r="3" class="table-ping__north" stroke="none"/>',
  // Three arms of a whirl around a dark heart, drawn as polylines.
  portalArms: [0, 120, 240]
    .map((turn) => {
      const points = Array.from({ length: 14 }, (_, step) => {
        const t = step / 13;
        const angle = ((turn + t * 200) * Math.PI) / 180;
        const radius = 30 - t * 20;
        return `${(Math.cos(angle) * radius).toFixed(1)} ${(Math.sin(angle) * radius).toFixed(1)}`;
      });
      return `<path fill="none" stroke-width="2.4" stroke-linecap="round" d="M${points.join("L")}"/>`;
    })
    .join(""),
  portalRim:
    '<circle r="31" fill="none" stroke-width="2"/><circle r="12" class="table-ping__void" stroke-width="1.5"/>',
  bell:
    '<circle cy="-47" r="2.6"/>' +
    '<path d="M-4-44C-12-42-13-30-13-22C-13-16-17-14-18-12H18C17-14 13-16 13-22C13-30 12-42 4-44Z"/>' +
    '<path class="table-ping__north" d="M-9-30C-9-36-7-39-4-40C-6-36-6-32-6-28Z"/>' +
    '<circle cy="-8" r="3.6"/>',
  // The eye's lid and lashes, and its iris apart: the iris looks around on a layer of its own.
  eye:
    '<path fill="none" stroke-width="2.6" stroke-linejoin="round" d="M-24-30C-14-44 14-44 24-30C14-16-14-16-24-30Z"/>' +
    [-16, -8, 0, 8, 16].map((x) => `<path fill="none" stroke-width="2" stroke-linecap="round" d="M${x}-${x === 0 ? 41 : 39}l${x * 0.12} -6"/>`).join(""),
  iris:
    '<g stroke="none"><circle cy="-30" r="8"/><circle cy="-30" r="3.6" class="table-ping__void"/>' +
    '<circle cx="2.4" cy="-32.6" r="1.6" class="table-ping__north"/></g>',
  feather:
    '<path stroke="none" d="M1 0C-9-8-11-27-3-46C9-33 10-12 1 0Z"/>' +
    '<path fill="none" class="table-ping__rachis" stroke-width="1.4" stroke-linecap="round" d="M1 2L-3-46"/>' +
    '<path fill="none" class="table-ping__rachis" stroke-width="0.9" d="M-1-14L-8-19M-2-24L-8-30M0-10L5-15M-1-21L5-27"/>',
  // An anchor on its chain: ring, shank, stock, curved arms with flukes; it lands on its crown.
  anchor:
    '<path fill="none" stroke-width="2.6" stroke-dasharray="4.5 2" d="M0-52V-112"/>' +
    '<circle cy="-47" r="4.6" fill="none" stroke-width="2.8"/>' +
    '<path stroke="none" d="M-2.3-42.6H2.3V-3H-2.3Z"/>' +
    '<path stroke="none" d="M-13.5-38.6H13.5A1.9 1.9 0 0 1 13.5-34.8H-13.5A1.9 1.9 0 0 1-13.5-38.6Z"/>' +
    '<path fill="none" stroke-width="4.2" stroke-linecap="round" d="M-17.5-18C-15.5-7.5-8.5-2 0-2C8.5-2 15.5-7.5 17.5-18"/>' +
    '<path stroke="none" d="M-17.5-27L-23.5-14.5L-12.5-15.8Z M17.5-27L23.5-14.5L12.5-15.8Z"/>' +
    '<path fill="none" class="table-ping__rachis" stroke-width="1" stroke-linecap="round" d="M-1-40V-8M-11-37.6H-3"/>',
  // An iron cannonball with a glint, rimmed in the pinger's colour.
  cannonball: '<circle cy="-12" r="12.5" class="table-ping__iron"/><circle cx="-4.2" cy="-16.8" r="3.4" class="table-ping__north" stroke="none"/>',
  // A brass-banded spyglass reaching in from the upper left, its lens just above the spot.
  spyglass:
    '<g transform="translate(-7 -9) rotate(-135) scale(1.5)">' +
    '<path stroke="none" d="M0-5.6H14V5.6H0Z"/>' +
    '<path stroke="none" d="M13-4.4H28V4.4H13Z" opacity="0.85"/>' +
    '<path stroke="none" d="M27-3.4H41V3.4H27Z" opacity="0.7"/>' +
    '<g class="table-ping__north" stroke="none"><path d="M-0.6-6.2H2.4V6.2H-0.6Z"/><path d="M12.4-5H15V5H12.4Z"/><path d="M26.4-4H29V4H26.4Z"/><path d="M40-3.8H43.6V3.8H40Z"/></g>' +
    '<ellipse class="table-ping__lens" rx="1.6" ry="5.2" stroke-width="0.8"/>' +
    "</g>",
  glint: '<path stroke="none" fill="#ffffff" d="M0-14C1.2-4 4-1.2 14 0C4 1.2 1.2 4 0 14C-1.2 4-4 1.2-14 0C-4-1.2-1.2-4 0-14Z" transform="translate(-7 -9)"/>',
};

/**
 * The marker of one ping at the spot: its style's parts in the pinger's colour, or with reduced
 * motion (system or the table's "reduce effects") a still ring and dot that fade.
 * @param {PingStyle} style
 * @param {string} color
 * @param {boolean} [reduced]
 */
export function pingElement(style, color, reduced = !effectEnabled("pings")) {
  const element = document.createElement("div");
  element.className = `table-ping table-ping--${reduced ? "still" : style}`;
  element.style.setProperty("--ping-color", color);
  element.innerHTML = reduced ? '<span class="table-ping__ring"></span><span class="table-ping__dot"></span>' : pingParts(style);
  return element;
}

/** @param {PingStyle} style */
function pingParts(style) {
  const dot = '<span class="table-ping__dot"></span>';
  const ring = '<span class="table-ping__ring"></span>';
  /** @param {string} shape  @param {string} [className] */
  const svg = (shape, className = "table-ping__shape") =>
    `<svg class="${className}" viewBox="-40 -80 80 120" aria-hidden="true">${shape}</svg>`;
  /**
   * A box the size of an SVG shape around SVG parts: it takes one of their motions, so that no
   * element runs two transform animations at once (the compositor can't play those; they would
   * repaint the table every frame).
   * @param {string} className  @param {string} parts
   */
  const box = (className, parts) => `<span class="table-ping__box ${className}">${parts}</span>`;
  /** @param {number} count  @param {string} className */
  const spread = (count, className) =>
    Array.from({ length: count }, (_, index) => `<span class="${className}" style="--i:${index};--n:${count}"></span>`).join("");
  switch (style) {
    case "beacon":
      return `<span class="table-ping__pillar"></span><span class="table-ping__ground"></span>${dot}`;
    case "starburst":
      return `<span class="table-ping__flash"></span>${spread(12, "table-ping__ray")}${dot}`;
    case "crosshair":
      return `<span class="table-ping__sight"></span>${spread(4, "table-ping__tick")}${dot}`;
    case "heart":
      return `${ring}${svg(SVG.heart)}${spread(3, "table-ping__float")}`;
    case "runes":
      return `${svg(SVG.runes, "table-ping__circle")}${dot}`;
    case "splash":
      return `<span class="table-ping__ground"></span>${spread(8, "table-ping__drop")}${dot}`;
    case "lightning":
      return `<span class="table-ping__flash"></span>${svg(SVG.lightning)}${ring}`;
    case "arrow":
      return `${svg(SVG.arrow)}<span class="table-ping__ground"></span>`;
    case "flame":
      return `${box("table-ping__flame", svg(SVG.flame))}${spread(5, "table-ping__ember")}`;
    case "compass":
      return `${ring}${svg(SVG.compass, "table-ping__circle")}`;
    case "portal":
      return (
        `${svg(SVG.portalRim, "table-ping__circle table-ping__portal")}` +
        `${box("table-ping__portal", svg(SVG.portalArms, "table-ping__circle table-ping__whirl"))}${spread(6, "table-ping__mote")}`
      );
    case "bell":
      return `${svg(SVG.bell)}${spread(3, "table-ping__wave")}${spread(3, "table-ping__wave table-ping__wave--left")}<span class="table-ping__ground"></span>`;
    case "eye":
      return `${box("table-ping__eye", svg(SVG.eye, "table-ping__circle") + svg(SVG.iris, "table-ping__circle table-ping__iris"))}${dot}`;
    case "feather":
      return `${svg(SVG.feather)}<span class="table-ping__ground"></span>${spread(4, "table-ping__puff")}`;
    case "anchor":
      return `${svg(SVG.anchor, "table-ping__circle table-ping__anchor")}<span class="table-ping__ground"></span>${spread(8, "table-ping__drop")}`;
    case "cannonball":
      return (
        `<span class="table-ping__shadow"></span>${svg(SVG.cannonball, "table-ping__circle table-ping__ball")}` +
        `<span class="table-ping__flash"></span><span class="table-ping__ground"></span>${spread(10, "table-ping__drop")}`
      );
    case "spyglass":
      return (
        `${box("table-ping__scope", svg(SVG.spyglass, "table-ping__circle"))}` +
        `${svg(SVG.glint, "table-ping__circle table-ping__glint")}${ring}${dot}`
      );
    default:
      return `${ring}${ring}${dot}`;
  }
}

/**
 * Pings on the table: a marker in the pinger's style and colour at a world position, with their
 * name, or an arrow at the viewport edge pointing towards it while the spot is out of view. Both follow
 * the camera; per frame only their transforms change.
 */
export class Pings {
  /**
   * @param {{overlay: HTMLElement, camera: Camera}} options
   */
  constructor({ overlay, camera }) {
    this.camera = camera;
    this.element = document.createElement("div");
    this.element.className = "table-pings";
    this.element.setAttribute("aria-hidden", "true");
    overlay.append(this.element);
    /** @type {Set<Ping>} */
    this.pings = new Set();
    /** Times of the local user's last pings, for the same throttle as the server's. */
    /** @type {number[]} */
    this._sent = [];
    camera.on("change", () => {
      if (this.pings.size) this._placeAll();
    });
  }

  /**
   * Whether the local user may ping now; counts the ping when it may.
   * @param {number} [now]
   */
  take(now = performance.now()) {
    this._sent = this._sent.filter((time) => now - time < PING_WINDOW_MS);
    if (this._sent.length >= PING_LIMIT) return false;
    this._sent.push(now);
    return true;
  }

  /**
   * @param {{x: number, y: number, name: string, userId: number | null, style?: unknown}} ping
   */
  show({ x, y, name, userId, style }) {
    const color = userColor(userId);
    const ripple = pingElement(readPingStyle(style), color);
    const arrow = document.createElement("div");
    arrow.className = "table-ping-arrow";
    arrow.style.setProperty("--ping-color", color);
    arrow.innerHTML = '<span class="table-ping-arrow__head"></span>';
    for (const element of [ripple, arrow]) {
      const label = document.createElement("span");
      label.className = "table-ping__label";
      label.textContent = name;
      element.append(label);
    }
    /** @type {Ping} */
    const ping = { x, y, ripple, arrow, inside: null };
    this.pings.add(ping);
    this.element.append(ripple, arrow);
    this._place(ping, this.camera.rect);
    window.setTimeout(() => {
      ripple.remove();
      arrow.remove();
      this.pings.delete(ping);
    }, PING_MS);
  }

  _placeAll() {
    const rect = this.camera.rect;
    for (const ping of this.pings) this._place(ping, rect);
  }

  /**
   * @param {Ping} ping
   * @param {DOMRect} rect  the viewport
   */
  _place(ping, rect) {
    const screen = this.camera.worldToScreen(ping.x, ping.y);
    const inside = screen.x >= 0 && screen.y >= 0 && screen.x <= rect.width && screen.y <= rect.height;
    if (inside !== ping.inside) {
      ping.inside = inside;
      ping.ripple.hidden = !inside;
      ping.arrow.hidden = inside;
    }
    if (inside) {
      ping.ripple.style.transform = `translate(${screen.x}px, ${screen.y}px)`;
      return;
    }
    // Where the line from the viewport centre to the ping leaves the inset viewport.
    const cx = rect.width / 2;
    const cy = rect.height / 2;
    const dx = screen.x - cx;
    const dy = screen.y - cy;
    const halfW = Math.max(cx - EDGE_MARGIN, 1);
    const halfH = Math.max(cy - EDGE_MARGIN, 1);
    const t = Math.min(halfW / Math.abs(dx || 1e-9), halfH / Math.abs(dy || 1e-9));
    const angle = Math.atan2(dy, dx);
    ping.arrow.style.transform = `translate(${cx + dx * t}px, ${cy + dy * t}px)`;
    ping.arrow.style.setProperty("--ping-angle", `${angle}rad`);
    // The label sits on the side facing the table's middle, so it stays on screen.
    ping.arrow.classList.toggle("is-right", dx > 0);
    ping.arrow.classList.toggle("is-bottom", dy > 0);
  }
}
