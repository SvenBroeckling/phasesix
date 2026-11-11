// @ts-check
import { setLabels } from "./i18n.js";
import { SyncClient } from "./SyncClient.js";
import { Table } from "./Table.js";

/** @typedef {import("./types.js").TableConfig} TableConfig */

const configElement = document.getElementById("table-config");
const root = document.getElementById("table-root");
if (!configElement || !root) {
  throw new Error("table: #table-config or #table-root is missing");
}
/** @type {TableConfig} */
const config = JSON.parse(configElement.textContent || "{}");
setLabels(config.labels);
const role = config.me?.role;
const table = new Table(root, {
  sync: new SyncClient(config),
  players: config.players || [],
  gmUserIds: config.gm_user_ids || [],
  maxUploadMb: config.max_upload_mb,
  characterPanelUrl: config.character_panel_url,
  foePanelUrl: config.foe_panel_url,
  petPanelUrl: config.pet_panel_url,
  myCharacters: config.my_characters || [],
  dicePrefs: config.dice_prefs_url
    ? { url: config.dice_prefs_url, csrfToken: config.csrf_token, initial: config.dice_prefs || null }
    : null,
  diceLogUrl: config.dice_log_url,
  tablePrefs: config.prefs_url ? { url: config.prefs_url, csrfToken: config.csrf_token, initial: config.prefs || null } : null,
  role,
  loginUrl: config.me?.login_url || null,
  backUrl: document.querySelector(".table-back-link")?.getAttribute("href") || null,
});
table.start();
// Debugging handle for the browser console and end-to-end checks, only with DEBUG on.
if (config.debug) Object.defineProperty(root, "tableClient", { value: table });
