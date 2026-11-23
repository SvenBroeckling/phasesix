// @ts-check
import { addHiddenSwitch } from "./addHidden.js";
import { foeBadges, ROLES, roleName, tierMeter, TIERS } from "./foeBadges.js";
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { button, message } from "./ui.js";

/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").WorldListing} WorldListing */
/** @typedef {import("./types.js").WikiPageInfo} WikiPageInfo */
/** @typedef {import("./types.js").WorldAddRequest} WorldAddRequest */
/** @typedef {import("./types.js").WorldFoeInfo} WorldFoeInfo */
/** @typedef {import("./types.js").WorldFoeListing} WorldFoeListing */
/** @typedef {"wiki" | "foes"} WorldTab */

/** Pause after the last key before a search is sent. */
const SEARCH_DELAY_MS = 250;
/** @type {WorldTab[]} */
const TABS = ["wiki", "foes"];

/**
 * The GM's "From world" dialog, in tabs. "Wiki" searches the wiki pages of the campaign's world:
 * a page's picture becomes an image object, its text a note, hidden from the players while "Add
 * hidden" is on; the server puts it where it covers nothing and answers with it. "Foes" searches
 * the campaign's foes that are no plot foes, narrowed by role and tier if the GM likes; one
 * becomes a token at the view centre through `object.create` with `foe_id`, like a plot foe from
 * the token picker, with its own health. Each foe shows its role and tier.
 *
 * It shares the look of the adventure picker (`table-adventure-picker` classes) and the tabs of
 * the settings dialog.
 */
export class WorldPicker {
  /**
   * @param {{root: HTMLElement, sync: Sync,
   *   onCreated: (object: ObjectData) => void, onError: (message: string) => void,
   *   snapDrop?: (at: {x: number, y: number}) => {x: number, y: number}}} options  `snapDrop`:
   *   where a foe token placed at a point goes (the table's snapping)
   */
  constructor({ root, sync, onCreated, onError, snapDrop = (at) => at }) {
    this.sync = sync;
    this.snapDrop = snapDrop;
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
    /** @type {WorldFoeListing | null} */
    this.foeListing = null;
    this._foeLoads = 0;
    this._foeTimer = 0;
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
    // Pictures and notes from the wiki may stay hidden; foes are placed like plot foes.
    this.hiddenSwitch = addHiddenSwitch();
    this.panes.wiki.append(this.searchInput, this.hiddenSwitch.element, this.list);
    // Foes: the same, with foe cards.
    this.foeSearch = document.createElement("input");
    this.foeSearch.type = "search";
    this.foeSearch.className = "table-world-picker__search";
    this.foeSearch.placeholder = t("world.foeSearch");
    this.foeSearch.setAttribute("aria-label", t("world.foeSearch"));
    this.foeSearch.addEventListener("input", () => {
      window.clearTimeout(this._foeTimer);
      this._foeTimer = window.setTimeout(() => this._searchFoes(), SEARCH_DELAY_MS);
    });
    this.foeSearch.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        this._searchFoes();
      }
    });
    const filters = foeFilters(() => this._searchFoes());
    this.foeFilters = filters.element;
    this.roleSelect = filters.roleSelect;
    this.tierInputs = filters.tierInputs;
    this.foeList = document.createElement("div");
    this.foeList.className = "table-adventure-picker__list";
    this.foeList.setAttribute("aria-live", "polite");
    this.panes.foes.append(this.foeSearch, this.foeFilters, this.foeList);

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
    this.hiddenSwitch.sync();
    this._setBusy(false);
    this.select(this.tab);
    // Searched again every time: the wiki and the foes may have changed meanwhile.
    this._search();
    this._searchFoes();
  }

  close() {
    if (!this.isOpen) return;
    window.clearTimeout(this._searchTimer);
    window.clearTimeout(this._foeTimer);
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
    (tab === "wiki" ? this.searchInput : this.foeSearch).focus({ preventScroll: true });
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
      const object = await this.sync.addFromWorld({ ...this.at, ...what, hidden: this.hiddenSwitch.input.checked });
      this.close();
      this.onCreated(object);
    } catch (error) {
      this.onError(error instanceof Error ? error.message : String(error));
    } finally {
      this._setBusy(false);
    }
  }

  /** @returns {import("./types.js").FoeFilters} */
  _filterValues() {
    const tier = Number(this.tierInputs.find((input) => input.checked)?.value) || null;
    return { role: this.roleSelect.value, tier };
  }

  /** Back to every role and tier, and search again. */
  _clearFilters() {
    this.roleSelect.value = "";
    for (const input of this.tierInputs) input.checked = !input.value;
    this._searchFoes();
    this.roleSelect.focus({ preventScroll: true });
  }

  async _searchFoes() {
    window.clearTimeout(this._foeTimer);
    const load = ++this._foeLoads;
    this._foeMessage(t("tokens.loading"));
    let listing;
    try {
      listing = await this.sync.fetchWorldFoes(this.foeSearch.value.trim(), this._filterValues());
    } catch (error) {
      if (load === this._foeLoads) {
        this._foeMessage(t("world.foesError", { message: error instanceof Error ? error.message : String(error) }));
      }
      return;
    }
    if (load !== this._foeLoads) return;
    this.foeListing = listing;
    this.renderFoes();
  }

  renderFoes() {
    const foes = this.foeListing?.foes || [];
    if (!foes.length) {
      const { role, tier } = this._filterValues();
      if (role || tier) {
        this._foeMessage(t("world.foesFilterNoMatch"));
        this.foeList.append(button(t("world.clearFilters"), () => this._clearFilters(), "table-adventure-picker__text table-world-picker__clear"));
        return;
      }
      this._foeMessage(t(this.foeSearch.value.trim() ? "world.foesNoMatch" : "world.foesEmpty"));
      return;
    }
    const grid = document.createElement("div");
    grid.className = "table-adventure-picker__grid";
    for (const foe of foes) grid.append(this._foeCard(foe));
    this.foeList.replaceChildren(grid);
    if (this.foeListing?.truncated) {
      const more = document.createElement("div");
      more.className = "table-panel__muted";
      more.textContent = t("world.foesMore", { count: foes.length });
      this.foeList.append(more);
    }
  }

  /**
   * A foe: its picture (or a sigil) and "Place as token" put a token of it at the view centre.
   * @param {WorldFoeInfo} foe
   */
  _foeCard(foe) {
    const card = document.createElement("div");
    card.className = "table-adventure-picker__item";
    const label = t("world.placeFoe", { name: foe.name });
    const thumb = button("", () => this._placeFoe(foe), "table-adventure-picker__thumb");
    thumb.title = foe.name;
    thumb.setAttribute("aria-label", label);
    if (foe.image_url) {
      const img = document.createElement("img");
      img.src = foe.image_url;
      img.alt = "";
      img.loading = "lazy";
      thumb.append(img);
    } else {
      thumb.classList.add("is-empty");
      thumb.append(icon("pawn"));
    }
    const name = document.createElement("span");
    name.className = "table-adventure-picker__name";
    name.textContent = foe.name;
    name.title = foe.name;
    const meta = document.createElement("span");
    meta.className = "table-world-picker__parent";
    meta.textContent = t("world.foeMeta", { type: foe.type, health: foe.health });
    const place = button("", () => this._placeFoe(foe), "table-adventure-picker__text");
    place.setAttribute("aria-label", label);
    const text = document.createElement("span");
    text.textContent = t("world.asToken");
    place.append(icon("pawn"), text);
    card.append(thumb, name, meta);
    const badges = foeBadges(foe);
    if (badges) card.append(badges);
    card.append(place);
    return card;
  }

  /**
   * Ask the server for a token of the foe at the view centre (in the cell there when the
   * battlemap snaps); it arrives like any new object.
   * @param {WorldFoeInfo} foe
   */
  _placeFoe(foe) {
    const position = this.snapDrop({ x: Math.round(this.at.x), y: Math.round(this.at.y) });
    this.sync.create("token", { ...position, foe_id: foe.id });
    this.close();
  }

  /** @param {string} text */
  _foeMessage(text) {
    this.foeList.replaceChildren(message(text));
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
    this.list.replaceChildren(message(text));
  }
}

