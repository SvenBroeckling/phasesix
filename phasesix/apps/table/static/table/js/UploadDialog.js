// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";

/**
 * The GM's files on their way to the table, named first, and pictures kept as a handout or a
 * map (a location) of the plot (README "Kept as a handout or location").
 *
 * `UploadDialog` opens before an upload from the Add menu, a drop or a paste: one row per file
 * with a small preview and its name (the object's name, mandatory, at most 120 characters:
 * prefilled from the file name, empty for a pasted picture, whose "image.png" says nothing).
 * One choice above the rows keeps the pictures: as handouts (the default), as maps or not at
 * all; the device remembers it for the next upload once the dialog is confirmed. With several
 * pictures each row has its own choice too, set by the one above until changed. Audio and video
 * are listed with their name and stay on the table only. "Add" uploads every file (one request
 * each), shows each row's progress and closes when all arrived; rows that failed say why and the
 * dialog stays open with "Close". Escape and "Cancel" upload nothing.
 *
 * `KeepAsPrompt` asks the name for a picture already on the table that is to be kept.
 */

/** @typedef {"handout" | "location" | "none"} KeepChoice */
/** @typedef {"campaign" | "adventure"} KeepScope */
/**
 * A file the GM confirmed: its name and how its picture is kept.
 * @typedef {{file: File, name: string, keepAs: KeepChoice}} UploadEntry
 */

/** @type {KeepChoice[]} */
export const KEEP_CHOICES = ["handout", "location", "none"];
/** The server's limit of an object's (and a handout's) name. */
export const MAX_NAME = 120;
const KEEP_KEY = "table:keep-as";
/** The choice made on this page, for when storage refuses it. @type {KeepChoice | null} */
let keepSetting = null;

/** The keep choice of the last confirmed upload on this device; a handout by default. */
export function rememberedKeep() {
  if (keepSetting) return keepSetting;
  try {
    const stored = window.localStorage.getItem(KEEP_KEY);
    if (KEEP_CHOICES.includes(/** @type {KeepChoice} */ (stored))) return /** @type {KeepChoice} */ (stored);
  } catch {
    // no storage: the default
  }
  return "handout";
}

/** @param {KeepChoice} choice */
export function rememberKeep(choice) {
  keepSetting = choice;
  try {
    if (choice === "handout") window.localStorage.removeItem(KEEP_KEY);
    else window.localStorage.setItem(KEEP_KEY, choice);
  } catch {
    // the choice holds for this page
  }
}

/**
 * What a file becomes on the table, by its type as the server reads it.
 * @param {{type: string}} file
 * @returns {"image" | "audio" | "video" | "other"}
 */
export function fileKind(file) {
  const prefix = (file.type || "").split("/")[0];
  return prefix === "image" || prefix === "audio" || prefix === "video" ? prefix : "other";
}

/**
 * A file's name without its extension, as the name field starts; empty for a pasted picture.
 * @param {{name: string}} file
 * @param {boolean} pasted
 */
export function defaultName(file, pasted) {
  if (pasted) return "";
  return (file.name || "").replace(/\.[^./]{1,8}$/, "").trim().slice(0, MAX_NAME);
}

/**
 * What is wrong with a name, as a label key, or null.
 * @param {string} name
 * @returns {"upload.nameMissing" | "upload.nameTooLong" | null}
 */
export function nameProblem(name) {
  const trimmed = name.trim();
  if (!trimmed) return "upload.nameMissing";
  if (trimmed.length > MAX_NAME) return "upload.nameTooLong";
  return null;
}

/** @type {Record<KeepChoice, import("./i18n.js").LabelKey>} */
const CHOICE_LABELS = { handout: "keep.handout", location: "keep.location", none: "keep.none" };

let dialogCount = 0;

/**
 * The dialog shell both prompts share: a modal over the table with a title, a form and its
 * buttons; Escape cancels and Tab stays inside. Keys typed in it never reach the table.
 */
