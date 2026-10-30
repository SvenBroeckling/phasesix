// @ts-check
import { setLabels } from "../i18n.js";
import { Table } from "../Table.js";
import { SandboxSync } from "./SandboxSync.js";

/**
 * The sandbox page's config (`apps.table.sandbox.sandbox_config`): the demo scene and the
 * visitor's preferences. It has no endpoint, socket or CSRF token: nothing is sent anywhere.
 * @typedef {Object} SandboxConfig
 * @property {import("../types.js").TableInfo} table
 * @property {import("../types.js").Me} me  the GM, or a player with `?as=player`
 * @property {import("../types.js").ObjectData[]} objects
 * @property {{objects: Record<string, {x: number, y: number}>,
 *   view: {x: number, y: number, width: number, height: number}}} portrait  a portrait screen's
 *   layout: where these objects go, and the world box the camera starts on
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

const configElement = document.getElementById("table-config");
const root = document.getElementById("table-root");
if (!configElement || !root) {
  throw new Error("table: #table-config or #table-root is missing");
}
/** @type {SandboxConfig} */
const config = JSON.parse(configElement.textContent || "{}");
setLabels(config.labels);
// On a portrait screen the notes go above the map instead of beside it, and the camera starts
// with both as wide as the screen: showing everything would keep wide margins on a phone.
const portrait = window.matchMedia("(orientation: portrait)").matches;
const { objects: moved, view } = config.portrait;
const sync = new SandboxSync({
  table: config.table,
  me: config.me,
  objects: config.objects.map((object) => (portrait && moved[object.id] ? { ...object, ...moved[object.id] } : object)),
  sources: config.sources,
  props: config.props,
  looks: config.looks,
  roll: config.roll,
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
if (portrait) {
  // Measured now that the root is the table's: its class gives it its size.
  const scale = Math.min(root.clientWidth / view.width, root.clientHeight / view.height);
  sync.table = { ...sync.table, start_view: { x: view.x, y: view.y, scale } };
}
table.start();

// The bar's "Roll dice": on the selected token, if there is one.
document.querySelector("[data-sandbox-roll]")?.addEventListener("click", () => {
  const [id] = table.selection.ids;
  const object = id ? table.store.get(id)?.data : null;
  sync.rollDice(object?.kind === "token" ? object : null);
  // Back to the table, so its keys (M, the arrows) work again.
  table.viewport.focus({ preventScroll: true });
});
// Debugging handle for the browser console and end-to-end checks, only with DEBUG on.
if (config.debug) Object.defineProperty(root, "tableClient", { value: table });