/**
 * The foes' filters under their search: the role as a select, the tier as a row of toggles with
 * its meter, as on the site's foe lists (portal/_card_filters.html).
 * @param {() => void} onChange  a change searches at once
 */
function foeFilters(onChange) {
  const filters = document.createElement("div");
  filters.className = "table-world-picker__filters";
  filters.setAttribute("role", "group");
  filters.setAttribute("aria-label", t("world.foeFilters"));

  const role = document.createElement("label");
  role.className = "table-world-picker__filter";
  const roleLabel = document.createElement("span");
  roleLabel.className = "table-world-picker__filter-label";
  roleLabel.textContent = t("foe.role");
  const roleSelect = document.createElement("select");
  roleSelect.className = "table-world-picker__select";
  roleSelect.append(new Option(t("foe.any"), ""));
  for (const value of ROLES) roleSelect.append(new Option(roleName(value), value));
  roleSelect.addEventListener("change", onChange);
  role.append(roleLabel, roleSelect);

  // A radio group named by its label (a fieldset's legend would not line up with "Role").
  const tier = document.createElement("div");
  tier.className = "table-world-picker__filter table-world-picker__tiers";
  tier.setAttribute("role", "radiogroup");
  tier.setAttribute("aria-labelledby", "table-world-foe-tier-label");
  const legend = document.createElement("span");
  legend.id = "table-world-foe-tier-label";
  legend.className = "table-world-picker__filter-label";
  legend.textContent = t("foe.tier");
  const segments = document.createElement("span");
  segments.className = "table-world-picker__segments";
  /** @type {HTMLInputElement[]} */
  const tierInputs = [];
  for (const value of [0, ...TIERS]) {
    const input = document.createElement("input");
    input.type = "radio";
    input.name = "table-world-foe-tier";
    input.value = value ? String(value) : "";
    input.id = `table-world-foe-tier-${value || "any"}`;
    input.className = "table-world-picker__segment-input";
    input.checked = !value;
    input.addEventListener("change", onChange);
    const label = document.createElement("label");
    label.className = "table-world-picker__segment";
    label.htmlFor = input.id;
    if (value) {
      const spoken = document.createElement("span");
      spoken.className = "table-visually-hidden";
      spoken.textContent = t("foe.tierN", { tier: value });
      const number = document.createElement("span");
      number.setAttribute("aria-hidden", "true");
      number.textContent = String(value);
      label.append(tierMeter(value), number, spoken);
    } else {
      label.textContent = t("foe.any");
    }
    tierInputs.push(input);
    segments.append(input, label);
  }
  tier.append(legend, segments);
  filters.append(role, tier);
  return { element: filters, roleSelect, tierInputs };
}
