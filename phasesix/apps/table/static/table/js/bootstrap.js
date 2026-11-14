// @ts-check
import { setLabels } from "./i18n.js";

/**
 * What every table page's entry module starts with (`main.js`, `sandbox/main.js`, the preview):
 * the config the server rendered into `#table-config`, with its labels in place, and the root
 * element the table builds itself in.
 * @returns {{config: any, root: HTMLElement}}  the entry module types its own config
 */
export function readPage() {
  const configElement = document.getElementById("table-config");
  const root = document.getElementById("table-root");
  if (!configElement || !root) {
    throw new Error("table: #table-config or #table-root is missing");
  }
  const config = JSON.parse(configElement.textContent || "{}");
  setLabels(config.labels);
  return { config, root };
}

/**
 * Start a table. With `debug` (`settings.DEBUG`) it is exposed as `#table-root.tableClient`, a
 * handle for the browser console and end-to-end checks.
 * @param {HTMLElement} root
 * @param {import("./Table.js").Table} table
 * @param {{debug?: boolean}} config
 */
export function startTable(root, table, config) {
  table.start();
  if (config.debug) Object.defineProperty(root, "tableClient", { value: table });
}
