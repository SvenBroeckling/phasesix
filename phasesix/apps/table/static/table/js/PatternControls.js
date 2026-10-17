// @ts-check
import { derivedPatternColor, IMAGE_PATTERN, PATTERNS, patternUrl, readPattern } from "./clothPatterns.js";
import { t } from "./i18n.js";

/** @typedef {import("./types.js").TableInfo} TableInfo */
/** @typedef {import("./clothPatterns.js").PatternSettings} PatternSettings */

/**
 * The cloth pattern part of the settings dialog's table section (GM): a switch, swatches of the
 * bundled patterns and of the uploaded cloth image, the pattern colour (derived from the cloth's
 * colour unless chosen), its opacity and its scale. Changes go out as partial `pattern` patches,
 * which the server merges.
 */
export class PatternControls {
  /** @param {{update: (pattern: Partial<PatternSettings>) => void}} options */
  constructor({ update }) {
    this.update = update;
    /** @type {TableInfo | null} */
    this.table = null;

    this.element = document.createElement("fieldset");
    this.element.className = "table-panel__group table-pattern";
    const legend = document.createElement("legend");
    legend.textContent = t("pattern.title");

    this.enabled = checkbox();
    this.enabled.addEventListener("change", () => this.update({ enabled: this.enabled.checked }));
    const enabledField = field(t("pattern.enabled"), this.enabled, "is-check");

    this.details = document.createElement("div");
    this.details.className = "table-pattern__details";

    this.swatches = document.createElement("div");
    this.swatches.className = "table-pattern__swatches";
    this.swatches.setAttribute("role", "radiogroup");
    this.swatches.setAttribute("aria-label", t("pattern.choose"));
    /** @type {Map<string, HTMLButtonElement>} */
    this.buttons = new Map();
    for (const key of [...Object.keys(PATTERNS), IMAGE_PATTERN]) {
      const swatch = document.createElement("button");
      swatch.type = "button";
      swatch.className = "table-pattern__swatch";
      swatch.dataset.pattern = key;
      swatch.setAttribute("role", "radio");
      const label = key === IMAGE_PATTERN ? t("pattern.image") : t(PATTERNS[key].label);
      swatch.title = label;
      swatch.setAttribute("aria-label", label);
      const sample = document.createElement("span");
      sample.className = "table-pattern__sample";
      sample.setAttribute("aria-hidden", "true");
      if (key !== IMAGE_PATTERN) {
        const mask = `url("${patternUrl(key)}")`;
        sample.style.setProperty("mask-image", mask);
        sample.style.setProperty("-webkit-mask-image", mask);
        // A swatch shows the tile at half size, so a few repeats fit.
        const size = `${PATTERNS[key].size[0] / 2}px ${PATTERNS[key].size[1] / 2}px`;
        sample.style.setProperty("mask-size", size);
        sample.style.setProperty("-webkit-mask-size", size);
      }
      const name = document.createElement("span");
      name.className = "table-pattern__name";
      name.textContent = label;
      swatch.append(sample, name);
      swatch.addEventListener("click", () => this.update({ key }));
      this.swatches.append(swatch);
      this.buttons.set(key, swatch);
    }
    this.imageHint = document.createElement("p");
    this.imageHint.className = "table-panel__muted table-settings__hint";
    this.imageHint.textContent = t("pattern.imageHint");

    this.auto = checkbox();
    this.auto.addEventListener("change", () =>
      this.update({ color: this.auto.checked ? null : this.color.value }),
    );
    this.color = document.createElement("input");
    this.color.type = "color";
    this.color.addEventListener("change", () => this.update({ color: this.color.value }));
    const colorRow = document.createElement("span");
    colorRow.className = "table-pattern__color";
    const autoLabel = document.createElement("label");
    autoLabel.className = "table-pattern__auto";
    const autoText = document.createElement("span");
    autoText.textContent = t("pattern.auto");
    autoLabel.append(this.auto, autoText);
    colorRow.append(autoLabel, this.color);
    // A row, not a label: it holds the "auto" switch's own label.
    this.colorField = document.createElement("div");
    this.colorField.className = "table-panel__field";
    const colorText = document.createElement("span");
    colorText.textContent = t("pattern.color");
    this.color.setAttribute("aria-label", t("pattern.color"));
    this.colorField.append(colorText, colorRow);

    this.opacity = range(0, 100, 5);
    this.opacity.addEventListener("change", () => this.update({ opacity: Number(this.opacity.value) / 100 }));
    this.scale = range(25, 400, 25);
    this.scaleValue = document.createElement("output");
    this.scaleValue.className = "table-pattern__value";
    this.scale.addEventListener("input", () => (this.scaleValue.textContent = `${this.scale.value} %`));
    this.scale.addEventListener("change", () => this.update({ scale: Number(this.scale.value) / 100 }));
    const scaleRow = document.createElement("span");
    scaleRow.className = "table-pattern__range";
    scaleRow.append(this.scale, this.scaleValue);

    this.details.append(
      this.swatches,
      this.imageHint,
      this.colorField,
      field(t("pattern.opacity"), this.opacity),
      field(t("pattern.scale"), scaleRow),
    );
    this.element.append(legend, enabledField, this.details);
  }

