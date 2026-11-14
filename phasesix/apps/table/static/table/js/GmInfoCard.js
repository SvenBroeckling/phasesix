// @ts-check
import { t } from "./i18n.js";
import { gmInfoIcon, icon } from "./objects/icons.js";

/** @typedef {import("./objects/GmInfoObject.js").GmInfoObject} GmInfoObject */

/** The icons a GM info may have (`protocol.GMINFO_ICONS`), in the form's order. */
export const GM_INFO_ICONS = /** @type {const} */ (["info", "clue", "person", "secret", "creature", "danger"]);
/** The card is a bottom sheet below this width (the table's phone breakpoint). */
const PHONE_QUERY = "(max-width: 576px)";
const CARD_GAP = 24;
const EDGE = 16;
/** Room for the HUD bar below the card. */
const HUD_ROOM = 72;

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
 */

/**
 * The expanded GM info: a card in the overlay (screen space) next to its pin, with the rendered
 * Markdown, or its edit form. On phones it is a bottom sheet above the HUD bar. Keys typed in it
 * stay in it; Escape closes it (or cancels the form), Ctrl/⌘+Enter saves the form. Read-only
 * (`actions.readOnly`) it shows the text alone.
 */
export class GmInfoCard {
  /**
   * @param {HTMLElement} overlay
   * @param {GmInfoCardActions} actions
   */
  constructor(overlay, actions) {
    this.actions = actions;
    this.element = document.createElement("article");
    this.element.className = "table-gminfo-card";
    this.element.hidden = true;
    this.element.setAttribute("role", "dialog");
    this.element.id = "table-gminfo-card";
    this.element.setAttribute("aria-labelledby", "table-gminfo-card-title");
    overlay.append(this.element);
    /** @type {GmInfoObject | null} */
    this.object = null;
    this.editing = false;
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
    this.object = object;
    this.editing = editing && !this.readOnly;
    this.render();
    this.element.hidden = false;
    if (editing) /** @type {HTMLInputElement | null} */ (this.element.querySelector(".table-gminfo-card__heading"))?.focus();
  }

  hide() {
    this.element.hidden = true;
    this.object = null;
    this.editing = false;
    this.element.replaceChildren();
  }

  /** Draw the card for the current object again (after a change from the server). */
  render() {
    const object = this.object;
    if (!object) return;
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
    if (!this.editing && !readOnly) actions.append(iconButton("pencil", t("gminfo.edit"), () => this.actions.edit(object)));
    actions.append(iconButton("cross", t("gminfo.close"), () => this.actions.close()));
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
    this.element.replaceChildren(head, body, foot);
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
    }
    // Typed in the card, no key is a table shortcut (pan keys, M, Delete).
    event.stopPropagation();
  }

  /**
   * Put the card next to its pin at screen point `at` (the viewport's coordinates): right of it
   * when it fits, else left, kept inside the view; on phones the CSS makes it a bottom sheet.
   * @param {{x: number, y: number}} [at]
   * @param {{width: number, height: number}} [view]
   */
  place(at = this._at, view = this._view) {
    if (!at || !view || !this.isOpen) return;
    this._at = at;
    this._view = view;
    if (this.isPhone) {
      this.element.style.transform = "";
      return;
    }
    const width = this.element.offsetWidth;
    const height = this.element.offsetHeight;
    const right = at.x + CARD_GAP + width <= view.width - EDGE;
    const x = right ? at.x + CARD_GAP : Math.max(EDGE, at.x - CARD_GAP - width);
    const y = Math.max(EDGE + 40, Math.min(at.y - 32, view.height - height - HUD_ROOM));
    this.element.classList.toggle("is-left", !right);
    this.element.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    this.element.style.setProperty("--beak-y", `${Math.max(14, Math.min(height - 28, at.y - y - 7))}px`);
  }

  /** Room the card takes at the bottom of the view (the phone's sheet), else 0. */
  get reservedBottom() {
    return this.isOpen && this.isPhone ? this.element.offsetHeight + HUD_ROOM : 0;
  }
}

/** @param {string} className */
function div(className) {
  const element = document.createElement("div");
  element.className = className;
  return element;
}

function spacer() {
  return div("table-gminfo-card__spacer");
}

/**
 * @param {import("./objects/icons.js").IconName} name
 * @param {string} label
 * @param {() => void} action
 */
function iconButton(name, label, action) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "table-gminfo-card__icon-button";
  button.setAttribute("aria-label", label);
  button.title = label;
  button.append(icon(name));
  button.addEventListener("click", action);
  return button;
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
