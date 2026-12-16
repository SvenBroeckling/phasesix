// @ts-check
/**
 * The pack's movement trails: the distance from mark to mark in screen px, how long a mark lives
 * and how far it strays. The marks themselves are in `dystopia-b.css`
 * (`.table-token-trail--dystopia-pack--<name>`).
 */

/** @type {Record<string, {spacing: number, lifetime: number, scatter: number, sparse?: boolean}>} */
export const TRAILS = {
  neonstreak: { spacing: 8, lifetime: 1000, scatter: 0 },
  ashprints: { spacing: 25, lifetime: 2000, scatter: 0, sparse: true },
  pixels: { spacing: 12, lifetime: 1100, scatter: 7 },
  oilprints: { spacing: 26, lifetime: 2000, scatter: 0, sparse: true },
  tracked: { spacing: 32, lifetime: 1800, scatter: 0, sparse: true },
};