  /** @param {TableInfo} table */
  show(table) {
    this.table = table;
    const pattern = readPattern(table.pattern);
    const background = table.background_color || "#171b22";
    const derived = derivedPatternColor(background);
    const hasImage = !!table.cloth_image_url;
    this.enabled.checked = pattern.enabled;
    this.details.hidden = !pattern.enabled;
    for (const [key, swatch] of this.buttons) {
      const selected = key === pattern.key;
      swatch.setAttribute("aria-checked", String(selected));
      swatch.classList.toggle("is-selected", selected);
      swatch.tabIndex = selected ? 0 : -1;
      swatch.style.setProperty("--pattern-bg", background);
      swatch.style.setProperty("--pattern-fg", key === pattern.key && pattern.color ? pattern.color : derived);
      if (key === IMAGE_PATTERN) {
        const sample = /** @type {HTMLElement} */ (swatch.firstElementChild);
        const url = table.cloth_image_url;
        sample.style.backgroundImage = url ? `url("${url.replace(/["\\]/g, "\\$&")}")` : "";
        swatch.disabled = !hasImage && !selected;
      }
    }
    const image = pattern.key === IMAGE_PATTERN;
    // The uploaded image keeps its own colours; it needs one first.
    this.imageHint.hidden = !(image && !hasImage);
    this.colorField.hidden = image;
    this.auto.checked = pattern.color === null;
    setValue(this.color, pattern.color || derived);
    this.color.disabled = pattern.color === null;
    setValue(this.opacity, Math.round(pattern.opacity * 100));
    setValue(this.scale, Math.round(pattern.scale * 100));
    this.scaleValue.textContent = `${Math.round(pattern.scale * 100)} %`;
  }
}

function checkbox() {
  const node = document.createElement("input");
  node.type = "checkbox";
  return node;
}

/**
 * @param {number} min
 * @param {number} max
 * @param {number} step
 */
function range(min, max, step) {
  const node = document.createElement("input");
  node.type = "range";
  node.min = String(min);
  node.max = String(max);
  node.step = String(step);
  return node;
}

/**
 * @param {string} label
 * @param {HTMLElement} control
 * @param {string} [modifier]
 */
function field(label, control, modifier = "") {
  const node = document.createElement("label");
  node.className = `table-panel__field ${modifier}`.trim();
  const text = document.createElement("span");
  text.textContent = label;
  node.append(text, control);
  return node;
}

/**
 * Set a control's value unless the user is editing it.
 * @param {HTMLInputElement} control
 * @param {string | number} value
 */
function setValue(control, value) {
  if (document.activeElement !== control) control.value = String(value);
}
