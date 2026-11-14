// @ts-check
import { t } from "./i18n.js";
import { cleanNodes } from "./objects/pathData.js";
import {
  autoHandles,
  cloneNode,
  cornerAll,
  fitBox,
  insertNode,
  nearestOnPath,
  pathD,
  roundNodes,
  segments,
  smoothAll,
} from "./objects/pathGeometry.js";
import { PATH_KIND } from "./objects/PathObject.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./Selection.js").Selection} Selection */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./objects/PathObject.js").PathObject} PathObject */
/** @typedef {import("./objects/pathData.js").PathNode} PathNode */

const SVG = "http://www.w3.org/2000/svg";
/** Screen px: a press closer than this to the first node closes the drawn path. */
const CLOSE_DISTANCE = 10;
/** Screen px: pointer travel before a press pulls out handles, and how close a double click lands. */
const DRAG_THRESHOLD = 3;
/** Screen px around the curve within which a double click inserts a node. */
const INSERT_DISTANCE = 12;

/**
 * Drawing new paths (the GM's pen tool) and the edit mode of a selected path.
 *
 * Drawing: a click adds a smooth node whose handles follow its neighbours (`autoHandles`,
 * recomputed as nodes are added), a click-drag adds a smooth node and pulls out its handles,
 * which then stay as dragged, and Alt+click adds a corner. Enter or a double click finishes,
 * Escape cancels, Backspace takes the last node back, and a click on the first node closes the
 * path. The draft is drawn in world space; the
 * finished path is created with its box fitted to the curve and selected once it arrives.
 *
 * Edit mode shows a path's node and handle grips (`PathObject.setEditing`); the Transformer
 * drags them. Here: the selected node, deleting it, switching it between smooth and corner,
 * and inserting a node by a double click on the curve.
 */
export class PathTool {
  /**
   * @param {{world: HTMLElement, viewport: HTMLElement, camera: Camera, store: ObjectStore,
   *   selection: Selection, sync: Sync, canEdit: (object: TableObject) => boolean,
   *   look?: () => Record<string, unknown>, onChange: () => void}} options  `look`: style data
   *   for new paths
   */
  constructor({ world, viewport, camera, store, selection, sync, canEdit, look = () => ({}), onChange }) {
    this.world = world;
    this.viewport = viewport;
    this.camera = camera;
    this.store = store;
    this.selection = selection;
    this.sync = sync;
    this.canEdit = canEdit;
    /** The style data a new path starts with (the last one the user chose). */
    this.look = look;
    /** Something the path bar shows changed (edit mode, selected node). */
    this.onChange = onChange;

    /** The path in edit mode and its selected node. */
    /** @type {{id: string, node: number | null} | null} */
    this.editing = null;

    /**
     * The path being drawn: world-space nodes, which of them get automatic handles, the pressed
     * pointer, the pointer's position.
     * @type {{nodes: PathNode[], auto: boolean[], press: {pointerId: number, x: number, y: number, dragged: boolean} | null,
     *   hover: {x: number, y: number} | null} | null}
     */
    this.draft = null;
    this.draftElement = /** @type {SVGSVGElement} */ (document.createElementNS(SVG, "svg"));
    this.draftElement.classList.add("table-path-draft");
    this.draftElement.setAttribute("aria-hidden", "true");
    this.draftElement.style.display = "none";

    this._onDraftMove = this._onDraftMove.bind(this);
    this._onDraftUp = this._onDraftUp.bind(this);

    selection.on("change", () => {
      if (this.editing && !(selection.size === 1 && selection.has(this.editing.id))) this.stopEditing();
    });
    store.on("removed", (object) => {
      if (object.id === this.editing?.id) this.stopEditing();
    });
    store.on("changed", (object) => {
      // Another client may have removed nodes: keep the selected one in range.
      const editing = this.editing;
      if (!editing || object.id !== editing.id) return;
      if (!this.canEdit(object)) {
        this.stopEditing();
        return;
      }
      const count = cleanNodes(object.data.data.nodes).length;
      if (editing.node !== null && editing.node >= count) this._setNode(null);
      else /** @type {PathObject} */ (object).setEditing({ node: editing.node });
    });
    camera.on("change", () => {
      if (this.draft) this._renderDraft();
    });
  }

  // Edit mode ---------------------------------------------------------------------------

