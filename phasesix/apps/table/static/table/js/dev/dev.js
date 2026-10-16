// @ts-check
import { setLabels } from "../i18n.js";
import { OfflineSync } from "../OfflineSync.js";
import { Table } from "../Table.js";
import { demoCombat, demoObjects, demoPlot, demoPlotTexts, demoProps, demoSources } from "./demoObjects.js";

const params = new URLSearchParams(window.location.search);
const player = params.has("player");
if (params.has("de")) {
  // A few German labels, to check that translated labels from #table-config are used.
  setLabels({ "status.offline": "Offline-Modus", "map.title": "Kampfkarte", "map.use": "Als Kampfkarte nutzen" });
}
const sync = new OfflineSync({
  table: { id: "dev", name: "The Sunken Crypt", background_color: "" },
  me: player ? { user_id: 2, is_gm: false } : { user_id: 1, is_gm: true },
  // Players never receive hidden objects; the harness imitates the server filter.
  objects: demoObjects().filter((object) => !(player && object.hidden)),
  sources: demoSources(),
  // `?noplot`: a campaign without a plot.
  plot: params.has("noplot") ? null : demoPlot(),
  plotTexts: demoPlotTexts(),
  // `?combat=collect|order|gm`: a running combat; `?manual`: initiative is entered by hand.
  combat: demoCombat(params.get("combat")),
  rollOnSite: !params.has("manual"),
  props: demoProps(),
});
const root = /** @type {HTMLElement} */ (document.getElementById("table-root"));
const players = [
  { user_id: 2, name: "Mara" },
  { user_id: 3, name: "Jonas" },
];
// Dice preferences from a static file: they show, but saving fails (no server).
const dicePrefs = { url: "dev-media/dice-prefs.json", csrfToken: "", initial: null };
const table = new Table(root, { sync, players, dicePrefs });
table.start();

Object.assign(window, { table, sync });
