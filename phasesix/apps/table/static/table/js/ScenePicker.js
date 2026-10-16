// @ts-check
import { t } from "./i18n.js";

/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").PlotListing} PlotListing */
/** @typedef {import("./types.js").SceneRequest} SceneRequest */

/**
 * The GM's dialog for a new scene: from a location of the campaign plot (with the element's
 * NPCs and foes as hidden tokens), from an own image, or empty. The server places the scene
 * where it covers nothing and answers with it.
 */
export class ScenePicker {
  /**
   * @param {{root: HTMLElement, sync: Sync, maxUploadMb?: number,
   *   onCreated: (scene: ObjectData) => void, onError: (message: string) => void}} options
   */
  constructor({ root, sync, maxUploadMb, onCreated, onError }) {
    this.sync = sync;
    this.onCreated = onCreated;
    this.onError = onError;
    this.maxUploadMb = typeof maxUploadMb === "number" && maxUploadMb > 0 ? maxUploadMb : 50;
    /** World point the scene is centred on. */
    this.at = { x: 0, y: 0 };
    /** @type {PlotListing | null | undefined} undefined: not loaded yet */
    this.plot = undefined;
    this._busy = false;
    /** @type {HTMLElement | null} */
    this._returnFocus = null;

    this.backdrop = document.createElement("div");
    this.backdrop.className = "table-scene-picker";
    this.backdrop.hidden = true;
    this.backdrop.addEventListener("pointerdown", (event) => {
      if (event.target === this.backdrop) this.close();
    });

    this.element = document.createElement("div");
    this.element.className = "table-panel table-scene-picker__dialog";
    this.element.setAttribute("role", "dialog");
    this.element.setAttribute("aria-modal", "true");
    this.element.setAttribute("aria-label", t("scenes.title"));
    this.element.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        this.close();
      }
    });

    const header = document.createElement("div");
    header.className = "table-scene-picker__header";
    const title = document.createElement("div");
    title.className = "table-panel__title";
    title.textContent = t("scenes.title");
    const close = button("×", () => this.close(), "table-scene-picker__close");
    close.title = t("tokens.close");
    close.setAttribute("aria-label", t("tokens.close"));
    header.append(title, close);

    this.fileInput = document.createElement("input");
    this.fileInput.type = "file";
    this.fileInput.accept = "image/*";
    this.fileInput.hidden = true;
    this.fileInput.addEventListener("change", () => {
      const file = this.fileInput.files?.[0];
      this.fileInput.value = "";
      if (file) this._ownImage(file);
    });

    const quick = document.createElement("div");
    quick.className = "table-scene-picker__quick";
    quick.append(
      button(t("scenes.empty"), () => this._create({}), "table-panel__button"),
      button(t("scenes.ownImage"), () => this.fileInput.click(), "table-panel__button"),
      this.fileInput,
    );

    const plotTitle = document.createElement("div");
    plotTitle.className = "table-scene-picker__section";
    plotTitle.textContent = t("scenes.plot");
    this.list = document.createElement("div");
    this.list.className = "table-scene-picker__list";

    this.element.append(header, quick, plotTitle, this.list);
    this.backdrop.append(this.element);
    root.append(this.backdrop);
  }

  get isOpen() {
    return !this.backdrop.hidden;
  }

  /**
   * Open the dialog for a scene centred on a world point.
   * @param {{x: number, y: number}} at
   */
  open(at) {
    this.at = { x: at.x, y: at.y };
    this._returnFocus = /** @type {HTMLElement | null} */ (document.activeElement);
    this.backdrop.hidden = false;
    this._setBusy(false);
    // Reloaded every time: the plot may have changed in another tab.
    this.load();
    /** @type {HTMLButtonElement | null} */ (this.element.querySelector("button.table-panel__button"))?.focus({ preventScroll: true });
  }

  close() {
    if (!this.isOpen) return;
    this.backdrop.hidden = true;
    this._returnFocus?.focus({ preventScroll: true });
  }

  async load() {
    this._message(t("tokens.loading"));
    try {
      this.plot = await this.sync.fetchPlot();
    } catch (error) {
      this._message(t("scenes.plotError", { message: error instanceof Error ? error.message : String(error) }));
      return;
    }
    this.render();
  }

  render() {
    const plot = this.plot;
    if (!plot) {
      this._message(t("scenes.noPlot"));
      return;
    }
    if (!plot.elements.some((element) => element.locations.length)) {
      this._message(t("scenes.noLocations"));
      return;
    }
    this.list.replaceChildren();
    for (const element of plot.elements) {
      const group = document.createElement("div");
      group.className = "table-scene-picker__element";
      group.style.setProperty("--depth", String(Math.min(element.depth, 6)));
      const name = document.createElement("div");
      name.className = "table-scene-picker__element-name";
      name.textContent = element.name;
      group.append(name);
      if (element.locations.length && (element.npc_count || element.foe_count)) {
        const meta = document.createElement("div");
        meta.className = "table-panel__muted";
        meta.textContent = t("scenes.hiddenTokens", { npcs: element.npc_count, foes: element.foe_count });
        group.append(meta);
      }
      for (const location of element.locations) {
        const item = button("", () => this._create({ element: element.id, location: location.id }), "table-scene-picker__location");
        const thumb = document.createElement("span");
        thumb.className = "table-scene-picker__thumb";
        if (location.image_url) {
          const img = document.createElement("img");
          img.src = location.image_url;
          img.alt = "";
          img.loading = "lazy";
          thumb.append(img);
        }
        const label = document.createElement("span");
        label.textContent = location.name;
        item.append(thumb, label);
        group.append(item);
      }
      this.list.append(group);
    }
  }

  /** @param {File} file */
  _ownImage(file) {
    if (!file.type.startsWith("image/")) {
      this.onError(t("upload.unsupported", { type: file.type || "?" }));
      return;
    }
    if (file.size > this.maxUploadMb * 1024 * 1024) {
      this.onError(
        t("upload.tooLarge", { name: file.name, size: (file.size / 1024 / 1024).toFixed(1), limit: this.maxUploadMb }),
      );
      return;
    }
    this._create({ file });
  }

  /** @param {Omit<SceneRequest, "x" | "y">} what */
  async _create(what) {
    if (this._busy) return;
    this._setBusy(true);
    try {
      const scene = await this.sync.createScene({ ...this.at, ...what });
      this.close();
      this.onCreated(scene);
    } catch (error) {
      this.onError(error instanceof Error ? error.message : String(error));
    } finally {
      this._setBusy(false);
    }
  }

  /** @param {boolean} busy */
  _setBusy(busy) {
    this._busy = busy;
    this.element.classList.toggle("is-busy", busy);
    for (const control of this.element.querySelectorAll("button:not(.table-scene-picker__close)")) {
      /** @type {HTMLButtonElement} */ (control).disabled = busy;
    }
  }

  /** @param {string} text */
  _message(text) {
    const message = document.createElement("div");
    message.className = "table-panel__muted";
    message.textContent = text;
    this.list.replaceChildren(message);
  }
}

/**
 * @param {string} label
 * @param {() => void} onClick
 * @param {string} className
 */
function button(label, onClick, className) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = className;
  element.textContent = label;
  element.addEventListener("click", onClick);
  return element;
}
