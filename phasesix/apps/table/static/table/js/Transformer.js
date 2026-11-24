// @ts-check
import { t } from "./i18n.js";
import { round2 } from "./math.js";
import { icon } from "./objects/icons.js";
import { boxForEnd, MEASURE_KIND, readMeasure } from "./objects/measure.js";
import { battlemapAt, carriedPatch, carryChange, readGrid, scaledTokenBox, scaleGrid, tokensOn } from "./objects/grid.js";
import { isLabel } from "./objects/noteStyles.js";
import { NoteObject } from "./objects/NoteObject.js";
import { cleanNodes } from "./objects/pathData.js";
import { cloneNode, fitBox, roundNodes, scaleNodes } from "./objects/pathGeometry.js";
import { PATH_KIND } from "./objects/PathObject.js";
import { mayFly, MOTION, tossLandings, tossVelocity } from "./PropMotion.js";
import { controlSlots, guideSnap, rotatedBounds } from "./selectionGeometry.js";
import { isTouch, TOUCH_SLOP } from "./TouchGestures.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./Selection.js").Selection} Selection */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").Transform} Transform */
/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** Resize handles as [name, x direction, y direction] in the object's local frame. */
const HANDLES = /** @type {const} */ ([
  ["nw", -1, -1],
  ["n", 0, -1],
  ["ne", 1, -1],
  ["e", 1, 0],
  ["se", 1, 1],
  ["s", 0, 1],
  ["sw", -1, 1],
  ["w", -1, 0],
]);
const RESIZE_CURSORS = ["ew-resize", "nwse-resize", "ns-resize", "nesw-resize"];
const ROTATE_SNAP_DEG = 15;
/** Pointer travel in screen px before a press counts as a drag. */
const DRAG_THRESHOLD = 3;
/** Distance in screen pixels at which a free drag meets an edge or centre. */
const GUIDE_SNAP_PX = 7;
/** How far across an axis (screen px) another object may be to guide a drag on that axis. */
const GUIDE_BAND_PX = 360;
/** How many of the nearest objects per axis can guide a drag. */
const GUIDE_NEAREST = 4;
/** Screen px between a token's rotated bounds and its controls (transform toggle, portrait). */
const CONTROL_GAP = 10;
/** How often a drag held still repeats its last previews. */
const PREVIEW_KEEPALIVE_MS = 2000;
/** How long a hovered token keeps its portrait button after the pointer left it, so it can be reached. */
const HOVER_GRACE_MS = 400;
/** Pointer samples a drag keeps besides the press (ms): the release speed needs the last 80. */
const SAMPLE_KEEP_MS = 200;

/**
 * @typedef {Object} TossHooks  what a toss needs from the table
 * @property {() => boolean} enabled  tosses fly on this device (the switch, effects not reduced)
 * @property {(x: number, y: number) => number} cell  the grid cell (world px) at a world point
 * @property {() => import("./PropMotion.js").Rect} [view]  the world rectangle the user sees of
 *   the table, without what panels and bars cover (`camera.viewRect()` without one)
 * @property {(id: string, options: {ms: number, to: {x: number, y: number}, roll: boolean}) => boolean} fling
 *   start the flight before the store takes the landing (`PropLayer.fling`)
 * @property {(object: TableObject) => boolean} mayRoll  whether a tossed die is rolled too
 * @property {(ids: string[]) => void} [tossed]  the objects of a toss, as it is sent
 */

/**
 * @typedef {Object} Gesture
 * @property {number} pointerId
 * @property {number} startX  client coordinates of the press
 * @property {number} startY
 * @property {number} threshold  travel in screen px before the press counts as a drag
 * @property {boolean} started  true once the pointer travelled beyond the threshold
 * @property {Map<string, Transform>} start  transforms at the start, per object id
 * @property {Map<string, Transform>} carried  tokens on a moved battlemap, at the start: moved
 *   locally only, the server carries them along with the map
 * @property {Map<string, string>} startGrids  JSON of each object's grid at the start
 * @property {Map<string, string>} startNodes  JSON of each path's nodes at the start
 * @property {Map<string, ObjectPatch>} sent  the last preview sent per object
 * @property {ReturnType<typeof setInterval>} keepAlive  repeats `sent` while the drag is held still
 * @property {(event: PointerEvent) => void} move  computes and applies the new transforms
 * @property {boolean} [drag]  a move of the selection (not a resize or rotation), see `onDrag`
 * @property {string} [primary]  the object the move was pressed on
 * @property {import("./PropMotion.js").PointerSample[]} samples  the press, then the pointer's
 *   moves of the last `SAMPLE_KEEP_MS` (client px, `event.timeStamp`): the release speed
 */

/**
 * Draws the selection frames and the transform handles in screen space (so they keep their size
 * at every zoom level) and runs the move / resize / rotate gestures.
 */
