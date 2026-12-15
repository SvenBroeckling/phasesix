// @ts-check
/**
 * The plugin `dystopia-pack`: near-future looks for many of Taflor's catalogues. Its persisted ids
 * are `dystopia-pack:<name>`, its labels are its own (`i18n/`), keyed like the core's
 * (`effect.neonrain`, `fog.style.redacted`, ...).
 *
 * It declares no Performance switch of its own: its animated entries name the switches of their
 * catalogues (`table-effect`, `image-frames`, `token-frames`), so a switch that is off stills them
 * too. Each module exports plain defs by short name, and this one adds labels, groups and orders.
 */
import { CLOTH } from "./cloth.js";
import { CURSORS } from "./cursors.js";
import { DICE_EFFECTS } from "./diceEffects.js";
import { DICE_SKINS } from "./diceSkins.js";
import { EFFECTS } from "./effects.js";
import { FOG_STYLES } from "./fog/index.js";
import { IMAGE_FRAMES } from "./imageFrames.js";
import { AREAS, POSITIONS } from "./markers.js";
import { FONTS, INKS, PAPERS } from "./papers.js";
import { PATH_MARKERS, PATH_MOTIONS, PATH_STYLES } from "./paths.js";
import { PINGS } from "./pings.js";
import { TOKEN_FRAMES } from "./tokenFrames.js";
import { TRAILS } from "./trails.js";

/** The dice pickers' group, after the sea pack's (7). */
const DICE_GROUP = "dystopia-pack:dice-dystopia";
/** The path style picker's group, after the sea pack's (70). */
const PATH_GROUP = "dystopia-pack:path-dystopia";

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    const registry = ctx.registry;
    registry.groups.register("dice-dystopia", { label: "dice.family.dystopia", order: 8 });
    registry.groups.register("path-dystopia", { label: "path.group.dystopia", order: 80 });

    // On the map.
    for (const [name, def] of Object.entries(EFFECTS)) {
      registry.tableEffects.register(name, { label: `effect.${name}`, perfKey: "table-effect", ...def });
    }
    for (const [name, def] of Object.entries(FOG_STYLES)) registry.fogStyles.register(name, { label: `fog.style.${name}`, ...def });
    for (const [name, def] of Object.entries(IMAGE_FRAMES)) {
      registry.imageFrames.register(name, { label: `imageFrame.${name}`, ...def, ...(def.animated ? { perfKey: "image-frames" } : {}) });
    }
    for (const [name, build] of Object.entries(TOKEN_FRAMES)) {
      registry.tokenFrames.register(name, { label: `frame.${name}`, animated: true, perfKey: "token-frames", build });
    }
    Object.entries(POSITIONS).forEach(([name, def], index) => {
      registry.markerStyles.register(name, { group: "marker-position", label: `marker.style.${name}`, order: 200 + index * 10, ...def });
    });
    Object.entries(AREAS).forEach(([name, def], index) => {
      registry.markerStyles.register(name, { group: "marker-effect", label: `marker.style.${name}`, order: 200 + index * 10, ...def });
    });

    // Dice.
    for (const [name, def] of Object.entries(DICE_SKINS)) registry.diceSkins.register(name, { label: `dice.skin.${name}`, group: DICE_GROUP, ...def });
    for (const [name, play] of Object.entries(DICE_EFFECTS)) registry.diceEffects.register(name, { label: `dice.effect.${name}`, group: DICE_GROUP, play });

    // Pointers and trails.
    for (const [name, markup] of Object.entries(PINGS)) registry.pingStyles.register(name, { label: `ping.style.${name}`, markup });
    for (const [name, shape] of Object.entries(CURSORS)) registry.cursorStyles.register(name, { label: `cursor.style.${name}`, ...shape });
    for (const [name, def] of Object.entries(TRAILS)) registry.trails.register(name, { label: `trail.${name}`, ...def });

    // Paths.
    Object.entries(PATH_STYLES).forEach(([name, def], index) => {
      registry.pathStyles.register(name, { label: `path.style.${name}`, group: PATH_GROUP, order: 500 + index * 10, ...def });
    });
    for (const [name, def] of Object.entries(PATH_MOTIONS)) registry.pathMotions.register(name, { label: `path.motion.${name}`, ...def });
    Object.entries(PATH_MARKERS).forEach(([name, def], index) => {
      registry.pathMarkers.register(name, { label: `path.marker.${name}`, order: 100 + index * 10, ...def });
    });

    // Notes and the cloth.
    for (const [name, def] of Object.entries(PAPERS)) registry.notePapers.register(name, { label: `note.style.${name}`, ...def });
    for (const name of FONTS) registry.noteFonts.register(name, { label: `note.font.${name}` });
    for (const name of INKS) registry.noteInks.register(name, { label: `note.ink.${name}` });
    for (const [name, def] of Object.entries(CLOTH)) {
      registry.clothPatterns.register(name, { label: `pattern.${name}`, ...def, tile: ctx.plugin.assetUrl(def.tile) });
    }
  },
};
