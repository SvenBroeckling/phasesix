// @ts-check
import { CARD_HUD_ROOM, CARD_TOP, placeCard } from "./gmInfoLayout.js";
import { RESTORE_MS, ScrollRestore } from "./gmInfoScroll.js";
import { t } from "./i18n.js";
import { gmInfoIcon, icon } from "./objects/icons.js";
import { div, iconButton } from "./ui.js";

/** @typedef {import("./objects/GmInfoObject.js").GmInfoObject} GmInfoObject */
/** @typedef {import("./gmInfoLayout.js").ScreenBox} ScreenBox */

/** The icons a GM info may have (`protocol.GMINFO_ICONS`), in the form's order. */
export const GM_INFO_ICONS = /** @type {const} */ (["info", "clue", "person", "secret", "creature", "danger"]);
/** The card is a bottom sheet below this width (the table's phone breakpoint). */
const PHONE_QUERY = "(max-width: 576px)";
/** On a phone: the gap to a sheet below the card, and the least height (its head and a few
 * lines) worth sitting above it. */
const SHEET_GAP = 8;
const SHEET_MIN_HEIGHT = 140;
/** The scroll position is remembered this long after the last scroll event. */
const REMEMBER_DELAY_MS = 150;

/**
 * What the card does; `GmInfos` supplies it.
 * @typedef {Object} GmInfoCardActions
 * @property {() => void} close
 * @property {(object: GmInfoObject) => void} edit
 * @property {(object: GmInfoObject, patch: import("./types.js").ObjectPatch) => void} save
 * @property {(object: GmInfoObject) => void} copyAsNote
 * @property {(object: GmInfoObject) => string} where  the battlemap under it, or "On the table"
 * @property {() => boolean} [readOnly]  the user reads the card but changes nothing: no form, no
 *   pencil, no "Copy as note" (a locked table, a preview)
 * @property {() => boolean} [secret]  the user is the GM, so "only you see this" is true (default)
 * @property {(object: GmInfoObject) => number} [recall]  where its text was left scrolled (px)
 * @property {(object: GmInfoObject, top: number) => void} [remember]
 */

/**
 * The expanded GM info: a card on the table's viewport (screen space, beside the overlay rather
 * than in it, so it can come to the front of the panels on its own: `is-raised`) beside its pin,
 * with the rendered Markdown, or its edit form. On phones it is a bottom sheet above the HUD bar.
 * Read-only (`actions.readOnly`) it shows the text alone.
 *
 * Keys: Escape closes it (or cancels the form), Ctrl/⌘+Enter saves the form. Keys typed in the
 * form, a field or on its buttons stay in it. With the focus on the card itself or its text (a
 * click into it) every other key is the table's, as with the focus on the map (`keysPass`):
 * the arrows pan, M measures, the dice keys roll; only PageUp/PageDown scroll its text, which
 * the table has no use for. Delete never deletes from there (`Table._keyOnTable`).
 *
 * It is no modal: it takes the presses and wheel inside its box and nothing around it, and stays
 * open beside the map until its × or Escape closes it (`GmInfos`). It opens attached to its pin
 * and follows it; once the camera moves it is detached and stays where it is on screen
 * (`detach`), clear of the chrome (`place`). The text's scroll position is remembered per card
 * (`actions.remember`) and restored when it opens again.
 */
export class GmInfoCard {
  /**
   * @param {HTMLElement} parent  the viewport
   * @param {GmInfoCardActions} actions
   */
  constructor(parent, actions) {
    this.actions = actions;
    this.element = document.createElement("article");
    this.element.className = "table-gminfo-card";
    this.element.hidden = true;
    this.element.setAttribute("role", "dialog");
    this.element.id = "table-gminfo-card";
    this.element.setAttribute("aria-labelledby", "table-gminfo-card-title");
    // A click into the card focuses it, so Escape then closes the card and nothing else.
    this.element.tabIndex = -1;
    parent.append(this.element);
    /** @type {GmInfoObject | null} */
    this.object = null;
    this.editing = false;
    /** Whether the card sits beside its pin and follows it, or stays where it is (`detach`). */
    this.attached = true;
    /** @type {{x: number, y: number} | null} its top-left now (view px) */
    this._at = null;
    /** @type {{pin: {x: number, y: number} | null, view: {width: number, height: number}, obstacles: ScreenBox[]} | null} */
    this._placeArgs = null;
    /** @type {HTMLElement | null} the shown text (not the form), whose scroll is remembered */
    this._text = null;
    /** @type {ScrollRestore | null} a remembered position being restored */
    this._restoring = null;
    /** @type {ResizeObserver | null} */
    this._textObserver = null;
    this._rememberTimer = 0;
    this.element.addEventListener("keydown", (event) => this._onKey(event));
    // Presses inside the card are the card's: no selection, pan or marquee behind it.
    this.element.addEventListener("pointerdown", (event) => event.stopPropagation());
    this.element.addEventListener("wheel", (event) => event.stopPropagation(), { passive: true });
  }