export class Transformer {
  /**
   * @param {{overlay: HTMLElement, camera: Camera, store: ObjectStore, selection: Selection,
   *   sync: Sync, canEdit: (object: TableObject) => boolean,
   *   canEditContent?: (object: TableObject) => boolean,
   *   snap?: (object: TableObject, box: Transform, free?: boolean) => {x: number, y: number} | null,
   *   trail?: (from: {x: number, y: number} | null, to?: {x: number, y: number}, radius?: number) => void,
   *   onPathNode?: (id: string, index: number) => void,
   *   onDrag?: {started: (ids: string[], carried: string[]) => void, ended: (cancelled: boolean) => void},
   *   portrait?: {allowed: (object: TableObject) => boolean, open: (object: TableObject) => void},
   *   stepArrows?: (object: TableObject) => number, toss?: TossHooks}} options
   *   `onDrag`: a move of the selection starts and ends (the token ghosts, TokenMotionController);
   *   `portrait`: whose portrait (character, foe or pet) the user may open from a selected or hovered token;
   *   `stepArrows`: half the width of the touch step arrows around an object (0: none), which its
   *   controls keep clear of; `toss`: dice and props let go of fast fly on (`_toss`), without it
   *   every release places
   */
  constructor({ overlay, camera, store, selection, sync, canEdit, canEditContent, snap, trail, onPathNode, onDrag, portrait, stepArrows, toss }) {
    this.overlay = overlay;
    this.camera = camera;
    this.store = store;
    this.selection = selection;
    this.sync = sync;
    this.canEdit = canEdit;
    /** Whether `data` may change (the grid is scaled along on resize): GM only. */
    this.canEditContent = canEditContent || (() => false);
    /** Snaps a moved object's position, or returns null; `free` is Alt held while dragging. */
    this.snap = snap || (() => null);
    /** Shows how far a dragged token went from its start on a battlemap; null ends it. */
    this.trail = trail || (() => {});
    this.onDrag = onDrag || { started: () => {}, ended: () => {} };
    /** A node handle of a path in edit mode was pressed: it becomes the selected node. */
    this.onPathNode = onPathNode || (() => {});
    this.portrait = portrait || { allowed: () => false, open: () => {} };
    this.stepArrows = stepArrows || (() => 0);
    /** @type {TossHooks | null} */
    this.toss = toss || null;
    /** @type {Map<string, HTMLElement>} */
    this._frames = new Map();
    /** @type {Gesture | null} */
    this._gesture = null;
    this._frame = 0;
    /** The token whose resize/rotation handles are open for this selection only. */
    /** @type {string | null} */
    this._tokenHandlesFor = null;
    this._selectionKey = "";
    this.tokenToggle = document.createElement("button");
    this.tokenToggle.type = "button";
    this.tokenToggle.className = "table-token-transform-toggle";
    this.tokenToggle.append(icon("resize"));
    this.tokenToggle.hidden = true;
    this.tokenToggle.addEventListener("click", () => {
      const id = this.tokenToggle.dataset.selectionFor;
      const object = id && this.store.get(id);
      if (!object || object.kind !== "token" || this.selection.size !== 1 || !this.selection.has(id) || !this.canEdit(object)) return;
      this._tokenHandlesFor = this._tokenHandlesFor === id ? null : id;
      this.update();
    });
    this.overlay.append(this.tokenToggle);
    // The private portrait viewer, beside the selected or hovered character, foe or pet token.
    this.portraitAction = document.createElement("button");
    this.portraitAction.type = "button";
    this.portraitAction.className = "table-token-portrait-action";
    this.portraitAction.append(icon("image"));
    this.portraitAction.hidden = true;
    this.portraitAction.addEventListener("click", () => {
      const object = this.store.get(this.portraitAction.dataset.portraitFor || "");
      if (object && this.portrait.allowed(object)) this.portrait.open(object);
    });
    // Reaching the button from the hovered token keeps it shown.
    this.portraitAction.addEventListener("pointerenter", () => clearTimeout(this._hoverTimer));
    this.portraitAction.addEventListener("pointerleave", () => this.hover(null));
    this.overlay.append(this.portraitAction);
    /** The token under the mouse, see `hover`. @type {string | null} */
    this._hovered = null;
    /** The token a viewer tapped, see `pinPortrait`. @type {string | null} */
    this._pinned = null;
    /** @type {ReturnType<typeof setTimeout> | undefined} */
    this._hoverTimer = undefined;
    this.guideX = document.createElement("div");
    this.guideX.className = "table-alignment-guide table-alignment-guide--vertical";
    this.guideX.hidden = true;
    this.guideY = document.createElement("div");
    this.guideY.className = "table-alignment-guide table-alignment-guide--horizontal";
    this.guideY.hidden = true;
    this.overlay.append(this.guideX, this.guideY);

    this._onMove = this._onMove.bind(this);
    this._onUp = this._onUp.bind(this);

    const schedule = () => this.scheduleUpdate();
    camera.on("change", () => {
      schedule();
      // A zoom during a drag: the guides are in screen space, so they follow the camera.
      if (this._guide) this._showGuides(this._guide);
    });
    selection.on("change", () => {
      const key = [...selection.ids].sort().join("\0");
      if (key !== this._selectionKey) this._tokenHandlesFor = null;
      this._selectionKey = key;
      schedule();
    });
    store.on("moved", schedule);
    store.on("changed", schedule);
    store.on("removed", (object) => {
      if (this._hovered === object.id) this._hovered = null;
      if (this._pinned === object.id) this._pinned = null;
      selection.remove(object.id);
      // Its portrait button goes too, selected or not.
      schedule();
    });
  }

  /**
   * Whether the object has a frame or controls here (selected, hovered or pinned), so they
   * follow it while it glides.
   * @param {string} id
   */
  showsControlsFor(id) {
    return this.selection.has(id) || this._hovered === id || this._pinned === id;
  }

  get isActive() {
    return this._gesture !== null;
  }

  scheduleUpdate() {
    if (!this._frame) this._frame = requestAnimationFrame(() => this.update());
  }

  /**
   * Show the portrait button of this token until another tap (null hides it): a viewer on a touch
   * screen neither selects nor hovers.
   * @param {string | null} id
   */
  pinPortrait(id) {
    if (this._pinned === id) return;
    this._pinned = id;
    this.scheduleUpdate();
  }

