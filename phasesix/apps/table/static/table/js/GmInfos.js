// @ts-check
import { GmInfoCard } from "./GmInfoCard.js";
import { comesApart, groupPins, zoomScale } from "./gmInfoLayout.js";
import { ScrollMemory } from "./gmInfoScroll.js";
import { t } from "./i18n.js";
import { battlemapAt } from "./objects/grid.js";
import { NOTE_WIDTH, noteHeight } from "./objects/convert.js";
import { GM_INFO_KIND, GM_INFO_SIZE, GmInfoObject } from "./objects/GmInfoObject.js";
import { readStoredFlag, writeStoredFlag } from "./storedFlag.js";

/** @typedef {import("./Table.js").Table} Table */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {{x: number, y: number}} Point */
/** @typedef {{left: number, top: number, right: number, bottom: number}} Box */
/** @typedef {import("./gmInfoLayout.js").ScreenBox} ScreenBox */

/** Below this camera scale entries show a small dot without label or icon. */
const LABEL_SCALE = 0.3;
/** Pins closer than this on screen (px) fold into their section or merge into a chip; zoomed
 * out (dots) and with labels (sigils). */
const CLUSTER_PX = 40;
const TOUCH_PX = 22;
/** The camera's closest zoom (`Camera` MAX_SCALE) and the room around pins a zoom shows. */
const MAX_ZOOM = 6;
const ZOOM_MARGIN = 160;
/** `focus` zooms in to at least this scale, so the pin's surroundings are readable. */
const FOCUS_SCALE = 0.8;
/** Screen size of the sigils and of a label's line, for the overlap tests (gminfo.css). */
const SIGIL_PX = 18;
const DOT_PX = 10;
const SECTION_SIGIL_PX = 24;
const CHIP_PX = 20;
const LABEL_GAP = 5;
/** A label shorter than this is no label: the pin shows its sigil only. */
const MIN_LABEL_PX = 60;
const LABEL_MAX_PX = 220;
const SECTION_LABEL_MAX_PX = 320;
/** Rough width of a label's character (12 px medium; sections 14 px semibold) and of a count. */
const CHAR_PX = 6.6;
const SECTION_CHAR_PX = 8;
const COUNT_PX = 30;
/** World px between the pin and the note "Copy as note" puts next to it. */
const NOTE_OFFSET = 40;

/**
 * The GM's GM info on the table (`table.gmInfos`): its layer above the tokens, the labels and
 * clusters that keep it readable at every zoom, the card that opens on a click, and the API the
 * search (GI3) uses: `focus(id)` flies to a pin and opens it, `setShown(on)` shows or hides the
 * layer on this device. Only who sees hidden content ever has GM info (`Access.seesHidden`): the
 * server sends players none. Whoever sees it without managing the table (a locked table, a
 * preview) reads the cards and changes nothing.
 *
 * The layout is computed when the camera settles and when GM info changes, never per frame:
 * - pins that would touch (`TOUCH_PX` apart with labels, `CLUSTER_PX` zoomed out) group
 *   (`gmInfoLayout.groupPins`): entries next to a section fold into it and the section shows
 *   their count; entries without a section nearby merge into a chip with their count on the
 *   first of them. A click on either lists them (and offers to zoom in when that brings them
 *   apart). The open pin and selected pins never group, so a selection always shows.
 * - from `LABEL_SCALE` up every pin shows its heading; a label that would cover another pin or
 *   label is left out (sigil only, the heading as its tooltip). Sections, then the open pin,
 *   then the others from the top claim their room first. Below it, entries show a dot only and
 *   sections keep their heading.
 */
