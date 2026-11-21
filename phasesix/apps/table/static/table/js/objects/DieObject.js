// @ts-check
import { DIE_SIDES } from "../diceModels.js";
import { DEFAULT_SKIN, diceSkin } from "../diceSkins.js";
import { t } from "../i18n.js";
import { TableObject } from "./TableObject.js";

/**
 * What a die shows: its sides, value and skin, the server's defaults for whatever is missing or
 * broken (`protocol.die_data`).
 * @param {Record<string, any> | null | undefined} data  the object's `data`
 * @returns {{sides: number, value: number, skin: string}}
 */
export function readDie(data) {
  const sides = DIE_SIDES.includes(data?.sides) ? data?.sides : 6;
  const raw = data?.value;
  const value = Number.isInteger(raw) && raw >= 1 && raw <= sides ? raw : sides;
  const skin = typeof data?.skin === "string" ? diceSkin(data.skin).name : DEFAULT_SKIN;
  return { sides, value, skin };
}

/**
 * The label of a die: its name, else what it is and shows ("d20 showing 17").
 * @param {{name?: string, data?: Record<string, any>}} object
 */
export function dieLabel(object) {
  const { sides, value } = readDie(object.data);
  return object.name || t("die.label", { sides, value });
}

/**
 * A die lying on the table (`kind: "die"`): an invisible box for hit-testing, selection, the
 * transformer and the context menu, named for screen readers by what it shows. `PropLayer`
 * draws its 3D die, following the box, and animates sets and rolls.
 */
export class DieObject extends TableObject {
  renderContent() {
    this.content.classList.add("table-die");
    const label = dieLabel(this.data);
    this.element.title = label;
    this.content.setAttribute("role", "img");
    this.content.setAttribute("aria-label", label);
  }

  get minSize() {
    return 24;
  }
}
