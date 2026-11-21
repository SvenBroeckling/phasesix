// @ts-check
import { setLabels } from "../i18n.js";
import { OfflineSync } from "../OfflineSync.js";
import { Table } from "../Table.js";
import { demoCombat, demoObjects, demoPlot, demoPlotTexts, demoProps, demoSources, demoWiki, demoWorldFoes } from "./demoObjects.js";

const params = new URLSearchParams(window.location.search);
// `?viewer`: the read-only table of a non-member; `?denied` the access dialog (`&anon`: with
// "Log in"); `?preview`: read-only with everything the GM sees (a master table's preview);
// `?locked`: the GM's table, locked (`table.access.setLocked(false)` in the console unlocks it);
// `?master`: a master plot's table, which opens locked with its card and pill (MasterLock.js).
const viewer = params.has("viewer");
const denied = params.has("denied");
const preview = params.has("preview");
const locked = params.has("locked");
const player = params.has("player") || viewer;
if (params.has("de")) {
  // A few German labels, to check that translated labels from #table-config are used.
  setLabels({ "status.offline": "Offline-Modus", "map.title": "Kampfkarte", "map.use": "Als Kampfkarte nutzen" });
}
const fogRange = Number(params.get("fog"));
const demoFog = {
  enabled: true,
  ...(fogRange > 0 ? { range: fogRange } : {}),
  ...(params.get("fogStyle") ? { style: params.get("fogStyle") } : {}),
};
const sync = new OfflineSync({
  // `?playerNotes`: players may create and style notes and draw paths; `?editAll`: players edit
  // everything.
  table: {
    id: "dev",
    name: "The Sunken Crypt",
    background_color: "",
    ...(params.has("master") ? { master: true } : {}),
    player_permissions: {
      ...(params.has("playerNotes")
        ? { note: { create: true, text: true, style: true, font: true, size: true, color: true, align: true }, path: { create: true } }
        : {}),
      ...(params.has("editAll") ? { edit_all: true } : {}),
    },
  },
  me: viewer
    ? { user_id: 9, is_gm: false, role: /** @type {const} */ ("viewer") }
    : preview
      ? { user_id: null, is_gm: false, role: /** @type {const} */ ("preview") }
    : player
      ? { user_id: 2, is_gm: false }
      : { user_id: 1, is_gm: true },
  // Players never receive hidden objects; the harness imitates the server filter. `?fog`: the
  // crypt starts with fog of war on (`?fog=2`: with a reveal range of 2 m; `&fogStyle=stars`: in
  // that look).
  objects: demoObjects()
    .filter((object) => !(player && object.hidden))
    .map((object) => (params.has("fog") && object.name === "Crypt" ? { ...object, data: { ...object.data, fog: demoFog } } : object)),
  sources: demoSources(),
  // `?noplot`: a campaign without a plot.
  plot: params.has("noplot") ? null : demoPlot(),
  plotTexts: demoPlotTexts(),
  // `?combat=collect|order|gm`: a running combat; `?manual`: initiative is entered by hand.
  combat: demoCombat(params.get("combat")),
  rollOnSite: !params.has("manual"),
  props: demoProps(),
  // `?noworld`: a campaign whose world has no wiki.
  wiki: params.has("noworld") ? null : demoWiki(),
  worldFoes: demoWorldFoes(),
  // `?frame=vine`: the GM's and Sir Aldric's player's token frame.
  looks: { gm: params.get("frame") || "classic", characters: { 11: params.get("frame") || "classic" } },
});
const root = /** @type {HTMLElement} */ (document.getElementById("table-root"));
const players = [
  { user_id: 2, name: "Mara" },
  { user_id: 3, name: "Jonas" },
];
// Dice preferences from a static file: they show, but saving fails (no server).
const dicePrefs = { url: "dev-media/dice-prefs.json", csrfToken: "", initial: null };
const tablePrefs = { url: "dev-media/table-prefs.json", csrfToken: "", initial: null };
const table = new Table(root, {
  sync,
  players,
  dicePrefs,
  tablePrefs,
  role: denied ? "denied" : viewer ? "viewer" : preview ? "preview" : undefined,
  // The master table's page says it opens locked (`config.me.locked`).
  locked: params.has("master"),
  loginUrl: params.has("anon") ? "#login" : null,
  backUrl: "#campaign",
});
if (locked) table.access.setLocked(true);
// What reaches the sync while the table is read-only is a gate that failed (`window.leaks`).
// Previews are not watched: they store nothing, and a drag the lock cancelled sends one on
// purpose (the object back in place, for everyone else).
/** @type {string[]} */
const leaks = [];
for (const method of ["update", "create", "delete", "duplicate", "convert", "upload", "updateTable", "setCloth",
  "setSavedViews", "showcase", "combat", "fogReset", "removeBattlemap", "addFromPlot", "addFromWorld", "ping", "pullView", "die"]) {
  const original = /** @type {any} */ (sync)[method];
  if (typeof original !== "function") continue;
  /** @type {any} */ (sync)[method] = (/** @type {any[]} */ ...args) => {
    if (table.access.readOnly) {
      leaks.push(method);
      console.error(`table: "${method}" reached the sync on a read-only table`, args);
    }
    return original.apply(sync, args);
  };
}
table.start();

Object.assign(window, { table, sync, leaks });
