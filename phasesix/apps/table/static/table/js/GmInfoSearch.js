// @ts-check
import { t } from "./i18n.js";
import * as icons from "./objects/icons.js";
import { contains } from "./objects/grid.js";

/** @typedef {import("./types.js").ObjectData} ObjectData */

const GMINFO_KIND = "gminfo";
/** The "show on the table" switch, per browser and table. */
const SHOWN_KEY = "table-gminfo-shown:";
/** Text around the first text hit in a result's snippet (characters before it, and in all). */
const SNIPPET_BEFORE = 50;
const SNIPPET_LENGTH = 170;

/**
 * Stand-ins for the GM info icons until GI2 adds them to `icons.js` (with `gmInfoIcon`); the
 * paths are the GI0 mockup's. Remove once GI2 is merged.
 * @type {Record<string, string>}
 */
const STUB_PATHS = {
  search:
    "M10.5 3a7.5 7.5 0 0 1 6 12l4.7 4.7-1.5 1.5-4.7-4.7A7.5 7.5 0 1 1 10.5 3zm0 2a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM8 8h5v1.5H8zm0 3h3.5v1.5H8z",
  fly: "M21.5 2.5L2.5 10.4l7.7 3.4 3.4 7.7z",
};

/**
 * What the palette needs from the table.
 * @typedef {Object} GmInfoSearchActions
 * @property {() => ObjectData[]} objects  everything on the table, for the GM info and the maps
 * @property {() => {x: number, y: number, width: number, height: number}} viewRect  the world
 *   rectangle in view ("In view")
 * @property {(id: string) => void} focus  fly to a GM info and open its card
 * @property {(shown: boolean) => void} setShown  show or hide the pins on the table
 * @property {() => string | number | null | undefined} tableId  for the remembered switch
 */

/**
 * One GM info as the palette lists it.
 * @typedef {Object} Entry
 * @property {string} id
 * @property {string} title
 * @property {string} text  the rendered text as plain text
 * @property {string} icon  `data.icon`
 * @property {boolean} section
 * @property {{x: number, y: number}} anchor  the pin's centre
 * @property {string | null} mapId  the map under the anchor
 * @property {string} mapName
 * @property {number} mapOrder  the map's place, bottom to top (Infinity: none)
 * @property {number} order  table order (bottom to top)
 */

/**
 * The GM's search over every GM info of the table (Ctrl/⌘+K or the HUD button): a palette at
 * the top centre with the query, the "Whole table" / "In view" filters and the "Show on the
 * table" switch. Results are grouped by the map under their anchor; title hits come before text
 * hits, accents and case are ignored. Up/Down choose, Enter flies there and opens the card,
 * Escape closes. Everything is client side: the GM's state holds every GM info.
 *
 * ARIA: the input is a combobox controlling a listbox of groups (one per map) of options, with
 * `aria-activedescendant` on the input.
 */
