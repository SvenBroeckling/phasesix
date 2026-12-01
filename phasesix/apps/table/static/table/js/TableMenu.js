// @ts-check
import { t } from "./i18n.js";
import { GM_INFO_KIND } from "./objects/GmInfoObject.js";
import { MEASURE_KIND } from "./objects/measure.js";
import { PATH_KIND } from "./objects/PathObject.js";
import { showCredits } from "./props/credits.js";
import { hasCredit, propLibrary } from "./props/library.js";
import { ARRANGE_GROUPS, minCount, rotatedBounds } from "./selectionGeometry.js";
import { LAYERS } from "./types.js";

/** @typedef {import("./Table.js").Table} Table */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./types.js").Layer} Layer */
/** @typedef {import("./ContextMenu.js").MenuItem} MenuItem */


/**
 * The table's context menu entries: what a right click (or a long touch press) offers on an
 * object, on the selection it belongs to, or on the empty table. It builds the items; the Table
 * opens them (`Table._openMenu`) and owns everything they act on.
 */
export class TableMenu {
  /** @param {Table} table */
  constructor(table) {
    this.table = table;
  }

  /**
   * The context menu of `object` or the empty table, without opening it: the GM's quick actions
   * for the object, or for the selection it belongs to (`select` then names the object to select
   * first); a player's entries for the tokens they control. Null when there is none, as on a
   * read-only table.
   * @param {TableObject | null | undefined} object
   * @param {number} clientX
   * @param {number} clientY
   * @returns {{items: MenuItem[], select: string[] | null} | null}
   */
  menuAt(object, clientX, clientY) {
    const access = this.table.access;
    if (access.readOnly) return null;
    const at = { clientX, clientY };
    const path = object && object.kind === PATH_KIND && access.mayEdit(object) ? object : null;
    /** @type {MenuItem | null} */
    const openCharacter = this.table.canOpenCharacter(object)
      ? {
          label: t(
            object.data.character_vehicle_id != null
              ? "vehicle.open"
              : object.data.character_foe_id != null
                ? "pet.open"
                : object.data.character_id != null
                  ? "character.open"
                  : "foe.open",
          ),
          action: () => this.table.openCharacter(object),
        }
      : path
        ? { label: t("menu.editPath"), action: () => this.table.pathTool.edit(path.id) }
        : null;
    if (!access.mayManage) {
      // Players get a menu only on the tokens they control: their character, the combat. While
      // they edit everything, also the light switch and delete.
      const own = object && this.table.selection.has(object.id) ? this.table._selectedObjects() : object ? [object] : [];
      const items = [...(openCharacter ? [openCharacter] : []), ...this.diceItems(own), ...this.combatItems(own)];
      if (!object) return { items: this.tableItems(clientX, clientY), select: null };
      items.push(...this.markerItems(object, clientX, clientY));
      if (access.editsAll && own.length && own.every((o) => access.mayCopyOrDelete(o))) {
        items.push(...this.lightItems(own), {
          label: t("menu.delete"),
          danger: true,
          separator: true,
          action: () => {
            this.table.actions.delete(own.map((o) => o.id));
            this.table.selection.clear();
          },
        });
      }
      if (object.kind === "marker" && access.mayCopyOrDelete(object) && !access.editsAll) {
        items.push({
          label: t("menu.delete"), danger: true, separator: true,
          action: () => { this.table.actions.delete([object.id]); this.table.selection.remove(object.id); },
        });
      }
      items.push(...this.creditItems(object, at));
      if (!items.length) return null;
      items[0].separator = false;
      return { items, select: object.kind === "marker" && access.mayEdit(object) && !this.table.selection.has(object.id) ? [object.id] : null };
    }
    if (!object) return { items: this.tableItems(clientX, clientY), select: null };
    if (object.kind === GM_INFO_KIND) {
      // On a selection of GM info alone, the conversion takes all of it.
      const infos = this.table.selection.has(object.id) ? this.table._selectedObjects().filter((o) => o.kind === GM_INFO_KIND) : [object];
      return { items: this.gmInfoItems(object, infos), select: infos.length > 1 ? null : [object.id] };
    }
    const selected = this.table.selection.has(object.id);
    const objects = selected ? this.table._selectedObjects() : [object];
    const ids = objects.map((o) => o.id);
    // GM info in the selection stays hidden and on its layer: those entries leave it out.
    const visible = objects.filter((o) => o.kind !== GM_INFO_KIND);
    const visibleIds = visible.map((o) => o.id);
    const allHidden = visible.every((o) => o.data.hidden);
    const allLocked = objects.every((o) => o.data.locked);
    const layers = new Set(visible.map((o) => o.data.layer));
    const actions = this.table.actions;
    // The marker entries form their own group, between the sheet and the visibility entries.
    const markerItems = this.markerItems(object, clientX, clientY);
    if (openCharacter && markerItems.length) markerItems[0].separator = true;
    const diceItems = this.diceItems(objects);
    // A line only below the sheet entry, never at the top of the menu; the markers' entries
    // are set apart from the dice'.
    if (diceItems.length) diceItems[0].separator = !!openCharacter;
    if (diceItems.length && markerItems.length) markerItems[0].separator = true;
    /** @type {MenuItem[]} */
    const items = [
      ...(openCharacter ? [openCharacter] : []),
      ...diceItems,
      ...markerItems,
      {
        label: t(allHidden ? "menu.show" : "menu.hide"),
        action: () => actions.setHidden(visibleIds, !allHidden),
        separator: !!openCharacter || diceItems.length > 0 || markerItems.length > 0,
      },
      { label: t(allLocked ? "menu.unlock" : "menu.lock"), action: () => actions.setLocked(ids, !allLocked) },
      ...this.playerViewItems(objects),
      { label: t("menu.front"), action: () => actions.bringToFront(ids), separator: true },
      { label: t("menu.back"), action: () => actions.sendToBack(ids) },
    ];
    // Measures always lie on the objects layer.
    const hasMeasure = objects.some((o) => o.kind === MEASURE_KIND);
    LAYERS.filter((layer) => !hasMeasure && !(layers.size === 1 && layers.has(layer))).forEach((layer, index) =>
      items.push({
        label: t("menu.toLayer", { layer: t(`layer.${layer}`) }),
        action: () => actions.setLayer(visibleIds, layer),
        separator: index === 0,
      }),
    );
    const movable = actions.arrangementObjects(ids).length;
    for (const group of ARRANGE_GROUPS) {
      group.filter((action) => movable >= minCount(action)).forEach((action, index) => items.push({
        label: t(`arrange.${action}`), action: () => actions.arrange(ids, action), separator: index === 0,
      }));
    }
    items.push(...this.keptItems(objects));
    // The notes among the objects become GM info (each keeps its place, the pin at its corner).
    const notes = objects.filter((o) => o.kind === "note").map((o) => o.id);
    if (notes.length) {
      items.push({
        label: notes.length > 1 ? t("convert.toGmInfoCount", { count: notes.length }) : t("convert.toGmInfo"),
        action: () => this.table.convertObjects(notes, GM_INFO_KIND),
        separator: true,
      });
    }
    if (!this.table.isMaster) items.push({ label: t("menu.pull"), action: () => this.table.pullPlayers(boundsCenter(objects)), separator: true });
    // On a map or image the characters can be gathered right there, and the map then carries them.
    if (!this.table.isMaster && object.data.layer === "map") {
      items.push({ ...this.gatherItem(this.table.camera.screenToWorld(clientX, clientY)), separator: false });
    }
    items.push(...this.combatItems(objects), ...this.lightItems(objects), ...this.creditItems(object, at));
    const source = objects.length === 1 ? showcaseSourceOf(objects[0]) : null;
    if (source && !this.table.isMaster) {
      items.push({ label: t("menu.showcase"), action: () => this.table.showcaseSource(source), separator: true });
    }
    items.push({
      label: t("menu.delete"),
      danger: true,
      separator: true,
      action: () => {
        actions.delete(ids);
        this.table.selection.clear();
      },
    });
    return { items, select: selected ? null : [object.id] };
  }

