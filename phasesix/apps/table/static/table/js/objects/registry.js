// @ts-check
import { FallbackObject } from "./FallbackObject.js";
import { ImageObject } from "./ImageObject.js";
import { NoteObject } from "./NoteObject.js";

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {new (data: ObjectData) => import("./TableObject.js").TableObject} ObjectClass */

/** @type {Map<string, ObjectClass>} */
const classes = new Map([
  ["image", ImageObject],
  ["map", ImageObject],
  ["note", NoteObject],
]);

/**
 * Register the class that displays a kind, replacing an earlier one.
 * @param {string} kind
 * @param {ObjectClass} cls
 */
export function registerKind(kind, cls) {
  classes.set(kind, cls);
}

/**
 * @param {string} kind
 * @returns {ObjectClass}
 */
export function classForKind(kind) {
  return classes.get(kind) || FallbackObject;
}

/**
 * @param {ObjectData} data
 */
export function createObject(data) {
  const Cls = classForKind(data.kind);
  return new Cls(data);
}