  /** @param {string} id */
  edit(id) {
    const object = this.store.get(id);
    if (!object || object.kind !== PATH_KIND || !this.canEdit(object)) return;
    if (this.editing?.id === id) return;
    this.stopEditing();
    this.editing = { id, node: null };
    if (!(this.selection.size === 1 && this.selection.has(id))) this.selection.set([id]);
    /** @type {PathObject} */ (object).setEditing({ node: null });
    this.onChange();
  }

  stopEditing() {
    const editing = this.editing;
    if (!editing) return;
    this.editing = null;
    const object = /** @type {PathObject | undefined} */ (this.store.get(editing.id));
    object?.setEditing(null);
    this.onChange();
  }

  /**
   * A node grip was pressed: it becomes the selected node.
   * @param {string} id
   * @param {number} index
   */
  selectNode(id, index) {
    if (this.editing?.id !== id) return;
    this._setNode(index);
  }

  /** @param {number | null} index */
  _setNode(index) {
    const editing = this.editing;
    if (!editing) return;
    editing.node = index;
    /** @type {PathObject | undefined} */ (this.store.get(editing.id))?.setEditing({ node: index });
    this.onChange();
  }

  /** The path in edit mode and its nodes, if the user may still change it. */
  _edited() {
    const editing = this.editing;
    const object = editing ? this.store.get(editing.id) : undefined;
    if (!editing || !object || !this.canEdit(object)) return null;
    return { editing, object, nodes: cleanNodes(object.data.data.nodes), closed: object.data.data.closed === true };
  }

  /**
   * Delete the selected node; a path keeps at least two.
   * @returns {boolean} whether there was a node to delete
   */
  deleteNode() {
    const edited = this._edited();
    if (!edited || edited.editing.node === null) return false;
    if (edited.nodes.length <= 2) return true;
    const nodes = edited.nodes.filter((_node, index) => index !== edited.editing.node);
    // A closed path needs three nodes to enclose anything.
    const closed = edited.closed && nodes.length > 2;
    this._commit(edited.object, nodes, closed);
    this._setNode(null);
    return true;
  }

  /** Switch the selected node between smooth (handles in line) and corner (no handles). */
  toggleNodeType() {
    const edited = this._edited();
    const index = edited?.editing.node;
    if (!edited || index === null || index === undefined) return;
    const nodes = edited.nodes.map(cloneNode);
    const node = nodes[index];
    if (node.type === "smooth") {
      node.type = "corner";
      node.in = null;
      node.out = null;
    } else {
      node.type = "smooth";
      Object.assign(node, autoHandles(nodes, index, edited.closed));
    }
    this._commit(edited.object, nodes, edited.closed);
  }

  /**
   * Make a whole path smooth (every node with automatic handles) or cornered (no handles).
   * @param {string} id
   * @param {boolean} smooth
   */
  setSmooth(id, smooth) {
    const object = this.store.get(id);
    if (!object || object.kind !== PATH_KIND || !this.canEdit(object)) return;
    const nodes = cleanNodes(object.data.data.nodes);
    const closed = object.data.data.closed === true;
    this._commit(object, smooth ? smoothAll(nodes, closed) : cornerAll(nodes), closed);
  }

  /**
   * Insert a node where a double click hit the curve of the path in edit mode.
   * @param {number} clientX
   * @param {number} clientY
   * @returns {boolean} whether a node was inserted
   */
  insertAt(clientX, clientY) {
    const edited = this._edited();
    if (!edited || edited.nodes.length >= 200) return false;
    const point = this._toLocal(edited.object, this.camera.screenToWorld(clientX, clientY));
    const hit = nearestOnPath(edited.nodes, edited.closed, point);
    if (!hit || hit.distance > INSERT_DISTANCE / this.camera.scale) return false;
    const { nodes, index } = insertNode(edited.nodes, edited.closed, hit.segment, hit.t);
    this._commit(edited.object, nodes, edited.closed);
    this._setNode(index);
    return true;
  }

  /** The selected node's type, for the path bar. */
  get selectedNodeType() {
    const edited = this._edited();
    const index = edited?.editing.node;
    if (!edited || index === null || index === undefined) return null;
    return edited.nodes[index]?.type ?? null;
  }

  /**
   * New nodes for a path: the box re-fits them, then they are stored.
   * @param {TableObject} object
   * @param {PathNode[]} nodes  in the current box's local px
   * @param {boolean} closed
   */
  _commit(object, nodes, closed) {
    const fitted = fitBox(object.serializeTransform(), nodes, closed);
    const round = (/** @type {number} */ value) => Math.round(value * 100) / 100;
    const patch = {
      x: round(fitted.box.x),
      y: round(fitted.box.y),
      width: round(fitted.box.width),
      height: round(fitted.box.height),
      data: { nodes: roundNodes(fitted.nodes), closed },
    };
    this.store.patchLocal(object.id, patch);
    this.sync.update(object.id, patch);
  }