export class GmInfos {
  /** @param {Table} table */
  constructor(table) {
    this.table = table;
    /** The world layer of the pins and clusters, above the tokens layer. */
    this.layer = document.createElement("div");
    this.layer.className = "table-layer table-layer--gminfo";
    table.world.append(this.layer);
    /** Where each card was left scrolled, for the session (sessionStorage). */
    this.scrolls = new ScrollMemory();
    this.card = new GmInfoCard(table.viewport, {
      close: () => this.close(),
      edit: (object) => this.edit(object.id),
      save: (object, patch) => {
        if (!table.access.mayManage) return;
        table.store.patchLocal(object.id, patch);
        table.sync.update(object.id, patch);
      },
      copyAsNote: (object) => this.copyAsNote(object),
      where: (object) => this.where(object),
      readOnly: () => !table.access.mayManage,
      secret: () => table.access.isGm,
      recall: (object) => this.scrolls.get(table.store.table?.id, object.id),
      remember: (object, top) => this.scrolls.set(table.store.table?.id, object.id, top),
    });
    /** @type {string | null} the open pin's id */
    this.openId = null;
    /** @type {string | null} the pin `focus` flies to: its card follows it until the camera settles */
    this._flyingTo = null;
    /** `focus` is in `flyTo`, which jumps at once with reduced motion. */
    this._jumping = false;
    /** @type {ScreenBox[] | null} the chrome over the table, while it has not changed */
    this._obstacles = null;
    /** @type {ResizeObserver | null} the chrome's size, while a card is open */
    this._chromeSizes = null;
    /** @type {MutationObserver | null} the root's class (the character panel) and children */
    this._chromeRoot = null;
    this._chromeFrame = 0;
    /** Whether the pins show (this device, per table; `setShown`). */
    this.shown = true;
    /** @type {HTMLElement[]} */
    this._clusters = [];
    /** @type {Map<string, GmInfoObject[]>} the entries folded into each section, by its id */
    this._folded = new Map();
    this._scheduled = 0;
    const viewport = table.viewport;
    viewport.addEventListener("table-gminfo-open", (event) => this.open(/** @type {CustomEvent} */ (event).detail.id));
    viewport.addEventListener("table-gminfo-edit", (event) => this.edit(/** @type {CustomEvent} */ (event).detail.id));
    viewport.addEventListener("table-gminfo-unfold", (event) => {
      const section = this.get(/** @type {CustomEvent} */ (event).detail.id);
      const members = section && this._folded.get(section.id);
      const count = section?.count;
      if (section && count && members?.length) this._list(count, members, [section, ...members]);
    });
    // A selected entry leaves its fold, so the selection and its frame show.
    table.selection.on("change", () => this.schedule());
    // The card stays open beside the map while the GM works on the table (no press elsewhere
    // closes it): once the camera moves it stays where it is on screen, except while `focus`
    // flies to its pin.
    table.camera.on("change", () => {
      if (!this.card.isOpen) return;
      if (this._flyingTo === this.openId && (table.camera.isFlying || this._jumping)) this._placeCard();
      else this.card.detach();
    });
    table.camera.on("settle", () => {
      this._flyingTo = null;
      this.schedule();
    });
    const store = table.store;
    for (const event of /** @type {const} */ (["added", "changed", "removed", "moved"])) {
      store.on(event, (object) => {
        if (object.kind !== GM_INFO_KIND) return;
        if (event === "removed" && object.id === this.openId) this.close();
        // An open form keeps what the GM typed: a server echo (a drag, a lock, an MCP edit)
        // must not rebuild it. Its text shows the new state once it is saved or cancelled.
        else if (object.id === this.openId && event === "changed" && !this.card.editing) this.card.render();
        if (object.id === this.openId) this._placeCard();
        this.schedule();
      });
    }
    store.on("state", ({ table: info }) => {
      this.shown = readStoredFlag(shownKey(info?.id), true);
      this.layer.hidden = !this.shown;
      if (this.openId && !store.get(this.openId)) this.close();
      this.schedule();
    });
    window.addEventListener("resize", () => {
      this.schedule();
      this._chromeChanged();
    });
  }

  /** @returns {GmInfoObject[]} */
  all() {
    return /** @type {GmInfoObject[]} */ (this.table.store.all().filter((object) => object instanceof GmInfoObject));
  }

  /** @param {string | null | undefined} id */
  get(id) {
    const object = id ? this.table.store.get(id) : undefined;
    return object instanceof GmInfoObject ? object : null;
  }

  get isOpen() {
    return this.card.isOpen;
  }

  /**
   * Open a pin's card.
   * @param {string} id
   * @param {boolean} [editing]  with its edit form (for who manages the table; else the text)
   */
  open(id, editing = false) {
    const object = this.get(id);
    if (!object || !this.table.access.seesHidden) return;
    editing = editing && this.table.access.mayManage;
    // A click, double click or "Edit" on the pin whose form is open keeps the form and what was
    // typed into it; a click on the open pin brings its card back beside it, scrolled as it is.
    if (this.openId === id && this.card.isOpen && (this.card.editing || !editing)) {
      this.card.attach();
      this._placeCard();
      return;
    }
    if (this.openId && this.openId !== id) this.get(this.openId)?.setOpen(false);
    this.openId = id;
    object.setOpen(true);
    this.card.show(object, editing);
    this._watchChrome(true);
    this._placeCard();
    this._keepAboveSheet(object);
    this.schedule();
  }

