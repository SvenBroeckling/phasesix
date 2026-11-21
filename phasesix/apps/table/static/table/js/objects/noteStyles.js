// @ts-check
/**
 * The looks of a note: paper (`data.style`), font (`data.font`), text size (`data.size`),
 * alignment (`data.align`) and, for a text label, its ink (`data.ink`). All are optional; a note
 * without them looks like the original sticky note. The server accepts the same ids
 * (`NOTE_STYLES`, `NOTE_FONTS`, `NOTE_SIZES`, `NOTE_ALIGNS`, `NOTE_INKS` in
 * `apps/table/protocol.py`); the looks themselves are in table.css
 * (`.table-note[data-note-style]`, `[data-note-ink]`).
 *
 * The style `label` is no paper: the text alone with an outline, to name what lies on a map or
 * picture. Its colour is the ink; a paper's is `data.color`.
 */

/** @typedef {"sticky" | "parchment" | "tablet" | "slate" | "index" | "letter" | "typewriter" | "hologram" | "wanted" | "logbook" | "label"} NoteStyle */
/** @typedef {"default" | "hand" | "serif" | "fantasy" | "typewriter" | "chalk" | "sans" | "tech" | "pirate" | "oldprint"} NoteFont */
/** @typedef {"s" | "m" | "l" | "xl" | "2xl" | "3xl" | "4xl"} NoteSize */
/** @typedef {"left" | "center" | "right" | "justify"} NoteAlign */
/** @typedef {"light" | "parchment" | "red" | "blue" | "green" | "black"} NoteInk */
/** @typedef {import("../i18n.js").LabelKey} LabelKey */

/**
 * Each paper with its own font, used while the note names none; the text label also with its
 * own size and alignment (the server's `LABEL_DEFAULTS`), so a label whose creator may set only
 * its style still looks like one.
 * @type {Record<NoteStyle, {label: LabelKey, font: NoteFont, size?: NoteSize, align?: NoteAlign}>}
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
  wanted: { label: "note.style.wanted", font: "pirate" },
  logbook: { label: "note.style.logbook", font: "oldprint" },
  label: { label: "note.style.label", font: "oldprint", size: "xl", align: "center" },
};

/** The style that is no paper: a text label. */
export const LABEL_STYLE = "label";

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
  pirate: "note.font.pirate",
  oldprint: "note.font.oldprint",
};

/**
 * Text sizes in world px (the server's `NOTE_SIZE_PX`); `m` is the original size. 2xl to 4xl
 * are headings, to name a room or a region on a battlemap: the inspector offers them for text
 * labels only (`LABEL_SIZES`).
 * @type {Record<NoteSize, {label: LabelKey, px: number}>}
 */
export const NOTE_SIZES = {
  s: { label: "note.size.s", px: 14 },
  m: { label: "note.size.m", px: 18 },
  l: { label: "note.size.l", px: 24 },
  xl: { label: "note.size.xl", px: 32 },
  "2xl": { label: "note.size.2xl", px: 48 },
  "3xl": { label: "note.size.3xl", px: 72 },
  "4xl": { label: "note.size.4xl", px: 112 },
};

/** The sizes only text labels are offered. */
export const LABEL_SIZES = new Set(["2xl", "3xl", "4xl"]);

/**
 * Text alignments; `left` is the original.
 * @type {Record<NoteAlign, LabelKey>}
 */
export const NOTE_ALIGNS = {
  left: "note.align.left",
  center: "note.align.center",
  right: "note.align.right",
  justify: "note.align.justify",
};

/**
 * A text label's inks, light first (the default). Each is drawn with an outline in the opposite
 * tone (table.css, `[data-note-ink]`), so it reads on bright and dark maps alike.
 * @type {Record<NoteInk, {label: LabelKey}>}
 */
export const NOTE_INKS = {
  light: { label: "note.ink.light" },
  parchment: { label: "note.ink.parchment" },
  red: { label: "note.ink.red" },
  blue: { label: "note.ink.blue" },
  green: { label: "note.ink.green" },
  black: { label: "note.ink.black" },
};

/** A paper's colour (`data.color`) as the server takes it. */
const NOTE_COLOR = /^#[0-9a-f]{6}$/i;

/**
 * The note's look with every missing or unknown part filled in. `color` is the paper's own
 * colour when it is a valid one (notes stored before the server checked it may hold anything).
 * @param {Record<string, any>} data  the note's `data`
 * @returns {{style: NoteStyle, font: NoteFont, size: NoteSize, align: NoteAlign, ink: NoteInk, color: string | null}}
 */
export function readNoteLook(data) {
  const style = /** @type {NoteStyle} */ (Object.hasOwn(NOTE_STYLES, data.style) ? data.style : "sticky");
  const font = /** @type {NoteFont} */ (Object.hasOwn(NOTE_FONTS, data.font) ? data.font : NOTE_STYLES[style].font);
  const size = /** @type {NoteSize} */ (Object.hasOwn(NOTE_SIZES, data.size) ? data.size : NOTE_STYLES[style].size ?? "m");
  const align = /** @type {NoteAlign} */ (Object.hasOwn(NOTE_ALIGNS, data.align) ? data.align : NOTE_STYLES[style].align ?? "left");
  const ink = /** @type {NoteInk} */ (Object.hasOwn(NOTE_INKS, data.ink) ? data.ink : "light");
  const color = typeof data.color === "string" && NOTE_COLOR.test(data.color) ? data.color : null;
  return { style, font, size, align, ink, color };
}

/**
 * Whether a note's `data` makes it a text label.
 * @param {Record<string, any> | undefined} data
 */
export function isLabel(data) {
  return data?.style === LABEL_STYLE;
}
