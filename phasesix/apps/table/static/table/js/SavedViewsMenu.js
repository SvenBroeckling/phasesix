// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";
import { effectArt } from "./objects/effectArt.js";
import { markerArt } from "./objects/markerStyles.js";

/** @typedef {import("./types.js").StartView} StartView */
/** @typedef {import("./types.js").SavedView} SavedView */

/** How many views one user may keep on a table (the server's limit). */
export const MAX_SAVED_VIEWS = 24;
/** Longest name of a saved view (the server's limit). */
export const MAX_VIEW_NAME = 60;
/** A first press on × arms the delete for this long; a second one deletes. */
const ARM_MS = 3000;

/**
 * What the popup does; the table supplies the camera and the server side.
 * @typedef {Object} SavedViewsActions
 * @property {(view: StartView) => void} go  fly the camera to a view
 * @property {(name: string) => void} save  save the current view under a name
 * @property {(id: string, name: string) => void} rename
 * @property {(id: string) => void} remove
 * @property {(view: StartView | null) => void} setStart  GM: make a view the start view, or clear it
 * @property {() => StartView} [current]  the view on screen now (centre and zoom), for the GM's
 *   "use this view as the start view"
 * @property {() => MarkerGroup[]} [markers]  the markers the user sees, by owner (`markerGroups`)
 * @property {(id: string) => void} [goToMarker]  fly the camera to a marker (and select it if the
 *   user may edit it)
 */

/**
 * A marker as the popup lists it.
 * @typedef {Object} MarkerEntry
 * @property {string} id
 * @property {string} label  its name, else its style's name
 * @property {string} group  `position` or `effect`
 * @property {string} style
 * @property {string} color  its colour (`objectMarkerColor`)
 * @property {number | null} ownerId  who placed it (`created_by_id`)
 */

/**
 * One owner's markers: the GMs', one player's, or everyone else's ("Others").
 * @typedef {Object} MarkerGroup
 * @property {string} key  "gm", the player's user id or "others"
 * @property {string} name  the heading
 * @property {string | null} color  the owner's colour for the heading, null for mixed owners
 * @property {MarkerEntry[]} markers
 */

/**
 * The "Saved views" popup of the HUD's viewfinder button. A start view row at the top (go, and
 * for the GM clear), then the user's own named views (click flies there; the GM's star makes one
 * the start view; pencil or double click renames; × twice deletes), then an inline name field
 * that saves the current view, and below it the markers on the table by owner (click flies there). It stays open while the user hops between views and closes on
 * Escape, a press outside or window blur; focus returns to the button.
 *
 * Keys: Up/Down move between the rows, Left/Right between a row's controls, F2 renames,
 * Delete deletes (twice), Tab cycles inside the popup.
 */
