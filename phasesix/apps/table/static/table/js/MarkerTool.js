// @ts-check
import { t } from "./i18n.js";
import { battlemapAt } from "./objects/grid.js";
import { MARKER_SIZE } from "./objects/MarkerObject.js";
import { MARKER_STYLES, objectMarkerColor } from "./objects/markerStyles.js";
import { userColor } from "./userColors.js";

/** @typedef {import("./Table.js").Table} Table */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** A new effect marker covers this many cells of the battlemap under it, else `EFFECT_SIZE` px. */
const EFFECT_CELLS = 3;
const EFFECT_SIZE = 200;

/**
 * The marker flow: placing a marker with the style picker, restyling one, switching whether the
 * saved views menu lists it, and its accessible label. The Table owns the picker, the store and
 * the sync it uses.
 */
export class MarkerTool {
  /** @param {Table} table */
  constructor(table) {
    this.table = table;
  }

  /** Open the style picker at a world point and persist its choice. */
  async add(at) {
    if (!this.table.access.mayPlaceMarkers || this.table.markerPicker.pending) return;
    if (this.table.menu?.element?.contains(document.activeElement)) this.table.viewport.focus({ preventScroll: true });
    this.table.markerPicker.color = userColor(this.table.store.me.user_id);
    const choice = await this.table.markerPicker.open();
    // The table may have been locked while the picker was open.
    if (!choice || !this.table.access.mayPlaceMarkers) return;
    const name = t(`marker.style.${choice.style}`);
    const size = this.size(choice.group, at);
    // No stored name: every client labels it by its style in its own language (`label`).
    const id = await this.table.sync.create("marker", {
      x: Math.round(at.x - size / 2),
      y: Math.round(at.y - size / 2),
      width: size,
      height: size,
      data: choice,
    });
    if (id) {
      this.table._selectWhenAdded([id]);
      this.table.hud.notify(t("marker.placed", { name }));
    }
  }

  /** Restyle one marker the local user may edit; its saved colour stays server-owned. */
  async restyle(object) {
    if (object.kind !== "marker" || !this.table.access.mayEdit(object) || this.table.markerPicker.pending) return;
    if (this.table.menu?.element?.contains(document.activeElement)) this.table.viewport.focus({ preventScroll: true });
    this.table.markerPicker.color = objectMarkerColor(object.data);
    const choice = await this.table.markerPicker.open();
    // The marker may have changed or gone while the picker was open.
    const current = this.table.store.get(object.id);
    if (!choice || !current || !this.table.access.mayEdit(current)) return;
    /** @type {import("./types.js").ObjectPatch} */
    const patch = { data: choice };
    // A name a marker got automatically before is dropped, so the new style labels it; a name
    // someone gave it stays.
    if (current.data.name && current.data.name === t(`marker.style.${current.data.data.style}`)) patch.name = "";
    this.table.sync.update(current.id, patch);
  }

  /** Give stored markers a localized, nonvisual name even after a reload or copy. */
  label(object) {
    const { group, style } = object.data.data || {};
    const valid = Object.hasOwn(MARKER_STYLES, group) && MARKER_STYLES[group].includes(style);
    const name = valid ? t(`marker.style.${style}`) : t("marker.title");
    const label = t("marker.accessible", { name });
    object.element.setAttribute("role", "img");
    object.element.setAttribute("aria-label", label);
    object.element.title = label;
  }

  /**
   * A new marker's size: a position marker's fixed one; an effect covers three cells of the
   * battlemap under it, else `EFFECT_SIZE`.
   * @param {string} group
   * @param {{x: number, y: number}} at
   */
  size(group, at) {
    if (group !== "effect") return MARKER_SIZE;
    const found = battlemapAt(this.table.store.all().map((object) => object.data), at.x, at.y);
    return found ? Math.round(EFFECT_CELLS * found.grid.size) : EFFECT_SIZE;
  }

  /**
   * Whether the saved views menu lists the marker (`data.navigation`); the table shows it either way.
   * @param {TableObject} object
   * @param {boolean} navigation
   */
  setNavigation(object, navigation) {
    if (!this.table.access.mayEdit(object)) return;
    this.table.sync.update(object.id, { data: { navigation } });
  }
}