  /** @param {string} id */
  edit(id) {
    this.open(id, true);
  }

  /** The user's access changed: the open card gains or loses its form and buttons. */
  applyAccess() {
    if (!this.card.isOpen) return;
    if (!this.table.access.seesHidden) this.close();
    else if (!this.card.editing || !this.table.access.mayManage) this.card.render();
  }

  /** Close the card; whether one was open. */
  close() {
    if (!this.card.isOpen) return false;
    this.get(this.openId)?.setOpen(false);
    const pin = this.get(this.openId)?.pin;
    const hadFocus = this.card.element.contains(document.activeElement);
    this.openId = null;
    this._flyingTo = null;
    this.card.hide();
    this._watchChrome(false);
    if (hadFocus) (pin?.isConnected ? pin : this.table.viewport).focus({ preventScroll: true });
    this.schedule();
    return true;
  }

  /**
   * Escape pressed on the table, with nothing else left for it to close (`Table._onEscape`):
   * the card closes, but not with its form open, which keeps what was typed (Escape in the form
   * and Cancel end the form, × closes the card). Whether it closed.
   */
  closeByEscape() {
    if (!this.card.isOpen || this.card.editing) return false;
    return this.close();
  }

  /**
   * Fly the camera to a pin, zooming in to at least `FOCUS_SCALE`, select it and open its card.
   * For the search (GI3).
   * @param {string} id
   */
  focus(id) {
    const object = this.get(id);
    if (!object) return;
    const camera = this.table.camera;
    const rect = camera.rect;
    const anchor = anchorOf(object);
    if (this.table.access.maySelect(object)) this.table.selection.set([id]);
    this.open(id);
    if (!rect.width || !rect.height) return;
    const scale = Math.max(camera.scale, FOCUS_SCALE);
    const width = rect.width / scale;
    const height = rect.height / scale;
    // On a phone the card covers the bottom: the pin goes to the middle of the room above it.
    const below = this.card.reservedBottom;
    const shift = below ? below / 2 / scale : 0;
    // The card opened beside the pin follows it there (a jump, with reduced motion, too).
    this._flyingTo = id;
    this._jumping = true;
    camera.flyTo({ x: anchor.x - width / 2, y: anchor.y - height / 2 + shift, width, height });
    this._jumping = false;
    if (!camera.isFlying) this._flyingTo = null;
  }

  /**
   * Show or hide all pins on this device (remembered per table); the card closes with them.
   * @param {boolean} shown
   */
  setShown(shown) {
    this.shown = shown;
    this.layer.hidden = !shown;
    writeStoredFlag(shownKey(this.table.store.table?.id), shown, true);
    if (!shown) this.close();
    else this.schedule();
  }

  /**
   * New GM info anchored at a world point; its card opens with the form once it arrives.
   * @param {Point} at
   */
  async add(at) {
    if (!this.table.access.mayManage) return;
    if (!this.shown) this.setShown(true);
    const id = await this.table.sync.create(GM_INFO_KIND, { x: Math.round(at.x), y: Math.round(at.y), data: {} });
    if (!id) return;
    const ready = () => {
      if (!this.get(id)) return false;
      this.table.selection.set([id]);
      this.edit(id);
      return true;
    };
    if (ready()) return;
    const off = this.table.store.on("added", () => {
      if (ready()) off();
    });
    window.setTimeout(off, 5000);
  }

  /**
   * A hidden note with the text and heading, next to the pin: the GM may show it to players.
   * @param {GmInfoObject} object
   */
  async copyAsNote(object) {
    if (!this.table.access.mayManage) return;
    const text = object.data.data?.text || "";
    const anchor = anchorOf(object);
    const height = noteHeight(text);
    const id = await this.table.sync.create("note", {
      x: Math.round(anchor.x + NOTE_OFFSET),
      y: Math.round(anchor.y - height / 2),
      width: NOTE_WIDTH,
      height,
      name: object.data.name || "",
      hidden: true,
      data: { text },
    });
    if (!id) return;
    this.table.hud.notify(t("gminfo.copied"));
    this.close();
    this.table._selectWhenAdded([id]);
  }

