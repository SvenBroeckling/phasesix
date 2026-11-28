// @ts-check
import { foeBadges } from "./foeBadges.js";
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { button, message } from "./ui.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").TokenSource} TokenSource */

/** Drag data type of a token source. */
const DRAG_TYPE = "application/x-phasesix-token-source";
const GROUPS = /** @type {const} */ ([
  ["character", "tokens.characters"],
  ["pet", "tokens.pets"],
  ["vehicle", "tokens.vehicles"],
  ["npc", "tokens.npcs"],
  ["plot_foe", "tokens.plotFoes"],
]);
/** A master plot's table offers its pregens as characters (`sources.player_characters`). */
const MASTER_GROUP_LABELS = /** @type {Record<string, import("./i18n.js").LabelKey>} */ ({ character: "tokens.pregens" });
/** Hints shown below a group's heading. */
const GROUP_HINTS = /** @type {Record<string, import("./i18n.js").LabelKey>} */ ({ plot_foe: "tokens.plotFoesHint" });

/**
 * GM side panel listing the campaign's characters, pets and NPCs, and the foes of the campaign
 * plot. A source dragged onto the table (or clicked: view centre) becomes a token via
 * `object.create`; the server fills in name, image, size, border and owner. Every placed plot
 * foe is a token with its own health; a plot foe's row shows its role and tier.
 */
