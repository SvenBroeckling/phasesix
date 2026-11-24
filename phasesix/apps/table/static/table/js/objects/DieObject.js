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
 * draws its 3D die, following the box, and animates sets and rolls. Where it cannot (no WebGL,
 * three.js failed to load: `.is-without-3d` on the world) the box shows a flat die instead, its
 * type and value. A digit typed over it that waits for a second one shows at its corner
 * (`showPending`).
 */
export class DieObject extends TableObject {
  /** @type {HTMLElement | null} the waiting digit's badge */
  _pending = null;

  renderContent() {
    const content = this.content;
    content.classList.add("table-die");
    const label = dieLabel(this.data);
    this.element.title = label;
    content.setAttribute("role", "img");
    content.setAttribute("aria-label", label);
    const { sides, value } = readDie(this.data.data);
    const flat = document.createElement("span");
    flat.className = "table-die__flat";
    flat.setAttribute("aria-hidden", "true");
    const shown = document.createElement("span");
    shown.className = "table-die__value";
    shown.textContent = String(value);
    const type = document.createElement("span");
    type.className = "table-die__type";
    type.textContent = t("die.type", { sides });
    flat.append(shown, type);
    content.replaceChildren(flat);
    if (this._pending) content.append(this._pending);
  }

  /**
   * The first digit typed over the die while it waits for a second one; null takes it away.
   * @param {string | null} digit
   */
  showPending(digit) {
    if (digit === null) {
      this._pending?.remove();
      this._pending = null;
      return;
    }
    if (!this._pending) {
      this._pending = document.createElement("span");
      this._pending.className = "table-die__pending";
      this._pending.setAttribute("aria-hidden", "true");
    }
    this._pending.textContent = `${digit}…`;
    this.content.append(this._pending);
  }

  get minSize() {
    return 24;
  }
}
