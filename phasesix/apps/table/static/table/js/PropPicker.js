// @ts-check
import { t } from "./i18n.js";
import { showCredits } from "./props/credits.js";
import { hasCredit, propLibrary } from "./props/library.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").PropDef} PropDef */
/** @typedef {import("./PropLayer.js").PropLayer} PropLayer */

/** Drag data type of a prop from the picker. */
const DRAG_TYPE = "application/x-phasesix-prop";

/**
 * The GM's drawer of 3D props for this campaign's world, in the token picker's place (a bottom
 * sheet on phones): a grid of preview tiles, each dragged onto the table or clicked to place in
 * the middle of the view. A tile's ⓘ shows the model's credit.
 */
export class PropPicker {
  /**
   * @param {{root: HTMLElement, viewport: HTMLElement, camera: Camera, sync: Sync, layer: PropLayer,
   *   onError: (message: string) => void}} options
   */
  constructor({ root, viewport, camera, sync, layer, onError }) {
    this.root = root;
    this.camera = camera;
    this.sync = sync;
    this.layer = layer;
    this.onError = onError;
    /** @type {PropDef[] | null} */
    this.props = null;
    this._loading = false;

    this.element = document.createElement("aside");
    this.element.className = "table-panel table-token-picker table-prop-picker";
    this.element.hidden = true;
    this.element.setAttribute("aria-label", t("props.title"));

    const header = document.createElement("div");
    header.className = "table-token-picker__header";
    const title = document.createElement("div");
    title.className = "table-panel__title";
    title.textContent = t("props.title");
    header.append(
      title,
      smallButton("↻", t("tokens.reload"), () => this.load()),
      smallButton("×", t("tokens.close"), () => this.toggle(false)),
    );
    const hint = document.createElement("div");
    hint.className = "table-panel__muted";
    hint.textContent = t("tokens.hint");
    this.grid = document.createElement("div");
    this.grid.className = "table-prop-picker__grid";
    this.element.append(header, hint, this.grid);
    root.append(this.element);

    viewport.addEventListener("dragover", (event) => {
      if (!isPropDrag(event)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
    });
    viewport.addEventListener("drop", (event) => {
      if (!isPropDrag(event) || !event.dataTransfer) return;
      event.preventDefault();
      this.place(event.dataTransfer.getData(DRAG_TYPE), this.camera.screenToWorld(event.clientX, event.clientY));
    });
  }

  get isOpen() {
    return !this.element.hidden;
  }

  /** @param {boolean} [open] */
  toggle(open = !this.isOpen) {
    this.element.hidden = !open;
    this.root.classList.toggle("has-prop-picker", open);
    if (open && !this.props && !this._loading) this.load();
  }

  async load() {
    this._loading = true;
    this._message(t("tokens.loading"));
    try {
      this.props = await this.sync.fetchProps();
      // Newer than state.props maybe: placed props render at once.
      propLibrary.merge(this.props);
    } catch (error) {
      this.props = null;
      const message = t("tokens.error", { message: error instanceof Error ? error.message : String(error) });
      this._message(message);
      this.onError(message);
      return;
    } finally {
      this._loading = false;
    }
    this.render();
  }

  render() {
    if (!this.props) return;
    if (!this.props.length) {
      this._message(t("props.empty"));
      return;
    }
    this.grid.replaceChildren(...this.props.map((def) => this._tile(def)));
  }

  /**
   * Ask the server for a prop at a world position (its centre); it sizes it from the grid.
   * @param {string} identifier
   * @param {{x: number, y: number}} at
   */
  place(identifier, at) {
    if (!propLibrary.get(identifier) && !this.props?.some((def) => def.identifier === identifier)) return;
    this.sync.create("prop", { x: Math.round(at.x), y: Math.round(at.y), data: { prop: identifier } });
  }

  /** @param {PropDef} def */
  _tile(def) {
    const tile = document.createElement("div");
    tile.className = "table-prop-picker__tile";
    const item = document.createElement("button");
    item.type = "button";
    item.className = "table-prop-picker__item";
    item.draggable = true;
    item.dataset.prop = def.identifier;
    const picture = document.createElement("span");
    picture.className = "table-prop-picker__picture";
    const img = document.createElement("img");
    img.alt = "";
    img.draggable = false;
    picture.append(img);
    if (def.preview_url) {
      img.src = def.preview_url;
    } else {
      picture.classList.add("is-rendering");
      this.layer.thumbnail(def).then(
        (url) => {
          img.src = url;
          picture.classList.remove("is-rendering");
        },
        () => picture.classList.remove("is-rendering"),
      );
    }
    const name = document.createElement("span");
    name.className = "table-prop-picker__name";
    name.textContent = def.name;
    item.append(picture, name);
    item.addEventListener("click", () => this.place(def.identifier, this.camera.center()));
    item.addEventListener("dragstart", (event) => {
      if (!event.dataTransfer) return;
      event.dataTransfer.effectAllowed = "copy";
      event.dataTransfer.setData(DRAG_TYPE, def.identifier);
      event.dataTransfer.setData("text/plain", def.name);
      if (img.complete && img.naturalWidth) event.dataTransfer.setDragImage(img, img.width / 2, img.height / 2);
    });
    tile.append(item);
    if (hasCredit(def)) {
      const info = smallButton("ⓘ", t("props.credits"), (event) => {
        const box = info.getBoundingClientRect();
        showCredits(this.root, def, box.left, box.bottom);
        event.stopPropagation();
      });
      info.classList.add("table-prop-picker__info");
      tile.append(info);
    }
    return tile;
  }

  /** @param {string} text */
  _message(text) {
    const message = document.createElement("div");
    message.className = "table-panel__muted";
    message.textContent = text;
    this.grid.replaceChildren(message);
  }
}

/** @param {DragEvent} event */
function isPropDrag(event) {
  return !!event.dataTransfer && [...event.dataTransfer.types].includes(DRAG_TYPE);
}

/**
 * @param {string} text
 * @param {string} label
 * @param {(event: MouseEvent) => void} onClick
 */
function smallButton(text, label, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = "table-token-picker__icon-button";
  element.textContent = text;
  element.title = label;
  element.setAttribute("aria-label", label);
  element.addEventListener("click", onClick);
  return element;
}