export class GmInfoSearch {
  /**
   * @param {HTMLElement} root  element the palette is positioned in
   * @param {HTMLButtonElement} button  the HUD button that opens it
   * @param {GmInfoSearchActions} actions
   */
  constructor(root, button, actions) {
    this.root = root;
    this.button = button;
    this.actions = actions;
    /** Only the GM has GM info; off, the palette never opens. */
    this.enabled = false;
    /** @type {"all" | "view"} */
    this.scope = "all";
    /** @type {string | null} the active result's id */
    this.activeId = null;
    /** @type {string[]} the listed results' ids, in order */
    this._ids = [];
    /** @type {Map<string, {html: string, text: string}>} plain text by object, while its html is the same */
    this._plain = new Map();
    this._frame = 0;
    /** @type {Element | null} focused before opening; focus returns there on Escape */
    this._returnFocus = null;
    this._shown = true;

    this.element = document.createElement("div");
    this.element.className = "table-menu gi-search";
    this.element.id = "table-gminfo-search";
    this.element.setAttribute("role", "dialog");
    this.element.setAttribute("aria-label", t("gmSearch.title"));
    this.element.hidden = true;
    this.element.addEventListener("contextmenu", (event) => event.preventDefault());
    // The table's own shortcuts (Delete, M, WASD, ...) never see keys typed in here.
    this.element.addEventListener("keydown", (event) => {
      this._key(event);
      event.stopPropagation();
    });

    const field = document.createElement("div");
    field.className = "gi-search__field";
    this.input = document.createElement("input");
    this.input.type = "search";
    this.input.className = "gi-search__input";
    this.input.placeholder = t("gmSearch.placeholder");
    this.input.autocomplete = "off";
    this.input.spellcheck = false;
    this.input.enterKeyHint = "go";
    this.input.setAttribute("role", "combobox");
    this.input.setAttribute("aria-label", t("gmSearch.title"));
    this.input.setAttribute("aria-autocomplete", "list");
    this.input.setAttribute("aria-expanded", "true");
    this.input.setAttribute("aria-controls", "table-gminfo-results");
    this.input.addEventListener("input", () => {
      this.activeId = null;
      this._render();
    });
    const shortcut = document.createElement("kbd");
    shortcut.className = "gi-search__kbd";
    shortcut.textContent = shortcutLabel();
    shortcut.setAttribute("aria-hidden", "true");
    field.append(searchIcon("search"), this.input, shortcut);

    const filters = document.createElement("div");
    filters.className = "gi-search__filters";
    const chips = document.createElement("div");
    chips.className = "gi-search__chips";
    chips.setAttribute("role", "group");
    chips.setAttribute("aria-label", t("gmSearch.scope"));
    this.allChip = this._chip("all", t("gmSearch.all"));
    this.viewChip = this._chip("view", t("gmSearch.inView"));
    chips.append(this.allChip.button, this.viewChip.button);
    const toggle = document.createElement("label");
    toggle.className = "gi-search__switch";
    this.shownBox = document.createElement("input");
    this.shownBox.type = "checkbox";
    this.shownBox.checked = true;
    this.shownBox.addEventListener("change", () => this.setShown(this.shownBox.checked, true));
    const toggleText = document.createElement("span");
    toggleText.textContent = t("gmSearch.shown");
    toggle.append(this.shownBox, toggleText);
    filters.append(chips, toggle);

    this.results = document.createElement("ul");
    this.results.className = "gi-search__results";
    this.results.id = "table-gminfo-results";
    this.results.setAttribute("role", "listbox");
    this.results.setAttribute("aria-label", t("gmSearch.results"));
    // A press on a result must not take the focus from the input.
    this.results.addEventListener("pointerdown", (event) => event.preventDefault());
    this.results.addEventListener("click", (event) => {
      const option = /** @type {Element} */ (event.target).closest?.("[data-id]");
      if (option instanceof HTMLElement && option.dataset.id) this._go(option.dataset.id);
    });
    this.results.addEventListener("pointermove", (event) => {
      const option = /** @type {Element} */ (event.target).closest?.("[data-id]");
      if (option instanceof HTMLElement && option.dataset.id && option.dataset.id !== this.activeId) {
        this._setActive(option.dataset.id, false);
      }
    });
    this.empty = document.createElement("p");
    this.empty.className = "gi-search__empty";
    this.empty.hidden = true;

    this.foot = document.createElement("div");
    this.foot.className = "gi-search__foot";
    this.count = document.createElement("span");
    this.count.setAttribute("aria-live", "polite");
    this.foot.append(
      this.count,
      keyHint(["↑", "↓"], t("gmSearch.keySelect")),
      keyHint(["Enter"], t("gmSearch.keyOpen")),
      keyHint(["Esc"], t("gmSearch.keyClose")),
    );

    this.element.append(field, filters, this.results, this.empty, this.foot);
    root.append(this.element);

    // The button's look is the search's (its icon comes with GI2's icons).
    button.replaceChildren(searchIcon("search"));
    button.title = `${t("gmSearch.title")} (${shortcutLabel()})`;
    button.setAttribute("aria-haspopup", "dialog");
    button.setAttribute("aria-controls", this.element.id);
    button.setAttribute("aria-expanded", "false");

    this._onOutside = (/** @type {Event} */ event) => {
      const target = /** @type {Node} */ (event.target);
      if (!this.element.contains(target) && !this.button.contains(target)) this.close();
    };
  }

  get isOpen() {
    return !this.element.hidden;
  }

  /** @param {boolean} enabled  the user is the table's GM */
  setEnabled(enabled) {
    this.enabled = enabled;
    if (!enabled) this.close();
  }

