// @ts-check
import { t, tOr } from "./i18n.js";

/** The span of a foe's tier (`Foe.TIER_MIN`, `Foe.TIER_MAX`). */
export const TIERS = [1, 2, 3, 4];
/** A foe's roles in the rulebook's order (`Foe.Role`); their names are labels `foe.role.<value>`. */
export const ROLES = ["minion", "horde", "standard", "bruiser", "ranged", "skulk", "support", "leader", "solo", "social"];

/**
 * The tier as rising bars, filled up to it, like the site's foe badges (rules/_foe_badges.html):
 * the danger reads from the form, not from a colour. Decorative; the caller names the tier.
 * @param {number} filled  0 for an empty meter
 */
export function tierMeter(filled) {
  const meter = document.createElement("span");
  meter.className = "table-foe-tier__meter";
  meter.setAttribute("aria-hidden", "true");
  for (const step of TIERS) {
    const bar = document.createElement("span");
    if (step <= filled) bar.className = "is-on";
    meter.append(bar);
  }
  return meter;
}

/**
 * A role's name: the label of its value, else what the server sent.
 * @param {string} role
 * @param {string | null | undefined} [display]
 */
export function roleName(role, display) {
  return tOr(`foe.role.${role}`, display || role);
}

/**
 * A foe's role and tier as two small badges, or null when it has neither. The tier reads as on
 * the site's badges (rules/_foe_badges.html): its bars and "Tier N", with "Tier N of 4" for
 * screen readers and as the title.
 * @param {{role?: string | null, role_display?: string | null, tier?: number | null}} foe
 * @returns {HTMLElement | null}
 */
export function foeBadges(foe) {
  const tier = Number.isInteger(foe.tier) ? /** @type {number} */ (foe.tier) : 0;
  if (!foe.role && !tier) return null;
  const badges = document.createElement("span");
  badges.className = "table-foe-badges";
  if (foe.role) {
    const role = document.createElement("span");
    role.className = "table-foe-badge";
    role.textContent = roleName(foe.role, foe.role_display);
    badges.append(role);
  }
  if (tier) {
    const badge = document.createElement("span");
    badge.className = `table-foe-badge table-foe-tier is-tier-${tier}`;
    badge.title = t("foe.tierOf", { tier, max: TIERS.length });
    const name = document.createElement("span");
    name.setAttribute("aria-hidden", "true");
    name.textContent = t("foe.tierN", { tier });
    const spoken = document.createElement("span");
    spoken.className = "table-visually-hidden";
    spoken.textContent = t("foe.tierOf", { tier, max: TIERS.length });
    badge.append(tierMeter(tier), name, spoken);
    badges.append(badge);
  }
  return badges;
}
