// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";

/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").PlotListing} PlotListing */
/** @typedef {import("./types.js").PlotElementInfo} PlotElementInfo */
/** @typedef {import("./types.js").PlotItemInfo} PlotItemInfo */
/** @typedef {import("./types.js").PlotAddWhat} PlotAddWhat */

/**
 * The GM's "From adventure" dialog: the campaign plot's elements as a tree, each with its texts
 * (player summary, GM notes) and its locations and handouts. A picture becomes an image object,
 * a text a note (GM notes hidden from players); the server puts it where it covers nothing and
 * answers with it.
 */
export class AdventurePicker {
  /**
   * @param {{root: HTMLElement, sync: Sync,
   *   onCreated: (object: ObjectData) => void, onError: (message: string) => void}} options
   */
  constructor({ root, sync, onCreated, onError }) {
    this.sync = sync;
    this.onCreated = onCreated;
    this.onError = onError;
    /** World point the new object is centred on. */
    this.at = { x: 0, y: 0 };
    /** @type {PlotListing | null | undefined} undefined: not loaded yet */
    this.plot = undefined;
    this._busy = false;
    /** Counts `load` calls, so an older answer never replaces a newer one. */
    this._loads = 0;
    /** @type {HTMLElement | null} */
    this._returnFocus = null;

    this.backdrop = document.createElement("div");
    this.backdrop.className = "table-adventure-picker";
    this.backdrop.hidden = true;
    this.backdrop.addEventListener("pointerdown", (event) => {
      if (event.target === this.backdrop) this.close();
    });

    this.element = document.createElement("div");
    this.element.className = "table-panel table-adventure-picker__dialog";
    this.element.setAttribute("role", "dialog");
    this.element.setAttribute("aria-modal", "true");
    this.element.setAttribute("aria-label", t("adventure.title"));
    this.element.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        this.close();
      }
    });

    const header = document.createElement("div");
    header.className = "table-adventure-picker__header";
    const title = document.createElement("div");
    title.className = "table-panel__title";
    title.textContent = t("adventure.title");
    this.closeButton = button("×", () => this.close(), "table-adventure-picker__close");
    this.closeButton.title = t("tokens.close");
    this.closeButton.setAttribute("aria-label", t("tokens.close"));
    header.append(title, this.closeButton);

    this.list = document.createElement("div");
    this.list.className = "table-adventure-picker__list";

    this.element.append(header, this.list);
    this.backdrop.append(this.element);
    root.append(this.backdrop);
  }

  get isOpen() {
    return !this.backdrop.hidden;
  }

  /**
   * Open the dialog for an object centred on a world point.
   * @param {{x: number, y: number}} at
   */
  open(at) {
    this.at = { x: at.x, y: at.y };
    this._returnFocus = /** @type {HTMLElement | null} */ (document.activeElement);
    this.backdrop.hidden = false;
    this._setBusy(false);
    this.closeButton.focus({ preventScroll: true });
    // Reloaded every time: the plot may have changed in another tab.
    this.load();
  }

  close() {
    if (!this.isOpen) return;
    this.backdrop.hidden = true;
    this._returnFocus?.focus({ preventScroll: true });
  }

  async load() {
    const load = ++this._loads;
    this._message(t("tokens.loading"));
    let plot;
    try {
      plot = await this.sync.fetchPlot();
    } catch (error) {
      if (load === this._loads) {
        this._message(t("adventure.error", { message: error instanceof Error ? error.message : String(error) }));
      }
      return;
    }
    if (load !== this._loads) return;
    this.plot = plot;
    this.render();
  }

  render() {
    const plot = this.plot;
    if (!plot) {
      this._message(t("adventure.noPlot"));
      return;
    }
    const shown = elementsWithContent(plot.elements);
    if (!shown.length) {
      this._message(t("adventure.empty"));
      return;
    }
    this.list.replaceChildren();
    for (const element of shown) {
      const group = document.createElement("section");
      group.className = "table-adventure-picker__element";
      group.style.setProperty("--depth", String(Math.min(element.depth, 6)));
      const name = document.createElement("div");
      name.className = "table-adventure-picker__element-name";
      name.textContent = element.name;
      group.append(name);
      if (element.has_player_summary || element.has_gm_notes) {
        const texts = document.createElement("div");
        texts.className = "table-adventure-picker__texts";
        if (element.has_player_summary) {
          texts.append(this._textButton(t("adventure.playerSummary"), "note", element, "player_summary"));
        }
        if (element.has_gm_notes) {
          // Added hidden from the players.
          texts.append(this._textButton(t("adventure.gmNotes"), "eyeSlash", element, "gm_notes"));
        }
        group.append(texts);
      }
      if (element.locations.length) {
        group.append(this._section(t("adventure.locations"), element.locations, element, "location"));
      }
      if (element.handouts.length) {
        group.append(this._section(t("adventure.handouts"), element.handouts, element, "handout"));
      }
      this.list.append(group);
    }
    // Keep the keyboard in the dialog once the list is there.
    if (this.element.contains(document.activeElement) || document.activeElement === document.body) {
      /** @type {HTMLButtonElement | null} */ (this.list.querySelector("button"))?.focus({ preventScroll: true });
    }
  }

  /**
   * A button that adds a text as a note.
   * @param {string} label
   * @param {import("./objects/icons.js").IconName} iconName
   * @param {PlotElementInfo} element
   * @param {PlotAddWhat} what
   * @param {number} [id]
   */
  _textButton(label, iconName, element, what, id) {
    const add = button("", () => this._create({ element: element.id, what, id }), "table-adventure-picker__text");
    const text = document.createElement("span");
    text.textContent = label;
    add.append(icon(iconName), text);
    return add;
  }

  /**
   * A titled grid of locations or handouts: the picture adds an image, "Text as note" a note.
   * @param {string} label
   * @param {PlotItemInfo[]} items
   * @param {PlotElementInfo} element
   * @param {"location" | "handout"} kind
   */
  _section(label, items, element, kind) {
    const fragment = document.createDocumentFragment();
    const title = document.createElement("div");
    title.className = "table-adventure-picker__section";
    title.textContent = label;
    const grid = document.createElement("div");
    grid.className = "table-adventure-picker__grid";
    for (const item of items) {
      const card = document.createElement("div");
      card.className = "table-adventure-picker__item";
      if (item.image_url) {
        const add = button("", () => this._create({ element: element.id, what: kind, id: item.id }), "table-adventure-picker__thumb");
        add.title = item.name;
        add.setAttribute("aria-label", item.name);
        const img = document.createElement("img");
        img.src = item.image_url;
        img.alt = "";
        img.loading = "lazy";
        add.append(img);
        card.append(add);
      } else {
        const placeholder = document.createElement("span");
        placeholder.className = "table-adventure-picker__thumb is-empty";
        placeholder.append(icon("note"));
        card.append(placeholder);
      }
      const name = document.createElement("span");
      name.className = "table-adventure-picker__name";
      name.textContent = item.name;
      name.title = item.name;
      card.append(name);
      if (item.has_text) {
        card.append(this._textButton(t("adventure.textAsNote"), "note", element, kind === "location" ? "location_text" : "handout_text", item.id));
      }
      grid.append(card);
    }
    fragment.append(title, grid);
    return fragment;
  }

  /** @param {{element: number, what: PlotAddWhat, id?: number}} what */
  async _create(what) {
    if (this._busy) return;
    this._setBusy(true);
    try {
      const object = await this.sync.addFromPlot({ ...this.at, ...what });
      this.close();
      this.onCreated(object);
    } catch (error) {
      this.onError(error instanceof Error ? error.message : String(error));
    } finally {
      this._setBusy(false);
    }
  }

  /** @param {boolean} busy */
  _setBusy(busy) {
    this._busy = busy;
    this.element.classList.toggle("is-busy", busy);
    for (const control of this.list.querySelectorAll("button")) {
      /** @type {HTMLButtonElement} */ (control).disabled = busy;
    }
  }

  /** @param {string} text */
  _message(text) {
    const message = document.createElement("div");
    message.className = "table-panel__muted";
    message.textContent = text;
    this.list.replaceChildren(message);
  }
}

/**
 * The elements worth listing: those with something to add, and their ancestors so the tree
 * reads right.
 * @param {PlotElementInfo[]} elements  in tree order
 * @returns {PlotElementInfo[]}
 */
export function elementsWithContent(elements) {
  /** @type {Set<PlotElementInfo>} */
  const keep = new Set();
  /** @type {PlotElementInfo[]} ancestors of the current element, outermost first */
  const path = [];
  for (const element of elements) {
    while (path.length && path[path.length - 1].depth >= element.depth) path.pop();
    if (element.has_player_summary || element.has_gm_notes || element.locations.length || element.handouts.length) {
      for (const ancestor of path) keep.add(ancestor);
      keep.add(element);
    }
    path.push(element);
  }
  return elements.filter((element) => keep.has(element));
}

/**
 * @param {string} label
 * @param {() => void} onClick
 * @param {string} className
 */
function button(label, onClick, className) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = className;
  element.textContent = label;
  element.addEventListener("click", onClick);
  return element;
}
