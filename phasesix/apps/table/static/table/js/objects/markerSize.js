// @ts-check
// Marker sizes, the server's `protocol.MARKER_SIZE`/`MARKER_EFFECT_MIN`/`MARKER_EFFECT_MAX`
// (test_markers keeps them equal). No DOM, so grid.js and node tests import it as well.

/** A position marker's fixed size. */
export const MARKER_SIZE = 64;
/** An effect's smallest and largest width and height. */
export const MARKER_EFFECT_MIN = 32;
export const MARKER_EFFECT_MAX = 4000;

/**
 * An effect's box with width and height clamped to the bounds, keeping its centre.
 * @template {{x: number, y: number, width: number, height: number}} T
 * @param {T} box
 * @returns {T}
 */
export function clampEffectBox(box) {
  const width = Math.min(MARKER_EFFECT_MAX, Math.max(MARKER_EFFECT_MIN, box.width));
  const height = Math.min(MARKER_EFFECT_MAX, Math.max(MARKER_EFFECT_MIN, box.height));
  if (width === box.width && height === box.height) return box;
  const round = (/** @type {number} */ value) => Math.round(value * 100) / 100;
  return {
    ...box,
    x: round(box.x + (box.width - width) / 2),
    y: round(box.y + (box.height - height) / 2),
    width,
    height,
  };
}
