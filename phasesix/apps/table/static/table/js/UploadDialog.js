// @ts-check
import { t } from "./i18n.js";
import { icon } from "./objects/icons.js";

/**
 * The GM's files on their way to the table, named first, and pictures kept as a handout or a
 * map (a location) of the plot (README "Kept as a handout or location").
 *
 * `UploadDialog` opens before an upload from the Add menu, a drop or a paste: one row per file
 * with a small preview and its name (the object's name, mandatory, at most 120 characters:
 * prefilled from the file name, empty for a pasted picture or a file whose name says nothing,
 * like "image.png"). One choice above the rows keeps the pictures: as handouts (the default),
 * as maps or not at all; the device remembers it for the next upload once the dialog is
 * confirmed. With several pictures each row has its own choice too, set by the one above until
 * changed. Audio and video are listed with their name and stay on the table only; other files
 * are listed as refused and never sent. "Add" uploads every file (one request each), shows each
 * row's progress and closes when all arrived; rows that failed say why, and "Try again" sends
 * those alone (a file that arrived is never sent twice) while "Close" ends with what arrived.
 * Escape and "Cancel" upload nothing.
 *
 * More files while the dialog is open (another paste, a drop onto it) join it as new rows
 * before "Add"; while its files are on their way, or failures wait for "Try again" or "Close",
 * they are refused (`open` resolves "busy") and the table says so. Each opening is a session of
 * its own: a run that ends late never closes or changes a newer one.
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
 * Names that say nothing about a picture: what the clipboard, screenshot tools, cameras, phones
 * and messengers call their files ("image.png", "Screenshot 2026-11-21 at 10.22.33",
 * "Screenshot_20231121-101010", "IMG_0042", "IMG_20231121_101010", "PXL_20231121_101010123",
 * "IMG-20231121-WA0001", "WhatsApp Image 2023-11-21 at 10.10.10"): a word for a picture, then
 * only dates, times and counters (and an Android screenshot's app package), or a camera's
 * counter. A word that goes on ("Bild Taverne", "Image of the vale") keeps the name.
 */
const GENERIC_NAME = new RegExp(
  "^(?:" +
    "(?:image|img|picture|photo|pasted|clipboard|untitled|unbenannt|bild|foto|screenshot|screen shot|bildschirmfoto|whatsapp image)" +
    "(?=$|[\\s\\d._\\-:,()])(?:[\\s\\d._\\-:,()]|\\b(?:at|from|vom|um|am|pm)\\b|wa\\d+)*" +
    // An Android screenshot's app package, only right after the numbers ("…-123_com.android.chrome").
    "(?:(?<=\\d)_[a-z]+(?:\\.[a-z0-9_]+)+)?" +
    "|(?:img|dsc|dscn|pxl|mvimg)[_-]?\\d+(?:[_.-]\\d+|[_-]wa\\d+)*" +
    ")$",
  "i",
);

/**
 * A file's name without its extension, as the name field starts; empty for a pasted picture
 * and for a file whose name says nothing (`GENERIC_NAME`).
 * @param {{name: string}} file
 * @param {boolean} pasted
 */