  /**
   * The GM's switches for what players see of character tokens: their status effect icons and
   * civic stars, each shown only where one of the tokens has it. Checked while players see it on
   * all of them; a click hides it on all, or shows it again on all.
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  playerViewItems(objects) {
    const tokens = objects.filter((o) => o.kind === "token" && o.data.character_id != null);
    /** @type {MenuItem[]} */
    const items = [];
    for (const [key, shown, label] of /** @type {const} */ ([
      ["hide_status", "status_effects", "menu.playersSeeStatus"],
      ["hide_civic", "civic", "menu.playersSeeCivic"],
    ])) {
      const having = tokens.filter((o) => o.data.data?.[shown] != null);
      if (!having.length) continue;
      const visible = having.every((o) => o.data.data?.[key] !== true);
      items.push({
        label: t(label),
        checked: visible,
        action: () => this.table.actions.setTokenHide(having.map((o) => o.id), key, visible),
      });
    }
    return items;
  }

  /**
   * A single picture's handout or map in the plot: open it (in a new tab, the table stays), or
   * keep the picture as one (the GM's touch path to the inspector's buttons).
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  keptItems(objects) {
    if (objects.length !== 1) return [];
    const [object] = objects;
    const item = object.data.plot_item;
    if (item && this.table.access.mayManage) {
      return [{
        label: t(item.kind === "location" ? "kept.openMap" : "kept.openHandout", { name: item.name }),
        action: () => window.open(item.url, "_blank", "noopener"),
        separator: true,
      }];
    }
    if (!this.table.mayKeep(object)) return [];
    return [
      { label: t("keep.asHandout"), action: () => this.table.keepAs(object, "handout"), separator: true },
      { label: t("keep.asMap"), action: () => this.table.keepAs(object, "location") },
    ];
  }

  /**
   * The menu of the empty table at the clicked world point: everyone places a marker there, the
   * GM also adds a note or a text label, gathers the characters or pulls the players' views there.
   * @param {number} clientX
   * @param {number} clientY
   * @returns {MenuItem[]}
   */
  tableItems(clientX, clientY) {
    const at = this.table.camera.screenToWorld(clientX, clientY);
    /** @type {MenuItem[]} */
    const items = [{ label: t("marker.addHere"), action: () => this.table.markerTool.add(at) }];
    if (!this.table.access.mayManage) return items;
    items.push({ label: t("menu.addNote"), action: () => this.table.addNote(at) });
    items.push({ label: t("menu.addLabel"), action: () => this.table.addLabel(at) });
    items.push({ label: t("gminfo.addHere"), action: () => this.table.gmInfos.add(at) });
    if (!this.table.isMaster) items.push(this.gatherItem(at), { label: t("menu.pull"), action: () => this.table.pullPlayers(at) });
    return items;
  }

  /**
   * The GM's menu of a GM info: open or edit its card, make it a section, copy it as a note,
   * lock it and delete it. It has no visibility or layer entries: it is always hidden.
   * @param {TableObject} object
   * @param {TableObject[]} [infos]  the selected GM info it belongs to, for the conversion
   * @returns {MenuItem[]}
   */
  gmInfoItems(object, infos = [object]) {
    const gmInfos = this.table.gmInfos;
    const actions = this.table.actions;
    const section = object.data.data?.section === true;
    const info = /** @type {import("./objects/GmInfoObject.js").GmInfoObject} */ (object);
    return [
      { label: t("gminfo.open"), action: () => gmInfos.open(object.id) },
      { label: t("gminfo.edit"), action: () => gmInfos.edit(object.id) },
      {
        label: t("gminfo.section"),
        checked: section,
        action: () => {
          const patch = { data: { section: !section } };
          this.table.store.patchLocal(object.id, patch);
          this.table.sync.update(object.id, patch);
        },
      },
      { label: t("gminfo.copyAsNote"), action: () => gmInfos.copyAsNote(info) },
      {
        label: infos.length > 1 ? t("convert.toNoteCount", { count: infos.length }) : t("convert.toNote"),
        action: () => this.table.convertObjects(infos.map((o) => o.id), "note"),
      },
      { label: t(object.data.locked ? "menu.unlock" : "menu.lock"), action: () => actions.setLocked([object.id], !object.data.locked), separator: true },
      {
        label: t("menu.delete"),
        danger: true,
        separator: true,
        action: () => {
          actions.delete([object.id]);
          this.table.selection.remove(object.id);
        },
      },
    ];
  }

  /**
   * The marker entries of an object's menu: a marker placed here (not on tokens) and, on a marker
   * the user may edit, its restyle.
   * @param {TableObject} object
   * @param {number} clientX
   * @param {number} clientY
   * @returns {MenuItem[]}
   */
  markerItems(object, clientX, clientY) {
    /** @type {MenuItem[]} */
    const items = [];
    if (object.kind !== "token") {
      const at = this.table.camera.screenToWorld(clientX, clientY);
      items.push({ label: t("marker.addHere"), action: () => this.table.markerTool.add(at) });
    }
    if (object.kind === "marker" && this.table.access.mayEdit(object)) {
      const name = t(`marker.style.${object.data.data.style}`);
      items.push({ label: t("marker.changeStyle", { name }), action: () => this.table.markerTool.restyle(object) });
      // Listed in the saved views menu or not; the table shows it either way.
      const navigation = object.data.data?.navigation === true;
      items.push({
        label: t("marker.navigation"),
        checked: navigation,
        action: () => this.table.markerTool.setNavigation(object, !navigation),
      });
    }
    return items;
  }

  /**
   * The GM's "gather here" entry: the server places the characters and companions around `at`,
   * on a battlemap that snaps in its cells (`protocol.gather_boxes`).
   * @param {{x: number, y: number}} at
   * @returns {MenuItem}
   */
  gatherItem(at) {
    return {
      label: t("gather.here"),
      action: () => { if (!this.table.actions.gatherTokens(at)) this.table.hud.notify(t("status.offline"), "error"); },
      separator: true,
    };
  }

  /**
   * Context menu entries for the combat: add or remove the clicked tokens (the selection, when
   * the token is part of it) and roll or enter their initiative. Only tokens the user controls.
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  combatItems(objects) {
    if (this.table.isMaster) return [];
    const access = this.table.access;
    const tokens = objects.filter((object) => object.kind === "token" && access.mayControl(object.data)).map((object) => object.id);
    if (!tokens.length) return [];
    const tracker = this.table.combat;
    const inCombat = tokens.filter((id) => tracker.combatant(id));
    const outside = tokens.filter((id) => !tracker.combatant(id));
    const unrolled = inCombat.filter((id) => tracker.combatant(id)?.rolled === false);
    /** @type {MenuItem[]} */
    const items = [];
    if (outside.length) items.push({ label: t("combat.add"), action: () => this.table.sync.combat({ type: "combat.add", token_ids: outside }) });
    if (unrolled.length) items.push({ label: t("combat.roll"), action: () => tracker.roll(unrolled) });
    if (inCombat.length === 1) items.push({ label: t("combat.enterInitiative"), action: () => tracker.openEntry(inCombat[0]) });
    if (inCombat.length) {
      items.push({ label: t("combat.remove"), action: () => this.table.sync.combat({ type: "combat.remove", token_ids: inCombat }) });
    }
    if (items.length) items[0].separator = true;
    return items;
  }

  /**
   * "Roll" for the dice among `objects` the user may roll (all of them at once), and "Set value…"
   * for a single one: the touch path to the dice keys (`DiceKeys`).
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  diceItems(objects) {
    const access = this.table.access;
    const dice = objects.filter((object) => object.kind === "die" && access.mayRollDie(object));
    if (!dice.length) return [];
    const ids = dice.map((die) => die.id);
    /** @type {MenuItem[]} */
    const items = [
      {
        label: dice.length > 1 ? t("die.rollCount", { count: dice.length }) : t("die.roll"),
        separator: true,
        action: () => this.table.rollDice(ids),
      },
    ];
    if (dice.length === 1) items.push({ label: t("die.setValue"), action: () => this.table.askDieValue(dice[0]) });
    return items;
  }

  /**
   * The GM's light switch for the lit props among `objects`: off while any is lit.
   * @param {TableObject[]} objects
   * @returns {MenuItem[]}
   */
  lightItems(objects) {
    const lit = objects.filter((object) => object.kind === "prop" && propLibrary.get(object.data.data.prop)?.light);
    if (!lit.length) return [];
    const anyOn = lit.some((object) => object.data.data.light !== false);
    return [
      {
        label: t(anyOn ? "props.lightOff" : "props.lightOn"),
        separator: true,
        action: () => {
          for (const object of lit) {
            const patch = { data: { light: !anyOn } };
            this.table.store.patchLocal(object.id, patch);
            this.table.sync.update(object.id, patch);
          }
        },
      },
    ];
  }

  /**
   * "Credits" of a prop's model, for everyone.
   * @param {TableObject | null | undefined} object
   * @param {{clientX: number, clientY: number}} at  where the menu opened
   * @returns {MenuItem[]}
   */
  creditItems(object, at) {
    const def = object?.kind === "prop" ? propLibrary.get(object.data.data.prop) : undefined;
    if (!def || !hasCredit(def)) return [];
    return [{ label: t("props.credits"), separator: true, action: () => showCredits(this.table.root, def, at.clientX, at.clientY) }];
  }
}

/**
 * The centre of the objects' world bounding box.
 * @param {TableObject[]} objects
 */
function boundsCenter(objects) {
  const boxes = objects.map((object) => rotatedBounds(object.data));
  return {
    x: (Math.min(...boxes.map((box) => box.minX)) + Math.max(...boxes.map((box) => box.maxX))) / 2,
    y: (Math.min(...boxes.map((box) => box.minY)) + Math.max(...boxes.map((box) => box.maxY))) / 2,
  };
}

/**
 * The campaign source a token was made from, for the showcase, or null.
 * @param {TableObject} object
 * @returns {{kind: string, id: number} | null}
 */
function showcaseSourceOf(object) {
  if (object.kind !== "token") return null;
  if (object.data.foe_id != null) return { kind: "plot_foe", id: object.data.foe_id };
  if (object.data.character_foe_id != null) return { kind: "pet", id: object.data.character_foe_id };
  if (object.data.character_id != null) return { kind: "character", id: object.data.character_id };
  return null;
}