  /**
   * A world point in an object's box-local px.
   * @param {TableObject} object
   * @param {{x: number, y: number}} point
   */
  _toLocal(object, point) {
    const { x, y, width, height, rotation } = object.serializeTransform();
    const angle = (rotation * Math.PI) / 180;
    const dx = point.x - (x + width / 2);
    const dy = point.y - (y + height / 2);
    return {
      x: Math.cos(angle) * dx + Math.sin(angle) * dy + width / 2,
      y: -Math.sin(angle) * dx + Math.cos(angle) * dy + height / 2,
    };
  }

  // Drawing -----------------------------------------------------------------------------

  get drawing() {
    return this.draft !== null;
  }

  /**
   * Start drawing a new path, if the user may create one: not on a read-only or locked table,
   * whoever calls (the Add menu asks the same before it offers the entry).
   */
  startDraw() {
    if (!this.store.access.may("path", "create")) return;
    this.stopEditing();
    this.selection.clear();
    this.draft = { nodes: [], auto: [], press: null, hover: null };
    if (!this.draftElement.isConnected) this.world.append(this.draftElement);
    this.draftElement.style.display = "";
    this.viewport.classList.add("is-path-drawing");
    this.viewport.addEventListener("pointermove", this._onDraftMove);
    this.viewport.addEventListener("pointerup", this._onDraftUp);
    this.viewport.addEventListener("pointercancel", this._onDraftUp);
    this._renderDraft();
    this.onChange();
  }

  cancelDraw() {
    if (!this.draft) return;
    this.draft = null;
    this.draftElement.style.display = "none";
    this.draftElement.replaceChildren();
    this.viewport.classList.remove("is-path-drawing");
    this.viewport.removeEventListener("pointermove", this._onDraftMove);
    this.viewport.removeEventListener("pointerup", this._onDraftUp);
    this.viewport.removeEventListener("pointercancel", this._onDraftUp);
    this.onChange();
  }

  /** Take the last drawn node back. */
  undoNode() {
    if (!this.draft) return;
    this.draft.nodes.pop();
    this.draft.auto.pop();
    this._autoHandles();
    this._renderDraft();
  }

  /**
   * Recompute the automatic handles of the drawn nodes from their neighbours.
   * @param {boolean} [closed]
   */
  _autoHandles(closed = false) {
    const draft = this.draft;
    if (!draft) return;
    draft.nodes = autoNodes(draft.nodes, draft.auto, closed);
  }

  /**
   * A press while drawing: a node there, or closing the path on its first node.
   * @param {PointerEvent} event
   * @returns {boolean} whether the press was taken
   */
  handlePointerDown(event) {
    const draft = this.draft;
    if (!draft || event.button !== 0) return false;
    event.preventDefault();
    const point = this.camera.screenToWorld(event.clientX, event.clientY);
    const nodes = draft.nodes;
    const near = (/** @type {PathNode} */ node, /** @type {number} */ distance) =>
      Math.hypot(node.x - point.x, node.y - point.y) * this.camera.scale <= distance;
    if (nodes.length >= 3 && near(nodes[0], CLOSE_DISTANCE)) {
      this.finishDraw(true);
      return true;
    }
    // The second press of a double click lands on the node the first one made.
    if (nodes.length && near(nodes[nodes.length - 1], DRAG_THRESHOLD)) return true;
    if (nodes.length >= 200) return true;
    // Alt places a corner; otherwise the node is smooth, its handles following its neighbours.
    nodes.push({ x: point.x, y: point.y, in: null, out: null, type: event.altKey ? "corner" : "smooth" });
    draft.auto.push(!event.altKey);
    this._autoHandles();
    draft.press = { pointerId: event.pointerId, x: event.clientX, y: event.clientY, dragged: false };
    this.viewport.setPointerCapture(event.pointerId);
    this._renderDraft();
    return true;
  }