export function defaultName(file, pasted) {
  if (pasted) return "";
  const stem = (file.name || "").replace(/\.[^./]{1,8}$/, "").trim();
  return GENERIC_NAME.test(stem) ? "" : stem.slice(0, MAX_NAME);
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

/** @param {DragEvent} event */
function hasFiles(event) {
  return !!event.dataTransfer && [...event.dataTransfer.types].includes("Files");
}

/**
 * The dialog shell both prompts share: a modal over the table with a title, a form and its
 * buttons; Escape cancels and Tab stays inside. Keys typed in it never reach the table, and a
 * file dragged onto it never leaves the table (the browser would open it in the tab): it goes
 * to `acceptDrop` or nowhere.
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
    this.actions = document.createElement("div");
    this.actions.className = "table-file-dialog__actions";
    this.actions.append(this.cancelButton, this.okButton);
    this.form.append(this.title, this.body, this.actions);
    this.element.append(this.form);
    root.append(this.element);
    this._onKey = (/** @type {KeyboardEvent} */ event) => this._key(event);
    /** @type {Element | null} */
    this._returnFocus = null;
    this.element.addEventListener("dragover", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = this.acceptsDrop ? "copy" : "none";
    });
    this.element.addEventListener("drop", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      const files = [...(event.dataTransfer?.files || [])];
      if (files.length && this.acceptsDrop) this.acceptDrop(files);
    });
  }

  get isOpen() {
    return !this.element.hidden;
  }

  /** Whether a file dropped onto the dialog is taken (`acceptDrop`). */
  get acceptsDrop() {
    return false;
  }

  /** @param {File[]} _files */
  acceptDrop(_files) {}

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
      // A group of radios is one stop: its checked one.
      const focusable = /** @type {HTMLInputElement[]} */ ([...this.form.querySelectorAll("input, select, button, a[href]")]).filter(
        (element) => !element.disabled && !(element.type === "radio" && !element.checked) && element.getClientRects().length > 0,
      );
      const at = focusable.indexOf(/** @type {HTMLInputElement} */ (document.activeElement));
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
 * Where kept pictures land, as one line: for the choices in use (several when rows differ).
 * @param {KeepChoice[]} choices  the choices of the pictures
 * @param {KeepScope} scope
 */
export function keepHint(choices, scope) {
  const kept = new Set(choices.filter((choice) => choice !== "none"));
  if (!kept.size) return t("upload.keepNoneHint");
  const adventure = scope === "adventure";
  if (kept.size > 1) return t(adventure ? "keep.hintAdventureMixed" : "keep.hintCampaignMixed");
  const map = kept.has("location");
  if (adventure) return t(map ? "keep.hintAdventureMap" : "keep.hintAdventureHandout");
  return t(map ? "keep.hintCampaignMap" : "keep.hintCampaignHandout");
}

/** The side of a preview in px (twice its CSS size, for sharp screens). */
const PREVIEW_PX = 128;

/**
 * A small preview of a picture: decoded at preview size off the main thread where the browser
 * can (`createImageBitmap` with a resize), else a downscaled `<img>` of an object URL decoded
 * asynchronously (the URL is returned to be revoked). Null when nothing can show it.
 * @param {File} file
 * @param {HTMLElement} thumb  where it goes
 * @returns {string | null} an object URL to revoke
 */