  get isOpen() {
    return !this.element.hidden;
  }

  /** The user reads the card but changes nothing. */
  get readOnly() {
    return this.actions.readOnly?.() === true;
  }

  get isPhone() {
    return window.matchMedia?.(PHONE_QUERY).matches === true;
  }

  /**
   * Show `object`, as text or as its edit form.
   * @param {GmInfoObject} object
   * @param {boolean} editing
   */
  show(object, editing) {
    // Another card: the one shown keeps where it was scrolled, the new one opens at its pin.
    if (object !== this.object || !this.isOpen) {
      this._rememberScroll();
      this._text = null;
      this.attached = true;
    }
    this.object = object;
    this.editing = editing && !this.readOnly;
    // Shown before it is drawn: a hidden element has no layout to scroll.
    this.element.hidden = false;
    this.render();
    if (editing) /** @type {HTMLInputElement | null} */ (this.element.querySelector(".table-gminfo-card__heading"))?.focus();
  }

  hide() {
    this._rememberScroll();
    this.element.hidden = true;
    this.object = null;
    this.editing = false;
    this.attached = true;
    this._at = null;
    this._placeArgs = null;
    this._text = null;
    this._stopRestoring();
    this.element.classList.remove("is-detached", "is-raised");
    this.element.replaceChildren();
  }

  /** Stay where it is on screen while the camera moves, no longer beside the pin. */
  detach() {
    if (!this.attached) return;
    this.attached = false;
    // The pin moves away: the beak would point at nothing.
    this.element.classList.add("is-detached");
    this.element.classList.remove("has-beak");
  }

  /** Back beside the pin, following it (a click on the open pin). */
  attach() {
    this.attached = true;
    this.element.classList.remove("is-detached");
  }

  /** Draw the card for the current object again (after a change from the server). */
  render() {
    const object = this.object;
    if (!object) return;
    // The text drawn now keeps its place: the new one opens where it was (clamped to its length).
    this._rememberScroll();
    const readOnly = this.readOnly;
    // A form open while the table is locked goes: what was typed is not saved.
    if (readOnly) this.editing = false;
    const head = div("table-gminfo-card__head");
    const sigil = div("table-gminfo-card__sigil");
    sigil.dataset.icon = object.element.dataset.icon || "info";
    sigil.append(icon(gmInfoIcon(object.data.data)));
    const titles = div("table-gminfo-card__titles");
    const title = document.createElement("h2");
    title.className = "table-gminfo-card__title";
    title.id = "table-gminfo-card-title";
    title.textContent = this.editing ? t("gminfo.editTitle") : object.heading;
    const where = div("table-gminfo-card__where");
    where.textContent = this.actions.where(object);
    titles.append(title, where);
    const actions = div("table-gminfo-card__actions");
    if (!this.editing && !readOnly) {
      actions.append(iconButton("pencil", t("gminfo.edit"), () => this.actions.edit(object), "table-gminfo-card__icon-button"));
    }
    actions.append(iconButton("cross", t("gminfo.close"), () => this.actions.close(), "table-gminfo-card__icon-button"));
    head.append(sigil, titles, actions);
    const body = div("table-gminfo-card__body");
    const foot = div("table-gminfo-card__foot");
    if (this.editing) {
      body.append(this._form(object));
      foot.append(
        spacer(),
        textButton(t("gminfo.cancel"), () => this._cancel()),
        textButton(t("gminfo.save"), () => this._save(), true),
      );
    } else {
      const text = object.data.data?.text || "";
      if (object.data.html) {
        body.classList.add("is-markup");
        // The server's Markdown, cleaned like a note's (note_markup).
        body.innerHTML = object.data.html;
      } else if (text) {
        body.classList.add("is-plain");
        body.textContent = text;
      } else {
        body.classList.add("is-empty");
        body.textContent = t("gminfo.empty");
      }
      if (this.actions.secret?.() !== false) {
        const only = document.createElement("span");
        only.className = "table-gminfo-card__only";
        only.append(icon("eyeSlash"), document.createTextNode(t("gminfo.onlyYou")));
        foot.append(only);
      }
      if (!readOnly) {
        const copy = textButton(t("gminfo.copyAsNote"), () => this.actions.copyAsNote(object));
        copy.title = t("gminfo.copyAsNoteHint");
        foot.append(spacer(), copy);
      }
      foot.hidden = !foot.childElementCount;
    }
    this.element.classList.toggle("is-editing", this.editing);
    this.element.classList.toggle("is-detached", !this.attached);
    this._stopRestoring();
    this.element.replaceChildren(head, body, foot);
    this._text = this.editing ? null : body;
    if (this._text) this._watchText(this._text);
  }

