// @ts-check
import { GM_INFO_KIND, GM_INFO_SIZE } from "./GmInfoObject.js";

/** @typedef {import("../types.js").ObjectData} ObjectData */

/**
 * Converting notes to GM info and back, like the server's `convert.py` (keep the two in step):
 * `OfflineSync` (dev harness, sandbox) converts with it, `noteHeight` sizes "Copy as note".
 */

/** The pin of a converted note sits this far into the note from its top-left corner. */
export const ANCHOR_OFFSET = 24;
/** At most this many objects are converted at once (`convert.MAX_CONVERT`). */
export const MAX_CONVERT = 50;
/** The longest GM info text (`protocol.GMINFO_MAX_TEXT`): a longer note is not converted. */
export const GM_INFO_MAX_TEXT = (64 * 1024) / 4 - 256;
/** A note made from GM info (`plot_items.NOTE_WIDTH`, `note_height`). */
export const NOTE_WIDTH = 360;
export const NOTE_LINE_CHARACTERS = 45;
export const NOTE_LINE_HEIGHT = 22;
export const NOTE_HEIGHTS = [200, 600];
/** The longest heading (`TableObject.name`). */
export const MAX_NAME = 120;
/** Coordinates stay within this, like `protocol.MAX_COORDINATE`. */
export const MAX_COORDINATE = 1_000_000;
/** The line breaks of Python's `str.splitlines`. */
const LINE_BREAKS = /\r\n|[\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029]/;
const GM_SUFFIX = /\s*\((?:GM|SL|Spielleitung)\)\s*$/;
const BANNER_PREFIX = /^\s*(?:Titel|Title)\s*:\s*/i;
const HEADING = /^#{1,6}\s+/;

/**
 * A note's height for its text, like `plot_items.note_height`: short texts whole, long ones
 * scroll, 200 to 600 px.
 * @param {string} text
 */
export function noteHeight(text) {
  const lines = splitLines(text).reduce((sum, line) => sum + Math.max(1, Math.ceil(line.length / NOTE_LINE_CHARACTERS)), 0);
  return Math.max(NOTE_HEIGHTS[0], Math.min(NOTE_HEIGHTS[1], 60 + lines * NOTE_LINE_HEIGHT));
}

/**
 * The lines of `text` like Python's `str.splitlines()`: a trailing line break ends the last line
 * and adds no empty one.
 * @param {string} text
 */
export function splitLines(text) {
  const lines = text.split(LINE_BREAKS);
  if (lines[lines.length - 1] === "") lines.pop();
  return lines;
}

/** @param {string} text */
function textLines(text) {
  return splitLines(text).map((line) => line.trim()).filter(Boolean);
}

/**
 * A converted object's coordinate like `convert.py`: rounded to 2 decimals and kept in range.
 * @param {number} value
 */
function coordinate(value) {
  return Math.max(-MAX_COORDINATE, Math.min(MAX_COORDINATE, Math.round(value * 100) / 100));
}

/**
 * The first line of `text` (with `headingsOnly`: its first Markdown heading) without heading
 * marks and emphasis, or "".
 * @param {string} text
 * @param {boolean} [headingsOnly]
 */
function firstLine(text, headingsOnly = false) {
  for (const line of textLines(text)) {
    if (HEADING.test(line)) return line.replace(HEADING, "").replace(/^[*_ ]+|[*_ ]+$/g, "");
    if (!headingsOnly) return line.replace(/^#+/, "").replace(/^[*_ ]+|[*_ ]+$/g, "");
  }
  return "";
}

/** @param {ObjectData} object */
function textOf(object) {
  const text = object.data?.text;
  return typeof text === "string" ? text : "";
}

/**
 * Why `object` can't become `to`, or null when it can: GM info comes from notes, notes from GM
 * info, and a note's text must fit GM info.
 * @param {ObjectData} object
 * @param {"gminfo" | "note"} to
 */
export function convertRefusal(object, to) {
  if (to === GM_INFO_KIND && object.kind !== "note") return "only notes become GM info";
  if (to === "note" && object.kind !== GM_INFO_KIND) return "only GM info becomes a note";
  // Code points, as Python counts them.
  if (to === GM_INFO_KIND && Array.from(textOf(object)).length > GM_INFO_MAX_TEXT) return "the text is too long for GM info";
  return null;
}

/**
 * `object` converted to `to`, with its id, `z` and `locked`; check `convertRefusal` first.
 * @param {ObjectData} object
 * @param {"gminfo" | "note"} to
 * @returns {ObjectData}
 */
export function converted(object, to) {
  const text = textOf(object);
  /** @type {ObjectData} */
  const base = { ...object, rotation: 0, layer: "objects", hidden: true, controlled_by: [], fogged: false };
  delete base.html;
  if (to === GM_INFO_KIND) {
    const banner = BANNER_PREFIX.test(object.name) && object.width > object.height && textLines(text).length <= 2;
    const heading = banner
      ? firstLine(text, true) || object.name.replace(BANNER_PREFIX, "")
      : object.name.replace(GM_SUFFIX, "").trim() || firstLine(text);
    return {
      ...base,
      kind: GM_INFO_KIND,
      name: heading.trim().slice(0, MAX_NAME),
      x: coordinate(object.x + ANCHOR_OFFSET - GM_INFO_SIZE / 2),
      y: coordinate(object.y + ANCHOR_OFFSET - GM_INFO_SIZE / 2),
      width: GM_INFO_SIZE,
      height: GM_INFO_SIZE,
      data: { text, icon: "info", section: banner },
    };
  }
  const half = object.width / 2;
  return {
    ...base,
    kind: "note",
    x: coordinate(object.x + half - ANCHOR_OFFSET),
    y: coordinate(object.y + half - ANCHOR_OFFSET),
    width: NOTE_WIDTH,
    height: noteHeight(text),
    data: { text },
  };
}
