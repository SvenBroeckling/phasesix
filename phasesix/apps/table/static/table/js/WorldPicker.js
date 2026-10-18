// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";

/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").WorldListing} WorldListing */
/** @typedef {import("./types.js").WikiPageInfo} WikiPageInfo */
/** @typedef {import("./types.js").WorldAddRequest} WorldAddRequest */
/** @typedef {"wiki" | "foes"} WorldTab */

/** Pause after the last key before a search is sent. */
const SEARCH_DELAY_MS = 250;
/** @type {WorldTab[]} */
const TABS = ["wiki", "foes"];

/**
 * The GM's "From world" dialog, in tabs. "Wiki" searches the wiki pages of the campaign's world:
 * a page's picture becomes an image object, its text a note; the server puts it where it covers
 * nothing and answers with it. "Foes" lists the world's foes as tokens.
 *
 * It shares the look of the adventure picker (`table-adventure-picker` classes) and the tabs of
 * the settings dialog.
 */
export class WorldPicker {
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
    /** @type {WorldTab} */
    this.tab = "wiki";
    /** @type {WorldListing | null} */
    this.listing = null;
    this._busy = false;
    /** Counts searches, so an older answer never replaces a newer one. */
    this._loads = 0;
    this._searchTimer = 0;
    /** @type {HTMLElement | null} */
    this._returnFocus = null;

    this.backdrop = document.createElement("div");
    this.backdrop.className = "table-adventure-picker";
    this.backdrop.hidden = true;
    this.backdrop.addEventListener("pointerdown", (event) => {
      if (event.target === this.backdrop) this.close();
    });

    this.element = document.createElement("div");
    this.element.className = "table-panel table-adventure-picker__dialog table-world-picker";
    this.element.setAttribute("role", "dialog");
    this.element.setAttribute("aria-modal", "true");
    this.element.setAttribute("aria-label", t("world.title"));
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
    title.textContent = t("world.title");
    this.closeButton = button("×", () => this.close(), "table-adventure-picker__close");
    this.closeButton.title = t("tokens.close");
    this.closeButton.setAttribute("aria-label", t("tokens.close"));
    header.append(title, this.closeButton);

    this.tabList = document.createElement("div");
    this.tabList.className = "table-settings__tabs";
    this.tabList.setAttribute("role", "tablist");
    this.tabList.addEventListener("keydown", (event) => this._onTabKey(event));
    /** @type {Record<WorldTab, HTMLButtonElement>} */
    this.tabs = { wiki: this._tab("wiki", t("world.wiki")), foes: this._tab("foes", t("world.foes")) };
    this.tabList.append(this.tabs.wiki, this.tabs.foes);

