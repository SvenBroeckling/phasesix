// @ts-check
import { DIE_SIDES } from "./diceModels.js";
import { DEFAULT_SKIN } from "./diceSkins.js";
import { t } from "./i18n.js";
import { battlemapAt } from "./objects/grid.js";
import { button } from "./ui.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./PropLayer.js").PropLayer} PropLayer */

/** Drag data type of a die from the bag; its value is the number of sides. */
const DRAG_TYPE = "application/x-phasesix-die";
/** Picture of a die in the bag, CSS px. */
const PICTURE_SIZE = 56;
/** A new die off the battlemaps is this large (a cell of the default grid). */
const DIE_BOX = 64;
/** Columns of the dice in the bag, for the arrow keys (CSS lays them out the same). */
const COLUMNS = 3;

/**
 * The dice bag: a small pouch above the HUD's "Add" button with the six dice in the user's dice
 * skin (drawn by `PropLayer`). A die dragged onto the table lies where it is dropped; a click,
 * Enter or Space puts it in the middle of the view. New dice are one grid cell large (the
 * battlemap's under them, else 64 px) and selected once they arrive.
 *
 * It stays open for more dice and is closed by Escape, its ×, a press outside it or the "Add"
 * button. While it is open the table's keys stay with it (`Table._modalOpen`); the arrow keys
 * move between the dice and Tab stays inside.
 */