  /**
   * Show or hide the pins on the table; the choice is remembered per browser and table.
   * @param {boolean} shown
   * @param {boolean} [remember]
   */
  setShown(shown, remember = false) {
    this._shown = shown;
    this.shownBox.checked = shown;
    this.actions.setShown(shown);
    if (!remember) return;
    try {
      if (shown) window.localStorage.removeItem(this._shownKey());
      else window.localStorage.setItem(this._shownKey(), "0");
    } catch {
      // Private mode or blocked storage: the switch still works for this page.
    }
  }

  /** Apply the remembered "show on the table" switch (on the table's state). */
  restoreShown() {
    let shown = true;
    try {
      shown = window.localStorage.getItem(this._shownKey()) !== "0";
    } catch {
      // Nothing remembered.
    }
    if (shown !== this._shown) this.setShown(shown);
  }

  _shownKey() {
    return `${SHOWN_KEY}${this.actions.tableId() ?? window.location.pathname}`;
  }

  toggle() {
    if (this.isOpen) this.close(true);
    else this.open();
  }

  open() {
    if (!this.enabled) return;
    if (this.isOpen) {
      this.input.focus({ preventScroll: true });
      this.input.select();
      return;
    }
    const active = document.activeElement;
    this._returnFocus = active && active !== document.body && !this.element.contains(active) ? active : null;
    this.activeId = null;
    this.element.hidden = false;
    this.button.setAttribute("aria-expanded", "true");
    this.button.classList.add("is-active");
    this._render();
    this.input.focus({ preventScroll: true });
    this.input.select();
    window.addEventListener("pointerdown", this._onOutside, true);
  }

  /** @param {boolean} [returnFocus]  move focus back to where it was (or the HUD button) */
  close(returnFocus = false) {
    if (!this.isOpen) return;
    this.element.hidden = true;
    this.button.setAttribute("aria-expanded", "false");
    this.button.classList.remove("is-active");
    this.input.removeAttribute("aria-activedescendant");
    window.removeEventListener("pointerdown", this._onOutside, true);
    cancelAnimationFrame(this._frame);
    if (returnFocus) {
      const target = this._returnFocus instanceof HTMLElement && this._returnFocus.isConnected ? this._returnFocus : this.button;
      if (!target.hidden) target.focus({ preventScroll: true });
    }
    this._returnFocus = null;
  }

  /** The table changed (objects added, changed, removed, or the camera settled): redraw once per frame. */
  refresh() {
    if (!this.isOpen) return;
    cancelAnimationFrame(this._frame);
    this._frame = requestAnimationFrame(() => this._render());
  }

  // ---- Data ----

  /** @returns {Entry[]} every GM info on the table, bottom to top */
  entries() {
    const objects = this.actions.objects();
    const maps = objects.filter((object) => object.layer === "map" && (object.kind === "map" || object.kind === "image"));
    /** @type {Entry[]} */
    const entries = [];
    const seen = new Set();
    objects.forEach((object, order) => {
      if (object.kind !== GMINFO_KIND) return;
      seen.add(object.id);
      const anchor = { x: object.x + object.width / 2, y: object.y + object.height / 2 };
      const map = mapAt(maps, anchor.x, anchor.y);
      const data = object.data || {};
      entries.push({
        id: object.id,
        title: (object.name || "").trim() || t("gmSearch.untitled"),
        text: this._plainText(object),
        icon: typeof data.icon === "string" ? data.icon : "info",
        section: data.section === true,
        anchor,
        mapId: map?.id ?? null,
        mapName: map ? (map.name || "").trim() || t("gmSearch.unnamedMap") : t("gmSearch.onTable"),
        mapOrder: map ? maps.indexOf(map) : Infinity,
        order,
      });
    });
    for (const id of this._plain.keys()) if (!seen.has(id)) this._plain.delete(id);
    return entries;
  }