class TableDialog {
  /**
   * @param {HTMLElement} root
   * @param {string} className  the dialog's own class next to `table-file-dialog`
   */
  constructor(root, className) {
    dialogCount += 1;
    this.id = `table-file-dialog-${dialogCount}`;
    this.element = document.createElement("div");
    this.element.className = "table-file-dialog";
    this.element.hidden = true;
    this.form = document.createElement("form");
    this.form.className = `table-file-dialog__box ${className}`;
    this.form.setAttribute("role", "dialog");
    this.form.setAttribute("aria-modal", "true");
    this.form.setAttribute("aria-labelledby", `${this.id}-title`);
    this.form.noValidate = true;
    this.title = document.createElement("h2");
    this.title.className = "table-file-dialog__title";
    this.title.id = `${this.id}-title`;
    this.body = document.createElement("div");
    this.body.className = "table-file-dialog__body";
    this.cancelButton = document.createElement("button");
    this.cancelButton.type = "button";
    this.cancelButton.className = "table-file-dialog__button";
    this.cancelButton.textContent = t("upload.cancel");
    this.cancelButton.addEventListener("click", () => this.cancel());
    this.okButton = document.createElement("button");
    this.okButton.type = "submit";
    this.okButton.className = "table-file-dialog__button is-primary";
    const actions = document.createElement("div");
    actions.className = "table-file-dialog__actions";
    actions.append(this.cancelButton, this.okButton);
    this.form.append(this.title, this.body, actions);
    this.element.append(this.form);
    root.append(this.element);
    this._onKey = (/** @type {KeyboardEvent} */ event) => this._key(event);
    /** @type {Element | null} */
    this._returnFocus = null;
  }

  get isOpen() {
    return !this.element.hidden;
  }

  show() {
    this._returnFocus = document.activeElement;
    this.element.hidden = false;
    window.addEventListener("keydown", this._onKey, true);
  }

  hide() {
    if (!this.isOpen) return;
    this.element.hidden = true;
    window.removeEventListener("keydown", this._onKey, true);
    const back = this._returnFocus;
    if (back instanceof HTMLElement && back.isConnected && back.getClientRects().length) back.focus({ preventScroll: true });
  }

  /** Escape and "Cancel": overridden. */
  cancel() {
    this.hide();
  }

  /** @param {KeyboardEvent} event */
  _key(event) {
    if (event.key === "Escape") {
      event.preventDefault();
      this.cancel();
    } else if (event.key === "Tab") {
      const focusable = /** @type {HTMLElement[]} */ ([...this.form.querySelectorAll("input, select, button, a[href]")]).filter(
        (element) => !(/** @type {HTMLInputElement} */ (element).disabled) && element.getClientRects().length > 0,
      );
      const at = focusable.indexOf(/** @type {HTMLElement} */ (document.activeElement));
      if (at === -1 || (event.shiftKey ? at === 0 : at === focusable.length - 1)) {
        event.preventDefault();
        focusable.at(event.shiftKey ? -1 : 0)?.focus();
      }
    }
    // Typing goes to the fields; the table's shortcuts stay out of it.
    event.stopPropagation();
  }
}

/**
 * One choice among a few as a row of buttons (radio inputs): the keep choice above the rows.
 * @param {string} name
 * @param {string} legendText
 * @param {KeepChoice} value
 * @param {(choice: KeepChoice) => void} onChange
 */
function keepChoices(name, legendText, value, onChange) {
  const fieldset = document.createElement("fieldset");
  fieldset.className = "table-file-dialog__keep";
  const legend = document.createElement("legend");
  legend.textContent = legendText;
  const options = document.createElement("div");
  options.className = "table-file-dialog__segments";
  /** @type {Map<KeepChoice, HTMLInputElement>} */
  const inputs = new Map();
  for (const choice of KEEP_CHOICES) {
    const label = document.createElement("label");
    label.className = "table-file-dialog__segment";
    const input = document.createElement("input");
    input.type = "radio";
    input.name = name;
    input.value = choice;
    input.checked = choice === value;
    input.addEventListener("change", () => {
      if (input.checked) onChange(choice);
    });
    const text = document.createElement("span");
    text.textContent = t(CHOICE_LABELS[choice]);
    label.append(input, text);
    options.append(label);
    inputs.set(choice, input);
  }
  fieldset.append(legend, options);
  return { element: fieldset, inputs };
}

/**
 * Where a kept picture lands, as one line under the choice.
 * @param {KeepChoice} choice
 * @param {KeepScope} scope
 */
function keepHint(choice, scope) {
  if (choice === "none") return t("upload.keepNoneHint");
  const map = choice === "location";
  if (scope === "adventure") return t(map ? "keep.hintAdventureMap" : "keep.hintAdventureHandout");
  return t(map ? "keep.hintCampaignMap" : "keep.hintCampaignHandout");
}

