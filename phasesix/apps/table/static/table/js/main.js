// @ts-check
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
const table = new Table(root, { sync: new SyncClient(config) });
table.start();
