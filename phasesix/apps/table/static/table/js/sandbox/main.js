// @ts-check
import { readPage, startTable } from "../bootstrap.js";
import { addCredits } from "../props/credits.js";
import { Table } from "../Table.js";
import { SandboxSync } from "./SandboxSync.js";

/**
 * The sandbox page's config (`apps.table.sandbox.sandbox_config`): the demo scene and the
 * visitor's preferences. It has no endpoint, socket or CSRF token: nothing is sent anywhere.
 * @typedef {Object} SandboxConfig
 * @property {import("../types.js").TableInfo} table
 * @property {import("../types.js").Me} me  the GM, or a player with `?as=player`
 * @property {import("../types.js").ObjectData[]} objects
 * @property {{landscape: ViewBox, portrait: ViewBox, small_landscape: ViewBox,
 *   portrait_objects: Record<string, {x: number, y: number}>,
 *   small_landscape_objects: Record<string, {x: number, y: number}>, small_without: string[]}} views
 *   the world boxes the camera starts on (a wide screen, a portrait one, a phone held
 *   sideways), where these objects go on the latter two, and the ids a small screen leaves out
 * @property {import("../types.js").SavedView[]} saved_views  the views the scene comes with
 * @property {import("../props/credits.js").TableCredit[]} credits  who made the scene's music
 * @property {import("../types.js").TokenSource[]} sources
 * @property {import("../types.js").PropDef[]} props
 * @property {import("../types.js").Player[]} players
 * @property {import("../types.js").TableLooks} looks
 * @property {import("./SandboxSync.js").SandboxRoll} roll
 * @property {Record<string, string>} labels
 * @property {import("../types.js").DicePreferences} dice_prefs
 * @property {import("../types.js").TablePreferences} prefs
 * @property {number} max_upload_mb
 * @property {boolean} debug
 */

/** @typedef {{x: number, y: number, width: number, height: number}} ViewBox  centre and size */

/** @type {{config: SandboxConfig, root: HTMLElement}} */
const { config, root } = readPage();
addCredits(config.credits);
// The camera starts on a part of the desk that is readable, as large as it fits: showing
// everything would make the whole desk small.
const portrait = window.matchMedia("(orientation: portrait)").matches;
// A phone gets a calmer scene: every element that animates all the time costs it frames (the
// 3D props' layer redraws with the candles' flicker, and what moves near it is painted again
// with it). So it leaves out what the scene marks, and the heroes wear the plain token frame
// instead of the brand's animated ones. Wider screens show both.
const small = window.matchMedia("(max-width: 700px), (max-height: 500px)").matches;
const without = new Set(small ? config.views.small_without : []);
const looks = small ? { ...config.looks, characters: {} } : config.looks;
// The first view follows the same rule: the whole note and battlemap on a wide screen, the
// heroes' corner with the note below on a portrait one, and the heroes' rows with the note
// beside them on a phone held sideways (too low for the map: it would open at a third).
const layout = portrait ? "portrait" : small ? "small_landscape" : "landscape";
const view = config.views[layout];
const moved = layout === "landscape" ? {} : config.views[`${layout}_objects`];
const sync = new SandboxSync({
  table: config.table,
  me: config.me,
  objects: config.objects
    .filter((object) => !without.has(object.id))
    .map((object) => (moved[object.id] ? { ...object, ...moved[object.id] } : object)),
  sources: config.sources,
  props: config.props,
  looks,
  roll: config.roll,
  savedViews: config.saved_views,
});
const table = new Table(root, {
  sync,
  players: config.players,
  maxUploadMb: config.max_upload_mb,
  // No url: the Dice and Appearance settings apply to this page and are stored nowhere.
  dicePrefs: { url: "", csrfToken: "", initial: config.dice_prefs },
  tablePrefs: { url: "", csrfToken: "", initial: config.prefs },
});
sync.rollLook = () => {
  const dice = table.dicePanel?.saved;
  if (!dice) return null;
  const color = table.looksPanel?.saved.color || null;
  return { ...dice, player_color: dice.effect_tint === "player" ? color : null };
};
{
  // Measured now that the root is the table's: its class gives it its size. Never larger
  // than life, on a wide screen the rest of the desk shows beside the map.
  const scale = Math.min(1, root.clientWidth / view.width, root.clientHeight / view.height);
  sync.table = { ...sync.table, start_view: { x: view.x, y: view.y, scale } };
}
startTable(root, table, config);

// The bar's "Roll dice": on the selected token, if there is one.
document.querySelector("[data-sandbox-roll]")?.addEventListener("click", () => {
  const [id] = table.selection.ids;
  const object = id ? table.store.get(id)?.data : null;
  sync.rollDice(object?.kind === "token" ? object : null);
  // Back to the table, so its keys (M, the arrows) work again.
  table.viewport.focus({ preventScroll: true });
});
