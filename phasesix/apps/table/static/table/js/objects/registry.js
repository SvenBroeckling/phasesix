// @ts-check
import { AudioObject } from "./AudioObject.js";
import { DieObject } from "./DieObject.js";
import { FallbackObject } from "./FallbackObject.js";
import { GmInfoObject } from "./GmInfoObject.js";
import { ImageObject } from "./ImageObject.js";
import { MarkerObject } from "./MarkerObject.js";
import { MeasureObject } from "./MeasureObject.js";
import { NoteObject } from "./NoteObject.js";
import { PathObject } from "./PathObject.js";
import { PropObject } from "./PropObject.js";
import { TokenObject } from "./TokenObject.js";
import { VideoObject } from "./VideoObject.js";

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {new (data: ObjectData) => import("./TableObject.js").TableObject} ObjectClass */

/** @type {Map<string, ObjectClass>} */
const classes = new Map(/** @type {[string, ObjectClass][]} */ ([
  ["image", ImageObject],
  ["map", ImageObject],
  ["note", NoteObject],
  ["audio", AudioObject],
  ["video", VideoObject],
  ["token", TokenObject],
  ["measure", MeasureObject],
  ["prop", PropObject],
  ["path", PathObject],
  ["marker", MarkerObject],
  ["gminfo", GmInfoObject],
  ["die", DieObject],
]));

/**
 * Add a kind that only one page has (the preview's silhouettes), so the others don't load it.
 * @param {string} kind
 * @param {ObjectClass} Cls
 */
export function registerKind(kind, Cls) {
  classes.set(kind, Cls);
}

/**
 * @param {string} kind
 * @returns {ObjectClass}
 */
function classForKind(kind) {
  return classes.get(kind) || FallbackObject;
}

/**
 * @param {ObjectData} data
 */
export function createObject(data) {
  const Cls = classForKind(data.kind);
  return new Cls(data);
}
