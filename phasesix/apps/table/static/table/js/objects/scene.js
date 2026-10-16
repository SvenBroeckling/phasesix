// @ts-check
/**
 * The carrying rule of scenes, shared by the dragging client, the clients that watch the drag
 * and the offline server. It mirrors `protocol.carry_contents`: the contents of a scene are all
 * other objects except scenes whose centre lies inside the scene's (rotated) bounds.
 */

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").ObjectPatch} ObjectPatch */

export const SCENE_KIND = "scene";
/** Fallback background colour of a scene, also the inspector's default. */
export const DEFAULT_SCENE_BACKGROUND = "#2a2f3a";

/**
 * Whether world point x/y lies inside the box, taking its rotation into account.
 * @param {{x: number, y: number, width: number, height: number, rotation: number}} box
 * @param {number} x
 * @param {number} y
 */
export function insideRotated(box, x, y) {
  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  const angle = (-box.rotation * Math.PI) / 180;
  const dx = x - cx;
  const dy = y - cy;
  const localX = dx * Math.cos(angle) - dy * Math.sin(angle);
  const localY = dx * Math.sin(angle) + dy * Math.cos(angle);
  return Math.abs(localX) <= box.width / 2 && Math.abs(localY) <= box.height / 2;
}

/**
 * The objects a scene carries when it moves.
 * @template {{id: string, kind: string, data: ObjectData}} T  table objects
 * @param {ObjectData} scene
 * @param {Iterable<T>} objects
 * @returns {T[]}
 */
export function sceneContents(scene, objects) {
  const contents = [];
  for (const object of objects) {
    const { kind, x, y, width, height } = object.data;
    if (kind === SCENE_KIND || object.id === scene.id) continue;
    if (insideRotated(scene, x + width / 2, y + height / 2)) contents.push(object);
  }
  return contents;
}

/**
 * How far a change moves a scene without resizing or turning it, or null: only a pure move
 * carries the contents.
 * @param {ObjectData} scene  the state before the change
 * @param {ObjectPatch} patch
 * @returns {{dx: number, dy: number} | null}
 */
export function sceneMove(scene, patch) {
  for (const key of /** @type {const} */ (["width", "height", "rotation"])) {
    if (key in patch && patch[key] !== scene[key]) return null;
  }
  const dx = (patch.x ?? scene.x) - scene.x;
  const dy = (patch.y ?? scene.y) - scene.y;
  return dx || dy ? { dx, dy } : null;
}