  /**
   * The token under the mouse (null: none). A hovered character, foe or pet token shows its portrait button;
   * after the pointer left it, the button stays a moment so the pointer can reach it.
   * @param {string | null} id
   */
  hover(id) {
    clearTimeout(this._hoverTimer);
    if (id) {
      if (this._hovered !== id) {
        this._hovered = id;
        this.scheduleUpdate();
      }
      return;
    }
    if (!this._hovered) return;
    this._hoverTimer = setTimeout(() => {
      this._hovered = null;
      this.scheduleUpdate();
    }, HOVER_GRACE_MS);
  }

  /** Synchronise the frames with the selection, the objects and the camera. */
  update() {
    this._frame = 0;
    // Measures, and paths in edit mode, draw their own handles instead of a frame; GM info's pin
    // shows its selection itself (`noFrame`).
    const ids = [...this.selection.ids].filter((id) => {
      const object = this.store.get(id);
      return object && object.kind !== MEASURE_KIND && !(object.kind === PATH_KIND && /** @type {any} */ (object).editing) &&
        /** @type {{noFrame?: boolean}} */ (object).noFrame !== true;
    });
    for (const [id, frame] of this._frames) {
      if (!ids.includes(id)) {
        frame.remove();
        this._frames.delete(id);
      }
    }
    const single = this.selection.size === 1;
    this.tokenToggle.hidden = true;
    this.portraitAction.hidden = true;
    /** @type {TableObject | null} the token whose transform toggle shows */
    let toggleFor = null;
    for (const id of ids) {
      const object = /** @type {TableObject} */ (this.store.get(id));
      let frame = this._frames.get(id);
      if (!frame) {
        frame = this._createFrame(id);
        this._frames.set(id, frame);
        this.overlay.append(frame);
      }
      const editable = this.canEdit(object);
      if (!editable && this._tokenHandlesFor === id) this._tokenHandlesFor = null;
      const token = object.kind === "token" && single && editable;
      // A position marker keeps its size and stands upright: a frame without handles.
      const fixed = /** @type {{fixedSize?: boolean}} */ (object).fixedSize === true;
      frame.classList.toggle("is-token", object.kind === "token");
      frame.classList.toggle("has-handles", single && editable && !fixed && (!token || this._tokenHandlesFor === id));
      frame.classList.toggle("is-readonly", !editable);
      this._placeFrame(frame, object);
      if (token) toggleFor = object;
    }
    const portraitFor = this._portraitToken(single ? ids[0] : null);
    if (toggleFor) this._showTokenToggle(toggleFor);
    if (toggleFor && portraitFor === toggleFor) {
      this._placeControls(toggleFor, [this.tokenToggle, this.portraitAction]);
    } else {
      if (toggleFor) this._placeControls(toggleFor, [this.tokenToggle]);
      if (portraitFor) this._placeControls(portraitFor, [this.portraitAction]);
    }
    if (portraitFor) {
      this.portraitAction.dataset.portraitFor = portraitFor.id;
      const label = t("character.viewPortrait", { name: portraitFor.data.name });
      this.portraitAction.setAttribute("aria-label", label);
      this.portraitAction.title = label;
    }
  }

  /**
   * The token whose portrait button shows: the single selected one, else the hovered one, else
   * the one a viewer tapped, if the user may see its character's portrait.
   * @param {string | null} selectedId
   * @returns {TableObject | null}
   */
  _portraitToken(selectedId) {
    for (const id of [selectedId, this._gesture ? null : this._hovered, this._pinned]) {
      const object = id ? this.store.get(id) : undefined;
      if (object?.kind === "token" && this.portrait.allowed(object)) return object;
    }
    return null;
  }

  /**
   * Start a resize or rotate gesture from a handle element of a selection frame.
   * @param {PointerEvent} event
   * @param {HTMLElement} handle
   */
  startHandle(event, handle) {
    if (handle.dataset.handle === "measure-end") {
      const id = /** @type {HTMLElement | null} */ (handle.closest("[data-object-id]"))?.dataset.objectId;
      if (id) this._startMeasureEnd(event, id);
      return;
    }
    const role = handle.dataset.handle || "";
    if (role === "path-node" || role === "path-in" || role === "path-out") {
      const id = /** @type {HTMLElement | null} */ (handle.closest("[data-object-id]"))?.dataset.objectId;
      if (id) this._startPathHandle(event, id, role, Number(handle.dataset.node));
      return;
    }
    const frame = /** @type {HTMLElement | null} */ (handle.closest("[data-selection-for]"));
    const id = frame?.dataset.selectionFor;
    if (!id || !this.selection.has(id) || this.selection.size !== 1 || !frame?.classList.contains("has-handles")) return;
    if (handle.dataset.handle === "rotate") {
      this._startRotate(event, id);
      return;
    }
    const entry = HANDLES.find(([name]) => name === handle.dataset.handle);
    if (entry) this._startResize(event, id, entry[1], entry[2]);
  }

