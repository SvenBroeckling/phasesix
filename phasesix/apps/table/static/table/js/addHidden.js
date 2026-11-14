// @ts-check
import { t } from "./i18n.js";
import { readStoredFlag, writeStoredFlag } from "./storedFlag.js";

/** Off is stored; on (hidden) is the default. */
const ADD_HIDDEN_KEY = "table:add-hidden";

/** The switch as set on this page, for when storage refuses it. @type {boolean | null} */
let addHiddenSetting = null;

/** Whether the adventure and world pickers add their pictures and notes hidden from the players. */
export function addHidden() {
  return addHiddenSetting ?? readStoredFlag(ADD_HIDDEN_KEY, true);
}

/** @param {boolean} hidden */
function setAddHidden(hidden) {
  addHiddenSetting = hidden;
  writeStoredFlag(ADD_HIDDEN_KEY, hidden, true);
}

/**
 * The pickers' "Add hidden" switch, shared by both: switching it in one switches the other.
 * `sync()` shows the current setting again, e.g. when a picker opens.
 */
export function addHiddenSwitch() {
  const element = document.createElement("label");
  element.className = "table-adventure-picker__hidden";
  element.title = t("adventure.addHiddenHint");
  const input = document.createElement("input");
  input.type = "checkbox";
  input.checked = addHidden();
  input.addEventListener("change", () => setAddHidden(input.checked));
  const label = document.createElement("span");
  label.textContent = t("adventure.addHidden");
  element.append(input, label);
  return { element, input, sync: () => (input.checked = addHidden()) };
}
