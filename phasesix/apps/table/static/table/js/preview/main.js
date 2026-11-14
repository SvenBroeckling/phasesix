// @ts-check
import { readPage, startTable } from "../bootstrap.js";
import { registerKind } from "../objects/registry.js";
import { Table } from "../Table.js";
import { PreviewSync } from "./PreviewSync.js";
import { SpoilerSwitch } from "./SpoilerSwitch.js";
import { VEIL_KIND } from "./veil.js";
import { VeilObject } from "./VeilObject.js";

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

/** @type {{config: PreviewConfig, root: HTMLElement}} */
const { config, root } = readPage();
registerKind(VEIL_KIND, VeilObject);
const sync = new PreviewSync({
  table: config.table,
  me: config.me,
  objects: config.objects,
  props: config.props,
  looks: config.looks,
  savedViews: config.saved_views,
  portraitUrl: config.portrait_url,
});
const table = new Table(root, {
  sync,
  // No url: the Appearance settings apply to this page and are stored nowhere.
  tablePrefs: { url: "", csrfToken: "", initial: config.prefs },
  role: "preview",
});
/** @type {HTMLElement | null} */
const hint = document.querySelector("[data-preview-hint]");
const spoilers = new SpoilerSwitch({
  button: document.querySelector("[data-preview-spoilers]"),
  hint,
  access: table.access,
  sync,
  // Sealing closes what shows hidden content: the GM info card goes with the seal
  // (`GmInfos.applyAccess`), a hidden token's portrait here. (The focus stays on the switch.)
  onChange: (on) => {
    if (!on && table.showcase.isModal && sync.showsSecretPortrait) table.showcase.close();
  },
});
startTable(root, table, config);
// Where the bar has no room for the hint (preview.css takes it out of sight there), the table
// says it once, above the HUD bar (preview.css).
if (hint && spoilers.available && hint.offsetWidth <= 1) {
  table.hud.notify((hint.textContent || "").replace(/\s+/g, " ").trim());
}