    // Wiki: a search field over the found pages.
    this.searchInput = document.createElement("input");
    this.searchInput.type = "search";
    this.searchInput.className = "table-world-picker__search";
    this.searchInput.placeholder = t("world.search");
    this.searchInput.setAttribute("aria-label", t("world.search"));
    this.searchInput.addEventListener("input", () => this._scheduleSearch());
    this.searchInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        this._search();
      }
    });
    this.list = document.createElement("div");
    this.list.className = "table-adventure-picker__list";
    this.list.setAttribute("aria-live", "polite");
    /** @type {Record<WorldTab, HTMLElement>} */
    this.panes = { wiki: this._pane("wiki"), foes: this._pane("foes") };
    this.panes.wiki.append(this.searchInput, this.list);
    const soon = document.createElement("div");
    soon.className = "table-panel__muted";
    soon.textContent = t("world.foesSoon");
    this.panes.foes.append(soon);

    this.element.append(header, this.tabList, this.panes.wiki, this.panes.foes);
    this.backdrop.append(this.element);
    root.append(this.backdrop);
    this.select("wiki");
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
    this.select(this.tab);
    // Searched again every time: the wiki may have changed meanwhile.
    this._search();
  }

  close() {
    if (!this.isOpen) return;
    window.clearTimeout(this._searchTimer);
    this.backdrop.hidden = true;
    this._returnFocus?.focus({ preventScroll: true });
  }

  /** @param {WorldTab} tab */
  select(tab) {
    this.tab = tab;
    for (const name of TABS) {
      const selected = name === tab;
      this.tabs[name].setAttribute("aria-selected", String(selected));
      this.tabs[name].tabIndex = selected ? 0 : -1;
      this.panes[name].hidden = !selected;
    }
    if (!this.isOpen) return;
    if (tab === "wiki") this.searchInput.focus({ preventScroll: true });
    else this.tabs[tab].focus({ preventScroll: true });
  }

  /** @param {WorldTab} tab @param {string} label */
  _tab(tab, label) {
    const element = button(label, () => this.select(tab), "table-settings__tab");
    element.id = `table-world-tab-${tab}`;
    element.setAttribute("role", "tab");
    element.setAttribute("aria-controls", `table-world-${tab}`);
    return element;
  }

  /** @param {WorldTab} tab */
  _pane(tab) {
    const pane = document.createElement("div");
    pane.className = "table-settings__pane table-world-picker__pane";
    pane.id = `table-world-${tab}`;
    pane.setAttribute("role", "tabpanel");
    pane.setAttribute("aria-labelledby", `table-world-tab-${tab}`);
    return pane;
  }

  /** Arrow keys, Home and End move between the tabs. @param {KeyboardEvent} event */
  _onTabKey(event) {
    const index = TABS.indexOf(this.tab);
    const next = {
      ArrowRight: (index + 1) % TABS.length,
      ArrowLeft: (index - 1 + TABS.length) % TABS.length,
      Home: 0,
      End: TABS.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    this.select(TABS[next]);
    this.tabs[TABS[next]].focus({ preventScroll: true });
  }

  _scheduleSearch() {
    window.clearTimeout(this._searchTimer);
    this._searchTimer = window.setTimeout(() => this._search(), SEARCH_DELAY_MS);
  }

  async _search() {
    window.clearTimeout(this._searchTimer);
    const load = ++this._loads;
    this._message(t("tokens.loading"));
    let listing;
    try {
      listing = await this.sync.fetchWorld(this.searchInput.value.trim());
    } catch (error) {
      if (load === this._loads) {
        this._message(t("world.error", { message: error instanceof Error ? error.message : String(error) }));
      }
      return;
    }
    if (load !== this._loads) return;
    this.listing = listing;
    this.render();
  }

  render() {
    const listing = this.listing;
    if (!listing?.world) {
      this._message(t("world.noWorld"));
      return;
    }
    if (!listing.pages.length) {
      this._message(t(this.searchInput.value.trim() ? "world.noMatch" : "world.empty"));
      return;
    }
    const grid = document.createElement("div");
    grid.className = "table-adventure-picker__grid";
    for (const page of listing.pages) grid.append(this._card(page));
    this.list.replaceChildren(grid);
    if (listing.more) {
      const more = document.createElement("div");
      more.className = "table-panel__muted";
      more.textContent = t("world.more", { count: listing.pages.length });
      this.list.append(more);
    }
    this._setBusy(this._busy);
  }

  /**
   * A page: the picture adds an image, "Text as note" a note.
   * @param {WikiPageInfo} page
   */
  _card(page) {
    const card = document.createElement("div");
    card.className = "table-adventure-picker__item";
    if (page.image_url) {
      const add = button("", () => this._create({ page: page.id, what: "image" }), "table-adventure-picker__thumb");
      add.title = page.name;
      add.setAttribute("aria-label", t("world.addImage", { name: page.name }));
      const img = document.createElement("img");
      img.src = page.image_url;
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
    name.textContent = page.name;
    name.title = page.parent ? `${page.parent} › ${page.name}` : page.name;
    card.append(name);
    if (page.parent) {
      const parent = document.createElement("span");
      parent.className = "table-world-picker__parent";
      parent.textContent = page.parent;
      card.append(parent);
    }
    if (page.has_text) {
      const add = button("", () => this._create({ page: page.id, what: "text" }), "table-adventure-picker__text");
      add.setAttribute("aria-label", t("world.addText", { name: page.name }));
      const label = document.createElement("span");
      label.textContent = t("adventure.textAsNote");
      add.append(icon("note"), label);
      card.append(add);
    }
    return card;
  }

  /** @param {{page: number, what: "image" | "text"}} what */
  async _create(what) {
    if (this._busy) return;
    this._setBusy(true);
    try {
      const object = await this.sync.addFromWorld({ ...this.at, ...what });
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