  /**
   * Start moving all selected, editable objects with the pointer. With snapping, the pressed
   * object snaps and the others keep their distance to it. A token whose centre comes onto
   * another battlemap than the one it started on takes that map's grid (`scaledTokenBox`); back
   * on its own map, or on no map, it has its own size again.
   * @param {PointerEvent} event
   * @param {string} [primaryId]  the object under the pointer
   */
  startMove(event, primaryId) {
    const objects = this._editableSelection();
    if (!objects.length) return;
    const primary = objects.find((object) => object.id === primaryId) || objects[0];
    const primaryStart = primary.serializeTransform();
    const selected = new Set(this.selection.ids);
    /** Bounds of the objects a free drag can align with, see `_guideReferences`. */
    let references = /** @type {import("./selectionGeometry.js").Bounds[]} */ ([]);
    const origin = this.camera.screenToWorld(event.clientX, event.clientY);
    /** The battlemap each moved token starts on (null: none). */
    const startMaps = new Map(
      objects.filter((object) => object.kind === "token").map((object) => [object.id, this._battlemapAt(object.id, object.serializeTransform())]),
    );
    /**
     * Where an object lands when moved by dx/dy, with a token's size on the grid under it.
     * @param {string} id
     * @param {Transform} start
     * @param {number} dx
     * @param {number} dy
     * @returns {Transform}
     */
    const landing = (id, start, dx, dy) => {
      const moved = { ...start, x: start.x + dx, y: start.y + dy };
      if (!startMaps.has(id)) return moved;
      const from = startMaps.get(id) || null;
      const to = this._battlemapAt(id, moved);
      if (!to || to.map.id === from?.map.id) return moved;
      return { ...moved, ...scaledTokenBox(moved, from ? from.grid.size : null, to.grid.size) };
    };
    // The pressed token's walk from its start, when it starts on a battlemap.
    const trailFrom = startMaps.get(primary.id)
      ? { x: primaryStart.x + primaryStart.width / 2, y: primaryStart.y + primaryStart.height / 2 }
      : null;
    this._begin(event, objects, (move) => {
      const point = this.camera.screenToWorld(move.clientX, move.clientY);
      let dx = point.x - origin.x;
      let dy = point.y - origin.y;
      const moved = landing(primary.id, primaryStart, dx, dy);
      const grid = this.snap(primary, moved, move.altKey);
      const scale = this.camera.scale;
      const guided = !grid && !move.altKey
        ? guideSnap(moved, references, GUIDE_SNAP_PX / scale, { band: GUIDE_BAND_PX / scale, nearest: GUIDE_NEAREST })
        : null;
      const snapped = grid || guided;
      this._showGuides(guided);
      if (snapped) {
        dx += snapped.x - moved.x;
        dy += snapped.y - moved.y;
      }
      if (trailFrom) {
        const box = landing(primary.id, primaryStart, dx, dy);
        this.trail(trailFrom, { x: box.x + box.width / 2, y: box.y + box.height / 2 }, Math.max(box.width, box.height) / 2);
      }
      return (start, id) => {
        const { x, y, width, height } = landing(id, start, dx, dy);
        // Tokens always carry their size: a preview may have scaled them before.
        return startMaps.has(id) ? { x, y, width, height } : { x, y };
      };
    });
    const gesture = this._gesture;
    if (gesture) {
      gesture.drag = true;
      gesture.primary = primary.id;
      references = this._guideReferences(new Set([...selected, ...gesture.carried.keys()]));
      this.onDrag.started([...gesture.start.keys()], [...gesture.carried.keys()]);
    }
  }

  /**
   * The objects a free drag aligns with, computed once at its start: what the user sees in the
   * viewport, without the moved and carried objects, the map layer, paths and measures (their
   * boxes don't match what they show).
   * @param {Set<string>} moving
   */
  _guideReferences(moving) {
    const view = this.camera.viewRect();
    const { access } = this.store;
    return this.store.all()
      .filter((other) => !moving.has(other.id) && other.data.layer !== "map" && other.kind !== PATH_KIND &&
        other.kind !== MEASURE_KIND && access.sees(other))
      .map((other) => rotatedBounds(other.serializeTransform()))
      .filter((box) => box.maxX >= view.x && box.minX <= view.x + view.width &&
        box.maxY >= view.y && box.minY <= view.y + view.height);
  }

  /**
   * The battlemap under the centre of a box, other than the object itself.
   * @param {string} id
   * @param {Transform} box
   */
  _battlemapAt(id, box) {
    return battlemapAt(
      this.store.all().map((object) => object.data),
      box.x + box.width / 2,
      box.y + box.height / 2,
      (object) => object.id === id,
    );
  }

  /**
   * Resize with a handle; the opposite handle stays put. The aspect ratio is kept (an edge handle
   * scales the other side around the centre line) unless Shift is held; a die stays square.
   * @param {PointerEvent} event
   * @param {string} id
   * @param {number} hx  -1, 0 or 1
   * @param {number} hy
   */
  _startResize(event, id, hx, hy) {
    const object = this.store.get(id);
    if (!object || !this.canEdit(object)) return;
    const start = object.serializeTransform();
    const angle = (start.rotation * Math.PI) / 180;
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    const cx = start.x + start.width / 2;
    const cy = start.y + start.height / 2;
    // The opposite handle (or edge centre) stays fixed.
    const ax = cx + cos * ((-hx * start.width) / 2) - sin * ((-hy * start.height) / 2);
    const ay = cy + sin * ((-hx * start.width) / 2) + cos * ((-hy * start.height) / 2);
    const minSize = object.minSize;
    /** An effect marker has an upper bound too (`MarkerObject.maxSize`). */
    const maxSize = /** @type {{maxSize?: number}} */ (object).maxSize ?? Infinity;
    // A die is drawn in the smaller side of its box: a longer box would only catch clicks beside it.
    const square = object.kind === "die";
    // A text label's height follows its text (fitted when the resize ends): only its width,
    // where the text wraps, is the user's.
    const label = object.kind === "note" && isLabel(object.data.data);
    const aspect = square ? 1 : start.width / start.height;
    // A battlemap grid is scaled along, so it stays aligned with the image.
    const grid = this.canEditContent(object) ? readGrid(object.data.data) : null;
    // A path's nodes scale with its box.
    const nodes = object.kind === PATH_KIND ? cleanNodes(object.data.data.nodes) : null;

    this._begin(event, [object], (move) => {
      const point = this.camera.screenToWorld(move.clientX, move.clientY);
      // Pointer relative to the anchor, in the object's unrotated frame.
      const vx = cos * (point.x - ax) + sin * (point.y - ay);
      const vy = -sin * (point.x - ax) + cos * (point.y - ay);
      let width = hx ? Math.max(minSize, hx * vx) : start.width;
      let height = hy && !label ? Math.max(minSize, hy * vy) : start.height;
      // The aspect ratio stays unless Shift is held; an edge handle scales the other side around
      // the box's centre line.
      if ((!move.shiftKey && !label) || square) {
        if (square && hx && hy) {
          width = height = Math.max(width, height);
        } else if (hx && hy) {
          const scale = Math.max(width / start.width, height / start.height);
          width = start.width * scale;
          height = start.height * scale;
        } else if (hx) {
          height = width / aspect;
        } else {
          width = height * aspect;
        }
        if (width < minSize || height < minSize) {
          const fix = minSize / Math.min(width, height);
          width *= fix;
          height *= fix;
        }
        if (width > maxSize || height > maxSize) {
          const fix = maxSize / Math.max(width, height);
          width *= fix;
          height *= fix;
        }
      }
      width = Math.min(maxSize, width);
      height = Math.min(maxSize, height);
      const lx = (hx * width) / 2;
      const ly = (hy * height) / 2;
      const ncx = ax + cos * lx - sin * ly;
      const ncy = ay + sin * lx + cos * ly;
      /** @type {ObjectPatch} */
      const patch = { x: ncx - width / 2, y: ncy - height / 2, width, height };
      if (grid) patch.data = { grid: scaleGrid(grid, width / start.width, height / start.height) };
      if (nodes) patch.data = { nodes: scaleNodes(nodes, width / start.width, height / start.height) };
      return () => patch;
    });
  }

