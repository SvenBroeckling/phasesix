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
const table = new Table(root, { sync: new SyncClient(config), players: config.players || [] });
table.start();
// Debugging handle (browser console, end-to-end checks).
Object.defineProperty(root, "tableClient", { value: table });