  /** @param {ObjectData} object */
  _plainText(object) {
    const html = typeof object.html === "string" ? object.html : "";
    const cached = this._plain.get(object.id);
    if (cached && cached.html === html) return cached.text;
    let text;
    if (html) {
      // A template's content is never rendered: no image loads, no script runs.
      const template = document.createElement("template");
      template.innerHTML = html.replace(/<\/(p|li|h[1-6]|blockquote|tr|div)>|<br\s*\/?>/gi, "$& ");
      text = template.content.textContent || "";
    } else {
      text = typeof object.data?.text === "string" ? object.data.text : "";
    }
    text = text.replace(/\s+/g, " ").trim();
    this._plain.set(object.id, { html, text });
    return text;
  }

  // ---- Rendering ----

  _render() {
    const all = this.entries();
    const view = this.actions.viewRect();
    const inView = all.filter((entry) => contains({ ...view, rotation: 0 }, entry.anchor.x, entry.anchor.y));
    this.allChip.count.textContent = String(all.length);
    this.viewChip.count.textContent = String(inView.length);
    for (const chip of [this.allChip, this.viewChip]) {
      const active = chip.scope === this.scope;
      chip.button.classList.toggle("is-active", active);
      chip.button.setAttribute("aria-pressed", String(active));
    }
    const pool = this.scope === "view" ? inView : all;
    const groups = search(pool, this.input.value);

    let index = 0;
    this._ids = [];
    this.results.replaceChildren(
      ...groups.map((group) => {
        const item = document.createElement("li");
        item.setAttribute("role", "presentation");
        const head = document.createElement("div");
        head.className = "gi-search__group";
        head.id = `table-gminfo-group-${index}`;
        head.setAttribute("role", "presentation");
        head.textContent = group.name;
        const list = document.createElement("ul");
        list.setAttribute("role", "group");
        list.setAttribute("aria-labelledby", head.id);
        list.append(
          ...group.hits.map((hit) => {
            this._ids.push(hit.entry.id);
            return resultRow(hit, index++);
          }),
        );
        item.append(head, list);
        return item;
      }),
    );
    const total = pool.length;
    this.results.hidden = !this._ids.length;
    this.empty.hidden = !!this._ids.length;
    this.empty.textContent = !total
      ? t(this.scope === "view" && all.length ? "gmSearch.noneInView" : "gmSearch.empty")
      : t("gmSearch.noMatch");
    this.count.textContent = t("gmSearch.count", { count: this._ids.length, total });
    if (!this.activeId || !this._ids.includes(this.activeId)) this.activeId = this._ids[0] ?? null;
    this._setActive(this.activeId, false);
  }

  /**
   * @param {"all" | "view"} scope
   * @param {string} label
   */
  _chip(scope, label) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "gi-search__chip";
    button.textContent = label;
    const count = document.createElement("span");
    count.className = "gi-search__chip-count";
    button.append(count);
    button.addEventListener("click", () => {
      this.scope = scope;
      this._render();
      this.input.focus({ preventScroll: true });
    });
    return { scope, button, count };
  }

  /**
   * @param {string | null} id
   * @param {boolean} scroll  bring it into view (keyboard)
   */
  _setActive(id, scroll) {
    this.activeId = id;
    let active = null;
    for (const option of this.results.querySelectorAll("[role='option']")) {
      const on = option instanceof HTMLElement && option.dataset.id === id;
      option.classList.toggle("is-active", on);
      option.setAttribute("aria-selected", String(on));
      if (on) active = option;
    }
    if (active) this.input.setAttribute("aria-activedescendant", active.id);
    else this.input.removeAttribute("aria-activedescendant");
    if (active && scroll) active.scrollIntoView({ block: "nearest" });
  }

  // ---- Keys ----

  /** @param {KeyboardEvent} event */
  _key(event) {
    if (event.isComposing) return;
    if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "k") {
      event.preventDefault();
      this.close(true);
      return;
    }
    switch (event.key) {
      case "ArrowDown":
      case "ArrowUp": {
        event.preventDefault();
        if (!this._ids.length) return;
        const at = this.activeId ? this._ids.indexOf(this.activeId) : -1;
        const step = event.key === "ArrowDown" ? 1 : -1;
        const next = (at + step + this._ids.length) % this._ids.length;
        this._setActive(this._ids[at < 0 && step < 0 ? this._ids.length - 1 : next], true);
        return;
      }
      case "Enter":
        event.preventDefault();
        if (this.activeId) this._go(this.activeId);
        return;
      case "Escape":
        event.preventDefault();
        this.close(true);
        return;
      case "Tab": {
        // Focus stays inside the palette.
        const focusable = /** @type {HTMLElement[]} */ ([
          ...this.element.querySelectorAll("input, button"),
        ]).filter((element) => !element.hidden && element.offsetParent !== null);
        if (!focusable.length) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    }
  }

  /** @param {string} id */
  _go(id) {
    this.close(false);
    this.actions.focus(id);
  }
}