  /**
   * Drag a measure's end handle: the origin stays, the pointer sets the length and direction of
   * a line or cone, a circle's radius, or a rectangle's far corner.
   * @param {PointerEvent} event
   * @param {string} id
   */
  _startMeasureEnd(event, id) {
    const object = this.store.get(id);
    if (!object || !this.canEdit(object)) return;
    const start = object.serializeTransform();
    const measure = readMeasure(object.data.data);
    this._begin(event, [object], (move) => {
      const box = boxForEnd(start, measure, this.camera.screenToWorld(move.clientX, move.clientY));
      const patch = {
        x: round2(box.x),
        y: round2(box.y),
        width: round2(box.width),
        height: round2(box.height),
        rotation: round2(box.rotation),
      };
      return () => patch;
    });
  }

  /**
   * Drag a node or one of its Bézier handles of a path in edit mode. A smooth node keeps its
   * handles opposite each other (the other keeps its length); Alt breaks that, making the node
   * a corner. The box re-fits the curve on release (`_onUp`).
   * @param {PointerEvent} event
   * @param {string} id
   * @param {string} role  path-node, path-in or path-out
   * @param {number} index
   */
  _startPathHandle(event, id, role, index) {
    const object = this.store.get(id);
    if (!object || !this.canEdit(object)) return;
    const start = cleanNodes(object.data.data.nodes);
    const node = start[index];
    if (!node) return;
    this.onPathNode(id, index);
    const box = object.serializeTransform();
    const angle = (box.rotation * Math.PI) / 180;
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    /** A world point in the box's local px. */
    const toLocal = (/** @type {{x: number, y: number}} */ point) => {
      const dx = point.x - (box.x + box.width / 2);
      const dy = point.y - (box.y + box.height / 2);
      return { x: cos * dx + sin * dy + box.width / 2, y: -sin * dx + cos * dy + box.height / 2 };
    };
    const pressed = toLocal(this.camera.screenToWorld(event.clientX, event.clientY));
    this._begin(event, [object], (move) => {
      const point = toLocal(this.camera.screenToWorld(move.clientX, move.clientY));
      const nodes = start.map(cloneNode);
      const target = nodes[index];
      if (role === "path-node") {
        target.x = round2(node.x + point.x - pressed.x);
        target.y = round2(node.y + point.y - pressed.y);
      } else {
        const side = role === "path-in" ? "in" : "out";
        const other = side === "in" ? "out" : "in";
        /** @type {[number, number]} */
        const offset = [round2(point.x - node.x), round2(point.y - node.y)];
        target[side] = offset;
        if (move.altKey) target.type = "corner";
        else if (target.type === "smooth") {
          // Opposite direction, own length (a missing handle takes the dragged one's length).
          const own = node[other];
          const length = own ? Math.hypot(own[0], own[1]) : Math.hypot(offset[0], offset[1]);
          const dragged = Math.hypot(offset[0], offset[1]) || 1;
          target[other] = [round2((-offset[0] / dragged) * length), round2((-offset[1] / dragged) * length)];
        }
      }
      return () => ({ data: { nodes } });
    });
  }

  /**
   * @param {PointerEvent} event
   * @param {string} id
   */
  _startRotate(event, id) {
    const object = this.store.get(id);
    if (!object || !this.canEdit(object)) return;
    const start = object.serializeTransform();
    const cx = start.x + start.width / 2;
    const cy = start.y + start.height / 2;
    this._begin(event, [object], (move) => {
      const point = this.camera.screenToWorld(move.clientX, move.clientY);
      let rotation = (Math.atan2(point.y - cy, point.x - cx) * 180) / Math.PI + 90;
      if (move.shiftKey) rotation = Math.round(rotation / ROTATE_SNAP_DEG) * ROTATE_SNAP_DEG;
      rotation = ((rotation % 360) + 360) % 360;
      return () => ({ rotation: Math.round(rotation * 10) / 10 });
    });
  }

