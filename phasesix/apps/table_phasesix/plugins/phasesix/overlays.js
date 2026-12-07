// @ts-check
/**
 * PhaseSix's token overlays (Taflor `tokenOverlays`, since 0.8.0), drawn as Taflor's core drew them
 * built in up to 0.7. They use the core's keys, so they take the place of its own overlays on every
 * token, and its GM switches, so the GM keeps "Players see …" and the flags already set:
 *
 * - `status`: a character's status effects (`status_effects`) down its right edge as small discs,
 *   at most four, a fifth place counting the rest. Hidden from players by `hide_status`.
 * - `civic`: a character's civic score (`civic`, Sternlos) above its head, a pill of five stars, as
 *   many lit as it has, all unlit when it is unrated. Hidden from players by `hide_civic`.
 *
 * The server writes both keys (`providers/tokens.py`, `writable_by="server"`) and keeps them from
 * players while the GM's switch is on (`hidden_by`). The look is `overlays.css`.
 */

/** Stars in the civic pill. */
export const CIVIC_STARS = 5;
/** Status effect discs shown at most; with more, the last place counts the rest ("+3"). */
export const MAX_STATUS_BADGES = 4;
/** Colours a status effect may have (`StatusEffect.color_class` without `text-`). */
export const STATUS_COLORS = ["white", "info", "success", "primary", "secondary", "warning", "danger"];

const STATUS_ICON = /^(fas|far|fab) fa-[a-z0-9-]+$/;
const SVG = "http://www.w3.org/2000/svg";
const STAR = "M10 1.6l2.5 5.4 5.9.7-4.4 4 1.2 5.8L10 14.6 4.8 17.5 6 11.7 1.6 7.7l5.9-.7z";

/**
 * A character's civic score as the server sends it: 0 to 100, with 0 (unrated) to 5 stars. Null
 * for anything else (no stars shown).
 * @param {Record<string, any> | undefined} data
 * @returns {{score: number, stars: number} | null}
 */
export function readCivic(data) {
  const raw = data && data.civic;
  if (!raw || typeof raw !== "object") return null;
  const score = Number(raw.score);
  const stars = Number(raw.stars);
  if (!Number.isInteger(score) || !Number.isInteger(stars)) return null;
  return { score: Math.min(100, Math.max(0, score)), stars: Math.min(CIVIC_STARS, Math.max(0, stars)) };
}

/**
 * @typedef {Object} StatusEffect
 * @property {string} name  in the page's language
 * @property {string} icon  Font Awesome classes, e.g. "fas fa-tint"
 * @property {string} color  one of STATUS_COLORS
 * @property {number} value  how often it stacks, at least 1
 */

/**
 * A character's status effects, checked; [] for none. A name comes in the page's language, else
 * in English, else in any language it has.
 * @param {Record<string, any> | undefined} data
 * @returns {StatusEffect[]}
 */
export function readStatusEffects(data) {
  const raw = data && data.status_effects;
  if (!Array.isArray(raw)) return [];
  const lang = (document.documentElement.lang || "en").slice(0, 2);
  return raw
    .filter((effect) => effect && typeof effect === "object" && STATUS_ICON.test(effect.icon))
    .map((effect) => {
      const names = effect.name && typeof effect.name === "object" ? effect.name : {};
      const name = names[lang] || names.en || Object.values(names).find((n) => typeof n === "string" && n) || "";
      return {
        name: String(name),
        icon: effect.icon,
        color: STATUS_COLORS.includes(effect.color) ? effect.color : "white",
        value: Math.max(1, Math.min(99, Math.trunc(Number(effect.value)) || 1)),
      };
    });
}

/**
 * The civic stars, built once and kept: a change only toggles which stars are lit. Static,
 * nothing animates.
 * @param {{score: number, stars: number}} civic
 * @param {HTMLElement} element
 * @param {(key: string, vars?: Record<string, unknown>) => string} t
 */
