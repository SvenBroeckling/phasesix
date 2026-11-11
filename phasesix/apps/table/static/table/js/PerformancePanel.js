// @ts-check
import {
  browserEngine,
  effectsByCost,
  effectsReduced,
  EFFECTS_EVENT,
  effectSwitchedOn,
  motionReduced,
  setEffectSwitch,
  setReduceEffects,
  setTokenTrailStyle,
  tokenTrailStyle,
  TOKEN_TRAIL_STYLES,
} from "./effectSettings.js";
import { t } from "./i18n.js";

/**
 * The settings dialog's "Performance" tab, for everyone: "reduce effects" on top, then a switch
 * per effect, most expensive first in this browser, each with its cost and what "off" looks
 * like. Everything applies at once and only on this device (effectSettings.js).
 */
export class PerformancePanel {
  constructor() {
    this.element = document.createElement("div");
    this.element.className = "table-perf";
    this.reduce = switchInput();
    this.reduceHint = element("p", "table-panel__muted table-settings__hint", t("perf.reduceHint"));
    this.reduceHint.id = "table-perf-reduce-hint";
    this.reduce.setAttribute("aria-describedby", this.reduceHint.id);
    this.reduce.addEventListener("change", () => setReduceEffects(this.reduce.checked));
    const reduce = element("label", "table-perf__switch is-master");
    reduce.append(this.reduce, element("span", "table-perf__name", t("dice.reduce")));

    this.trailSelect = document.createElement("select");
    for (const style of TOKEN_TRAIL_STYLES) {
      const option = document.createElement("option");
      option.value = style;
      option.textContent = t(`trail.${style}`);
      this.trailSelect.append(option);
    }
    this.trailSelect.addEventListener("change", () => setTokenTrailStyle(this.trailSelect.value));
    const trailField = element("label", "table-panel__field");
    trailField.append(element("span", "", t("trail.style")), this.trailSelect);
    const trailHint = element("p", "table-panel__muted table-settings__hint", t("trail.hint"));
    trailHint.id = "table-perf-trail-hint";
    this.trailSelect.setAttribute("aria-describedby", trailHint.id);

    const engine = browserEngine();
    /** @type {Map<string, {input: HTMLInputElement, row: HTMLElement, reduced: boolean}>} */
    this.switches = new Map();
    const list = element("ul", "table-perf__list");
    for (const effect of effectsByCost(engine)) {
      const input = switchInput();
      input.addEventListener("change", () => setEffectSwitch(effect.key, input.checked));
      const cost = effect.cost[engine];
      const label = element("label", "table-perf__switch");
      label.append(
        input,
        element("span", "table-perf__name", t(/** @type {any} */ (`perf.${effect.key}`))),
        element("span", `table-perf__cost is-${cost}`, t(/** @type {any} */ (`perf.cost.${cost}`))),
      );
      const hint = element("p", "table-panel__muted table-settings__hint table-perf__hint", t(/** @type {any} */ (`perf.${effect.key}.hint`)));
      hint.id = `table-perf-hint-${effect.key}`;
      input.setAttribute("aria-describedby", hint.id);
      const row = element("li", "table-perf__effect");
      row.append(label, hint);
      list.append(row);
      this.switches.set(effect.key, { input, row, reduced: effect.reduced });
    }

    this.element.append(
      element("p", "table-panel__muted table-settings__hint", t("perf.intro")),
      group(t("perf.master"), reduce, this.reduceHint),
      group(t("trail.title"), trailField, trailHint),
      group(t("perf.list"), element("p", "table-panel__muted table-settings__hint", t("perf.listHint")), list),
    );
    this.show();
    const refresh = () => this.show();
    window.addEventListener(EFFECTS_EVENT, refresh);
    window.addEventListener("storage", refresh);
    window.matchMedia?.("(prefers-reduced-motion: reduce)").addEventListener?.("change", refresh);
  }

  /** The current switches (when the tab opens, and after every change on this device). */
  show() {
    const reduced = effectsReduced();
    const system = motionReduced();
    this.reduce.checked = reduced;
    // The system's setting can't be overruled here.
    this.reduce.disabled = system;
    this.reduceHint.textContent = t(system ? "perf.reduceSystem" : "perf.reduceHint");
    this.trailSelect.value = tokenTrailStyle();
    for (const [key, { input, row, reduced: covered }] of this.switches) {
      const held = covered && reduced;
      input.checked = effectSwitchedOn(key) && !held;
      input.disabled = held;
      row.classList.toggle("is-held", held);
    }
  }
}

function switchInput() {
  const input = document.createElement("input");
  input.type = "checkbox";
  input.setAttribute("role", "switch");
  return input;
}

/**
 * @param {string} tag
 * @param {string} className
 * @param {string} [text]
 */
function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/**
 * @param {string} legend
 * @param {...HTMLElement} children
 */
function group(legend, ...children) {
  const node = document.createElement("fieldset");
  node.className = "table-panel__group";
  const title = document.createElement("legend");
  title.textContent = legend;
  node.append(title, ...children);
  return node;
}
