// @ts-check
import { setLabels } from "../i18n.js";
import { Table } from "../Table.js";
import { PreviewSync } from "./PreviewSync.js";

/**
 * The preview page's config (`apps.table.preview.preview_config`): a master plot's table as it
 * was when the page was rendered. It has no socket and no CSRF token, and its one endpoint
 * only reads: nothing a visitor does is sent anywhere.
 * @typedef {Object} PreviewConfig
 * @property {import("../types.js").TableInfo} table
 * @property {import("../types.js").Me} me  nobody at the table, role "preview"
 * @property {import("../types.js").ObjectData[]} objects  all of them, the hidden and fogged
 *   ones and GM info too
 * @property {string} portrait_url  a token's whole image (GET, `{id}` is the token's id)
 * @property {import("../types.js").PropDef[]} props
 * @property {import("../types.js").TableLooks} looks
 * @property {import("../types.js").SavedView[]} saved_views  the visitor's own, if they have any
 * @property {Record<string, string>} labels
 * @property {import("../types.js").TablePreferences} prefs
 * @property {boolean} debug
 */

const configElement = document.getElementById("table-config");
const root = document.getElementById("table-root");
if (!configElement || !root) {
  throw new Error("table: #table-config or #table-root is missing");
}
/** @type {PreviewConfig} */
const config = JSON.parse(configElement.textContent || "{}");
setLabels(config.labels);
const table = new Table(root, {
  sync: new PreviewSync({
    table: config.table,
    me: config.me,
    objects: config.objects,
    portraitUrl: config.portrait_url,
    props: config.props,
    looks: config.looks,
    savedViews: config.saved_views,
  }),
  // No url: the Appearance settings apply to this page and are stored nowhere.
  tablePrefs: { url: "", csrfToken: "", initial: config.prefs },
  // Until the client knows the "preview" role of the state: the page is view only, so every
  // press pans and nothing is selected, added or changed, not even locally.
  role: "viewer",
});
table.start();
// Debugging handle for the browser console and end-to-end checks, only with DEBUG on.
if (config.debug) Object.defineProperty(root, "tableClient", { value: table });
