// @ts-check
import { t } from "../i18n.js";
import { readBorder, readHealth, readShape } from "./token.js";
import { applyFrame, tokenLooks } from "./tokenFrames.js";
import { TableObject } from "./TableObject.js";

/**
 * A campaign character, NPC or foe: round or square image (cropped to fill) in its frame (its
 * own, or the one its player or the GM chose, see tokenFrames.js), the name below and an
 * optional health bar.
 */
export class TokenObject extends TableObject {
  renderContent() {
    const content = this.content;
    content.classList.add("table-token");
    if (!this.frame) {
      this.frame = document.createElement("div");
      this.frame.className = "table-token__frame";
      this.label = document.createElement("div");
      this.label.className = "table-token__name";
      this.healthBar = document.createElement("div");
      this.healthBar.className = "table-token__health";
      this.healthFill = document.createElement("div");
      this.healthFill.className = "table-token__health-fill";
      this.healthBar.append(this.healthFill);
      content.append(this.frame, this.healthBar, this.label);
    }
    const frame = this.frame;
    const { data, url, name } = this.data;

    /** @type {HTMLImageElement | null} */
    let img = frame.querySelector("img");
    if (url) {
      frame.querySelector(".table-token__sigil")?.remove();
      if (!img) {
        img = document.createElement("img");
        img.draggable = false;
        img.decoding = "async";
        img.alt = "";
        frame.append(img);
      }
      if (img.getAttribute("src") !== url) img.src = url;
    } else {
      img?.remove();
      if (!frame.querySelector(".table-token__sigil")) {
        const sigil = document.createElement("span");
        sigil.className = "table-token__sigil";
        frame.append(sigil);
      }
      const sigil = /** @type {HTMLElement} */ (frame.querySelector(".table-token__sigil"));
      sigil.textContent = initials(name);
    }

    const border = readBorder(data);
    const shape = readShape(data);
    content.dataset.shape = shape;
    applyFrame(content, frame, tokenLooks.frameFor(this.data), shape);
    const style = content.style;
    style.setProperty("--token-color", border.color);
    style.setProperty("--token-width", `${border.width}px`);

    /** @type {HTMLElement} */ (this.label).textContent = name || "";
    /** @type {HTMLElement} */ (this.label).hidden = !name;

    const health = readHealth(data);
    const bar = /** @type {HTMLElement} */ (this.healthBar);
    bar.hidden = !health;
    if (health) {
      const ratio = health.value / health.max;
      bar.title = t("tokens.health", { value: health.value, max: health.max });
      bar.dataset.level = ratio > 0.5 ? "high" : ratio > 0.25 ? "mid" : "low";
      /** @type {HTMLElement} */ (this.healthFill).style.width = `${Math.round(ratio * 100)}%`;
    }
  }

  /**
   * The combat turn marker: a slowly turning ring under the token.
   * @param {boolean} active
   */
  setTurn(active) {
    this.element.classList.toggle("is-turn", active);
    if (active && !this.ring) {
      this.ring = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      this.ring.setAttribute("class", "table-token__turn");
      this.ring.setAttribute("viewBox", "0 0 100 100");
      this.ring.setAttribute("aria-hidden", "true");
      // A dashed outer track with three longer arcs on it, and a faint inner circle.
      this.ring.innerHTML =
        '<circle class="table-token__turn-inner" cx="50" cy="50" r="43"/>' +
        '<circle class="table-token__turn-ticks" cx="50" cy="50" r="48" pathLength="120"/>' +
        '<circle class="table-token__turn-arcs" cx="50" cy="50" r="48" pathLength="120"/>';
      this.content.prepend(this.ring);
    }
    if (this.ring) this.ring.style.display = active ? "" : "none";
  }

  /**
   * Name and health bar grow with the square root of the token size: unchanged up to the default
   * grid cell, twice as large at four cells.
   */
  applyTransform() {
    super.applyTransform();
    const size = Math.min(this.data.width, this.data.height);
    const scale = Math.min(Math.max(Math.sqrt(size / LABEL_BASE_SIZE), 1), LABEL_MAX_SCALE);
    this.element.style.setProperty("--token-scale", scale.toFixed(3));
    if (this.visualPoint) this.setVisualPosition(this.visualPoint);
  }

  /** Only the rendered position eases; data and `serializeTransform()` stay authoritative. */
  /** @param {{x: number, y: number} | null} point */
  setVisualPosition(point) {
    /** @type {{x: number, y: number} | null} */
    this.visualPoint = point ? { x: point.x, y: point.y } : null;
    const { x, y } = this.visualPoint || this.data;
    this.element.style.transform = `translate(${x}px, ${y}px) rotate(${this.data.rotation}deg)`;
  }

  /**
   * A translucent copy of the token at `point` while someone drags it; the token itself stays
   * where it is shown until the drop. Null removes the copy. The copy takes no input, has no
   * object id and is hidden from assistive technology.
   * @param {{x: number, y: number} | null} point
   */
  setGhost(point) {
    /** @type {{x: number, y: number} | null} */
    this.ghostPoint = point;
    if (!point) {
      this.ghostElement?.remove();
      /** @type {HTMLElement | null} */
      this.ghostElement = null;
      return;
    }
    if (!this.ghostElement) {
      const ghost = /** @type {HTMLElement} */ (this.element.cloneNode(true));
      delete ghost.dataset.objectId;
      for (const node of ghost.querySelectorAll("[id]")) node.removeAttribute("id");
      ghost.classList.remove("is-selected", "is-appearing", "is-vanishing", "is-stepping");
      ghost.classList.add("table-object--ghost");
      ghost.setAttribute("aria-hidden", "true");
      ghost.inert = true;
      this.element.after(ghost);
      this.ghostElement = ghost;
    }
    const style = this.ghostElement.style;
    style.width = `${this.data.width}px`;
    style.height = `${this.data.height}px`;
    style.transform = `translate(${point.x}px, ${point.y}px) rotate(${this.data.rotation}deg)`;
  }

  /** A re-render (another image, the turn ring, the layer) shows in the ghost too: it is cloned anew. */
  render() {
    super.render();
    const point = this.ghostPoint;
    if (this.ghostElement && point) {
      this.setGhost(null);
      this.setGhost(point);
    }
  }

  /** @param {boolean} [fade] */
  destroy(fade = false) {
    this.setGhost(null);
    super.destroy(fade);
  }

  get minSize() {
    return 24;
  }
}

/** World px of a default token (one grid cell), at which name and health bar have their base size. */
const LABEL_BASE_SIZE = 100;
const LABEL_MAX_SCALE = 2;

/** @param {string} name */
function initials(name) {
  const parts = (name || "?").trim().split(/\s+/).filter(Boolean);
  return parts.slice(0, 2).map((part) => part[0].toUpperCase()).join("") || "?";
}
