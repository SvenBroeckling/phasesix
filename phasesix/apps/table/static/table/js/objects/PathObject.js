// @ts-check
import { t } from "../i18n.js";
import { seededRandom } from "../math.js";
import { SVG_NS } from "../svg.js";
import { renderPathExtras } from "./pathExtras.js";
import { activeMotion, applyPathMotion } from "./pathMotions.js";
import { completePathData } from "./pathData.js";
import { createSampler, pathD } from "./pathGeometry.js";
import { pathStyle } from "./pathStyles.js";
import { TableObject } from "./TableObject.js";

export const PATH_KIND = "path";

/** Settled camera scale for styles that care (`ctx.scale`); set by the table. */
let cameraScale = 1;
/** @param {number} scale */
export function setPathCameraScale(scale) {
  cameraScale = scale;
}

let renders = 0;

/**
 * A cubic Bézier curve on the table (see pathData.js), drawn by its style (pathStyles.js) plus
 * markers and label (pathExtras.js) into an SVG in the box's local px. Only a wide invisible
 * stroke along the curve and, in edit mode, the node handles take pointer input, so the box
 * never covers what lies beneath it. The SVG re-renders when the data or the size changes,
 * never per camera frame.
 */
export class PathObject extends TableObject {
  /** @param {import("../types.js").ObjectData} data */
  constructor(data) {
    super(data);
    /**
     * Edit mode, set by the table: the node handles are shown; `node` is the selected node.
     * @type {{node: number | null} | null}
     */
    this.editing = null;
  }

  /**
   * The parts, made on first use (the base class renders before this constructor), bottom to
   * top: the invisible hit stroke; the drawing, which carries the path's opacity (and the hidden
   * and selected looks) over all of its layers: the style's artwork, an HTML layer for sparkles,
   * rings and motes, and the markers and label; then the edit arms and handles.
   *
   * Chrome animates transforms of SVG elements on the main thread and repaints the SVG every
   * frame; small SVGs of their own in an HTML layer move on the compositor instead. The hit
   * stroke takes no part in that: above animated parts, Chrome would give it a compositing
   * layer of its own for overlapping them, as large as the whole curve.
   */
  _parts() {
    if (!this.parts) {
      this.content.classList.add("table-path");
      const layer = () => {
        const svg = /** @type {SVGSVGElement} */ (document.createElementNS(SVG_NS, "svg"));
        svg.classList.add("table-path__svg");
        svg.setAttribute("aria-hidden", "true");
        const group = /** @type {SVGGElement} */ (document.createElementNS(SVG_NS, "g"));
        svg.append(group);
        return { svg, group };
      };
      const hitLayer = layer();
      const hit = /** @type {SVGPathElement} */ (document.createElementNS(SVG_NS, "path"));
      hit.classList.add("table-path__hit");
      hitLayer.group.replaceWith(hit);
      const art = layer();
      const html = document.createElement("div");
      html.className = "table-path__html";
      const top = layer();
      const drawing = document.createElement("div");
      drawing.className = "table-path__drawing";
      drawing.append(art.svg, html, top.svg);
      const armsLayer = layer();
      const arms = armsLayer.group;
      arms.classList.add("table-path__arms");
      const handles = document.createElement("div");
      handles.className = "table-path__handles";
      this.content.append(hitLayer.svg, drawing, armsLayer.svg, handles);
      this.parts = { drawing, art: art.group, html, top: top.group, hit, arms, handles };
    }
    return this.parts;
  }

  /** The complete data, with the style's defaults. */
  get pathData() {
    return completePathData(this.data.data, pathStyle(this.data.data.style).defaults);
  }

  renderContent() {
    const { drawing, art, html, top, hit } = this._parts();
    const data = this.pathData;
    const style = pathStyle(data.style);
    const d = pathD(data.nodes, data.closed);
    art.replaceChildren();
    html.replaceChildren();
    top.replaceChildren();
    // A custom property, so the hidden look (table.css) still replaces it.
    drawing.style.setProperty("--path-opacity", String(data.opacity));
    drawing.dataset.style = data.style;
    const motion = activeMotion(style, data);
    drawing.dataset.motion = motion ? motion.id : "none";
    hit.setAttribute("d", d);
    hit.style.setProperty("--path-hit", String(data.width + 10));
    if (data.nodes.length >= 2) {
      const ctx = {
        group: art,
        html,
        d,
        sampler: createSampler(data.nodes, data.closed),
        data,
        random: seededRandom(this.id),
        scale: cameraScale,
        id: `path-${this.id}-${++renders}`,
        motion,
      };
      try {
        style.render(ctx);
        applyPathMotion(ctx);
        // Markers and label stay still, above everything that moves.
        renderPathExtras({ ...ctx, group: top });
      } catch (error) {
        console.error("[table] path style failed", data.style, error);
      }
    }
    this._renderHandles(data);
  }

  /**
   * Show or hide the node handles.
   * @param {{node: number | null} | null} editing
   */
  setEditing(editing) {
    const wasEditing = !!this.editing;
    this.editing = editing;
    this.element.classList.toggle("is-path-editing", !!editing);
    if (wasEditing && editing && this.parts) {
      // Only the selected node changed: keep the grips (a double click needs the same element).
      for (const grip of this.parts.handles.querySelectorAll('[data-handle="path-node"]')) {
        grip.classList.toggle("is-selected", Number(/** @type {HTMLElement} */ (grip).dataset.node) === editing.node);
      }
      return;
    }
    this._renderHandles(this.pathData);
  }

  /** @param {import("./pathData.js").PathData} data */
  _renderHandles(data) {
    const { arms, handles } = this._parts();
    arms.replaceChildren();
    handles.replaceChildren();
    const editing = this.editing;
    if (!editing) return;
    data.nodes.forEach((node, index) => {
      for (const side of /** @type {const} */ (["in", "out"])) {
        const offset = node[side];
        if (!offset) continue;
        const x = node.x + offset[0];
        const y = node.y + offset[1];
        const arm = document.createElementNS(SVG_NS, "line");
        arm.setAttribute("x1", String(node.x));
        arm.setAttribute("y1", String(node.y));
        arm.setAttribute("x2", String(x));
        arm.setAttribute("y2", String(y));
        arms.append(arm);
        handles.append(handle(`table-path__control`, `path-${side}`, index, x, y, t("path.handle")));
      }
    });
    data.nodes.forEach((node, index) => {
      const anchor = handle(`table-path__node is-${node.type}`, "path-node", index, node.x, node.y, t("path.node"));
      anchor.classList.toggle("is-selected", editing.node === index);
      handles.append(anchor);
    });
  }

  /**
   * The GM may always pick a path (to unlock it, say); others only the paths they may change.
   * Everyone else's pointer passes through to what lies beneath.
   * @param {import("./TableObject.js").Viewer} viewer
   */
  setViewer(viewer) {
    super.setViewer(viewer);
    this.element.classList.toggle("is-path-interactive", viewer.mayManage || viewer.canEdit);
  }

  /** Paths may be as flat as a line; the box follows the curve. */
  get minSize() {
    return 1;
  }
}

/**
 * @param {string} className
 * @param {string} role  `data-handle`: path-node, path-in or path-out
 * @param {number} index
 * @param {number} x
 * @param {number} y
 * @param {string} title
 */
function handle(className, role, index, x, y, title) {
  const element = document.createElement("span");
  element.className = className;
  element.dataset.handle = role;
  element.dataset.node = String(index);
  element.style.left = `${x}px`;
  element.style.top = `${y}px`;
  element.title = title;
  return element;
}