export class TokenPicker {
  /**
   * @param {{root: HTMLElement, viewport: HTMLElement, camera: Camera, sync: Sync,
   *   onError: (message: string) => void, onShowcase?: (source: TokenSource) => void,
   *   snapDrop?: (at: {x: number, y: number}) => {x: number, y: number}, isMaster?: () => boolean}} options
   *   `snapDrop`: where a token dropped at a point goes (the table's snapping); `isMaster`: whether
   *   it is a master plot's table, whose characters are its pregens
   */
  constructor({ root, viewport, camera, sync, onError, onShowcase, snapDrop = (at) => at, isMaster = () => false }) {
    /** Shows the source's image to everyone; the button is left out without it. */
    this.onShowcase = onShowcase;
    this.snapDrop = snapDrop;
    this.isMaster = isMaster;
    this.root = root;
    this.viewport = viewport;
    this.camera = camera;
    this.sync = sync;
    this.onError = onError;
    /** @type {TokenSource[] | null} */
    this.sources = null;
    this._loading = false;

    this.element = document.createElement("aside");
    this.element.className = "table-panel table-token-picker";
    this.element.hidden = true;
    this.element.setAttribute("aria-label", t("tokens.title"));

    const header = document.createElement("div");
    header.className = "table-token-picker__header";
    const title = document.createElement("div");
    title.className = "table-panel__title";
    title.textContent = t("tokens.title");
    const reload = button("↻", () => this.load(), "table-token-picker__icon-button", t("tokens.reload"));
    const close = button("×", () => this.toggle(false), "table-token-picker__icon-button", t("tokens.close"));
    header.append(title, reload, close);

    this.search = document.createElement("input");
    this.search.type = "search";
    this.search.className = "table-token-picker__search";
    this.search.placeholder = t("tokens.search");
    this.search.setAttribute("aria-label", t("tokens.search"));
    this.search.addEventListener("input", () => this.render());

    const hint = document.createElement("div");
    hint.className = "table-panel__muted";
    hint.textContent = t("tokens.hint");

    this.list = document.createElement("div");
    this.list.className = "table-token-picker__list";

    this.element.append(header, this.search, hint, this.list);
    root.append(this.element);

    viewport.addEventListener("dragover", (event) => {
      if (!isSourceDrag(event)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
    });
    viewport.addEventListener("drop", (event) => {
      if (!isSourceDrag(event) || !event.dataTransfer) return;
      event.preventDefault();
      try {
        const source = JSON.parse(event.dataTransfer.getData(DRAG_TYPE));
        this.place(source, this.camera.screenToWorld(event.clientX, event.clientY));
      } catch {
        // not one of ours
      }
    });
  }

  get isOpen() {
    return !this.element.hidden;
  }

  /** @param {boolean} [open] */
  toggle(open = !this.isOpen) {
    this.element.hidden = !open;
    this.root.classList.toggle("has-token-picker", open);
    if (open && !this.sources && !this._loading) this.load();
    if (open) this.search.focus({ preventScroll: true });
  }

  async load() {
    this._loading = true;
    this._message(t("tokens.loading"));
    try {
      this.sources = await this.sync.fetchSources();
    } catch (error) {
      this.sources = null;
      const message = t("tokens.error", { message: error instanceof Error ? error.message : String(error) });
      this._message(message);
      this.onError(message);
      return;
    } finally {
      this._loading = false;
    }
    this.render();
  }

  render() {
    if (!this.sources) return;
    const query = this.search.value.trim().toLowerCase();
    const matching = this.sources.filter((source) => !query || source.name.toLowerCase().includes(query));
    this.list.replaceChildren();
    if (!matching.length) {
      this._message(t("tokens.empty"));
      return;
    }
    for (const [kind, label] of GROUPS) {
      const group = matching.filter((source) => source.kind === kind);
      if (!group.length) continue;
      const heading = document.createElement("div");
      heading.className = "table-token-picker__group";
      heading.textContent = t((this.isMaster() && MASTER_GROUP_LABELS[kind]) || label);
      this.list.append(heading);
      const hint = GROUP_HINTS[kind];
      if (hint) {
        const text = document.createElement("div");
        text.className = "table-panel__muted";
        text.textContent = t(hint);
        this.list.append(text);
      }
      for (const source of group) this.list.append(this._row(source));
    }
  }

  /**
   * Ask the server for a token of the source at a world position (the token's centre), in the
   * cell there when the battlemap snaps.
   * @param {{kind: string, id: number}} source
   * @param {{x: number, y: number}} at
   */
  place(source, at) {
    const id = Number(source.id);
    if (!Number.isInteger(id)) return;
    const position = this.snapDrop({ x: Math.round(at.x), y: Math.round(at.y) });
    this.sync.create("token", { ...position, ...sourceLink(source.kind, id) });
  }

  /**
   * The source's item, and next to it the showcase button.
   * @param {TokenSource} source
   */
  _row(source) {
    const item = this._item(source);
    const onShowcase = this.onShowcase;
    if (!onShowcase) return item;
    const row = document.createElement("div");
    row.className = "table-token-picker__row";
    const show = button("", () => onShowcase(source), "table-token-picker__icon-button", t("tokens.showcase", { name: source.name }));
    show.append(icon("image"));
    show.classList.add("table-token-picker__showcase");
    row.append(item, show);
    return row;
  }

  /** @param {TokenSource} source */
  _item(source) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "table-token-picker__item";
    item.draggable = true;
    item.dataset.sourceKind = source.kind;
    item.dataset.sourceId = String(source.id);

    const portrait = document.createElement("span");
    portrait.className = "table-token-picker__portrait";
    if (source.image_url) {
      const img = document.createElement("img");
      img.src = source.image_url;
      img.alt = "";
      img.loading = "lazy";
      img.draggable = false;
      portrait.append(img);
    } else {
      portrait.textContent = (source.name || "?").trim().charAt(0).toUpperCase() || "?";
    }
    const name = document.createElement("span");
    name.className = "table-token-picker__name";
    name.textContent = source.name;
    const badges = source.kind === "plot_foe" ? foeBadges(source) : null;
    if (badges) {
      const text = document.createElement("span");
      text.className = "table-token-picker__text";
      text.append(name, badges);
      item.append(portrait, text);
    } else {
      item.append(portrait, name);
    }
    if (source.health && source.health.max > 0) {
      const health = document.createElement("span");
      health.className = "table-token-picker__health";
      health.textContent = `${source.health.value}/${source.health.max}`;
      health.title = t("tokens.health", { value: source.health.value, max: source.health.max });
      item.append(health);
    }

    item.addEventListener("click", () => this.place(source, this.camera.center()));
    item.addEventListener("dragstart", (event) => {
      if (!event.dataTransfer) return;
      event.dataTransfer.effectAllowed = "copy";
      event.dataTransfer.setData(DRAG_TYPE, JSON.stringify({ kind: source.kind, id: source.id }));
      event.dataTransfer.setData("text/plain", source.name);
    });
    return item;
  }

  /** @param {string} text */
  _message(text) {
    this.list.replaceChildren(message(text));
  }
}

/** @param {DragEvent} event */
function isSourceDrag(event) {
  return !!event.dataTransfer && [...event.dataTransfer.types].includes(DRAG_TYPE);
}

/**
 * How a source is named in `object.create` and `showcase.show`.
 * @param {string} kind
 * @param {number} id
 * @returns {import("./types.js").SourceLink}
 */
export function sourceLink(kind, id) {
  if (kind === "pet") return { character_foe_id: id };
  if (kind === "vehicle") return { character_vehicle_id: id };
  if (kind === "plot_foe") return { foe_id: id };
  return { character_id: id };
}
