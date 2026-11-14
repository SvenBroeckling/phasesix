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
 * @property {{landscape: ViewBox, portrait: ViewBox,
 *   portrait_objects: Record<string, {x: number, y: number}>}} views  the world boxes the
 *   camera starts on, by the screen's orientation, and where these objects go on a portrait
 *   screen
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
// The camera starts on the note and the battlemap, as large as they fit: showing everything
// would make the whole desk small. On a portrait screen the note goes above the map instead
// of beside it.
const portrait = window.matchMedia("(orientation: portrait)").matches;
const moved = portrait ? config.views.portrait_objects : {};
const view = portrait ? config.views.portrait : config.views.landscape;
const sync = new SandboxSync({
  table: config.table,
  me: config.me,
  objects: config.objects.map((object) => (moved[object.id] ? { ...object, ...moved[object.id] } : object)),
  sources: config.sources,
  props: config.props,
  looks: config.looks,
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
