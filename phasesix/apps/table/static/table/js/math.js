// @ts-check
/**
 * Small numeric helpers and the seeded random generators of the drawing modules. A leaf module:
 * it imports nothing, so every module may use it.
 *
 * The generators are part of what a table looks like: path stamps, frame cracks, dice faces and
 * effect textures are drawn from them, and every client must draw the same from the same data.
 * Their sequences are pinned by `tests/js/test_math.mjs`; do not change them.
 */

/** @typedef {{x: number, y: number}} Point */

/** @param {number} value @param {number} min @param {number} max */
export function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

/** Two decimals: plenty for world px and keeps markup short. @param {number} value */
export function round2(value) {
  return Math.round(value * 100) / 100;
}

/** @param {number} value @param {number} digits */
export function roundTo(value, digits) {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

/** `value` wrapped into 0..size, also for negative values. @param {number} value @param {number} size */
export function mod(value, size) {
  return ((value % size) + size) % size;
}

/** @param {Point} a @param {Point} b */
export function distance(a, b) {
  return Math.hypot(b.x - a.x, b.y - a.y);
}

/**
 * A 32-bit FNV-1a hash of a text's UTF-16 code units, the same in every browser.
 * @param {string} text
 * @returns {number}  an unsigned 32-bit integer
 */
export function fnv1a(text) {
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 0x01000193);
  return hash >>> 0;
}

/**
 * The mulberry32 generator.
 * @param {number} seed  its 32 low bits count
 * @returns {() => number}  values in [0, 1)
 */
export function mulberry32(seed) {
  let state = seed | 0;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), state | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * A deterministic random generator seeded by a text (an object id, a frame and its size, a die
 * face): mulberry32 over the text's FNV-1a hash.
 * @param {string} text
 * @returns {() => number}  values in [0, 1)
 */
export function seededRandom(text) {
  return mulberry32(fnv1a(text));
}

/**
 * The Park–Miller generator ("minimal standard", multiplier 16807).
 * @param {number} seed  an integer in 1…2147483646
 * @returns {() => number}  values in (0, 1)
 */
export function parkMiller(seed) {
  let state = seed;
  return () => {
    state = (state * 16807) % 2147483647;
    return state / 2147483647;
  };
}