// ---- Search ----

/**
 * A hit: the entry, whether every term is in its title, and its snippet.
 * @typedef {{entry: Entry, inTitle: boolean, terms: string[]}} Hit
 */

/**
 * The entries that contain every term of `query` (title or text, accents and case ignored),
 * grouped by their map. Title hits come before text hits, and the groups follow their best hit.
 * An empty query lists everything as a table of contents: sections first per map, maps in table
 * order, "On the table" last.
 * @param {Entry[]} entries
 * @param {string} query
 * @returns {{name: string, hits: Hit[]}[]}
 */
export function search(entries, query) {
  const terms = [...new Set(fold(query).split(/\s+/).filter(Boolean))];
  /** @type {Hit[]} */
  let hits;
  if (!terms.length) {
    hits = entries
      .map((entry) => ({ entry, inTitle: false, terms }))
      .sort((a, b) =>
        a.entry.mapOrder - b.entry.mapOrder ||
        Number(b.entry.section) - Number(a.entry.section) ||
        a.entry.order - b.entry.order);
  } else {
    hits = [];
    for (const entry of entries) {
      const title = fold(entry.title);
      const text = fold(entry.text);
      if (!terms.every((term) => title.includes(term) || text.includes(term))) continue;
      hits.push({ entry, inTitle: terms.every((term) => title.includes(term)), terms });
    }
    // Title hits first, sections before entries among them; then table order.
    hits.sort((a, b) =>
      Number(b.inTitle) - Number(a.inTitle) ||
      Number(b.entry.section) - Number(a.entry.section) ||
      a.entry.order - b.entry.order);
  }
  /** @type {Map<string, {name: string, hits: Hit[]}>} */
  const groups = new Map();
  for (const hit of hits) {
    const key = hit.entry.mapId ?? "";
    if (!groups.has(key)) groups.set(key, { name: hit.entry.mapName, hits: [] });
    groups.get(key)?.hits.push(hit);
  }
  return [...groups.values()];
}

/**
 * Lower case without accents ("Brünnen" → "brunnen"), like DicePanel's filter.
 * @param {string} text
 */
export function fold(text) {
  return text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
}

/**
 * `text` folded, with the index in `text` of every folded character, so a hit in the folded
 * text can be marked in the original.
 * @param {string} text
 * @returns {{folded: string, at: number[]}}
 */
function foldWithIndex(text) {
  let folded = "";
  /** @type {number[]} */
  const at = [];
  let index = 0;
  for (const char of text) {
    const part = fold(char);
    folded += part;
    for (let i = 0; i < part.length; i += 1) at.push(index);
    index += char.length;
  }
  at.push(text.length);
  return { folded, at };
}

/**
 * The ranges of `text` (start, end) where a term occurs, merged and in order.
 * @param {string} text
 * @param {string[]} terms  folded
 * @returns {[number, number][]}
 */
export function matchRanges(text, terms) {
  if (!terms.length) return [];
  const { folded, at } = foldWithIndex(text);
  /** @type {[number, number][]} */
  const ranges = [];
  for (const term of terms) {
    let from = folded.indexOf(term);
    while (from >= 0) {
      ranges.push([at[from], at[from + term.length]]);
      from = folded.indexOf(term, from + term.length);
    }
  }
  ranges.sort((a, b) => a[0] - b[0]);
  /** @type {[number, number][]} */
  const merged = [];
  for (const range of ranges) {
    const last = merged[merged.length - 1];
    if (last && range[0] <= last[1]) last[1] = Math.max(last[1], range[1]);
    else merged.push([...range]);
  }
  return merged;
}

/**
 * The part of `text` around its first hit (or its start), with "…" where it was cut.
 * @param {string} text
 * @param {string[]} terms  folded
 * @returns {{text: string, ranges: [number, number][]}}
 */