  // ---- The scroll position ----

  /**
   * Follow the shown text's scrolling, and put it where it was left (`ScrollRestore`): the text
   * may still grow (images, fonts), and until it settles the position is put back after each
   * change of its size, unless the user scrolled meanwhile.
   * @param {HTMLElement} text
   */
  _watchText(text) {
    // The user scrolls (wheel, scrollbar, finger, keys): the restore must not undo that.
    const own = () => this._restoring?.user();
    for (const type of ["wheel", "pointerdown", "touchstart", "keydown"]) text.addEventListener(type, own, { passive: true });
    text.addEventListener("scroll", () => {
      if (this._restoring?.active || text !== this._text) return;
      window.clearTimeout(this._rememberTimer);
      this._rememberTimer = window.setTimeout(() => this._rememberScroll(), REMEMBER_DELAY_MS);
    }, { passive: true });
    const target = this.object ? this.actions.recall?.(this.object) ?? 0 : 0;
    const restoring = new ScrollRestore(text, target, performance.now());
    if (!restoring.active) return;
    this._restoring = restoring;
    const again = () => {
      if (this._restoring !== restoring) return;
      restoring.grew(performance.now());
      if (!restoring.active) this._stopRestoring();
    };
    // Images load later; the observer sees the text grow for any other reason (fonts, layout).
    text.addEventListener("load", again, true);
    if (typeof ResizeObserver === "function") {
      this._textObserver = new ResizeObserver(again);
      this._textObserver.observe(text);
      for (const child of text.children) this._textObserver.observe(child);
    }
    window.setTimeout(() => {
      if (this._restoring === restoring) this._stopRestoring();
    }, RESTORE_MS + 50);
  }

  _stopRestoring() {
    this._restoring = null;
    this._textObserver?.disconnect();
    this._textObserver = null;
  }

  /** Remember where the shown text is scrolled (not while a remembered position is restored). */
  _rememberScroll() {
    window.clearTimeout(this._rememberTimer);
    const text = this._text;
    if (!text || !this.object || this._restoring?.active || !text.isConnected || this.element.hidden) return;
    this.actions.remember?.(this.object, text.scrollTop);
  }