  /**
   * Where a GM info lies: the battlemap under its anchor (`battlemapAt`, the token rule), else
   * the table.
   * @param {GmInfoObject} object
   */
  where(object) {
    const anchor = anchorOf(object);
    const objects = this.table.store.all();
    const map = battlemapAt(objects.map((other) => other.data), anchor.x, anchor.y);
    return map?.name || t("gminfo.onTable");
  }

  /** Lay the pins out again at the next frame. */
  schedule() {
    if (this._scheduled) return;
    this._scheduled = window.requestAnimationFrame(() => {
      this._scheduled = 0;
      this.layout();
    });
  }

  /** Labels, folded entries and chips for the current camera (see the class comment). */
  layout() {
    const camera = this.table.camera;
    const objects = this.all();
    for (const cluster of this._clusters) cluster.remove();
    this._clusters = [];
    for (const id of this._folded.keys()) this.get(id)?.setCount(0);
    this._folded = new Map();
    if (!this.shown || !objects.length) return;
    const compact = camera.scale < LABEL_SCALE;
    const pins = objects.map((object) => {
      const anchor = anchorOf(object);
      const section = object.isSection;
      // A section's heading, with a count: entries on it fold into the section.
      const reach = section
        ? { right: SECTION_SIGIL_PX / 2 + LABEL_GAP + labelWidth(object.heading, true) + COUNT_PX, half: SECTION_SIGIL_PX / 2 + DOT_PX / 2 }
        : undefined;
      return { id: object.id, object, anchor, at: camera.worldToScreen(anchor.x, anchor.y), section, reach };
    });
    const selection = this.table.selection;
    const { folded, chips } = groupPins(pins, compact ? CLUSTER_PX : TOUCH_PX, (pin) => pin.id === this.openId || selection.has(pin.id));
    /** @type {Set<typeof pins[number]>} */
    const merged = new Set([...folded.values(), ...chips.map((chip) => chip.members)].flat());
    for (const [section, members] of folded) {
      const entries = members.map((pin) => pin.object);
      this._folded.set(section.id, entries);
      section.object.setCount(entries.length, entries.map((entry) => entry.heading));
    }
    /** @param {typeof pins[number]} pin */
    const sigilPx = (pin) => (pin.section ? SECTION_SIGIL_PX : compact && pin.id !== this.openId ? DOT_PX : SIGIL_PX);
    /** @type {Box[]} every sigil and chip on screen: no label may cover one */
    const sigils = [];
    for (const pin of pins) {
      if (merged.has(pin)) continue;
      sigils.push(box(pin.at, sigilPx(pin) / 2));
    }
    for (const chip of chips) sigils.push({ ...box(chip.at.at, CHIP_PX / 2), right: chip.at.at.x + CHIP_PX });
    // Sections first, then the open pin, then the others from the top.
    const order = [...pins].sort((a, b) =>
      Number(b.section) - Number(a.section) ||
      Number(b.id === this.openId) - Number(a.id === this.openId) ||
      a.at.y - b.at.y || a.at.x - b.at.x);
    /** @type {Box[]} */
    const labels = [];
    for (const pin of order) {
      const element = pin.object.element;
      const clustered = merged.has(pin);
      const dot = compact && !pin.section && pin.id !== this.openId;
      element.classList.toggle("is-clustered", clustered);
      element.classList.toggle("is-compact", dot);
      if (clustered || dot) {
        element.classList.remove("is-crowded");
        continue;
      }
      const half = sigilPx(pin) / 2;
      const left = pin.at.x + half + LABEL_GAP;
      const count = this._folded.get(pin.id)?.length ? COUNT_PX : 0;
      const wanted = labelWidth(pin.object.heading, pin.section) + count;
      // The label ends before the first sigil or label in its way.
      let room = wanted;
      const line = { top: pin.at.y - half, bottom: pin.at.y + half };
      for (const other of [...sigils, ...labels]) {
        if (other.bottom <= line.top || other.top >= line.bottom || other.right <= left) continue;
        room = Math.min(room, other.left - LABEL_GAP - left);
      }
      const crowded = room - count < Math.min(MIN_LABEL_PX, wanted - count);
      element.classList.toggle("is-crowded", crowded);
      element.style.setProperty("--gminfo-label-room", `${Math.max(0, Math.floor(room - count))}px`);
      // A crowded label is hidden; only a section's count stays in the way of later labels.
      if (!crowded || count) labels.push({ left, top: line.top, right: left + (crowded ? count : room), bottom: line.bottom });
    }
    for (const chip of chips) {
      this._clusters.push(this._cluster(chip.at.at, chip.members.map((pin) => pin.object)));
    }
  }