  /** @param {PointerEvent} event */
  _onDraftMove(event) {
    const draft = this.draft;
    if (!draft) return;
    const point = this.camera.screenToWorld(event.clientX, event.clientY);
    const press = draft.press;
    if (press && event.pointerId === press.pointerId) {
      if (!press.dragged && Math.hypot(event.clientX - press.x, event.clientY - press.y) < DRAG_THRESHOLD) return;
      press.dragged = true;
      // Pull out the new node's handles: out follows the pointer, in mirrors it. They stay as
      // dragged from now on.
      const last = draft.nodes.length - 1;
      const node = draft.nodes[last];
      draft.auto[last] = false;
      node.type = "smooth";
      node.out = [point.x - node.x, point.y - node.y];
      node.in = [node.x - point.x, node.y - point.y];
      this._autoHandles();
    } else {
      draft.hover = point;
    }
    this._renderDraft();
  }

  /** @param {PointerEvent} event */
  _onDraftUp(event) {
    const draft = this.draft;
    if (draft?.press && event.pointerId === draft.press.pointerId) draft.press = null;
  }

  /**
   * Create the drawn path (two nodes at least) and select it once it arrives.
   * @param {boolean} [closed]
   */
  finishDraw(closed = false) {
    const draft = this.draft;
    if (!draft) return;
    const isClosed = closed && draft.nodes.length > 2;
    // Closing gives the first and last node both neighbours.
    const nodes = autoNodes(draft.nodes, draft.auto, isClosed);
    this.cancelDraw();
    if (nodes.length < 2) return;
    const fitted = fitBox({ x: 0, y: 0, width: 0, height: 0, rotation: 0 }, nodes, isClosed);
    const round = (/** @type {number} */ value) => Math.round(value * 100) / 100;
    const box = {
      x: round(fitted.box.x),
      y: round(fitted.box.y),
      width: round(fitted.box.width),
      height: round(fitted.box.height),
    };
    const off = this.store.on("added", (object) => {
      if (object.kind !== PATH_KIND || object.data.x !== box.x || object.data.y !== box.y) return;
      off();
      this.selection.set([object.id]);
    });
    window.setTimeout(off, 5000);
    this.sync.create(PATH_KIND, {
      name: t("path.title"),
      ...box,
      rotation: 0,
      data: { ...this.look(), nodes: roundNodes(fitted.nodes), closed: isClosed },
    });
  }

  /** The draft: its curve, a rubber band to the pointer, its nodes; in world space. */
  _renderDraft() {
    const draft = this.draft;
    const element = this.draftElement;
    element.replaceChildren();
    if (!draft) return;
    const nodes = draft.nodes;
    const add = (/** @type {string} */ tag, /** @type {Record<string, string | number>} */ attributes) => {
      const child = document.createElementNS(SVG, tag);
      for (const [name, value] of Object.entries(attributes)) child.setAttribute(name, String(value));
      element.append(child);
      return child;
    };
    if (nodes.length && draft.hover && !draft.press) {
      // The curve as it would be with a node at the pointer; that last segment dashed.
      const preview = autoNodes(
        [...nodes, { x: draft.hover.x, y: draft.hover.y, in: null, out: null, type: "smooth" }],
        [...draft.auto, true],
        false,
      );
      add("path", { class: "table-path-draft__curve", d: pathD(preview.slice(0, -1), false) });
      const [start, c1, c2, end] = segments(preview, false)[preview.length - 2];
      add("path", {
        class: "table-path-draft__band",
        d: `M${start.x} ${start.y}C${c1.x} ${c1.y} ${c2.x} ${c2.y} ${end.x} ${end.y}`,
      });
    } else if (nodes.length) {
      add("path", { class: "table-path-draft__curve", d: pathD(nodes, false) });
    }
    const radius = 4 / this.camera.scale;
    for (const node of nodes) {
      for (const handle of [node.in, node.out]) {
        if (!handle) continue;
        add("line", { class: "table-path-draft__arm", x1: node.x, y1: node.y, x2: node.x + handle[0], y2: node.y + handle[1] });
        add("circle", { class: "table-path-draft__control", cx: node.x + handle[0], cy: node.y + handle[1], r: radius * 0.75 });
      }
    }
    nodes.forEach((node, index) => {
      add("circle", { class: `table-path-draft__node${index === 0 && nodes.length >= 3 ? " is-first" : ""}`, cx: node.x, cy: node.y, r: radius });
    });
  }
}

/**
 * The drawn nodes with automatic handles where `auto` says so.
 * @param {PathNode[]} nodes
 * @param {boolean[]} auto
 * @param {boolean} closed
 * @returns {PathNode[]}
 */
function autoNodes(nodes, auto, closed) {
  return nodes.map((node, index) => (auto[index] ? { ...cloneNode(node), ...autoHandles(nodes, index, closed), type: "smooth" } : node));
}