  /** @param {GmInfoObject} object */
  _form(object) {
    // What the form started from: saving sends only what the GM changed, so a change made
    // meanwhile (a lock, the menu's section toggle, an MCP edit) is not undone.
    this._initial = {
      name: object.data.name || "",
      text: object.data.data?.text || "",
      icon: GM_INFO_ICONS.includes(object.data.data?.icon) ? object.data.data.icon : "info",
      section: object.isSection,
    };
    const form = document.createElement("form");
    form.className = "table-gminfo-card__form";
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      this._save();
    });
    const heading = document.createElement("input");
    heading.type = "text";
    heading.className = "table-gminfo-card__heading";
    heading.maxLength = 120;
    heading.value = object.data.name || "";
    heading.placeholder = t("gminfo.title");
    form.append(labelled(t("gminfo.fieldTitle"), heading));
    const icons = div("table-gminfo-card__icons");
    icons.setAttribute("role", "radiogroup");
    icons.setAttribute("aria-label", t("gminfo.fieldIcon"));
    const current = GM_INFO_ICONS.includes(object.data.data?.icon) ? object.data.data.icon : "info";
    for (const name of GM_INFO_ICONS) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.icon = name;
      button.setAttribute("role", "radio");
      button.setAttribute("aria-checked", String(name === current));
      button.tabIndex = name === current ? 0 : -1;
      button.title = t(`gminfo.icon.${name}`);
      button.setAttribute("aria-label", button.title);
      button.append(icon(gmInfoIcon({ icon: name })));
      button.addEventListener("click", () => {
        for (const other of icons.children) {
          other.setAttribute("aria-checked", String(other === button));
          /** @type {HTMLElement} */ (other).tabIndex = other === button ? 0 : -1;
        }
      });
      icons.append(button);
    }
    icons.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
      event.preventDefault();
      const buttons = /** @type {HTMLButtonElement[]} */ ([...icons.children]);
      const index = buttons.indexOf(/** @type {HTMLButtonElement} */ (document.activeElement));
      const step = event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 1;
      const next = buttons[(index + step + buttons.length) % buttons.length];
      next.click();
      next.focus();
    });
    const iconField = div("table-gminfo-card__field");
    const iconLabel = document.createElement("span");
    iconLabel.textContent = t("gminfo.fieldIcon");
    iconField.append(iconLabel, icons);
    form.append(iconField);
    const section = document.createElement("input");
    section.type = "checkbox";
    section.className = "table-gminfo-card__section";
    section.checked = object.isSection;
    const sectionLabel = document.createElement("label");
    sectionLabel.className = "table-gminfo-card__check";
    sectionLabel.append(section, document.createTextNode(t("gminfo.fieldSection")));
    form.append(sectionLabel);
    const text = document.createElement("textarea");
    text.className = "table-gminfo-card__text";
    text.value = object.data.data?.text || "";
    text.rows = 10;
    form.append(labelled(t("gminfo.fieldText"), text));
    const hint = document.createElement("p");
    hint.className = "table-gminfo-card__hint";
    hint.textContent = t("gminfo.markdownHint");
    form.append(hint);
    return form;
  }

  _save() {
    const object = this.object;
    if (!object || !this.editing || this.readOnly) return;
    const field = (/** @type {string} */ selector) => this.element.querySelector(selector);
    const name = /** @type {HTMLInputElement} */ (field(".table-gminfo-card__heading")).value.trim();
    const text = /** @type {HTMLTextAreaElement} */ (field(".table-gminfo-card__text")).value;
    const section = /** @type {HTMLInputElement} */ (field(".table-gminfo-card__section")).checked;
    const checked = /** @type {HTMLElement | null} */ (field('[role="radio"][aria-checked="true"]'));
    const values = { text, icon: checked?.dataset.icon || "info", section };
    const initial = this._initial || {};
    /** @type {Record<string, any>} */
    const data = {};
    for (const [key, value] of Object.entries(values)) {
      if (value !== initial[/** @type {keyof typeof initial} */ (key)]) data[key] = value;
    }
    /** @type {import("./types.js").ObjectPatch} */
    const patch = {};
    if (Object.keys(data).length) patch.data = data;
    // Like the data: only a heading the GM changed, so a rename made meanwhile stays.
    if (name !== initial.name) patch.name = name;
    this.editing = false;
    if (Object.keys(patch).length) this.actions.save(object, patch);
    this.render();
    this.place();
  }

  _cancel() {
    this.editing = false;
    this.render();
    this.place();
  }

  /**
   * Whether a key pressed with the focus at `target` is the table's: the focus is on the card
   * itself or its text, not in the form, on a field, a button or a link.
   * @param {EventTarget | null} target
   */
  keysPass(target) {
    if (typeof Node === "undefined" || !(target instanceof Node) || !this.element.contains(target) || this.editing) return false;
    const element = target instanceof Element ? target : target.parentElement;
    return !element?.closest("button, a[href], input, textarea, select, [role='radio'], form");
  }

  /** @param {KeyboardEvent} event */
  _onKey(event) {
    if (event.key === "Escape") {
      event.preventDefault();
      if (this.editing) this._cancel();
      else this.actions.close();
    } else if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && this.editing) {
      event.preventDefault();
      this._save();
    } else if (event.ctrlKey || event.metaKey || event.altKey) {
      // Shortcuts with a modifier still reach the table (copy, the search, ...).
      return;
    } else if (this.keysPass(event.target)) {
      if ((event.key === "PageDown" || event.key === "PageUp") && this._text) {
        event.preventDefault();
        this._restoring?.user();
        const page = Math.max(40, this._text.clientHeight - 40);
        this._text.scrollBy({ top: event.key === "PageDown" ? page : -page });
      }
      // Read, not typed: the table's keys (pan, M, the dice keys) work as on the map.
      return;
    }
    // Typed in the form or on a control, no key is a table shortcut (pan keys, M, Delete).
    event.stopPropagation();
  }

  /**
   * Put the card on screen (the viewport's coordinates), clear of the chrome (`placeCard`):
   * attached, beside its pin at `pin`; detached, where it is. On phones the CSS makes it a bottom
   * sheet. Without arguments it places itself again with the last ones (its size changed).
   * @param {{x: number, y: number} | null} [pin]  the pin on screen
   * @param {{width: number, height: number}} [view]
   * @param {ScreenBox[]} [obstacles]  the chrome over the table
   */
  place(pin = this._placeArgs?.pin ?? null, view = this._placeArgs?.view, obstacles = this._placeArgs?.obstacles ?? []) {
    if (!view || !this.isOpen) return;
    this._placeArgs = { pin, view, obstacles };
    // Its own width (the CSS's), unless the chrome leaves less room (below).
    this.element.style.width = "";
    if (this.isPhone) {
      this.element.style.transform = "";
      this._placeSheet(view, obstacles);
      return;
    }
    this.element.style.bottom = "";
    this.element.style.maxHeight = "";
    this.element.classList.remove("is-raised");
    const size = { width: this.element.offsetWidth, height: this.element.offsetHeight };
    const attached = this.attached && !!pin;
    const where = attached ? { pin } : { at: this._at ?? pin };
    let { x, y, width, side } = placeCard(size, view, obstacles, where);
    if (width < size.width) {
      // Narrower, the text wraps more: placed again with the height it has now.
      this.element.style.width = `${Math.floor(width)}px`;
      ({ x, y, width, side } = placeCard({ width: Math.floor(width), height: this.element.offsetHeight }, view, obstacles, where));
    }
    this._at = { x, y };
    this.element.classList.toggle("is-left", side === "left");
    // The beak points at the pin only while the card sits right beside it.
    this.element.classList.toggle("has-beak", side !== null);
    this.element.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    if (side && pin) this.element.style.setProperty("--beak-y", `${Math.max(14, Math.min(this.element.offsetHeight - 28, pin.y - y - 7))}px`);
  }

  /**
   * On a phone the card is a bottom sheet above the HUD bar (gminfo.css). Sheets docked there too
   * (the Inspector, collapsed or open, the dice log) lie above it: the card sits on top of them
   * while that leaves it room for its head and a few lines. Where they leave less (the open
   * Inspector and the dice log on a short phone) it stays in its place and comes to the front
   * (`is-raised`), so its × is never covered; its × or Escape then uncovers them. The character
   * panel covers the whole phone and is not docked: the card waits behind it.
   * @param {{width: number, height: number}} view
   * @param {ScreenBox[]} obstacles
   */
  _placeSheet(view, obstacles) {
    const half = view.height / 2;
    // Sheets reach up from the bottom (the Inspector stacks above the dice log); the map panel
    // hangs from the top; the character panel covers everything.
    const docked = obstacles.filter((box) => box.bottom >= half && box.top > CARD_TOP);
    const ceiling = Math.max(CARD_TOP, ...obstacles.filter((box) => box.bottom < half).map((box) => box.bottom + SHEET_GAP));
    const top = Math.min(...docked.map((box) => box.top));
    // The card's border is outside its max-height.
    const room = top - SHEET_GAP - ceiling - 4;
    const above = docked.length > 0 && room >= SHEET_MIN_HEIGHT;
    this.element.style.bottom = above ? `${Math.round(view.height - top + SHEET_GAP)}px` : "";
    this.element.style.maxHeight = above ? `min(52vh, ${Math.round(room)}px)` : "";
    this.element.classList.toggle("is-raised", docked.length > 0 && !above);
  }

  /** Room the card takes at the bottom of the view (the phone's sheet), else 0. */
  get reservedBottom() {
    return this.isOpen && this.isPhone ? this.element.offsetHeight + CARD_HUD_ROOM : 0;
  }
}

function spacer() {
  return div("table-gminfo-card__spacer");
}

/**
 * @param {string} label
 * @param {() => void} action
 * @param {boolean} [primary]
 */
function textButton(label, action, primary = false) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = `table-gminfo-card__button${primary ? " is-primary" : ""}`;
  button.textContent = label;
  button.addEventListener("click", action);
  return button;
}

/**
 * @param {string} text
 * @param {HTMLElement} control
 */
function labelled(text, control) {
  const label = document.createElement("label");
  label.className = "table-gminfo-card__field";
  const caption = document.createElement("span");
  caption.textContent = text;
  label.append(caption, control);
  return label;
}