  /**
   * A chip at a screen point (its first entry's): their count, and a click lists them.
   * @param {Point} at
   * @param {GmInfoObject[]} members
   */
  _cluster(at, members) {
    const camera = this.table.camera;
    const world = { x: (at.x - camera.x) / camera.scale, y: (at.y - camera.y) / camera.scale };
    const element = document.createElement("div");
    element.className = "table-gminfo-cluster";
    element.style.transform = `translate(${world.x}px, ${world.y}px)`;
    const button = document.createElement("div");
    button.className = "table-gminfo-cluster__count";
    button.setAttribute("role", "button");
    button.tabIndex = 0;
    button.textContent = String(members.length);
    const label = t("gminfo.cluster", { count: members.length });
    button.setAttribute("aria-label", label);
    button.title = `${label}\n${members.map((member) => member.heading).join("\n")}`;
    element.append(button);
    const list = () => this._list(button, members, members);
    button.addEventListener("pointerdown", (event) => {
      // The press is the cluster's: no marquee or ping behind it (the middle button still pans).
      if (event.button === 0) event.stopPropagation();
    });
    button.addEventListener("click", list);
    button.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      event.stopPropagation();
      list();
    });
    this.layer.append(element);
    return element;
  }

  /**
   * The menu of folded entries below a count or chip: a click on one flies to it and opens its
   * card (`focus`). "Zoom in" is there only when zooming brings `around` apart (pins created on
   * the same spot never come apart; the list still reaches each of them).
   * @param {HTMLElement} button  the count or chip
   * @param {GmInfoObject[]} members  the folded entries, in reading order
   * @param {GmInfoObject[]} around  what a zoom shows (a section and its entries)
   */
  _list(button, members, around) {
    const rect = button.getBoundingClientRect();
    /** @type {import("./ContextMenu.js").MenuItem[]} */
    const items = members.map((member) => ({ label: member.heading, action: () => this.focus(member.id) }));
    const anchors = around.map(anchorOf);
    if (comesApart(anchors, this._zoomScale(anchors), TOUCH_PX)) {
      items.push({ label: t("gminfo.zoomIn"), action: () => this._zoomTo(around), separator: true });
    }
    this.table.menu.open(rect.left, rect.bottom + 4, items, { className: "table-gminfo-list" });
  }

  /**
   * The scale `_zoomTo` flies to for these anchors.
   * @param {Point[]} anchors
   */
  _zoomScale(anchors) {
    const rect = this.table.camera.rect;
    return zoomScale(anchors, rect, { margin: ZOOM_MARGIN, min: LABEL_SCALE * 1.25, max: MAX_ZOOM });
  }

  /**
   * Fly to the pins' bounds, at least so close that their labels show, so they come apart.
   * @param {GmInfoObject[]} members
   */
  _zoomTo(members) {
    const camera = this.table.camera;
    const rect = camera.rect;
    if (!rect.width || !rect.height) return;
    const anchors = members.map(anchorOf);
    const scale = this._zoomScale(anchors);
    const x = (Math.min(...anchors.map((anchor) => anchor.x)) + Math.max(...anchors.map((anchor) => anchor.x))) / 2;
    const y = (Math.min(...anchors.map((anchor) => anchor.y)) + Math.max(...anchors.map((anchor) => anchor.y))) / 2;
    const width = rect.width / scale;
    const height = rect.height / scale;
    camera.flyTo({ x: x - width / 2, y: y - height / 2, width, height });
  }

  /**
   * Place the card: beside its pin while attached (it follows the pin, one transform per frame),
   * else where it is; clear of the chrome either way.
   */
  _placeCard() {
    if (!this.card.isOpen || !this.openId) return;
    const object = this.get(this.openId);
    if (!object) return;
    const anchor = anchorOf(object);
    const rect = this.table.camera.rect;
    this._obstacles ??= this._chromeBoxes();
    this.card.place(this.table.camera.worldToScreen(anchor.x, anchor.y), { width: rect.width, height: rect.height }, this._obstacles);
  }

  /**
   * While a card is open, watch the chrome it keeps clear of: the panels' sizes (the Inspector
   * shows on a selection, the dice log, the map panel, the pickers) and the root's class and
   * children (the character panel slides in by class).
   * @param {boolean} on
   */
  _watchChrome(on) {
    this._obstacles = null;
    this._chromeSizes?.disconnect();
    this._chromeSizes = null;
    this._chromeRoot?.disconnect();
    this._chromeRoot = null;
    window.cancelAnimationFrame(this._chromeFrame);
    this._chromeFrame = 0;
    const root = this.table.root;
    if (!on || !root || typeof ResizeObserver !== "function" || typeof MutationObserver !== "function") return;
    const sizes = new ResizeObserver(() => this._chromeChanged());
    for (const element of chromeElements(root)) sizes.observe(element);
    this._chromeSizes = sizes;
    this._chromeRoot = new MutationObserver((records) => {
      // A panel added later (the token picker) is watched from now on.
      for (const record of records) {
        for (const node of record.addedNodes) if (node instanceof HTMLElement && isChrome(node)) sizes.observe(node);
      }
      this._chromeChanged();
    });
    this._chromeRoot.observe(root, { attributes: true, attributeFilter: ["class"], childList: true });
  }

  /** The chrome changed: the card moves clear of it at the next frame. */
  _chromeChanged() {
    this._obstacles = null;
    if (!this.card.isOpen || this._chromeFrame) return;
    this._chromeFrame = window.requestAnimationFrame(() => {
      this._chromeFrame = 0;
      this._placeCard();
    });
  }

  /**
   * The chrome over the table, in the viewport's px: layout boxes (`offset*`), so the character
   * panel counts where it ends up, not where its slide is.
   * @returns {ScreenBox[]}
   */
  _chromeBoxes() {
    const root = this.table.root;
    if (!root) return [];
    /** @type {ScreenBox[]} */
    const boxes = [];
    for (const element of chromeElements(root)) {
      if (element.hidden || !element.offsetWidth || !element.offsetHeight) continue;
      // A closed panel, or one stepped aside for a roll (a 36 px handle on a phone), is no obstacle.
      if (element.classList.contains("table-character-panel") && (!element.classList.contains("is-open") || element.classList.contains("is-aside"))) continue;
      const left = element.offsetLeft;
      const top = element.offsetTop;
      boxes.push({ left, top, right: left + element.offsetWidth, bottom: top + element.offsetHeight });
    }
    return boxes;
  }

  /**
   * On a phone, pan the pin above the card's sheet when the sheet would cover it.
   * @param {GmInfoObject} object
   */
  _keepAboveSheet(object) {
    const below = this.card.reservedBottom;
    if (!below) return;
    const camera = this.table.camera;
    const anchor = anchorOf(object);
    const at = camera.worldToScreen(anchor.x, anchor.y);
    const room = camera.rect.height - below;
    if (at.y > 40 && at.y < room - 24) return;
    camera.panBy(camera.rect.width / 2 - at.x, room / 2 - at.y);
  }
}

