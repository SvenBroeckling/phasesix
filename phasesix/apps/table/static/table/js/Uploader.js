// @ts-check

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").ObjectData} ObjectData */

/** Offset in world px between several files dropped at once. */
const CASCADE = 32;

/**
 * Turns pasted images (Ctrl+V) and files dropped onto the table into uploads at the world
 * position of the cursor or the drop.
 */
export class Uploader {
  /**
   * @param {{viewport: HTMLElement, camera: Camera, sync: Sync, enabled: () => boolean,
   *   onUploaded: (object: ObjectData) => void, onError: (message: string) => void,
   *   onBusy: (busy: boolean) => void}} options
   */
  constructor({ viewport, camera, sync, enabled, onUploaded, onError, onBusy }) {
    this.viewport = viewport;
    this.camera = camera;
    this.sync = sync;
    this.enabled = enabled;
    this.onUploaded = onUploaded;
    this.onError = onError;
    this.onBusy = onBusy;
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
   * Upload files, cascading them from the given world position.
   * @param {File[]} files
   * @param {{x: number, y: number}} at
   */
  async uploadFiles(files, at) {
    await Promise.all(
      files.map(async (file, index) => {
        this._setPending(1);
        try {
          const object = await this.sync.upload(file, at.x + index * CASCADE, at.y + index * CASCADE);
          this.onUploaded(object);
        } catch (error) {
          this.onError(`${file.name}: ${error instanceof Error ? error.message : error}`);
        } finally {
          this._setPending(-1);
        }
      }),
    );
  }

  /** @param {ClipboardEvent} event */
  _onPaste(event) {
    if (!this.enabled() || isEditable(event.target)) return;
    const files = [...(event.clipboardData?.files || [])];
    if (!files.length) return;
    event.preventDefault();
    const at = this._pointer
      ? this.camera.screenToWorld(this._pointer.x, this._pointer.y)
      : this.camera.center();
    this.uploadFiles(files, at);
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
function isEditable(target) {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
  );
}