  /**
   * @param {PointerEvent} event
   * @param {TableObject[]} objects
   * @param {(move: PointerEvent) => (start: Transform, id: string) => ObjectPatch} compute
   */
  _begin(event, objects, compute) {
    event.preventDefault();
    // Battlemaps carry their tokens (`carriedTokenBox`); a selected token on a moved map is
    // carried, not moved twice.
    /** @type {{id: string, start: Transform, object: ObjectData, mapId: string, map: ObjectData}[]} */
    const carriedTokens = [];
    const table = this.store.all().map((object) => object.data);
    for (const map of objects) {
      if (map.data.layer !== "map" || !readGrid(map.data.data)?.enabled) continue;
      const before = structuredClone(map.data);
      for (const token of tokensOn(table, before)) {
        const { x, y, width, height, rotation } = token;
        carriedTokens.push({
          id: token.id,
          start: { x, y, width, height, rotation },
          object: structuredClone(token),
          mapId: map.id,
          map: before,
        });
      }
    }
    const carriedIds = new Set(carriedTokens.map((token) => token.id));
    objects = objects.filter((object) => !carriedIds.has(object.id));
    /** @type {Map<string, Transform>} */
    const start = new Map(objects.map((object) => [object.id, object.serializeTransform()]));
    this._gesture = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      samples: [{ x: event.clientX, y: event.clientY, t: event.timeStamp }],
      threshold: isTouch(event) ? TOUCH_SLOP : DRAG_THRESHOLD,
      started: false,
      start,
      carried: new Map(carriedTokens.map((token) => [token.id, token.start])),
      sent: new Map(),
      // A drag held still sends its last previews again, so the others don't take it for a
      // broken connection (TokenMotionController drops a silent remote drag after 5 s).
      keepAlive: setInterval(() => {
        for (const [id, sent] of this._gesture?.sent || []) this.sync.preview(id, sent);
      }, PREVIEW_KEEPALIVE_MS),
      startGrids: new Map(objects.map((object) => [object.id, JSON.stringify(object.data.data.grid)])),
      startNodes: new Map(
        objects.filter((object) => object.kind === PATH_KIND).map((object) => [object.id, JSON.stringify(object.data.data.nodes)]),
      ),
      move: (move) => {
        const patchFor = compute(move);
        for (const [id, transform] of start) {
          const patch = patchFor(transform, id);
          this.store.patchLocal(id, patch);
          // Previews only carry the transform, and a path's nodes.
          const { data, ...preview } = patch;
          /** @type {ObjectPatch} */
          const sent = data?.nodes ? { ...preview, data: { nodes: data.nodes } } : preview;
          if (Object.keys(sent).length) {
            this.sync.preview(id, sent);
            this._gesture?.sent.set(id, sent);
          }
        }
        // Other clients carry the tokens along with the map's preview themselves.
        for (const token of carriedTokens) {
          const map = this.store.get(token.mapId)?.data;
          if (!map) continue;
          // Back where it started, a path also gets its nodes back.
          const back = token.object.kind === "path" ? { ...token.start, data: { nodes: token.object.data.nodes } } : token.start;
          this.store.patchLocal(token.id, carryChange(token.map, map) ? carriedPatch(token.object, token.map, map) : back);
        }
      },
    };
    this.store.beginInteraction([...start.keys(), ...carriedIds]);
    this.overlay.ownerDocument.body.classList.add("is-transforming");
    // Pointer capture starts with the drag, so plain clicks and double clicks keep their target.
    const target = this.camera.viewport;
    target.addEventListener("pointermove", this._onMove);
    target.addEventListener("pointerup", this._onUp);
    target.addEventListener("pointercancel", this._onUp);
  }

  /** @param {PointerEvent} event */
  _onMove(event) {
    const gesture = this._gesture;
    if (!gesture || event.pointerId !== gesture.pointerId) return;
    // The press stays first (the drag's length), then the newest move older than the kept time
    // (where the pointer was when the kept time began, should it have stood still since), then
    // the last moments.
    const samples = gesture.samples;
    samples.push({ x: event.clientX, y: event.clientY, t: event.timeStamp });
    while (samples.length > 3 && samples[2].t < event.timeStamp - SAMPLE_KEEP_MS) samples.splice(1, 1);
    if (!gesture.started) {
      const distance = Math.hypot(event.clientX - gesture.startX, event.clientY - gesture.startY);
      if (distance < gesture.threshold) return;
      gesture.started = true;
      this.camera.viewport.setPointerCapture(event.pointerId);
    }
    gesture.move(event);
  }

  /**
   * Drop the gesture of this pointer while it has not moved yet (a long press turned it into a
   * ping): nothing is sent, and its release does nothing.
   * @param {number} pointerId
   * @returns {boolean} whether a gesture was dropped
   */
  abandon(pointerId) {
    const gesture = this._gesture;
    if (!gesture || gesture.pointerId !== pointerId || gesture.started) return false;
    this._teardown(gesture);
    if (gesture.drag) this.onDrag.ended(true);
    return true;
  }

  /** Put everything back as before the gesture (Escape): nothing is saved. */
  cancel() {
    if (this._gesture) this._end(this._gesture, true);
  }

  /**
   * End this pointer's gesture where it is, as if released: a second finger turned it into a
   * pinch. An unmoved press does nothing.
   * @param {number} [pointerId]  only this pointer's gesture; any when omitted
   */
  finish(pointerId) {
    const gesture = this._gesture;
    if (gesture && (pointerId === undefined || gesture.pointerId === pointerId)) this._end(gesture, false);
  }

  /** @param {Gesture} gesture */
  _teardown(gesture) {
    clearInterval(gesture.keepAlive);
    this._gesture = null;
    this.trail(null);
    this._showGuides(null);
    const target = this.camera.viewport;
    target.removeEventListener("pointermove", this._onMove);
    target.removeEventListener("pointerup", this._onUp);
    target.removeEventListener("pointercancel", this._onUp);
    this.overlay.ownerDocument.body.classList.remove("is-transforming");
    this.store.endInteraction([...gesture.start.keys(), ...gesture.carried.keys()]);
  }

  /**
   * Draw each guide as a segment between the moved object and the one it aligns with.
   * @param {{guideX?: import("./selectionGeometry.js").GuideSegment, guideY?: import("./selectionGeometry.js").GuideSegment} | null} guide
   */
  _showGuides(guide) {
    this._guide = guide;
    const vertical = guide?.guideX;
    const horizontal = guide?.guideY;
    this.guideX.hidden = !vertical;
    this.guideY.hidden = !horizontal;
    if (vertical) {
      const from = this.camera.worldToScreen(vertical.at, vertical.from);
      const to = this.camera.worldToScreen(vertical.at, vertical.to);
      this.guideX.style.transform = `translate(${from.x}px, ${from.y}px)`;
      this.guideX.style.height = `${to.y - from.y}px`;
    }
    if (horizontal) {
      const from = this.camera.worldToScreen(horizontal.from, horizontal.at);
      const to = this.camera.worldToScreen(horizontal.to, horizontal.at);
      this.guideY.style.transform = `translate(${from.x}px, ${from.y}px)`;
      this.guideY.style.width = `${to.x - from.x}px`;
    }
  }

  /**
   * A release the viewport did not get, because it landed on chrome that opened over the table
   * during the press (`Table._guardChrome`): the gesture ends as on the table.
   * @param {PointerEvent} event
   */
  release(event) {
    this._onUp(event);
  }

  /** @param {PointerEvent} event */
  _onUp(event) {
    const gesture = this._gesture;
    if (!gesture || event.pointerId !== gesture.pointerId) return;
    const cancelled = event.type === "pointercancel";
    this._end(gesture, cancelled, cancelled ? null : event);
  }

  /**
   * @param {Gesture} gesture
   * @param {boolean} cancelled  put everything back instead of sending the result
   * @param {PointerEvent | null} [release]  the pointer's release (not a pinch, `finish` or
   *   `cancel`): only a release can toss
   */
  _end(gesture, cancelled, release = null) {
    this._teardown(gesture);
    if (!gesture.started) {
      if (gesture.drag) this.onDrag.ended(true);
      return;
    }
    if (gesture.drag) this.onDrag.ended(cancelled);
    if (!cancelled && release && gesture.drag && this._toss(gesture, release)) return;
    if (cancelled) for (const id of gesture.carried.keys()) this.store.revert(id);
    for (const [id, before] of gesture.start) {
      const object = this.store.get(id);
      if (!object) continue;
      if (cancelled) {
        this.store.revert(id);
        // The others saw the previews: show them the object back where it was, a path with
        // its old nodes (a pending preview of the dragged curve would keep them otherwise).
        const nodes = gesture.startNodes.get(id);
        this.sync.preview(id, nodes === undefined ? before : { ...before, data: { nodes: JSON.parse(nodes) } });
        continue;
      }
      // A reshaped path: the box re-fits the curve, which stays where it is.
      if (gesture.startNodes.has(id) && JSON.stringify(object.data.data.nodes) !== gesture.startNodes.get(id)) {
        const fitted = fitBox(object.serializeTransform(), cleanNodes(object.data.data.nodes), object.data.data.closed === true);
        const box = { x: round2(fitted.box.x), y: round2(fitted.box.y), width: round2(fitted.box.width), height: round2(fitted.box.height) };
        const nodes = roundNodes(fitted.nodes);
        this.store.patchLocal(id, { ...box, data: { nodes } });
        this.sync.update(id, { ...box, data: { nodes } });
        continue;
      }
      const after = object.serializeTransform();
      /** @type {ObjectPatch} */
      const patch = {};
      for (const key of /** @type {(keyof Transform)[]} */ (Object.keys(after))) {
        if (after[key] !== before[key]) patch[key] = round2(after[key]);
      }
      const grid = object.data.data.grid;
      if (JSON.stringify(grid) !== gesture.startGrids.get(id)) patch.data = { grid };
      // A text label that got wider or narrower takes the height of its rewrapped text.
      const fit = "width" in patch && object instanceof NoteObject ? object.labelFit() : null;
      if (fit) {
        this.store.patchLocal(id, fit);
        Object.assign(patch, fit);
      }
      if (Object.keys(patch).length) this.sync.update(id, patch);
    }
  }

  /**
   * Toss the moved dice and props if the release was fast (`tossVelocity`): each flies on to its
   * landing (`tossLandings`, in the thrower's view, snapped like a drop) and a die is rolled
   * where the user may roll it. Not with Alt (a precise drop), a token or anything else among
   * them, more than `MOTION.MAX_OBJECTS`, or the switch off: then the release places them.
   * The landings lie in the part of the view the panels and bars leave free (`toss.view`), and a
   * toss whose pressed object would travel less than half a cell is a plain drop.
   * @param {Gesture} gesture
   * @param {PointerEvent} release
   * @returns {boolean}  whether it was a toss (sent); false: place as usual
   */
  _toss(gesture, release) {
    const toss = this.toss;
    if (!toss || release.altKey || gesture.carried.size) return false;
    const ids = [...gesture.start.keys()];
    if (!ids.length || ids.length > MOTION.MAX_OBJECTS) return false;
    const objects = ids.map((id) => this.store.get(id));
    if (!objects.every((object) => object && mayFly(object.kind))) return false;
    if (!toss.enabled()) return false;
    const velocity = tossVelocity(gesture.samples, release.timeStamp);
    if (!velocity) return false;
    const moved = /** @type {TableObject[]} */ (objects);
    const point = this.camera.screenToWorld(release.clientX, release.clientY);
    const cell = toss.cell(point.x, point.y);
    const landings = tossLandings(
      moved.map((object) => ({ id: object.id, kind: object.kind, ...object.serializeTransform() })),
      {
        velocity,
        scale: this.camera.scale,
        view: toss.view?.() ?? this.camera.viewRect(),
        cell,
        snap: (tossed, box) => {
          const object = this.store.get(tossed.id);
          return object ? this.snap(object, { ...box, rotation: object.data.rotation }, false) : null;
        },
      },
    );
    if (!landings.every((landing) => landing.ms > 0)) return false;
    // Going nowhere (shoved against the view's edge): placed, not tossed, so no die is rolled.
    // The set decides as one: the pressed object, or all of them, too short.
    const short = (/** @type {import("./PropMotion.js").Landing} */ landing) => landing.distance < MOTION.MIN_TRAVEL_CELLS * cell;
    const pressed = landings.find((landing) => landing.id === gesture.primary);
    if ((pressed && short(pressed)) || landings.every(short)) return false;
    for (const landing of landings) {
      const object = /** @type {TableObject} */ (this.store.get(landing.id));
      const roll = object.kind === "die" && toss.mayRoll(object);
      const patch = { x: round2(landing.x), y: round2(landing.y) };
      // The flight starts where the object is drawn now, before the store has the landing.
      toss.fling(landing.id, { ms: landing.ms, to: patch, roll });
      this.store.patchLocal(landing.id, patch);
      this.sync.update(landing.id, patch, roll ? { ms: landing.ms, roll: true } : { ms: landing.ms });
    }
    toss.tossed?.(ids);
    return true;
  }

  _editableSelection() {
    return [...this.selection.ids]
      .map((id) => this.store.get(id))
      .filter(
        /** @returns {object is TableObject} */
        (object) => !!object && this.canEdit(object),
      );
  }

  /** @param {string} id */
  _createFrame(id) {
    const frame = document.createElement("div");
    frame.className = "table-selection";
    frame.dataset.selectionFor = id;
    for (const [name] of HANDLES) {
      const handle = document.createElement("div");
      handle.className = `table-handle table-handle--${name}`;
      handle.dataset.handle = name;
      frame.append(handle);
    }
    const rotate = document.createElement("div");
    rotate.className = "table-handle table-handle--rotate";
    rotate.dataset.handle = "rotate";
    rotate.title = t("transform.rotate");
    frame.append(rotate);
    return frame;
  }

  /** @param {TableObject} object  the selected token whose transform toggle shows */
  _showTokenToggle(object) {
    this.tokenToggle.dataset.selectionFor = object.id;
    const open = this._tokenHandlesFor === object.id;
    const label = t(open ? "transform.hideHandles" : "transform.showHandles");
    this.tokenToggle.setAttribute("aria-label", label);
    this.tokenToggle.setAttribute("aria-pressed", String(open));
    this.tokenToggle.title = label;
  }

  /**
   * Show controls beside the token's rotated visible bounds (`controlSlots`), in screen space so
   * they keep their size and never cover the token's face while there is room.
   * @param {TableObject} object
   * @param {HTMLElement[]} controls
   */
  _placeControls(object, controls) {
    const { x, y, width, height, rotation } = shownTransform(object);
    const center = this.camera.worldToScreen(x + width / 2, y + height / 2);
    const { scale } = this.camera;
    const world = rotatedBounds({ x, y, width, height, rotation });
    const bounds = { cx: center.x, cy: center.y, halfW: (world.width * scale) / 2, halfH: (world.height * scale) / 2 };
    const slots = controlSlots(bounds, this.camera.rect, controls.length, { gap: CONTROL_GAP, cross: this.stepArrows(object) });
    controls.forEach((control, index) => {
      control.style.left = `${slots[index].left}px`;
      control.style.top = `${slots[index].top}px`;
      control.hidden = false;
    });
  }

  /**
   * @param {HTMLElement} frame
   * @param {TableObject} object
   */
  _placeFrame(frame, object) {
    const { x, y, width, height, rotation } = shownTransform(object);
    const scale = this.camera.scale;
    const center = this.camera.worldToScreen(x + width / 2, y + height / 2);
    const w = width * scale;
    const h = height * scale;
    frame.style.width = `${w}px`;
    frame.style.height = `${h}px`;
    frame.style.transform = `translate(${center.x - w / 2}px, ${center.y - h / 2}px) rotate(${rotation}deg)`;
    // Small frames hide the edge handles so the corners stay usable.
    frame.classList.toggle("is-small", Math.min(w, h) < 48);
    for (const handle of frame.querySelectorAll("[data-handle]")) {
      const name = /** @type {HTMLElement} */ (handle).dataset.handle;
      const entry = HANDLES.find(([handleName]) => handleName === name);
      if (!entry) continue;
      const angle = (Math.atan2(entry[2], entry[1]) * 180) / Math.PI + rotation;
      const index = Math.round((((angle % 180) + 180) % 180) / 45) % 4;
      /** @type {HTMLElement} */ (handle).style.cursor = RESIZE_CURSORS[index];
    }
  }
}

/**
 * Where the object is shown: a token gliding to a new place is drawn at its eased point
 * (`TokenObject.visualPoint`), and its frame follows it there.
 * @param {TableObject} object
 * @returns {Transform}
 */
function shownTransform(object) {
  const transform = object.serializeTransform();
  const token = /** @type {{visualPoint?: {x: number, y: number} | null, ghostElement?: HTMLElement | null}} */ (object);
  // While a ghost shows the drag, the frame is the ghost's: the store has its position.
  if (token.ghostElement || !token.visualPoint) return transform;
  return { ...transform, x: token.visualPoint.x, y: token.visualPoint.y };
}
