// @ts-check
/**
 * UI strings of the table. Every label goes through `t(key)`; the page can pass translated
 * labels as `labels` in `#table-config` (see `setLabels`), English is the fallback.
 */

const ENGLISH = {
  "table.aria": "Table",
  "status.connecting": "Connecting…",
  "status.open": "Connected",
  "status.closed": "Connection lost – reconnecting…",
  "status.offline": "Offline",
  "status.queued": "Not connected – your changes will be sent on reconnect",
  "zoom.in": "Zoom in",
  "zoom.out": "Zoom out",
  "zoom.fit": "Show everything (Home)",
  "snap.toggle": "Snap to grid",
  "upload.busy": "Uploading…",
  "upload.unsupported": "Unsupported file type: {type}",
  "upload.unreadable": "The image could not be read",
  "transform.rotate": "Rotate (Shift: 15° steps)",
  "sound.enable": "Click to enable sound",
  "media.play": "Play",
  "media.pause": "Pause",
  "media.stop": "Stop",
  "media.loop": "Loop",
  "media.volume": "Volume",
  "media.mute": "Mute for me",
  "media.unmute": "Unmute",
  "media.seek": "Position",
  "media.untitled": "Untitled",
  "map.title": "Battlemap",
  "map.use": "Use as battlemap",
  "map.grid": "Show grid",
  "map.size": "Cell size",
  "map.offsetX": "Offset X",
  "map.offsetY": "Offset Y",
  "map.color": "Line colour",
  "map.opacity": "Opacity",
  "map.fit": "Fit grid to a cell",
  "map.fitHint": "Drag a rectangle over exactly one cell of the map (Esc cancels)",
  "map.fitCancel": "Cancel",
};

/** @typedef {keyof typeof ENGLISH} LabelKey */

/** @type {Record<string, string>} */
let labels = {};

/**
 * Use translated labels; unknown keys keep the English text.
 * @param {Record<string, string> | undefined | null} translated
 */
export function setLabels(translated) {
  labels = translated && typeof translated === "object" ? { ...translated } : {};
}

/**
 * @param {LabelKey} key
 * @param {Record<string, string | number>} [vars]  replaces `{name}` placeholders
 * @returns {string}
 */
export function t(key, vars) {
  let text = labels[key] ?? ENGLISH[key] ?? key;
  if (vars) {
    text = text.replace(/\{(\w+)\}/g, (match, name) => (name in vars ? String(vars[name]) : match));
  }
  return text;
}

/** All keys with their English text, e.g. for building the translation dict server side. */
export const DEFAULT_LABELS = Object.freeze({ ...ENGLISH });