export function renderCivic(civic, element, t) {
  if (!element.classList.contains("phasesix-civic")) {
    element.classList.add("phasesix-civic");
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("viewBox", `0 0 ${CIVIC_STARS * 20} 20`);
    svg.setAttribute("aria-hidden", "true");
    for (let index = 0; index < CIVIC_STARS; index++) {
      const path = document.createElementNS(SVG, "path");
      path.setAttribute("transform", `translate(${index * 20} 0)`);
      path.setAttribute("d", STAR);
      svg.append(path);
    }
    element.replaceChildren(svg);
  }
  element.classList.toggle("is-unrated", civic.stars === 0);
  element.title = civic.stars ? t("overlay.civic", { score: civic.score, stars: civic.stars }) : t("overlay.civicUnrated");
  element.querySelectorAll("path").forEach((path, index) => {
    path.classList.toggle("is-lit", index < civic.stars);
  });
}

/**
 * The status effect discs: the effect's icon in its colour on a dark disc, how often it stacks in
 * the corner. Rebuilt only when the effects change. Static.
 * @param {StatusEffect[]} effects
 * @param {HTMLElement} element
 * @param {(key: string, vars?: Record<string, unknown>) => string} t
 */
export function renderStatus(effects, element, t) {
  element.classList.add("phasesix-status");
  const key = JSON.stringify(effects);
  if (element.dataset.effects === key) return;
  element.dataset.effects = key;
  const shown = effects.length > MAX_STATUS_BADGES ? effects.slice(0, MAX_STATUS_BADGES - 1) : effects;
  element.replaceChildren(
    ...shown.map((effect) => {
      const badge = document.createElement("span");
      badge.className = "phasesix-status__badge";
      badge.dataset.color = effect.color;
      const icon = document.createElement("i");
      icon.className = effect.icon;
      icon.setAttribute("aria-hidden", "true");
      badge.append(icon);
      if (effect.value > 1) {
        const count = document.createElement("span");
        count.className = "phasesix-status__count";
        count.textContent = String(effect.value);
        badge.append(count);
      }
      const label = effect.value > 1 ? `${effect.name}: ${effect.value}` : effect.name;
      badge.title = label;
      badge.setAttribute("role", "img");
      badge.setAttribute("aria-label", label);
      return badge;
    }),
  );
  const rest = effects.length - shown.length;
  if (rest > 0) {
    const more = document.createElement("span");
    more.className = "phasesix-status__badge phasesix-status__more";
    more.textContent = `+${rest}`;
    more.title = effects.slice(shown.length).map((effect) => effect.name).join(", ");
    more.setAttribute("role", "img");
    more.setAttribute("aria-label", t("overlay.statusMore", { count: rest }));
    element.append(more);
  }
}

/**
 * Register both overlays, status first: the GM's switches list status effects before civic stars,
 * as the core's did.
 *
 * A def's `label` is the switch's "<label>" in "Players see <label>". The core looks it up in its
 * own labels only, so the def gets the text in the user's language rather than a key of this
 * plugin.
 * @param {any} ctx  the plugin's context
 */
export function registerOverlays(ctx) {
  const t = ctx.plugin.t;
  ctx.registry.tokenOverlays.register("status", {
    label: t("overlay.statusEffects"),
    slot: "right",
    key: "status_effects",
    hiddenBy: "hide_status",
    when: (/** @type {any} */ token) => readStatusEffects(token.data).length > 0,
    render: (/** @type {any} */ token, /** @type {HTMLElement} */ element) => renderStatus(readStatusEffects(token.data), element, t),
  });
  ctx.registry.tokenOverlays.register("civic", {
    label: t("overlay.civicStars"),
    slot: "above",
    key: "civic",
    hiddenBy: "hide_civic",
    when: (/** @type {any} */ token) => readCivic(token.data) !== null,
    render: (/** @type {any} */ token, /** @type {HTMLElement} */ element) =>
      renderCivic(/** @type {{score: number, stars: number}} */ (readCivic(token.data)), element, t),
  });
}
