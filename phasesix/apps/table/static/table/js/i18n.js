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
  "upload.tooLarge": "{name} is too large ({size} MB); the limit is {limit} MB",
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
  "inspector.title": "Object",
  "inspector.titleMany": "{count} objects",
  "inspector.name": "Name",
  "inspector.hidden": "Hidden from players",
  "inspector.locked": "Locked",
  "inspector.layer": "Layer",
  "inspector.controlledBy": "Controlled by",
  "inspector.noPlayers": "No players in this campaign",
  "inspector.front": "Bring to front",
  "inspector.back": "Send to back",
  "layer.map": "Map",
  "layer.objects": "Objects",
  "layer.tokens": "Tokens",
  "scene.title": "Scene",
  "scene.background": "Background",
  "scene.image": "Background image…",
  "scene.clearImage": "Remove image",
  "border.title": "Token border",
  "border.color": "Colour",
  "border.width": "Width",
  "border.style": "Style",
  "border.glow": "Glow",
  "border.shape": "Shape",
  "border.solid": "Solid",
  "border.double": "Double",
  "border.dashed": "Dashed",
  "border.glowStyle": "Glow",
  "shape.round": "Round",
  "shape.square": "Square",
  "menu.hide": "Hide from players",
  "menu.show": "Show to players",
  "menu.lock": "Lock",
  "menu.unlock": "Unlock",
  "menu.front": "Bring to front",
  "menu.back": "Send to back",
  "menu.toLayer": "Move to layer: {layer}",
  "menu.delete": "Delete",
  "menu.addNote": "Add a note here",
  "add.open": "Add",
  "add.title": "Add to the table",
  "add.media": "Image, audio or video…",
  "add.note": "Note",
  "add.scene": "Scene",
  "dice.successes": "Successes: {count} (on {minimum}+)",
  "dice.total": "Total: {total}",
  "dice.totalModifier": "Total: {total} (incl. {modifier})",
  "dice.crit": "Critical success!",
  "dice.megacrit": "Mega critical success!",
  "dice.prefs": "Dice",
  "dice.prefsTitle": "Your dice",
  "dice.prefsHint": "Everyone sees your rolls with these dice and effects.",
  "dice.skin": "Dice skin",
  "dice.skin.light": "Light",
  "dice.skin.dark": "Dark",
  "dice.effects": "Effects",
  "dice.event.one": "A 1",
  "dice.event.six": "A 6",
  "dice.event.explode": "Exploding die",
  "dice.event.crit": "Critical (11+)",
  "dice.event.megacrit": "Mega critical (17+)",
  "dice.effect.none": "None",
  "dice.effect.glow": "Glow",
  "dice.effect.burst": "Burst",
  "dice.effect.shake": "Shake",
  "dice.effect.flash": "Flash",
  "dice.previewEvent": "Preview: {event}",
  "dice.reduce": "Reduce effects on this device",
  "dice.saving": "Saving…",
  "dice.saved": "Saved",
  "dice.saveError": "Could not save: {message}",
  "dice.close": "Close",
  "session.expired": "You are no longer logged in. Please log in again.",
  "menu.addScene": "Add a scene here",
  "badge.hidden": "Hidden from players",
  "badge.locked": "Locked",
  "tokens.open": "Tokens",
  "tokens.title": "Campaign tokens",
  "tokens.search": "Search…",
  "tokens.reload": "Reload",
  "tokens.loading": "Loading…",
  "tokens.empty": "No matching characters",
  "tokens.error": "Could not load the token list: {message}",
  "tokens.hint": "Drag onto the table, or click to place in the middle",
  "tokens.characters": "Player characters",
  "tokens.npcs": "NPCs",
  "tokens.foes": "Foes",
  "tokens.health": "Health {value} / {max}",
  "tokens.close": "Close",
  "ping.you": "You",
  "ping.gm": "{name} (GM)",
  "pull.open": "Bring players here",
  "pull.title": "Move every player's view to what you see",
  "pull.done": "The players now see your view",
  "character.open": "Open character sheet",
  "character.mine": "My character",
  "character.mineTitle": "Open your character sheet",
  "character.close": "Close character sheet",
  "character.frame": "Character sheet of {name}",
  "foe.open": "Open foe panel",
  "foe.frame": "Foe panel of {name}",
  "tokens.showcase": "Show the image of {name} to everyone",
  "menu.showcase": "Show image to everyone",
  "showcase.close": "Close",
  "showcase.hideAll": "Hide for everyone",
  "scenes.title": "Add a scene",
  "scenes.empty": "Empty scene",
  "scenes.ownImage": "Own image…",
  "scenes.plot": "From the plot",
  "scenes.noPlot": "This campaign has no plot.",
  "scenes.noLocations": "The plot has no locations yet.",
  "scenes.plotError": "Could not load the plot: {message}",
  "scenes.hiddenTokens": "{npcs} NPCs and {foes} foes are added hidden",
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