/** The panels over the table the card keeps clear of (direct children of the table's root). */
const CHROME = ["table-panel", "table-dice-log", "table-character-panel"];

/** @param {HTMLElement} element */
function isChrome(element) {
  return CHROME.some((name) => element.classList.contains(name)) && !element.classList.contains("table-credits-popover");
}

/**
 * @param {HTMLElement} root
 * @returns {HTMLElement[]}
 */
function chromeElements(root) {
  return /** @type {HTMLElement[]} */ ([...root.children]).filter(isChrome);
}

/**
 * The anchor of a GM info: its box's centre.
 * @param {TableObject} object
 * @returns {Point}
 */
function anchorOf(object) {
  const { x, y, width, height } = object.data;
  return { x: x + (width || GM_INFO_SIZE) / 2, y: y + (height || GM_INFO_SIZE) / 2 };
}

/**
 * The square of a sigil on screen.
 * @param {Point} at
 * @param {number} half
 * @returns {Box}
 */
function box(at, half) {
  return { left: at.x - half, top: at.y - half, right: at.x + half, bottom: at.y + half };
}

/**
 * A label's width on screen, roughly, for the overlap tests.
 * @param {string} text
 * @param {boolean} section
 */
function labelWidth(text, section) {
  const width = text.length * (section ? SECTION_CHAR_PX : CHAR_PX) + (section ? 20 : 14);
  return Math.min(section ? SECTION_LABEL_MAX_PX : LABEL_MAX_PX, width);
}

/** @param {string | number | undefined} tableId */
function shownKey(tableId) {
  return `table.gminfo.shown.${tableId}`;
}
