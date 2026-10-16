// @ts-check

/** @typedef {import("./Camera.js").Camera} Camera */

/** As the server (consumers.PING_LIMIT / PING_WINDOW): more pings are dropped there. */
const PING_LIMIT = 3;
const PING_WINDOW_MS = 2000;
/** How long a ping (ripple or edge arrow) stays; the CSS animations fit into it. */
const PING_MS = 2600;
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
 * The colour of a user's pings: hues spread by the golden angle, so neighbouring ids differ.
 * @param {number | null} userId
 */
export function pingColor(userId) {
  const hue = Math.round(((userId || 0) * 137.508) % 360);
  return `hsl(${hue} 85% 62%)`;
}

/**
 * Pings on the table: a ripple at a world position in the pinger's colour, with their name, or
 * an arrow at the viewport edge pointing towards it while the spot is out of view. Both follow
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
   * @param {{x: number, y: number, name: string, userId: number | null}} ping
   */
  show({ x, y, name, userId }) {
    const color = pingColor(userId);
    const ripple = document.createElement("div");
    ripple.className = "table-ping";
    ripple.style.setProperty("--ping-color", color);
    ripple.innerHTML =
      '<span class="table-ping__ring"></span><span class="table-ping__ring"></span><span class="table-ping__dot"></span>';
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
