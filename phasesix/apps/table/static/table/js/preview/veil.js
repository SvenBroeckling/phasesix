// @ts-check

/** @typedef {import("../types.js").ObjectData} ObjectData */

/** The kind of the silhouettes a preview shows in place of what the game master hid. */
export const VEIL_KIND = "veil";

/**
 * Whether an object is the game master's alone: hidden, in unexplored fog of war, or GM info.
 * Players never receive these; a preview shows them only with spoilers.
 * @param {ObjectData} object
 */
export function isSecret(object) {
  return !!object.hidden || !!object.fogged || object.kind === "gminfo";
}

/**
 * What a preview shows of a secret object without spoilers: where it lies and how large it is,
 * and nothing else. No name, image, text, links or data of the object is carried over, so
 * nothing on the page can show or read out what it is. GM info becomes a sealed pin
 * (`data.sealed`), above everything like GM info itself.
 * @param {ObjectData} object
 * @returns {ObjectData}
 */
export function veilOf(object) {
  const sealed = object.kind === "gminfo";
  return {
    id: object.id,
    kind: VEIL_KIND,
    name: "",
    x: object.x,
    y: object.y,
    width: object.width,
    height: object.height,
    rotation: object.rotation,
    z: object.z,
    layer: sealed ? "tokens" : object.layer,
    hidden: false,
    locked: false,
    url: null,
    controlled_by: [],
    character_id: null,
    foe_id: null,
    character_foe_id: null,
    character_vehicle_id: null,
    owner_character_id: null,
    data: sealed ? { sealed: true } : {},
  };
}

/**
 * The objects a preview puts on the table: all of them as they are with spoilers, else the
 * secret ones as silhouettes.
 * @param {ObjectData[]} objects
 * @param {boolean} spoilers
 * @returns {ObjectData[]}
 */
export function shown(objects, spoilers) {
  return objects.map((object) => (spoilers || !isSecret(object) ? structuredClone(object) : veilOf(object)));
}