export class DiceBag {
  /**
   * @param {{root: HTMLElement, viewport: HTMLElement, anchor: HTMLElement, camera: Camera,
   *   sync: Sync, layer: PropLayer, objects: () => ObjectData[], skin: () => string | null,
   *   mayPlace: () => boolean, mayChooseSkin: () => boolean, onPlaced: (id: string) => void}} options
   *   `anchor`: the button the bag opens above; `objects`: the table's, for the grid under a drop;
   *   `skin`: the user's dice skin (null: the page doesn't know it, the default shows), which the
   *   bag shows and, where the user may choose a die's skin, sends along, so the placed die is
   *   the one in the picture
   */
  constructor({ root, viewport, anchor, camera, sync, layer, objects, skin, mayPlace, mayChooseSkin, onPlaced }) {
    this.root = root;
    this.anchor = anchor;
    this.camera = camera;
    this.sync = sync;
    this.layer = layer;
    this.objects = objects;
    this.skin = skin;
    this.mayPlace = mayPlace;
    this.mayChooseSkin = mayChooseSkin;
    this.onPlaced = onPlaced;
    /** The anchor's `aria-controls` while the bag is closed (the Add menu's). */
    this._controls = null;
    /** The skin the pictures show. */
    this._drawn = "";

    this.element = document.createElement("div");
    this.element.className = "table-dice-bag";
    this.element.id = "table-dice-bag";
    this.element.hidden = true;
    this.element.setAttribute("role", "dialog");
    this.element.setAttribute("aria-label", t("diceBag.title"));
    this.element.addEventListener("keydown", (event) => this._key(event));
    this.element.addEventListener("contextmenu", (event) => event.preventDefault());

    const mouth = document.createElement("div");
    mouth.className = "table-dice-bag__mouth";
    const title = document.createElement("span");
    title.className = "table-dice-bag__title";
    title.textContent = t("diceBag.title");
    this.closeButton = button("×", () => this.close(true), "table-dice-bag__close", t("tokens.close"));
    mouth.append(title, this.closeButton);

    const hint = document.createElement("p");
    hint.className = "table-dice-bag__hint";
    hint.id = "table-dice-bag-hint";
    hint.textContent = t("diceBag.hint");
    // The dice keys, where the dice come from: found nowhere else but in the README.
    const keys = document.createElement("p");
    keys.className = "table-dice-bag__hint table-dice-bag__keys";
    keys.textContent = t("die.keysHint");

    this.well = document.createElement("div");
    this.well.className = "table-dice-bag__well";
    this.well.setAttribute("role", "group");
    this.well.setAttribute("aria-describedby", hint.id);
    /** @type {Map<number, HTMLImageElement>} */
    this.pictures = new Map();
    /** @type {HTMLButtonElement[]} */
    this.dice = DIE_SIDES.map((sides) => this._die(sides));
    this.well.append(...this.dice);
    this.element.append(mouth, hint, this.well, keys);
    root.append(this.element);

    this._onOutside = (/** @type {Event} */ event) => {
      const target = /** @type {Node} */ (event.target);
      if (!this.element.contains(target)) this.close();
    };
    this._onResize = () => this._position();

    viewport.addEventListener("dragover", (event) => {
      if (!isDieDrag(event)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
    });
    viewport.addEventListener("drop", (event) => {
      if (!isDieDrag(event) || !event.dataTransfer) return;
      event.preventDefault();
      this.place(Number(event.dataTransfer.getData(DRAG_TYPE)), this.camera.screenToWorld(event.clientX, event.clientY));
    });
  }

  get isOpen() {
    return !this.element.hidden;
  }

  open() {
    if (this.isOpen || !this.mayPlace()) return;
    this.element.hidden = false;
    this.anchor.classList.add("is-active");
    this._controls = this.anchor.getAttribute("aria-controls");
    this.anchor.setAttribute("aria-controls", this.element.id);
    this.anchor.setAttribute("aria-expanded", "true");
    this._position();
    this._draw();
    this.dice[0].focus({ preventScroll: true });
    window.addEventListener("pointerdown", this._onOutside, true);
    window.addEventListener("resize", this._onResize);
  }

  /** @param {boolean} [returnFocus]  back to the "Add" button */
  close(returnFocus = false) {
    if (!this.isOpen) return;
    this.element.hidden = true;
    this.anchor.classList.remove("is-active");
    this.anchor.setAttribute("aria-expanded", "false");
    if (this._controls) this.anchor.setAttribute("aria-controls", this._controls);
    window.removeEventListener("pointerdown", this._onOutside, true);
    window.removeEventListener("resize", this._onResize);
    if (returnFocus) this.anchor.focus({ preventScroll: true });
  }

  /**
   * Put a die on the table, centred on a world point.
   * @param {number} sides
   * @param {{x: number, y: number}} at
   */
  async place(sides, at) {
    if (!DIE_SIDES.includes(sides) || !this.mayPlace()) return;
    const size = battlemapAt(this.objects(), at.x, at.y)?.grid.size ?? DIE_BOX;
    const id = await this.sync.create("die", {
      x: Math.round(at.x),
      y: Math.round(at.y),
      width: size,
      height: size,
      data: this.skin() && this.mayChooseSkin() ? { sides, skin: this.skin() } : { sides },
    });
    if (id) this.onPlaced(id);
  }

  /**
   * One die of the bag: a button with its picture and name, dragged or pressed.
   * @param {number} sides
   */
  _die(sides) {
    const die = document.createElement("button");
    die.type = "button";
    die.className = "table-dice-bag__die";
    die.draggable = true;
    die.dataset.sides = String(sides);
    die.setAttribute("aria-label", t("diceBag.place", { sides }));
    const picture = document.createElement("img");
    picture.className = "table-dice-bag__picture";
    picture.alt = "";
    picture.draggable = false;
    picture.width = picture.height = PICTURE_SIZE;
    this.pictures.set(sides, picture);
    const name = document.createElement("span");
    name.className = "table-dice-bag__name";
    name.textContent = t("die.type", { sides });
    name.setAttribute("aria-hidden", "true");
    die.append(picture, name);
    die.addEventListener("click", () => this.place(sides, this.camera.center()));
    die.addEventListener("dragstart", (event) => {
      if (!event.dataTransfer) return;
      event.dataTransfer.effectAllowed = "copy";
      event.dataTransfer.setData(DRAG_TYPE, String(sides));
      event.dataTransfer.setData("text/plain", t("die.type", { sides }));
      if (picture.complete && picture.naturalWidth) event.dataTransfer.setDragImage(picture, PICTURE_SIZE / 2, PICTURE_SIZE / 2);
    });
    return die;
  }

  /** The dice in the user's skin; until they are drawn (or without WebGL) their names alone. */
  _draw() {
    const skin = this.skin() || DEFAULT_SKIN;
    if (skin === this._drawn) return;
    this._drawn = skin;
    this.element.classList.add("is-drawing");
    this.layer.dieThumbnails(skin, PICTURE_SIZE).then(
      (thumbs) => {
        if (this._drawn !== skin) return;
        for (const [sides, picture] of this.pictures) picture.src = thumbs[sides] || "";
        this.element.classList.remove("is-drawing");
        this.element.classList.add("has-pictures");
        // Taller with the pictures: up from the anchor again.
        if (this.isOpen) this._position();
      },
      (error) => {
        console.warn("[table] dice bag pictures failed", error);
        this.element.classList.remove("is-drawing");
        this._drawn = "";
      },
    );
  }

  /** Above the anchor, right-aligned with it, kept inside the root element (as the Add menu). */
  _position() {
    const rootRect = this.root.getBoundingClientRect();
    const anchor = this.anchor.getBoundingClientRect();
    const { width, height } = this.element.getBoundingClientRect();
    const margin = 8;
    let left = anchor.right - rootRect.left - width;
    let top = anchor.top - rootRect.top - height - 8;
    if (top < margin) top = anchor.bottom - rootRect.top + 8;
    left = Math.max(margin, Math.min(left, rootRect.width - width - margin));
    top = Math.max(margin, Math.min(top, rootRect.height - height - margin));
    this.element.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  }

  /**
   * Escape closes, the arrows move over the dice, Tab stays inside the bag. Every key stops
   * here: the table's own keys don't act behind the bag.
   * @param {KeyboardEvent} event
   */
  _key(event) {
    const focusable = [this.closeButton, ...this.dice];
    const index = this.dice.indexOf(/** @type {HTMLButtonElement} */ (document.activeElement));
    /** @type {Record<string, number>} */
    const steps = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: COLUMNS, ArrowUp: -COLUMNS };
    if (event.key === "Escape") {
      this.close(true);
    } else if (event.key in steps && index >= 0) {
      const next = index + steps[event.key];
      if (next >= 0 && next < this.dice.length) this.dice[next].focus();
    } else if (event.key === "Home" || event.key === "End") {
      this.dice.at(event.key === "Home" ? 0 : -1)?.focus();
    } else if (event.key === "Tab") {
      const at = focusable.indexOf(/** @type {HTMLButtonElement} */ (document.activeElement));
      const next = (at + (event.shiftKey ? -1 : 1) + focusable.length) % focusable.length;
      focusable[next].focus();
    } else {
      event.stopPropagation();
      return; // Enter and Space press the focused die
    }
    event.preventDefault();
    event.stopPropagation();
  }
}

/** @param {DragEvent} event */
function isDieDrag(event) {
  return !!event.dataTransfer && [...event.dataTransfer.types].includes(DRAG_TYPE);
}