export function snippet(text, terms) {
  const first = matchRanges(text, terms)[0];
  let start = 0;
  if (first && first[0] > SNIPPET_BEFORE) {
    // Start at a word boundary before the hit.
    const space = text.lastIndexOf(" ", first[0] - SNIPPET_BEFORE);
    start = space >= 0 ? space + 1 : first[0] - SNIPPET_BEFORE;
  }
  let end = Math.min(text.length, start + SNIPPET_LENGTH);
  if (end < text.length) {
    const space = text.lastIndexOf(" ", end);
    if (space > start) end = space;
  }
  const part = (start > 0 ? "… " : "") + text.slice(start, end) + (end < text.length ? " …" : "");
  return { text: part, ranges: matchRanges(part, terms) };
}

/**
 * `text` as text nodes with the ranges in `<mark>`.
 * @param {string} text
 * @param {[number, number][]} ranges
 */
function marked(text, ranges) {
  const fragment = document.createDocumentFragment();
  let at = 0;
  for (const [start, end] of ranges) {
    if (start > at) fragment.append(text.slice(at, start));
    const mark = document.createElement("mark");
    mark.textContent = text.slice(start, end);
    fragment.append(mark);
    at = end;
  }
  if (at < text.length) fragment.append(text.slice(at));
  return fragment;
}

/**
 * @param {Hit} hit
 * @param {number} index
 */
function resultRow({ entry, terms }, index) {
  const row = document.createElement("li");
  row.className = "gi-search__result";
  row.classList.toggle("is-section", entry.section);
  row.id = `table-gminfo-option-${index}`;
  row.dataset.id = entry.id;
  row.dataset.icon = entry.icon;
  row.setAttribute("role", "option");
  row.setAttribute("aria-selected", "false");
  const sigil = document.createElement("span");
  sigil.className = "gi-search__sigil";
  sigil.append(gmInfoSigil(entry));
  const text = document.createElement("span");
  text.className = "gi-search__text";
  const title = document.createElement("span");
  title.className = "gi-search__title";
  title.append(marked(entry.title, matchRanges(entry.title, terms)));
  text.append(title);
  if (entry.text) {
    const part = snippet(entry.text, terms);
    const body = document.createElement("span");
    body.className = "gi-search__snippet";
    body.append(marked(part.text, part.ranges));
    text.append(body);
  }
  const go = searchIcon("fly");
  go.classList.add("gi-search__go");
  row.append(sigil, text, go);
  return row;
}

/**
 * The topmost map or map-layer image under a point (any rotation), or null.
 * @param {ObjectData[]} maps  bottom to top
 * @param {number} x
 * @param {number} y
 */
function mapAt(maps, x, y) {
  for (let i = maps.length - 1; i >= 0; i -= 1) if (contains(maps[i], x, y)) return maps[i];
  return null;
}

// ---- Icons and keys ----

/** @param {Entry} entry */
function gmInfoSigil(entry) {
  const named = /** @type {any} */ (icons).gmInfoIcon;
  return searchIcon(typeof named === "function" ? named({ icon: entry.icon, section: entry.section }) : "note");
}

/**
 * An icon of `icons.js`, or its stand-in until GI2 adds it.
 * @param {string} name
 */
function searchIcon(name) {
  const svg = icons.icon(/** @type {import("./objects/icons.js").IconName} */ (name));
  const path = svg.querySelector("path");
  if (path && name in STUB_PATHS && !/[0-9]/.test(path.getAttribute("d") || "")) {
    path.setAttribute("d", STUB_PATHS[name]);
    path.setAttribute("fill-rule", "evenodd");
  }
  return svg;
}

/** "⌘K" on Apple devices, else "Ctrl K" (translated). */
export function shortcutLabel() {
  const platform = /** @type {any} */ (navigator).userAgentData?.platform || navigator.platform || "";
  return /mac|iphone|ipad/i.test(platform) ? "⌘K" : `${t("gmSearch.ctrl")} K`;
}

/**
 * @param {string[]} keys
 * @param {string} label
 */
function keyHint(keys, label) {
  const hint = document.createElement("span");
  for (const key of keys) {
    const kbd = document.createElement("kbd");
    kbd.textContent = key;
    hint.append(kbd, " ");
  }
  hint.append(label);
  return hint;
}
