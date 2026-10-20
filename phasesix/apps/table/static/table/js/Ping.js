// @ts-check
import { effectsReduced } from "./DiceEffects.js";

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
};

/**
 * The marker of one ping at the spot: its style's parts in the pinger's colour, or with reduced
 * motion (system or the table's "reduce effects") a still ring and dot that fade.
 * @param {PingStyle} style
 * @param {string} color
 * @param {boolean} [reduced]
 */
export function pingElement(style, color, reduced = effectsReduced()) {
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
      return `${svg(SVG.flame)}${spread(5, "table-ping__ember")}`;
    default:
      return `${ring}${ring}${dot}`;
  }
}

/**
 * The colour of a user's pings: hues spread by the golden angle, so neighbouring ids differ.
 * @param {number | null} userId
 */
export function pingColor(userId) {
  const hue = Math.round(((userId || 0) * 137.508) % 360);
  return `hsl(${hue} 85% 62%)`;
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
    const color = pingColor(userId);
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
