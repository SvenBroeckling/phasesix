// @ts-check
/**
 * The looks of a note: paper (`data.style`), font (`data.font`) and text size (`data.size`).
 * All three are optional; a note without them looks like the original sticky note. The server
 * accepts the same ids (`NOTE_STYLES`, `NOTE_FONTS`, `NOTE_SIZES` in `apps/table/protocol.py`);
 * the looks themselves are in table.css (`.table-note[data-note-style]`).
 */

/** @typedef {"sticky" | "parchment" | "tablet" | "slate" | "index" | "letter" | "typewriter" | "hologram"} NoteStyle */
/** @typedef {"default" | "hand" | "serif" | "fantasy" | "typewriter" | "chalk" | "sans" | "tech"} NoteFont */
/** @typedef {"s" | "m" | "l" | "xl"} NoteSize */
/** @typedef {import("../i18n.js").LabelKey} LabelKey */

/**
 * Each paper with its own font, used while the note names none.
 * @type {Record<NoteStyle, {label: LabelKey, font: NoteFont}>}
 */
export const NOTE_STYLES = {
  sticky: { label: "note.style.sticky", font: "default" },
  parchment: { label: "note.style.parchment", font: "fantasy" },
  tablet: { label: "note.style.tablet", font: "sans" },
  slate: { label: "note.style.slate", font: "chalk" },
  index: { label: "note.style.index", font: "hand" },
  letter: { label: "note.style.letter", font: "hand" },
  typewriter: { label: "note.style.typewriter", font: "typewriter" },
  hologram: { label: "note.style.hologram", font: "tech" },
};

/** @type {Record<NoteFont, LabelKey>} */
export const NOTE_FONTS = {
  default: "note.font.default",
  hand: "note.font.hand",
  serif: "note.font.serif",
  fantasy: "note.font.fantasy",
  typewriter: "note.font.typewriter",
  chalk: "note.font.chalk",
  sans: "note.font.sans",
  tech: "note.font.tech",
};

/**
 * Text sizes in world px; `m` is the original size.
 * @type {Record<NoteSize, {label: LabelKey, px: number}>}
 */
export const NOTE_SIZES = {
  s: { label: "note.size.s", px: 14 },
  m: { label: "note.size.m", px: 18 },
  l: { label: "note.size.l", px: 24 },
  xl: { label: "note.size.xl", px: 32 },
};

/**
 * The note's look with every missing or unknown part filled in.
 * @param {Record<string, any>} data  the note's `data`
 * @returns {{style: NoteStyle, font: NoteFont, size: NoteSize}}
 */
export function readNoteLook(data) {
  const style = /** @type {NoteStyle} */ (Object.hasOwn(NOTE_STYLES, data.style) ? data.style : "sticky");
  const font = /** @type {NoteFont} */ (Object.hasOwn(NOTE_FONTS, data.font) ? data.font : NOTE_STYLES[style].font);
  const size = /** @type {NoteSize} */ (Object.hasOwn(NOTE_SIZES, data.size) ? data.size : "m");
  return { style, font, size };
}
