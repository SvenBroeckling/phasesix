// @ts-check
/**
 * Measure objects (kind `measure`, like Foundry's measured templates): a line, circle, cone or
 * rectangle drawn on the table. The shape lives in the normal object box, so selection, layers,
 * hiding, controllers and carrying with a battlemap work as for every object:
 * - line: from the box's left-centre (the origin) to its right-centre; length = width,
 *   direction = rotation; the height is only a thin hit area (`LINE_HEIGHT`)
 * - circle: centred on the origin, radius = width / 2 (width = height)
 * - cone: apex at the box's left-centre (the origin), length = width, opening `data.angle`;
 *   height = 2 · length · sin(angle / 2)
 * - rect: width × height from the origin at the box's top-left corner
 * `data`: `shape`, `color` (`#rrggbb`) and `angle` (cones, degrees).
 */

import { toLocal, toWorld } from "./grid.js";

/** @typedef {import("../types.js").Transform} Transform */
/** @typedef {"line" | "circle" | "cone" | "rect"} MeasureShape */
/** @typedef {{shape: MeasureShape, color: string, angle: number}} Measure */

export const MEASURE_KIND = "measure";
export const SHAPES = /** @type {MeasureShape[]} */ (["line", "circle", "cone", "rect"]);
/** Soft colours that read on a dark table and on battlemaps; the first is the default. The last is
 * a deep sea teal, darker than the blue and the green so the three stay apart. */
export const COLORS = ["#e8b04a", "#e0675a", "#5fb3d9", "#7cc47f", "#b48fe0", "#e6e1d6", "#1f9e8f"];
export const DEFAULT_ANGLE = 60;
export const MIN_ANGLE = 1;
export const MAX_ANGLE = 180;
/** Height of a line's box in world px (only the hit area). */
export const LINE_HEIGHT = 8;
/** Smallest length / radius / side in world px. */
export const MIN_EXTENT = 8;

/**
 * Validated measure data.
 * @param {Record<string, any>} data  the object's `data`
 * @returns {Measure}
 */
export function readMeasure(data) {
  const shape = SHAPES.includes(data?.shape) ? data.shape : "line";
  const color = /^#[0-9a-f]{6}$/i.test(data?.color) ? data.color : COLORS[0];
  const raw = Number(data?.angle);
  const angle = Number.isFinite(raw) ? Math.min(MAX_ANGLE, Math.max(MIN_ANGLE, raw)) : DEFAULT_ANGLE;
  return { shape, color, angle };
}

/**
 * Height of a cone's box for its length and opening.
 * @param {number} length
 * @param {number} angle  degrees
 */
export function coneHeight(length, angle) {
  return Math.max(MIN_EXTENT, 2 * length * Math.sin((Math.min(angle, MAX_ANGLE) * Math.PI) / 360));
}

/**
 * The origin (where the measure starts) in world coordinates.
 * @param {Transform} box
 * @param {MeasureShape} shape
 */
export function measureOrigin(box, shape) {
  if (shape === "circle") return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  if (shape === "rect") return toWorld(box, 0, 0);
  return toWorld(box, 0, box.height / 2);
}

/**
 * The end handle in world coordinates: the far end of a line or cone, the circle's edge on its
 * right, the rectangle's far corner.
 * @param {Transform} box
 * @param {MeasureShape} shape
 */
export function measureEnd(box, shape) {
  if (shape === "rect") return toWorld(box, box.width, box.height);
  return toWorld(box, box.width, box.height / 2);
}

/**
 * The box after dragging the end handle to `to`, with the origin kept.
 * @param {Transform} start  the box at the start of the drag
 * @param {Measure} measure
 * @param {{x: number, y: number}} to  pointer, world
 * @returns {Transform}
 */
export function boxForEnd(start, measure, to) {
  const origin = measureOrigin(start, measure.shape);
  if (measure.shape === "rect") {
    // The corner moves in the rectangle's own frame; it keeps its rotation.
    const local = toLocal(start, to.x, to.y);
    const width = Math.max(MIN_EXTENT, local.x);
    const height = Math.max(MIN_EXTENT, local.y);
    const sized = { ...start, width, height };
    // Keep the origin corner where it was.
    const corner = toWorld(sized, 0, 0);
    return { ...sized, x: start.x + origin.x - corner.x, y: start.y + origin.y - corner.y };
  }
  const length = Math.max(MIN_EXTENT, Math.hypot(to.x - origin.x, to.y - origin.y));
  if (measure.shape === "circle") {
    return { x: origin.x - length, y: origin.y - length, width: 2 * length, height: 2 * length, rotation: 0 };
  }
  const rotation = (Math.atan2(to.y - origin.y, to.x - origin.x) * 180) / Math.PI;
  const height = measure.shape === "cone" ? coneHeight(length, measure.angle) : LINE_HEIGHT;
  return lineBox(origin, length, height, rotation);
}

/**
 * The box of a line or cone from its origin, length, height and direction.
 * @param {{x: number, y: number}} origin
 * @param {number} length
 * @param {number} height
 * @param {number} rotation  degrees
 * @returns {Transform}
 */
export function lineBox(origin, length, height, rotation) {
  const angle = (rotation * Math.PI) / 180;
  const cx = origin.x + (Math.cos(angle) * length) / 2;
  const cy = origin.y + (Math.sin(angle) * length) / 2;
  return { x: cx - length / 2, y: cy - height / 2, width: length, height, rotation: ((rotation % 360) + 360) % 360 };
}

/**
 * The box after a shape change, keeping the origin and the measured extent.
 * @param {Transform} box
 * @param {Measure} from
 * @param {Measure} to
 * @returns {Transform}
 */
export function boxForShape(box, from, to) {
  const origin = measureOrigin(box, from.shape);
  const extent = from.shape === "circle" ? box.width / 2 : box.width;
  if (to.shape === "circle") {
    return { x: origin.x - extent, y: origin.y - extent, width: 2 * extent, height: 2 * extent, rotation: 0 };
  }
  if (to.shape === "rect") {
    const height = from.shape === "rect" ? box.height : extent;
    const sized = { ...box, width: extent, height, rotation: from.shape === "circle" ? 0 : box.rotation };
    const corner = toWorld(sized, 0, 0);
    return { ...sized, x: sized.x + origin.x - corner.x, y: sized.y + origin.y - corner.y };
  }
  const rotation = from.shape === "circle" ? 0 : box.rotation;
  const height = to.shape === "cone" ? coneHeight(extent, to.angle) : LINE_HEIGHT;
  return lineBox(origin, extent, height, rotation);
}

/**
 * A new measure's box with its origin at a world point: a line or cone of 4 cells, a circle
 * of 2 cells radius, a rectangle of 3 × 2 cells.
 * @param {MeasureShape} shape
 * @param {{x: number, y: number}} at
 * @param {number} cell  cell size in world px (the battlemap's, or a default)
 * @returns {Transform}
 */
export function newMeasureBox(shape, at, cell) {
  if (shape === "circle") return { x: at.x - 2 * cell, y: at.y - 2 * cell, width: 4 * cell, height: 4 * cell, rotation: 0 };
  if (shape === "rect") return { x: at.x, y: at.y, width: 3 * cell, height: 2 * cell, rotation: 0 };
  const height = shape === "cone" ? coneHeight(4 * cell, DEFAULT_ANGLE) : LINE_HEIGHT;
  return lineBox(at, 4 * cell, height, 0);
}