export class SavedViewsMenu {
  /**
   * @param {HTMLElement} root  element the popup is positioned in
   * @param {HTMLButtonElement} button  opens the popup
   * @param {SavedViewsActions} actions
   */
  constructor(root, button, actions) {
    this.root = root;
    this.button = button;
    this.actions = actions;
    /** @type {SavedView[]} */
    this.views = [];
    /** @type {StartView | null} */
    this.startView = null;
    /** The GM sees the stars and may clear the start view. */
    this.canSetStart = false;
    /** The user saves, renames and removes views; else the popup only goes to them. */
    this.canSave = true;
    /** The row being renamed, by view id. */
    /** @type {string | null} */
    this._renaming = null;
    /** The row whose × was pressed once. */
    /** @type {string | null} */
    this._armed = null;
    this._armTimer = 0;
    /** The name the save field was prefilled with; it follows the list until the user types. */
    this._autoName = "";

    this.element = document.createElement("div");
    this.element.className = "table-menu table-views";
    this.element.id = "table-saved-views";
    this.element.setAttribute("role", "dialog");
    this.element.setAttribute("aria-label", t("views.title"));
    this.element.hidden = true;
    this.element.addEventListener("contextmenu", (event) => event.preventDefault());
    // The table's own shortcuts (Delete, M, arrows, ...) never see keys typed in here.
    this.element.addEventListener("keydown", (event) => event.stopPropagation());

    const head = document.createElement("div");
    head.className = "table-views__head";
    head.textContent = t("views.title");
    /** The start view row, or a muted line without one. */
    this.startRow = document.createElement("div");
    this.startRow.className = "table-views__start";
    this.list = document.createElement("ul");
    this.list.className = "table-views__list";
    this.list.setAttribute("aria-label", t("views.mine"));
    this.empty = document.createElement("p");
    this.empty.className = "table-views__empty";
    this.empty.textContent = t("views.empty");

    this.form = document.createElement("form");
    this.form.className = "table-views__save";
    this.nameInput = document.createElement("input");
    this.nameInput.type = "text";
    this.nameInput.className = "table-views__input";
    this.nameInput.maxLength = MAX_VIEW_NAME;
    this.nameInput.enterKeyHint = "done";
    this.nameInput.autocomplete = "off";
    this.nameInput.spellcheck = false;
    this.nameInput.setAttribute("aria-label", t("views.nameLabel"));
    this.nameInput.addEventListener("focus", () => this.nameInput.select());
    this.saveButton = document.createElement("button");
    this.saveButton.type = "submit";
    this.saveButton.className = "table-views__save-button";
    this.saveButton.title = t("views.save");
    this.saveButton.setAttribute("aria-label", t("views.save"));
    this.saveButton.append(icon("camera"));
    this.form.append(this.nameInput, this.saveButton);
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this._save();
    });
    this.full = document.createElement("p");
    this.full.className = "table-views__empty";
    this.full.textContent = t("views.full", { max: MAX_SAVED_VIEWS });

    /** The markers the user sees, by owner; hidden without any. */
    this.markers = document.createElement("div");
    this.markers.className = "table-views__markers";
    this.markers.hidden = true;

    this.element.append(head, this.startRow, this.list, this.empty, this.form, this.full, this.markers);
    root.append(this.element);

    button.setAttribute("aria-haspopup", "dialog");
    button.setAttribute("aria-controls", this.element.id);
    button.setAttribute("aria-expanded", "false");
    button.addEventListener("keydown", (event) => {
      if (!this.enabled || (event.key !== "ArrowDown" && event.key !== "ArrowUp")) return;
      event.preventDefault();
      this.open();
    });

    /** Off for viewers: the button then only jumps to the start view. */
    this.enabled = true;
    this._onOutside = (/** @type {Event} */ event) => {
      const target = /** @type {Node} */ (event.target);
      if (!this.element.contains(target) && !this.button.contains(target)) this.close();
    };
    this._onKey = (/** @type {KeyboardEvent} */ event) => this._key(event);
    this._onClose = () => this.close();
  }

  get isOpen() {
    return !this.element.hidden;
  }

  /** @param {boolean} enabled  the user may have saved views (not a viewer) */
  setEnabled(enabled) {
    this.enabled = enabled;
    if (!enabled) this.close();
    if (enabled) {
      this.button.setAttribute("aria-haspopup", "dialog");
      this.button.setAttribute("aria-controls", this.element.id);
    } else {
      this.button.removeAttribute("aria-haspopup");
      this.button.removeAttribute("aria-controls");
    }
  }

  /**
   * Show the user's views and the table's start view; an open popup follows along.
   * @param {{views: SavedView[], startView: StartView | null, canSetStart: boolean, canSave?: boolean}} state
   *   `canSave` false (a read-only table): the views and markers are only gone to
   */
  setState({ views, startView, canSetStart, canSave = true }) {
    // The server's echo of a change shown already: nothing to redraw under the pointer.
    const same =
      canSetStart === this.canSetStart &&
      canSave === this.canSave &&
      JSON.stringify(startView) === JSON.stringify(this.startView) &&
      JSON.stringify(views) === JSON.stringify(this.views);
    if (same) return;
    this.views = views;
    this.startView = startView;
    this.canSetStart = canSetStart;
    this.canSave = canSave;
    if (!canSave) this._renaming = null;
    if (this._armed && !views.some((view) => view.id === this._armed)) this._armed = null;
    if (this._renaming && !views.some((view) => view.id === this._renaming)) this._renaming = null;
    if (this.nameInput.value === this._autoName) this._prefill();
    if (this.isOpen && !this._renaming) this._render();
  }

  /** The table's markers changed: an open popup shows them anew. */
  refreshMarkers() {
    if (this.isOpen && !this._renaming) this._render();
  }

  toggle() {
    if (this.isOpen) this.close(true);
    else this.open();
  }

  open() {
    if (this.isOpen || !this.enabled) return;
    this._renaming = null;
    this._disarm();
    this._prefill();
    this._render();
    this.element.hidden = false;
    this.button.setAttribute("aria-expanded", "true");
    this.button.classList.add("is-active");
    this._position();
    (this._rows()[0]?.[0] ?? (this.canSave ? this.nameInput : null))?.focus({ preventScroll: true });

    window.addEventListener("pointerdown", this._onOutside, true);
    window.addEventListener("keydown", this._onKey, true);
    window.addEventListener("resize", this._onClose);
    window.addEventListener("blur", this._onClose);
  }

  /** @param {boolean} [returnFocus]  move focus back to the button */
  close(returnFocus = false) {
    if (!this.isOpen) return;
    this.element.hidden = true;
    this._renaming = null;
    this._disarm();
    this.button.setAttribute("aria-expanded", "false");
    this.button.classList.remove("is-active");
    window.removeEventListener("pointerdown", this._onOutside, true);
    window.removeEventListener("keydown", this._onKey, true);
    window.removeEventListener("resize", this._onClose);
    window.removeEventListener("blur", this._onClose);
    if (returnFocus) this.button.focus({ preventScroll: true });
  }

  // ---- Rendering ----

  _render() {
    // Keep the focus on the same control of the same row across a re-render.
    const active = /** @type {HTMLElement | null} */ (document.activeElement);
    const focusRow = active?.closest?.("[data-view]")?.getAttribute("data-view") ?? null;
    const focusMarker = active?.closest?.("[data-marker]")?.getAttribute("data-marker") ?? null;
    const focusPart = active?.dataset?.part ?? null;

    this._renderStart();
    const startId = this._startViewId();
    this.list.replaceChildren(...this.views.map((view) => this._row(view, view.id === startId)));
    this.list.hidden = !this.views.length;
    // "No saved views yet." only where one can be saved: not in a preview or on a locked table.
    this.empty.hidden = !!this.views.length || !this.canSave;
    const full = this.views.length >= MAX_SAVED_VIEWS;
    this.form.hidden = full || !this.canSave;
    this.full.hidden = !full || !this.canSave;
    this._renderMarkers();
    if (this.isOpen) this._position();

    if (focusMarker && this.element.contains(active) === false) {
      /** @type {HTMLElement | null} */ (
        this.markers.querySelector(`[data-marker="${CSS.escape(focusMarker)}"] [data-part="go"]`)
      )?.focus({ preventScroll: true });
    }

    if (focusRow && focusPart && this.element.contains(active) === false) {
      const selector = `[data-view="${CSS.escape(focusRow)}"] [data-part="${focusPart}"]`;
      /** @type {HTMLElement | null} */ (this.element.querySelector(selector))?.focus({ preventScroll: true });
    }
  }

  _renderMarkers() {
    const groups = (this.actions.markers?.() ?? []).filter((group) => group.markers.length);
    this.markers.hidden = !groups.length;
    if (!groups.length) {
      this.markers.replaceChildren();
      return;
    }
    const head = document.createElement("div");
    head.className = "table-views__head";
    head.textContent = t("views.markers");
    const parts = [head];
    for (const group of groups) {
      const owner = document.createElement("div");
      owner.className = "table-views__owner";
      owner.id = `table-views-owner-${group.key}`;
      owner.textContent = group.name;
      if (group.color) owner.style.setProperty("--owner-color", group.color);
      const list = document.createElement("ul");
      list.className = "table-views__list";
      list.setAttribute("aria-labelledby", owner.id);
      list.append(...group.markers.map((marker) => this._markerRow(marker)));
      parts.push(owner, list);
    }
    this.markers.replaceChildren(...parts);
  }

  /** @param {MarkerEntry} marker */
  _markerRow(marker) {
    const row = document.createElement("li");
    row.className = "table-views__row table-views__marker";
    row.dataset.marker = marker.id;
    const go = this._part("go", "table-views__go", t("views.goMarker", { name: marker.label }));
    go.title = marker.label;
    const art = document.createElement("span");
    art.className = "table-views__marker-icon";
    art.style.setProperty("--marker-color", marker.color);
    art.append(markerIcon(marker.group, marker.style));
    const name = document.createElement("span");
    name.className = "table-views__name";
    name.textContent = marker.label;
    go.append(art, name);
    go.addEventListener("click", () => this.actions.goToMarker?.(marker.id));
    row.append(go);
    return row;
  }

  /**
   * The start view: go there; for the GM also make the view on screen the start view (or replace
   * the start view with it) and remove it. Without a start view the GM gets the one button that
   * sets it, everyone else a muted line.
   */
  _renderStart() {
    this.startRow.replaceChildren();
    this.startRow.dataset.view = "start";
    this.startRow.classList.toggle("is-gm", this.canSetStart);
    const view = this.startView;
    const current = this.canSetStart && this.actions.current ? this.actions.current : null;
    if (!view) {
      const none = document.createElement("p");
      none.className = "table-views__empty";
      none.textContent = t("views.startNone");
      this.startRow.append(none);
      if (current) {
        const use = this._part("use", "table-views__go table-views__start-use", t("views.startUseCurrent"));
        use.append(icon("viewfinder"));
        const text = document.createElement("span");
        text.className = "table-views__name";
        text.textContent = t("views.startUseCurrent");
        use.append(text);
        use.addEventListener("click", () => this.actions.setStart(current()));
        this.startRow.append(use);
      }
      return;
    }
    const go = this._part("go", "table-views__go table-views__go--start", t("views.startGo"));
    go.append(icon("viewfinder"));
    const label = document.createElement("span");
    label.className = "table-views__name";
    // Which of the user's views it is, when it sits exactly on one.
    const named = this.views.find((saved) => saved.id === this._startViewId());
    label.textContent = named ? t("views.startOn", { name: named.name }) : t("views.start");
    go.append(label);
    go.addEventListener("click", () => this.actions.go(view));
    this.startRow.append(go);
    if (current) {
      const replace = this._part("replace", "table-views__tool table-views__replace", t("views.startReplace"));
      replace.append(icon("camera"));
      replace.addEventListener("click", () => this.actions.setStart(current()));
      this.startRow.append(replace);
    }
    if (this.canSetStart) {
      const clear = this._part("clear", "table-views__tool table-views__delete", t("views.startClear"));
      clear.append(icon("cross"));
      clear.addEventListener("click", () => this._armOrRun("start", () => this.actions.setStart(null)));
      this._showArmed(this.startRow, clear, "start", t("views.startClear"));
      this.startRow.append(clear);
    }
  }

  /**
   * @param {SavedView} view
   * @param {boolean} isStart  the start view sits exactly here
   */
  _row(view, isStart) {
    const row = document.createElement("li");
    row.className = "table-views__row";
    row.dataset.view = view.id;
    row.classList.toggle("is-start", isStart);

    if (this.canSetStart) {
      const star = this._part(
        "star",
        "table-views__tool table-views__star",
        t(isStart ? "views.isStart" : "views.makeStart"),
      );
      star.setAttribute("aria-pressed", String(isStart));
      star.append(icon(isStart ? "star" : "starOutline"));
      star.addEventListener("click", () => this.actions.setStart(isStart ? null : pick(view)));
      row.append(star);
    }

    if (this._renaming === view.id) {
      row.append(this._renameInput(view));
    } else {
      const go = this._part("go", "table-views__go", t("views.go", { name: view.name }));
      go.title = view.name;
      const name = document.createElement("span");
      name.className = "table-views__name";
      name.textContent = view.name;
      go.append(name);
      go.addEventListener("click", () => this.actions.go(pick(view)));
      go.addEventListener("dblclick", () => this._startRename(view.id));
      row.append(go);
      if (!this.canSave) return row;

      const edit = this._part("rename", "table-views__tool table-views__edit", t("views.rename"));
      edit.append(icon("pencil"));
      edit.addEventListener("click", () => this._startRename(view.id));
      row.append(edit);
    }

    const remove = this._part("delete", "table-views__tool table-views__delete", t("views.delete"));
    remove.append(icon("cross"));
    remove.addEventListener("click", () => this._armOrRun(view.id, () => this.actions.remove(view.id)));
    this._showArmed(row, remove, view.id, t("views.delete"));
    row.append(remove);
    return row;
  }

  /** @param {SavedView} view */
  _renameInput(view) {
    const input = document.createElement("input");
    input.type = "text";
    input.className = "table-views__input table-views__rename";
    input.dataset.part = "go";
    input.value = view.name;
    input.maxLength = MAX_VIEW_NAME;
    input.enterKeyHint = "done";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.setAttribute("aria-label", t("views.rename"));
    let done = false;
    /** @param {boolean} keep */
    const finish = (keep) => {
      if (done) return;
      done = true;
      const name = input.value.trim();
      this._renaming = null;
      if (keep && name && name !== view.name) this.actions.rename(view.id, name);
      this._render();
      /** @type {HTMLElement | null} */ (
        this.list.querySelector(`[data-view="${CSS.escape(view.id)}"] [data-part="go"]`)
      )?.focus({ preventScroll: true });
    };
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        finish(true);
      } else if (event.key === "Escape") {
        event.preventDefault();
        finish(false);
      }
    });
    input.addEventListener("blur", () => finish(true));
    return input;
  }

  /** @param {string} id */
  _startRename(id) {
    if (!this.canSave) return;
    this._disarm();
    this._renaming = id;
    this._render();
    const input = /** @type {HTMLInputElement | null} */ (this.list.querySelector(".table-views__rename"));
    input?.focus({ preventScroll: true });
    input?.select();
  }

  /**
   * A small icon or text button that is one "part" of a row (for keyboard moves).
   * @param {string} part
   * @param {string} className
   * @param {string} label
   */
  _part(part, className, label) {
    const element = document.createElement("button");
    element.type = "button";
    element.className = className;
    element.dataset.part = part;
    element.setAttribute("aria-label", label);
    if (!className.includes("table-views__go")) element.title = label;
    return element;
  }

  // ---- Deleting: press twice ----

  /**
   * @param {string} id  view id, or "start"
   * @param {() => void} run
   */
  _armOrRun(id, run) {
    if (this._armed === id) {
      this._disarm();
      run();
      return;
    }
    this._disarm();
    this._armed = id;
    this._armTimer = window.setTimeout(() => {
      this._disarm();
      if (this.isOpen && !this._renaming) this._render();
    }, ARM_MS);
    this._render();
  }

  _disarm() {
    window.clearTimeout(this._armTimer);
    this._armed = null;
  }

  /**
   * @param {HTMLElement} row
   * @param {HTMLButtonElement} button
   * @param {string} id
   * @param {string} label
   */
  _showArmed(row, button, id, label) {
    const armed = this._armed === id;
    row.classList.toggle("is-armed", armed);
    const text = armed ? t("views.confirmDelete") : label;
    button.title = text;
    button.setAttribute("aria-label", text);
  }

  // ---- Saving ----

  _save() {
    const name = this.nameInput.value.trim() || this._nextName();
    if (this.views.length >= MAX_SAVED_VIEWS) return;
    this.actions.save(name.slice(0, MAX_VIEW_NAME));
    // Ready for the next one (the list has the new view by now).
    this._prefill();
    this.nameInput.select();
  }

  _prefill() {
    this._autoName = this._nextName();
    this.nameInput.value = this._autoName;
  }

  /** "View 3": the first free number after the user's views. */
  _nextName() {
    const names = new Set(this.views.map((view) => view.name));
    let number = this.views.length + 1;
    while (names.has(t("views.defaultName", { number }))) number += 1;
    return t("views.defaultName", { number });
  }

  /** The id of the named view the start view sits on, if any. */
  _startViewId() {
    const start = this.startView;
    if (!start) return null;
    return this.views.find((view) => sameView(view, start))?.id ?? null;
  }

  // ---- Keyboard and layout ----

  /** Each row's focusable controls, top to bottom. */
  _rows() {
    return [...this.element.querySelectorAll(".table-views__start, .table-views__row, .table-views__save")]
      .filter((row) => !(/** @type {HTMLElement} */ (row).hidden))
      .map((row) => /** @type {HTMLElement[]} */ ([...row.querySelectorAll("button, input")]))
      .filter((controls) => controls.length);
  }

  /** @param {KeyboardEvent} event */
  _key(event) {
    const active = /** @type {HTMLElement} */ (document.activeElement);
    const inside = this.element.contains(active);
    const typing = active instanceof HTMLInputElement;
    if (event.key === "Escape") {
      // The rename field handles its own Escape (cancel).
      if (typing && active.classList.contains("table-views__rename")) return;
      this.close(true);
    } else if (event.key === "Tab") {
      const controls = this._rows().flat();
      if (!controls.length) return;
      const index = controls.indexOf(active);
      const next = event.shiftKey ? index - 1 : index + 1;
      controls[(next + controls.length) % controls.length].focus();
    } else if (!inside) {
      return;
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      const rows = this._rows();
      const rowIndex = rows.findIndex((controls) => controls.includes(active));
      const step = event.key === "ArrowDown" ? 1 : -1;
      const target = rows[(rowIndex + step + rows.length) % rows.length];
      const part = active.dataset.part;
      (target.find((control) => control.dataset.part === part) ?? target.find((c) => c.dataset.part === "go") ?? target[0]).focus();
    } else if (typing) {
      return; // Left/Right, Home/End and Delete edit the text
    } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      const row = this._rows().find((controls) => controls.includes(active)) ?? [];
      const step = event.key === "ArrowRight" ? 1 : -1;
      row[(row.indexOf(active) + step + row.length) % row.length]?.focus();
    } else if (event.key === "F2" || event.key === "Delete" || event.key === "Backspace") {
      const id = active.closest("[data-view]")?.getAttribute("data-view");
      if (!id) return;
      if (event.key === "F2") {
        if (id !== "start") this._startRename(id);
      } else {
        /** @type {HTMLButtonElement | null} */ (
          active.closest("[data-view]")?.querySelector('[data-part="delete"], [data-part="clear"]')
        )?.click();
      }
    } else {
      return; // Enter / Space activate the focused button natively
    }
    event.preventDefault();
    event.stopPropagation();
  }

  /** Above the button, right-aligned with it, kept inside the root element (as the Add menu). */
  _position() {
    const rootRect = this.root.getBoundingClientRect();
    const anchor = this.button.getBoundingClientRect();
    const { width, height } = this.element.getBoundingClientRect();
    const margin = 8;
    let left = anchor.right - rootRect.left - width;
    let top = anchor.top - rootRect.top - height - 6;
    if (top < margin) top = anchor.bottom - rootRect.top + 6;
    left = Math.max(margin, Math.min(left, rootRect.width - width - margin));
    top = Math.max(margin, Math.min(top, rootRect.height - height - margin));
    this.element.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  }
}

