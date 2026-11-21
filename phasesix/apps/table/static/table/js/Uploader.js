// @ts-check
import { t } from "./i18n.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./UploadDialog.js").UploadEntry} UploadEntry */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").ObjectData} ObjectData */

/** Offset in world px between several files dropped at once. */
const CASCADE = 32;
/** Upload limit when the page does not pass one; matches the server's default. */
const DEFAULT_MAX_UPLOAD_MB = 50;
/** File sizes in the page language, e.g. "51,0" in German. */
const MB_FORMAT = new Intl.NumberFormat(document.documentElement.lang || undefined, {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

/**
 * Turns pasted images (Ctrl+V) and files dropped onto the table into uploads at the world
 * position of the cursor or the drop. Other pastes go to `onPasteText` (copied table objects).
 * With `ask` (a table that keeps pictures in its plot) the files are named first
 * (UploadDialog.js) and each upload carries its name and keep choice; without it (the sandbox,
 * offline) they go up as they are.
 */
export class Uploader {
  /**
   * @param {{viewport: HTMLElement, camera: Camera, sync: Sync, enabled: () => boolean,
   *   onUploaded: (object: ObjectData) => void, onError: (message: string) => void,
   *   onBusy: (busy: boolean) => void, maxUploadMb?: number,
   *   onPasteText?: (text: string, at: {x: number, y: number}) => boolean,
   *   onNotice?: (message: string) => void,
   *   ask?: (files: File[], pasted: boolean, upload: (entry: UploadEntry, index: number) => Promise<void>) => Promise<unknown>}} options
   *   `enabled`: whether files may be uploaded; `onPasteText`: a paste without files outside
   *   text fields, with the cursor's world position (the camera centre when it is off the
   *   viewport); true when it was handled; `onNotice`: what the server says about an upload
   *   that went through (an audio file is not kept); `ask`: names the files and uploads each
   *   with the given function, showing each file's progress itself (no busy toast then)
   */
  constructor({ viewport, camera, sync, enabled, onUploaded, onError, onBusy, maxUploadMb, onPasteText, onNotice, ask }) {
    this.viewport = viewport;
    this.camera = camera;
    this.sync = sync;
    this.enabled = enabled;
    this.onUploaded = onUploaded;
    this.onError = onError;
    this.onBusy = onBusy;
    this.onPasteText = onPasteText;
    this.onNotice = onNotice || (() => {});
    this.ask = ask || null;
    /** Files above this size are refused before uploading (the server would reject them too). */
    this.maxUploadMb =
      typeof maxUploadMb === "number" && Number.isFinite(maxUploadMb) && maxUploadMb > 0
        ? maxUploadMb
        : DEFAULT_MAX_UPLOAD_MB;
    /** Last known pointer position (client coordinates), used for pastes. */
    /** @type {{x: number, y: number} | null} */
    this._pointer = null;
    this._pending = 0;
    this._dragDepth = 0;

    viewport.addEventListener("pointermove", (event) => {
      this._pointer = { x: event.clientX, y: event.clientY };
    });
    viewport.addEventListener("pointerleave", () => {
      this._pointer = null;
    });
    window.addEventListener("paste", (event) => this._onPaste(event));
    viewport.addEventListener("dragenter", (event) => this._onDragEnter(event));
    viewport.addEventListener("dragover", (event) => this._onDragOver(event));
    viewport.addEventListener("dragleave", () => this._onDragLeave());
    viewport.addEventListener("drop", (event) => this._onDrop(event));
  }

  /**
   * Upload files, cascading them from the given world position; with `ask`, after their names
   * and keep choices were confirmed.
   * @param {File[]} files
   * @param {{x: number, y: number}} at
   * @param {boolean} [pasted]  from the clipboard, whose file names say nothing
   */
  async uploadFiles(files, at, pasted = false) {
    if (!this.enabled()) return;
    // Same unit as the server: TABLE_MAX_UPLOAD_MB * 1024 * 1024 bytes.
    const maxBytes = this.maxUploadMb * 1024 * 1024;
    const accepted = files.filter((file) => {
      if (file.size <= maxBytes) return true;
      this.onError(
        t("upload.tooLarge", {
          name: file.name,
          size: MB_FORMAT.format(file.size / 1024 / 1024),
          limit: this.maxUploadMb,
        }),
      );
      return false;
    });
    if (!accepted.length) return;
    /** @param {UploadEntry} entry @param {number} index */
    const upload = async (entry, index) => {
      // The dialog shows each file's progress; the busy toast is for uploads without it.
      const toast = !this.ask;
      if (toast) this._setPending(1);
      try {
        const { object, notice } = await this.sync.upload(entry.file, at.x + index * CASCADE, at.y + index * CASCADE, {
          name: entry.name,
          keepAs: entry.keepAs,
        });
        this.onUploaded(object);
        if (notice) this.onNotice(notice);
      } finally {
        if (toast) this._setPending(-1);
      }
    };
    if (this.ask) {
      await this.ask(accepted, pasted, upload);
      return;
    }
    await Promise.all(
      accepted.map(async (file, index) => {
        try {
          await upload({ file, name: "", keepAs: "none" }, index);
        } catch (error) {
          this.onError(`${file.name}: ${error instanceof Error ? error.message : error}`);
        }
      }),
    );
  }

  /** @param {ClipboardEvent} event */
  _onPaste(event) {
    const files = [...(event.clipboardData?.files || [])];
    // A paste into a text field stays a text paste, except clipboard files in the upload
    // dialog (its name field has the focus when it opens): they join it as rows.
    if (isEditable(event.target) && !(files.length && inUploadDialog(event.target))) return;
    const at = this._pointer
      ? this.camera.screenToWorld(this._pointer.x, this._pointer.y)
      : this.camera.center();
    if (files.length) {
      if (!this.enabled()) return;
      event.preventDefault();
      this.uploadFiles(files, at, true);
      return;
    }
    const text = event.clipboardData?.getData("text/plain") || "";
    if (text && this.onPasteText?.(text, at)) event.preventDefault();
  }

  /** @param {DragEvent} event */
  _onDragEnter(event) {
    if (!this.enabled() || !hasFiles(event)) return;
    event.preventDefault();
    this._dragDepth += 1;
    this.viewport.classList.add("is-drop-target");
  }

  /** @param {DragEvent} event */
  _onDragOver(event) {
    if (!this.enabled() || !hasFiles(event)) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
  }

  _onDragLeave() {
    this._dragDepth = Math.max(0, this._dragDepth - 1);
    if (!this._dragDepth) this.viewport.classList.remove("is-drop-target");
  }

  /** @param {DragEvent} event */
  _onDrop(event) {
    this._dragDepth = 0;
    this.viewport.classList.remove("is-drop-target");
    if (!this.enabled() || !hasFiles(event)) return;
    event.preventDefault();
    const files = [...(event.dataTransfer?.files || [])];
    if (files.length) this.uploadFiles(files, this.camera.screenToWorld(event.clientX, event.clientY));
  }

  /** @param {number} delta */
  _setPending(delta) {
    const before = this._pending;
    this._pending += delta;
    if (!before !== !this._pending) this.onBusy(this._pending > 0);
  }
}

/** @param {DragEvent} event */
function hasFiles(event) {
  return !!event.dataTransfer && [...event.dataTransfer.types].includes("Files");
}

/** @param {EventTarget | null} target */
function inUploadDialog(target) {
  return target instanceof HTMLElement && !!target.closest(".table-upload-dialog");
}

/**
 * Keeps files dragged over the table page from leaving it. A file dropped where nothing takes
 * it (a side panel, the HUD, a modal other than the upload dialog) would make the browser open
 * it in the tab and leave the table. The board (the Uploader) and the upload dialog take their
 * drops first and prevent the default; any other file drop is refused (`dropEffect` "none") and
 * does nothing, whoever drags. Drags of the table's own things (the dice bag, the token and prop
 * pickers) carry no "Files" and pass untouched.
 * @param {EventTarget} target  the table page's document
 */
export function guardFileDrops(target) {
  for (const type of ["dragover", "drop"]) {
    target.addEventListener(type, (event) => {
      const drag = /** @type {DragEvent} */ (event);
      if (drag.defaultPrevented || !hasFiles(drag)) return;
      drag.preventDefault();
      if (drag.dataTransfer) drag.dataTransfer.dropEffect = "none";
    });
  }
}

/** @param {EventTarget | null} target */
function isEditable(target) {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
  );
}
