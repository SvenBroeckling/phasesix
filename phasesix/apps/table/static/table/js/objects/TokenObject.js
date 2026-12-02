// @ts-check
import { t } from "../i18n.js";
import { SVG_NS } from "../svg.js";
import { initials } from "../ui.js";
import { CIVIC_STARS, readBorder, readCivic, readHealth, readShape, readStatusEffects } from "./token.js";
import { applyFrame, tokenLooks } from "./tokenFrames.js";
import { TableObject } from "./TableObject.js";

/** Status effect badges shown at most; with more, the last place counts the rest ("+3"). */
const MAX_STATUS_BADGES = 4;

/**
 * A campaign character, NPC or foe: round or square image (cropped to fill) in its frame (its
 * own, or the one its player or the GM chose, see tokenFrames.js), the name below and an
 * optional health bar. A Sternlos character wears its civic score above its head: a pill of five
 * stars, as many lit as it has (all unlit when it is unrated), the same for everyone at the table.
 * A character's status effects run down its right edge as small badges. The GM may hide either
 * from players (`hide_status`, `hide_civic`): players then don't get them at all, the GM sees them
 * dimmed in a dashed outline.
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

    this.renderCivic(readCivic(data), data.hide_civic === true);
    this.renderStatus(readStatusEffects(data), data.hide_status === true);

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
   * The civic stars above the head, built the first time a token has a score and kept (hidden)
   * after: a change only toggles which stars are lit. Static, nothing animates.
   * @param {{score: number, stars: number} | null} civic
   * @param {boolean} hiddenFromPlayers  the GM's view of stars hidden from players
   */
  renderCivic(civic, hiddenFromPlayers) {
    if (!civic) {
      if (this.civic) this.civic.hidden = true;
      return;
    }
    if (!this.civic) {
      this.civic = document.createElement("div");
      this.civic.className = "table-token__civic";
      const star = "M10 1.6l2.5 5.4 5.9.7-4.4 4 1.2 5.8L10 14.6 4.8 17.5 6 11.7 1.6 7.7l5.9-.7z";
      this.civic.innerHTML =
        `<svg viewBox="0 0 ${CIVIC_STARS * 20} 20" aria-hidden="true">` +
        Array.from({ length: CIVIC_STARS }, (_, i) => `<path transform="translate(${i * 20} 0)" d="${star}"/>`).join("") +
        "</svg>";
      this.content.append(this.civic);
    }
    this.civic.hidden = false;
    this.civic.classList.toggle("is-unrated", civic.stars === 0);
    this.civic.classList.toggle("is-hidden-from-players", hiddenFromPlayers);
    const title = civic.stars
      ? t("tokens.civic", { score: civic.score, stars: civic.stars })
      : t("tokens.civicUnrated");
    this.civic.title = hiddenFromPlayers ? `${title} (${t("tokens.hiddenFromPlayers")})` : title;
    this.civic.querySelectorAll("path").forEach((path, index) => {
      path.classList.toggle("is-lit", index < civic.stars);
    });
  }

  /**
   * The status effect badges down the right edge: the effect's icon in its colour on a dark disc,
   * how often it stacks in the corner. Rebuilt only when the effects change; static.
   * @param {import("./token.js").StatusEffect[]} effects
   * @param {boolean} hiddenFromPlayers  the GM's view of badges hidden from players
   */
  renderStatus(effects, hiddenFromPlayers) {
    if (!effects.length) {
      if (this.status) this.status.hidden = true;
      return;
    }
    if (!this.status) {
      this.status = document.createElement("div");
      this.status.className = "table-token__status";
      this.content.append(this.status);
    }
    const status = this.status;
    status.hidden = false;
    status.classList.toggle("is-hidden-from-players", hiddenFromPlayers);
    const key = JSON.stringify(effects);
    if (status.dataset.key !== key) {
      status.dataset.key = key;
      const shown = effects.length > MAX_STATUS_BADGES ? effects.slice(0, MAX_STATUS_BADGES - 1) : effects;
      status.replaceChildren(
        ...shown.map((effect) => {
          const badge = document.createElement("span");
          badge.className = "table-token__status-badge";
          badge.dataset.color = effect.color;
          const icon = document.createElement("i");
          icon.className = effect.icon;
          icon.setAttribute("aria-hidden", "true");
          badge.append(icon);
          if (effect.value > 1) {
            const count = document.createElement("span");
            count.className = "table-token__status-count";
            count.textContent = String(effect.value);
            badge.append(count);
          }
          const label = effect.value > 1 ? `${effect.name}: ${effect.value}` : effect.name;
          badge.title = label;
          badge.setAttribute("role", "img");
          badge.setAttribute("aria-label", label);
          return badge;
        }),
      );
      const rest = effects.length - shown.length;
      if (rest > 0) {
        const more = document.createElement("span");
        more.className = "table-token__status-badge table-token__status-more";
        more.textContent = `+${rest}`;
        more.title = effects.slice(shown.length).map((effect) => effect.name).join(", ");
        more.setAttribute("role", "img");
        more.setAttribute("aria-label", t("tokens.statusMore", { count: rest }));
        status.append(more);
      }
    }
    status.title = hiddenFromPlayers ? t("tokens.hiddenFromPlayers") : "";
  }

  /**
   * The combat turn marker: a slowly turning ring under the token.
   * @param {boolean} active
   */
  setTurn(active) {
    this.element.classList.toggle("is-turn", active);
    if (active && !this.ring) {
      this.ring = document.createElementNS(SVG_NS, "svg");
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
// Camera.TOKEN_CAM_MIN relies on it (--token-ui-max / LABEL_MAX_SCALE).
const LABEL_MAX_SCALE = 2;