/**
 * A marker's art for its row: an effect's area art (it fills the row's fixed-size icon box) or a
 * position marker's glyph, as the style picker shows them.
 * @param {string} group
 * @param {string} style
 */
export function markerIcon(group, style) {
  return group === "effect" ? effectArt(style) : markerArt(group, style);
}

/**
 * The markers by owner, for the popup: the game master's first (placed by a user whose role here
 * is GM), then each player's, alphabetically by name, then everyone else's (a former player's,
 * or by someone unknown) as "Others" without a colour. Inside a group by label; groups without
 * markers are left out.
 * @param {MarkerEntry[]} markers  the markers the user sees
 * @param {Map<number, string>} players  the campaign's players by user id, with their names
 * @param {(userId: number | null) => string} ownerColor  an owner's colour (`userColor`)
 * @param {Set<number>} gms  the users whose role here is GM (`gm_user_ids`)
 * @returns {MarkerGroup[]}
 */
export function markerGroups(markers, players, ownerColor, gms) {
  const byLabel = (/** @type {MarkerEntry} */ a, /** @type {MarkerEntry} */ b) => a.label.localeCompare(b.label);
  const isGm = (/** @type {MarkerEntry} */ marker) => marker.ownerId != null && gms.has(marker.ownerId);
  const isPlayer = (/** @type {MarkerEntry} */ marker) => marker.ownerId != null && players.has(marker.ownerId) && !isGm(marker);
  /** @type {MarkerGroup[]} */
  const groups = [];
  const gm = markers.filter(isGm).sort(byLabel);
  if (gm.length) {
    const owners = new Set(gm.map((marker) => marker.ownerId));
    const [only] = owners;
    groups.push({ key: "gm", name: t("presence.role.gm"), color: owners.size === 1 ? ownerColor(only ?? null) : null, markers: gm });
  }
  const owned = [...players]
    .filter(([userId]) => !gms.has(userId))
    .map(([userId, name]) => ({ userId, name, markers: markers.filter((marker) => isPlayer(marker) && marker.ownerId === userId).sort(byLabel) }))
    .filter((player) => player.markers.length)
    .sort((a, b) => a.name.localeCompare(b.name));
  for (const player of owned) {
    groups.push({ key: String(player.userId), name: player.name, color: ownerColor(player.userId), markers: player.markers });
  }
  const others = markers.filter((marker) => !isGm(marker) && !isPlayer(marker)).sort(byLabel);
  if (others.length) groups.push({ key: "others", name: t("views.markersOthers"), color: null, markers: others });
  return groups;
}

/**
 * Just the camera part of a saved view.
 * @param {StartView} view
 * @returns {StartView}
 */
function pick({ x, y, scale }) {
  return { x, y, scale };
}

/**
 * Two views show the same (the server rounds x/y to 0.01 and the scale to 0.0001).
 * @param {StartView} a
 * @param {StartView} b
 */
function sameView(a, b) {
  return Math.abs(a.x - b.x) < 0.006 && Math.abs(a.y - b.y) < 0.006 && Math.abs(a.scale - b.scale) < 0.00006;
}