function preview(file, thumb) {
  const fallback = () => thumb.replaceChildren(icon("image"));
  if (typeof createImageBitmap === "function") {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = PREVIEW_PX;
    thumb.append(canvas);
    createImageBitmap(file, { resizeWidth: PREVIEW_PX, resizeQuality: "medium" })
      .then((bitmap) => {
        // Cover the square, cut in the middle like the CSS `object-fit: cover` it replaces.
        const scale = Math.max(PREVIEW_PX / bitmap.width, PREVIEW_PX / bitmap.height);
        const width = bitmap.width * scale;
        const height = bitmap.height * scale;
        canvas.getContext("2d")?.drawImage(bitmap, (PREVIEW_PX - width) / 2, (PREVIEW_PX - height) / 2, width, height);
        bitmap.close();
      })
      .catch(fallback);
    return null;
  }
  if (typeof URL.createObjectURL !== "function") {
    fallback();
    return null;
  }
  const url = URL.createObjectURL(file);
  const image = document.createElement("img");
  image.alt = "";
  image.decoding = "async";
  image.width = image.height = PREVIEW_PX / 2;
  image.addEventListener("error", fallback, { once: true });
  image.src = url;
  thumb.append(image);
  return url;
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
 * @property {(entry: UploadEntry, index: number) => Promise<void>} upload  its batch's upload
 * @property {number} index  its place in its batch (the cascade on the table)
 * @property {"new" | "busy" | "done" | "failed" | "refused"} state
 */

/** How an upload dialog ended. @typedef {"done" | "partial" | "failed" | "cancelled" | "busy"} UploadOutcome */

export class UploadDialog extends TableDialog {
  /**
   * @param {{root: HTMLElement, onDrop?: (files: File[]) => void}} options  `onDrop`: files
   *   dropped onto the open dialog (the table sends them back through `open`)
   */
  constructor({ root, onDrop = () => {} }) {
    super(root, "table-upload-dialog");
    this.title.textContent = t("upload.title");
    this.okButton.textContent = t("upload.add");
    this.onDrop = onDrop;
    /** @type {UploadRow[]} */
    this.rows = [];
    /** @type {KeepChoice} */
    this.choice = "handout";
    /** @type {KeepScope} */
    this.scope = "campaign";
    this.keep = true;
    /** "editing" until "Add", "running" while files are on their way, "failed" after failures. */
    /** @type {"editing" | "running" | "failed"} */
    this.phase = "editing";
    /** Counts the openings: a run checks it is still the dialog's own before it acts. */
    this.session = 0;
    /** @type {((outcome: UploadOutcome) => void) | null} */
    this._resolve = null;
    /** @type {Promise<UploadOutcome> | null} */
    this._promise = null;
    this.list = document.createElement("ul");
    this.list.className = "table-upload-dialog__rows";
    this.list.setAttribute("aria-label", t("upload.files"));
    /** @type {{element: HTMLElement, inputs: Map<KeepChoice, HTMLInputElement>} | null} */
    this.choices = null;
    this.hint = document.createElement("p");
    this.hint.className = "table-file-dialog__hint";
    this.hint.id = `${this.id}-keep-hint`;
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (this.phase === "running") return;
      this._confirm();
    });
  }

  get acceptsDrop() {
    return this.isOpen && this.phase === "editing";
  }

  /** @param {File[]} files */
  acceptDrop(files) {
    this.onDrop(files);
  }

  /**
   * Ask for the files' names and the keep choice, then upload them with `upload` (one call per
   * file; it throws to report that file's failure). While the dialog is open the files join it
   * (before "Add"), or are refused ("busy") while it uploads or waits after failures.
   * @param {File[]} files
   * @param {{pasted?: boolean, scope?: KeepScope, keep?: boolean}} options  `pasted`: from the
   *   clipboard (no useful file name); `scope`: where kept pictures land; `keep`: whether
   *   pictures may be kept at all
   * @param {(entry: UploadEntry, index: number) => Promise<void>} upload
   * @returns {Promise<UploadOutcome>} "done" when all arrived, "partial" or "failed" when the GM
   *   closed it after failures, "cancelled", or "busy" when the files were refused
   */
  open(files, { pasted = false, scope = "campaign", keep = true } = {}, upload) {
    if (this.isOpen && this._promise) {
      if (this.phase !== "editing") return Promise.resolve("busy");
      this._addRows(files, pasted, upload);
      return this._promise;
    }
    this.session += 1;
    this.phase = "editing";
    this.scope = scope;
    this.keep = keep;
    this.choice = rememberedKeep();
    this.rows = [];
    this.list.replaceChildren();
    this.body.replaceChildren(this.list);
    this.choices = null;
    this.cancelButton.hidden = false;
    this.cancelButton.textContent = t("upload.cancel");
    this.okButton.disabled = false;
    this.okButton.textContent = t("upload.add");
    this.form.classList.remove("is-running");
    this._promise = new Promise((resolve) => {
      this._resolve = resolve;
    });
    this.show();
    this._addRows(files, pasted, upload);
    return this._promise;
  }

  /**
   * New rows for files of a batch, at the end; the first one without a name takes the focus.
   * @param {File[]} files
   * @param {boolean} pasted
   * @param {(entry: UploadEntry, index: number) => Promise<void>} upload
   */
  _addRows(files, pasted, upload) {
    const rows = files.map((file, index) => this._row(file, index, pasted, upload));
    this.rows.push(...rows);
    this.list.append(...rows.map((row) => row.element));
    this._layout();
    const first = rows.find((row) => row.state === "new" && !row.input.value) || (rows.length === this.rows.length ? rows[0] : null);
    if (first && first.state === "new") {
      first.input.focus({ preventScroll: true });
      if (first.input.value) first.input.select();
    }
    rows[0]?.element.scrollIntoView?.({ block: "nearest" });
  }

  /**
   * The keep choice above the rows (with a picture to keep) and each picture's own choice (with
   * several), after rows came or went.
   */
  _layout() {
    const images = this.rows.filter((row) => row.kind === "image");
    if (this.keep && images.length && !this.choices) {
      this.choices = keepChoices(`${this.id}-keep`, t(this.scope === "adventure" ? "upload.keepAdventure" : "upload.keepCampaign"), this.choice, (choice) => {
        this.choice = choice;
        for (const row of this.rows) if (row.select) row.select.value = choice;
        this._showHint();
      });
      this.choices.element.setAttribute("aria-describedby", this.hint.id);
      this.body.prepend(this.choices.element, this.hint);
    }
    if (this.keep && images.length > 1) {
      for (const row of images) if (!row.select) this._addSelect(row);
    }
    this._showHint();
    // Only refused files: nothing to add.
    this.okButton.disabled = this.phase === "editing" && !this.rows.some((row) => row.state !== "refused");
  }

  _showHint() {
    const choices = this.rows
      .filter((row) => row.kind === "image")
      .map((row) => /** @type {KeepChoice} */ (row.select ? row.select.value : this.choice));
    this.hint.textContent = keepHint(choices, this.scope);
  }

  /** @param {UploadRow} row */
  _addSelect(row) {
    const select = document.createElement("select");
    select.className = "table-upload-dialog__choice";
    select.setAttribute("aria-label", t("upload.keepThis", { name: row.input.value || row.file.name }));
    for (const choice of KEEP_CHOICES) {
      const option = document.createElement("option");
      option.value = choice;
      option.textContent = t(CHOICE_LABELS[choice]);
      select.append(option);
    }
    select.value = this.choice;
    select.addEventListener("change", () => this._showHint());
    row.input.after(select);
    row.select = select;
  }

  /**
   * @param {File} file
   * @param {number} index
   * @param {boolean} pasted
   * @param {(entry: UploadEntry, index: number) => Promise<void>} upload
   * @returns {UploadRow}
   */
  _row(file, index, pasted, upload) {
    const kind = fileKind(file);
    const id = `${this.id}-row-${this.session}-${this.rows.length + index}`;
    const element = document.createElement("li");
    element.className = "table-upload-dialog__row";
    element.dataset.kind = kind;
    const thumb = document.createElement("div");
    thumb.className = "table-upload-dialog__thumb";
    thumb.setAttribute("aria-hidden", "true");
    const url = kind === "image" ? preview(file, thumb) : null;
    if (kind !== "image") thumb.append(icon(kind === "audio" ? "music" : kind === "video" ? "play" : "image"));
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
    const status = document.createElement("p");
    status.className = "table-upload-dialog__status";
    status.id = `${id}-status`;
    status.setAttribute("role", "status");
    status.hidden = true;
    input.setAttribute("aria-describedby", `${source.id} ${error.id} ${status.id}`);
    const head = document.createElement("div");
    head.className = "table-upload-dialog__head";
    head.append(label, source);
    fields.append(head, input, error);
    if (kind !== "image") {
      const note = document.createElement("p");
      note.className = "table-upload-dialog__note";
      note.textContent = t(kind === "audio" ? "upload.audioStays" : kind === "video" ? "upload.videoStays" : "upload.unsupportedFile");
      fields.append(note);
    }
    fields.append(status);
    element.append(thumb, fields);
    /** @type {UploadRow} */
    const row = { file, kind, element, input, error, status, select: null, preview: url, upload, index, state: kind === "other" ? "refused" : "new" };
    if (row.state === "refused") {
      element.classList.add("is-refused");
      input.disabled = true;
      label.hidden = true;
      input.hidden = true;
    }
    input.addEventListener("input", () => {
      if (input.getAttribute("aria-invalid") && !nameProblem(input.value)) this._showProblem(row, null);
    });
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

  /**
   * The rows to send now (new ones, or the failed ones again) with their entries, or null with
   * the rows that miss a name marked and the first focused.
   */
  entries() {
    const rows = this.rows.filter((row) => row.state === "new" || row.state === "failed");
    /** @type {UploadRow | null} */
    let firstBad = null;
    for (const row of rows) {
      const problem = nameProblem(row.input.value);
      this._showProblem(row, problem);
      if (problem && !firstBad) firstBad = row;
    }
    if (firstBad) {
      firstBad.input.focus();
      return null;
    }
    return rows.map((row) => ({
      row,
      entry: /** @type {UploadEntry} */ ({
        file: row.file,
        name: row.input.value.trim(),
        keepAs: /** @type {KeepChoice} */ (row.kind !== "image" || !this.keep ? "none" : row.select ? row.select.value : this.choice),
      }),
    }));
  }

  async _confirm() {
    const pending = this.entries();
    if (!pending) return;
    if (!pending.length) {
      this._finish(this._outcome());
      return;
    }
    if (this.phase === "editing" && this.keep && this.rows.some((row) => row.kind === "image")) rememberKeep(this.choice);
    const session = this.session;
    this.phase = "running";
    this.form.classList.add("is-running");
    this.cancelButton.hidden = true;
    this.okButton.disabled = true;
    this.okButton.textContent = t("upload.adding");
    for (const row of this.rows) {
      row.input.readOnly = true;
      if (row.select) row.select.disabled = true;
    }
    for (const input of this.choices?.inputs.values() || []) input.disabled = true;
    await Promise.all(
      pending.map(async ({ row, entry }) => {
        this._status(row, "busy", t("upload.busy"));
        try {
          await row.upload(entry, row.index);
          if (session === this.session) this._status(row, "done", t("upload.done"));
        } catch (error) {
          if (session === this.session) this._status(row, "failed", error instanceof Error ? error.message : String(error));
        }
      }),
    );
    // A newer dialog (this one closed and opened again) is not this run's to change.
    if (session !== this.session) return;
    if (!this.rows.some((row) => row.state === "failed")) {
      this._finish(this._outcome());
      return;
    }
    // Failures wait: "Try again" sends them alone (their names can be corrected), "Close" ends.
    this.phase = "failed";
    this.form.classList.remove("is-running");
    for (const row of this.rows) if (row.state === "failed") row.input.readOnly = false;
    this.cancelButton.hidden = false;
    this.cancelButton.textContent = t("upload.close");
    this.okButton.disabled = false;
    this.okButton.textContent = t("upload.retry");
    this.rows.find((row) => row.state === "failed")?.input.focus();
  }

  /**
   * @param {UploadRow} row
   * @param {"busy" | "done" | "failed"} state
   * @param {string} text
   */
  _status(row, state, text) {
    row.state = state;
    row.element.classList.remove("is-busy", "is-done", "is-failed");
    row.element.classList.add(`is-${state}`);
    row.status.hidden = false;
    row.status.textContent = text;
  }

  /** @returns {UploadOutcome} */
  _outcome() {
    const sent = this.rows.filter((row) => row.state !== "refused" && row.state !== "new");
    if (!sent.length) return "cancelled";
    // Left-out files were never sendable: all that could go arrived, so it is done.
    if (sent.every((row) => row.state === "done")) return "done";
    return sent.some((row) => row.state === "done") ? "partial" : "failed";
  }

  cancel() {
    if (this.phase === "running") return;
    this._finish(this._outcome());
  }

  /** @param {UploadOutcome} outcome */
  _finish(outcome) {
    for (const row of this.rows) if (row.preview) URL.revokeObjectURL(row.preview);
    this.session += 1;
    this.hide();
    this.phase = "editing";
    const resolve = this._resolve;
    this._resolve = null;
    this._promise = null;
    resolve?.(outcome);
  }
}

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
    const rename = document.createElement("p");
    rename.className = "table-file-dialog__hint";
    rename.id = `${this.id}-rename`;
    rename.textContent = t("keep.renameHint");
    this.input.setAttribute("aria-describedby", `${this.error.id} ${this.hint.id} ${rename.id}`);
    this.body.append(label, this.input, this.error, this.hint, rename);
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
    this.hint.textContent = keepHint([kind], scope);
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
