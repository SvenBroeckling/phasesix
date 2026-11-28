// @ts-check
import { readPage, startTable } from "./bootstrap.js";
import { ProtocolReload } from "./protocolVersion.js";
import { SyncClient } from "./SyncClient.js";
import { Table } from "./Table.js";

/** @typedef {import("./types.js").TableConfig} TableConfig */

/** @type {{config: TableConfig, root: HTMLElement}} */
const { config, root } = readPage();
const sync = new SyncClient(config);
// A server of another protocol version (after a deploy): reload for the JavaScript that fits.
new ProtocolReload({ root }).watch(sync);
const table = new Table(root, {
  sync,
  players: config.players || [],
  gmUserIds: config.gm_user_ids || [],
  maxUploadMb: config.max_upload_mb,
  characterPanelUrl: config.character_panel_url,
  foePanelUrl: config.foe_panel_url,
  petPanelUrl: config.pet_panel_url,
  vehiclePanelUrl: config.vehicle_panel_url,
  myCharacters: config.my_characters || [],
  dicePrefs: config.dice_prefs_url
    ? { url: config.dice_prefs_url, csrfToken: config.csrf_token, initial: config.dice_prefs || null }
    : null,
  diceLogUrl: config.dice_log_url,
  tablePrefs: config.prefs_url ? { url: config.prefs_url, csrfToken: config.csrf_token, initial: config.prefs || null } : null,
  role: config.me?.role,
  locked: config.me?.locked === true,
  loginUrl: config.me?.login_url || null,
  backUrl: document.querySelector(".table-back-link")?.getAttribute("href") || null,
});
startTable(root, table, config);