/**
 * @typedef {Object} UploadRow
 * @property {File} file
 * @property {"image" | "audio" | "video" | "other"} kind
 * @property {HTMLLIElement} element
 * @property {HTMLInputElement} input
 * @property {HTMLElement} error
 * @property {HTMLElement} status
 * @property {HTMLSelectElement | null} select  a picture's own keep choice, with several pictures
 * @property {string | null} preview  an object URL to revoke
 */

export class UploadDialog extends TableDialog {
  /** @param {{root: HTMLElement}} options */
  constructor({ root }) {
    super(root, "table-upload-dialog");
    this.title.textContent = t("upload.title");
    this.okButton.textContent = t("upload.add");
    /** @type {UploadRow[]} */
    this.rows = [];
    /** @type {KeepChoice} */
    this.choice = "handout";
    /** @type {((entry: UploadEntry, index: number) => Promise<void>) | null} */
    this._upload = null;
    /** @type {((done: boolean) => void) | null} */
    this._resolve = null;
    this._running = false;
    /** Whether some files arrived before others failed. */
    this._uploaded = false;
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this._confirm();
    });
  }

  /**
   * Ask for the files' names and the keep choice, then upload them with `upload` (one call per
   * file; it throws to report that file's failure).
   * @param {File[]} files
   * @param {{pasted?: boolean, scope?: KeepScope, keep?: boolean}} options  `pasted`: from the
   *   clipboard (no useful file name); `scope`: where kept pictures land; `keep`: whether
   *   pictures may be kept at all
   * @param {(entry: UploadEntry, index: number) => Promise<void>} upload
   * @returns {Promise<boolean>} whether anything was uploaded (false: cancelled)
   */
  open(files, { pasted = false, scope = "campaign", keep = true } = {}, upload) {
    this._finish(false);
    this._upload = upload;
    this._running = false;
    this.choice = rememberedKeep();
    const images = files.filter((file) => fileKind(file) === "image").length;
    const several = images > 1;
    const list = document.createElement("ul");
    list.className = "table-upload-dialog__rows";
    list.setAttribute("aria-label", t("upload.files"));
    this.rows = files.map((file, index) => this._row(file, index, pasted, keep && several));
    list.append(...this.rows.map((row) => row.element));
    this.body.replaceChildren();
    if (keep && images) {
      const hint = document.createElement("p");
      hint.className = "table-file-dialog__hint";
      hint.id = `${this.id}-keep-hint`;
      const choices = keepChoices(`${this.id}-keep`, t(scope === "adventure" ? "upload.keepAdventure" : "upload.keepCampaign"), this.choice, (choice) => {
        this.choice = choice;
        hint.textContent = keepHint(choice, scope);
        for (const row of this.rows) if (row.select) row.select.value = choice;
      });
      choices.element.setAttribute("aria-describedby", hint.id);
      hint.textContent = keepHint(this.choice, scope);
      this.body.append(choices.element, hint);
    }
    this.body.append(list);
    this.cancelButton.hidden = false;
    this.okButton.disabled = false;
    this.okButton.textContent = t("upload.add");
    this.form.classList.remove("is-running");
    this.show();
    // A pasted picture's empty name first, else the first name, ready to be overwritten.
    const first = this.rows.find((row) => !row.input.value) || this.rows[0];
    first?.input.focus({ preventScroll: true });
    if (first?.input.value) first.input.select();
    return new Promise((resolve) => {
      this._resolve = resolve;
    });
  }

  /**
   * @param {File} file
   * @param {number} index
   * @param {boolean} pasted
   * @param {boolean} ownChoice  a select of its own (several pictures)
   * @returns {UploadRow}
   */
  _row(file, index, pasted, ownChoice) {
    const kind = fileKind(file);
    const id = `${this.id}-row-${index}`;
    const element = document.createElement("li");
    element.className = "table-upload-dialog__row";
    element.dataset.kind = kind;
    const thumb = document.createElement("div");
    thumb.className = "table-upload-dialog__thumb";
    thumb.setAttribute("aria-hidden", "true");
    let preview = null;
    if (kind === "image" && typeof URL.createObjectURL === "function") {
      preview = URL.createObjectURL(file);
      const image = document.createElement("img");
      image.alt = "";
      // A file the browser can't show keeps the plain sign instead of a broken picture.
      image.addEventListener("error", () => image.replaceWith(icon("image")), { once: true });
      image.src = preview;
      thumb.append(image);
    } else {
      thumb.append(icon(kind === "audio" ? "music" : kind === "video" ? "play" : "image"));
    }
    const fields = document.createElement("div");
    fields.className = "table-upload-dialog__fields";
    const label = document.createElement("label");
    label.className = "table-upload-dialog__name";
    label.htmlFor = `${id}-name`;
    label.textContent = t("upload.name");
    const source = document.createElement("span");
    source.className = "table-upload-dialog__file";
    source.id = `${id}-file`;
    source.textContent = pasted ? t("upload.pasted") : file.name;
    const input = document.createElement("input");
    input.type = "text";
    input.id = `${id}-name`;
    input.maxLength = MAX_NAME;
    input.required = true;
    input.autocomplete = "off";
    input.spellcheck = false;
    input.value = defaultName(file, pasted);
    const error = document.createElement("p");
    error.className = "table-upload-dialog__error";
    error.id = `${id}-error`;
    error.hidden = true;
    input.setAttribute("aria-describedby", `${source.id} ${error.id}`);
    input.addEventListener("input", () => {
      if (!input.getAttribute("aria-invalid")) return;
      const problem = nameProblem(input.value);
      if (!problem) this._showProblem(row, null);
    });
    const head = document.createElement("div");
    head.className = "table-upload-dialog__head";
    head.append(label, source);
    fields.append(head, input);
    /** @type {HTMLSelectElement | null} */
    let select = null;
    if (kind === "image" && ownChoice) {
      select = document.createElement("select");
      select.className = "table-upload-dialog__choice";
      select.setAttribute("aria-label", t("upload.keepThis", { name: pasted ? t("upload.pasted") : file.name }));
      for (const choice of KEEP_CHOICES) {
        const option = document.createElement("option");
        option.value = choice;
        option.textContent = t(CHOICE_LABELS[choice]);
        select.append(option);
      }
      select.value = this.choice;
      fields.append(select);
    }
    fields.append(error);
    if (kind === "audio" || kind === "video") {
      const note = document.createElement("p");
      note.className = "table-upload-dialog__note";
      note.textContent = t(kind === "audio" ? "upload.audioStays" : "upload.videoStays");
      fields.append(note);
    }
    const status = document.createElement("p");
    status.className = "table-upload-dialog__status";
    status.setAttribute("role", "status");
    status.hidden = true;
    fields.append(status);
    element.append(thumb, fields);
    /** @type {UploadRow} */
    const row = { file, kind, element, input, error, status, select, preview };
    return row;
  }

  /**
   * @param {UploadRow} row
   * @param {"upload.nameMissing" | "upload.nameTooLong" | null} problem
   */
  _showProblem(row, problem) {
    row.error.hidden = !problem;
    row.error.textContent = problem ? t(problem, { count: MAX_NAME }) : "";
    row.element.classList.toggle("is-invalid", !!problem);
    if (problem) row.input.setAttribute("aria-invalid", "true");
    else row.input.removeAttribute("aria-invalid");
  }

  /** The confirmed entries, or null with the rows that miss a name marked and the first focused. */
  entries() {
    /** @type {UploadRow | null} */
    let firstBad = null;
    for (const row of this.rows) {
      const problem = nameProblem(row.input.value);
      this._showProblem(row, problem);
      if (problem && !firstBad) firstBad = row;
    }
    if (firstBad) {
      firstBad.input.focus();
      return null;
    }
    return this.rows.map((row) => ({
      file: row.file,
      name: row.input.value.trim(),
      keepAs: /** @type {KeepChoice} */ (row.kind !== "image" ? "none" : row.select ? row.select.value : this.choice),
    }));
  }

  async _confirm() {
    if (this._running) return;
    if (!this._upload) {
      this._finish(true);
      return;
    }
    const entries = this.entries();
    if (!entries) return;
    if (this.rows.some((row) => row.kind === "image")) rememberKeep(this.choice);
    this._running = true;
    this.form.classList.add("is-running");
    this.cancelButton.hidden = true;
    this.okButton.disabled = true;
    this.okButton.textContent = t("upload.adding");
    for (const row of this.rows) {
      row.input.readOnly = true;
      if (row.select) row.select.disabled = true;
    }
    for (const input of this.body.querySelectorAll("fieldset input")) /** @type {HTMLInputElement} */ (input).disabled = true;
    const upload = this._upload;
    const results = await Promise.all(
      entries.map(async (entry, index) => {
        const row = this.rows[index];
        this._status(row, "is-busy", t("upload.busy"));
        try {
          await upload(entry, index);
          this._status(row, "is-done", t("upload.done"));
          return true;
        } catch (error) {
          this._status(row, "is-failed", error instanceof Error ? error.message : String(error));
          return false;
        }
      }),
    );
    this._running = false;
    if (results.every(Boolean)) {
      this._finish(true);
      return;
    }
    // Some failed: they stay listed with their reason until the GM closes the dialog.
    this.okButton.disabled = false;
    this.okButton.textContent = t("upload.close");
    this._upload = null;
    this._uploaded = results.some(Boolean);
    this.okButton.focus();
  }

  /**
   * @param {UploadRow} row
   * @param {string} state
   * @param {string} text
   */
  _status(row, state, text) {
    row.element.classList.remove("is-busy", "is-done", "is-failed");
    row.element.classList.add(state);
    row.status.hidden = false;
    row.status.textContent = text;
  }

  cancel() {
    if (this._running) return;
    this._finish(!!this._uploaded);
  }

  /** @param {boolean} done */
  _finish(done) {
    for (const row of this.rows) if (row.preview) URL.revokeObjectURL(row.preview);
    this.hide();
    this._uploaded = false;
    const resolve = this._resolve;
    this._resolve = null;
    resolve?.(done);
  }
}

