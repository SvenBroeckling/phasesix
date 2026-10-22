// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { PresenceDots } from "./PresenceDots.js";

/** @typedef {import("./types.js").SyncStatus} SyncStatus */

const TOAST_MS = 4000;
/** Radius of the health ring round the "my character" portrait (SVG units, 48 × 48 box). */
const RING_RADIUS = 22;

/**
 * What the "my character" badge shows: the character's name, portrait (its token's image, else
 * its own) and health (from its token on the table, when there is one).
 * @typedef {{name: string, image: string | null, health: {value: number, max: number} | null}} CharacterLook
 */

/**
 * The minimal chrome on top of the table: connection status, who else is at the table, zoom
 * controls and short notifications. The top centre belongs to the combat tracker; a player's own character sits
 * in the top left corner as a portrait badge, below the link back to the campaign.
 */
export class Hud {
  /**
   * @param {HTMLElement} root
   * @param {{onZoomIn: () => void, onZoomOut: () => void, onFit: () => void,
   *   onToggleSnap: () => void, onEnableSound: () => void, onToggleCharacter: () => void,
   *   onToggleRuler: () => void, onSaveView: () => void, onStartView: () => void}} actions
   */
  constructor(root, actions) {
    this.element = document.createElement("div");
    this.element.className = "table-hud";

    const bar = document.createElement("div");
    bar.className = "table-hud__bar";
    this.status = document.createElement("span");
    this.status.className = "table-hud__status";
    this.status.setAttribute("role", "status");
    /** Who is at the table, as coloured dots next to the status (PresenceDots). */
    this.presence = new PresenceDots(root);
    this.zoom = document.createElement("button");
    this.zoom.type = "button";
    this.zoom.className = "table-hud__zoom";
    this.zoom.title = `${t("zoom.fit")}\n${t("pan.hint")}`;
    this.zoom.addEventListener("click", actions.onFit);
    /** The ruler tool (key M): an icon only, like the snap toggle next to it. */
    this.ruler = document.createElement("button");
    this.ruler.type = "button";
    this.ruler.className = "table-hud__ruler";
    this.ruler.title = t("ruler.title");
    this.ruler.setAttribute("aria-label", t("ruler.tool"));
    this.ruler.setAttribute("aria-pressed", "false");
    this.ruler.append(icon("ruler"));
    this.ruler.addEventListener("click", actions.onToggleRuler);
    this.snap = button("#", t("snap.toggle"), actions.onToggleSnap);
    this.snap.classList.add("table-hud__snap");
    this.snap.setAttribute("aria-pressed", "false");
    /** The GM's camera: saves the current view as the table's start view. */
    this.saveView = iconButton("camera", t("startView.save"), actions.onSaveView);
    this.saveView.classList.add("table-hud__save-view");
    this.saveView.hidden = true;
    /** Back to the start view, shown while the table has one. */
    this.startView = iconButton("viewfinder", t("startView.go"), actions.onStartView);
    this.startView.classList.add("table-hud__start-view");
    this.startView.hidden = true;
    /**
     * A player's "my character" badge, like a game's player frame: portrait with a health ring,
     * name and health; it opens their sheet in the character panel.
     */
    this.character = document.createElement("button");
    this.character.type = "button";
    this.character.className = "table-character-badge";
    this.character.title = t("character.mineTitle");
    this.character.setAttribute("aria-pressed", "false");
    this.character.hidden = true;
    this.character.addEventListener("click", actions.onToggleCharacter);
    const portrait = document.createElement("span");
    portrait.className = "table-character-badge__portrait";
    this.characterImage = document.createElement("img");
    this.characterImage.alt = "";
    this.characterImage.decoding = "async";
    this.characterImage.draggable = false;
    this.characterSigil = document.createElement("span");
    this.characterSigil.className = "table-character-badge__sigil";
    const ring = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    ring.setAttribute("class", "table-character-badge__ring");
    ring.setAttribute("viewBox", "0 0 48 48");
    ring.setAttribute("aria-hidden", "true");
    ring.innerHTML =
      `<circle class="table-character-badge__track" cx="24" cy="24" r="${RING_RADIUS}"/>` +
      `<circle class="table-character-badge__fill" cx="24" cy="24" r="${RING_RADIUS}" pathLength="100"/>`;
    this.characterRing = ring;
    portrait.append(this.characterImage, this.characterSigil, ring);
    const text = document.createElement("span");
    text.className = "table-character-badge__text";
    this.characterName = document.createElement("span");
    this.characterName.className = "table-character-badge__name";
    this.characterHealth = document.createElement("span");
    this.characterHealth.className = "table-character-badge__health";
    text.append(this.characterName, this.characterHealth);
    this.character.append(portrait, text);
    this.setCharacterLook({ name: t("character.mine"), image: null, health: null });
    /** Opens the settings dialog (wired by SettingsDialog): dice for everyone, the table for the GM. */
    this.settings = document.createElement("button");
    this.settings.type = "button";
    this.settings.className = "table-hud__settings";
    const label = document.createElement("span");
    label.textContent = t("settings.open");
    this.settings.append(icon("gear"), label);
    this.settings.title = t("settings.title");
    this.settings.hidden = true;
    /** Opens the GM's "Add" menu (wired by AddMenu). */
    this.add = document.createElement("button");
    this.add.type = "button";
    this.add.className = "table-hud__add";
    this.add.textContent = t("add.open");
    this.add.title = t("add.title");
    this.add.hidden = true;
    /** Shown to viewers, who see the table but change nothing. */
    this.viewOnly = document.createElement("span");
    this.viewOnly.className = "table-hud__view-only";
    this.viewOnly.textContent = t("viewer.badge");
    this.viewOnly.title = t("viewer.badgeTitle");
    this.viewOnly.hidden = true;
    bar.append(
      this.viewOnly,
      this.status,
      this.presence.button,
      this.add,
      this.settings,
      this.ruler,
      this.snap,
      this.saveView,
      this.startView,
      button("−", t("zoom.out"), actions.onZoomOut),
      this.zoom,
      button("+", t("zoom.in"), actions.onZoomIn),
    );

    this.soundHint = document.createElement("button");
    this.soundHint.type = "button";
    this.soundHint.className = "table-hud__sound";
    this.soundHint.textContent = t("sound.enable");
    this.soundHint.hidden = true;
    this.soundHint.addEventListener("click", actions.onEnableSound);

    this.toasts = document.createElement("div");
    this.toasts.className = "table-hud__toasts";
    this.toasts.setAttribute("aria-live", "polite");

    this.element.append(this.character, this.soundHint, bar, this.toasts);
    root.append(this.element);
  }

  /** @param {SyncStatus} status */
  setStatus(status) {
    this.status.dataset.status = status;
    this.status.textContent = t(`status.${status}`);
  }

  /** @param {boolean} visible */
  setViewOnly(visible) {
    this.viewOnly.hidden = !visible;
  }

  /** @param {boolean} active */
  setRuler(active) {
    this.ruler.setAttribute("aria-pressed", String(active));
    this.ruler.classList.toggle("is-active", active);
  }

  /** @param {boolean} enabled */
  setSnap(enabled) {
    this.snap.setAttribute("aria-pressed", String(enabled));
    this.snap.classList.toggle("is-active", enabled);
  }

  /**
   * @param {boolean} visible  the user has a character of their own in the campaign
   * @param {boolean} active  the character panel shows that character
   */
  setCharacter(visible, active) {
    this.character.hidden = !visible;
    this.character.classList.toggle("is-active", active);
    this.character.setAttribute("aria-pressed", String(active));
  }

  /** @param {CharacterLook} look */
  setCharacterLook({ name, image, health }) {
    this.character.setAttribute("aria-label", `${t("character.mine")}: ${name}`);
    this.characterName.textContent = name;
    if (image) {
      if (this.characterImage.getAttribute("src") !== image) this.characterImage.src = image;
    } else {
      this.characterImage.removeAttribute("src");
    }
    this.characterImage.hidden = !image;
    this.characterSigil.hidden = !!image;
    this.characterSigil.textContent = initials(name);
    this.characterRing.classList.toggle("is-empty", !health);
    this.characterHealth.hidden = !health;
    if (health) {
      const ratio = health.value / health.max;
      this.characterHealth.textContent = t("tokens.health", { value: health.value, max: health.max });
      this.character.dataset.level = ratio > 0.5 ? "high" : ratio > 0.25 ? "mid" : "low";
      this.character.style.setProperty("--health", String(Math.round(ratio * 100)));
    } else {
      delete this.character.dataset.level;
    }
  }

  /** @param {boolean} visible  only those who may upload add objects */
  setAdd(visible) {
    this.add.hidden = !visible;
  }

  /**
   * @param {boolean} canSave  the GM may save the view as the start view
   * @param {boolean} hasStart  the table has a start view to go to
   */
  setStartView(canSave, hasStart) {
    this.saveView.hidden = !canSave;
    this.startView.hidden = !hasStart;
  }

  /** A short shutter flash on the camera button: the view was saved. */
  flashSaveView() {
    this.saveView.classList.remove("is-flashing");
    // Restart the animation when saving twice in a row.
    void this.saveView.offsetWidth;
    this.saveView.classList.add("is-flashing");
  }

  /** @param {boolean} visible */
  setSoundHint(visible) {
    this.soundHint.hidden = !visible;
  }

  /** @param {number} scale */
  setZoom(scale) {
    // Called every camera frame: only touch the DOM when the shown value changes.
    const text = `${Math.round(scale * 100)}%`;
    if (this.zoom.textContent !== text) this.zoom.textContent = text;
  }

  /**
   * @param {string} message
   * @param {"info" | "error"} [level]
   * @param {boolean} [sticky]  stays until the returned function is called
   * @returns {() => void} removes the toast
   */
  notify(message, level = "info", sticky = false) {
    const toast = document.createElement("div");
    toast.className = `table-toast table-toast--${level}`;
    toast.textContent = message;
    this.toasts.append(toast);
    const remove = () => toast.remove();
    if (!sticky) window.setTimeout(remove, TOAST_MS);
    return remove;
  }
}

/**
 * @param {string} label
 * @param {string} title
 * @param {() => void} onClick
 */
function button(label, title, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = label;
  element.title = title;
  element.setAttribute("aria-label", title);
  element.addEventListener("click", onClick);
  return element;
}

/**
 * An icon-only HUD button.
 * @param {import("./objects/icons.js").IconName} name
 * @param {string} title
 * @param {() => void} onClick
 */
function iconButton(name, title, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = "table-hud__icon";
  element.title = title;
  element.setAttribute("aria-label", title);
  element.append(icon(name));
  element.addEventListener("click", onClick);
  return element;
}

/**
 * The portrait's stand-in without an image: up to two initials.
 * @param {string} name
 */
function initials(name) {
  const parts = (name || "?").trim().split(/\s+/).filter(Boolean);
  return parts.slice(0, 2).map((part) => part[0].toUpperCase()).join("") || "?";
}