/**
 * "Keep as handout…" / "Keep as map…" of a picture on the table: its name, prefilled with the
 * object's, and where the handout or map will be; resolves with the name or null.
 */
export class KeepAsPrompt extends TableDialog {
  /** @param {{root: HTMLElement}} options */
  constructor({ root }) {
    super(root, "table-keep-dialog");
    this.input = document.createElement("input");
    this.input.type = "text";
    this.input.id = `${this.id}-name`;
    this.input.maxLength = MAX_NAME;
    this.input.autocomplete = "off";
    const label = document.createElement("label");
    label.className = "table-upload-dialog__name";
    label.htmlFor = this.input.id;
    label.textContent = t("upload.name");
    this.error = document.createElement("p");
    this.error.className = "table-upload-dialog__error";
    this.error.id = `${this.id}-error`;
    this.error.hidden = true;
    this.hint = document.createElement("p");
    this.hint.className = "table-file-dialog__hint";
    this.hint.id = `${this.id}-hint`;
    this.input.setAttribute("aria-describedby", `${this.error.id} ${this.hint.id}`);
    this.body.append(label, this.input, this.error, this.hint);
    /** @type {((name: string | null) => void) | null} */
    this._resolve = null;
    this.input.addEventListener("input", () => {
      if (this.input.getAttribute("aria-invalid") && !nameProblem(this.input.value)) this._problem(null);
    });
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      const problem = nameProblem(this.input.value);
      this._problem(problem);
      if (problem) this.input.focus();
      else this._close(this.input.value.trim());
    });
  }

  /**
   * @param {string} name  the object's name, the field's start
   * @param {"handout" | "location"} kind
   * @param {KeepScope} scope
   * @returns {Promise<string | null>}
   */
  open(name, kind, scope) {
    this._close(null);
    this.title.textContent = t(kind === "location" ? "keep.asMapTitle" : "keep.asHandoutTitle");
    this.okButton.textContent = t("keep.confirm");
    this.hint.textContent = `${keepHint(kind, scope)} ${t("keep.renameHint")}`;
    this.input.value = name.slice(0, MAX_NAME);
    this._problem(null);
    this.show();
    this.input.focus({ preventScroll: true });
    this.input.select();
    return new Promise((resolve) => {
      this._resolve = resolve;
    });
  }

  /** @param {"upload.nameMissing" | "upload.nameTooLong" | null} problem */
  _problem(problem) {
    this.error.hidden = !problem;
    this.error.textContent = problem ? t(problem, { count: MAX_NAME }) : "";
    if (problem) this.input.setAttribute("aria-invalid", "true");
    else this.input.removeAttribute("aria-invalid");
  }

  cancel() {
    this._close(null);
  }

  /** @param {string | null} name */
  _close(name) {
    this.hide();
    const resolve = this._resolve;
    this._resolve = null;
    resolve?.(name);
  }
}
