// @ts-check
/**
 * Host plugin `phasesix` (TABLE_HOST_PLUGIN_DIRS): PhaseSix's dice in the tray and the dice log.
 * The server's dice system `phasesix` rolls; this plugin reads its results (`dice.js`):
 *
 * - `dice.classify` colours a die's chip: megacrit from 17, crit from 11, else success or fail
 *   against the roll's minimum, all from `ext.phasesix` ({minimum, can_crit});
 * - `dice.summary` writes "Successes: N (on M+)" under the total;
 * - the `diceSystems` entry `phasesix:phasesix` rolls PhaseSix dice on pages without a server.
 *
 * Foe badges, civic stars and status effects are drawn by Taflor's core, not here.
 */
import { classify, evaluate, initiative, parse, summaryWith } from "./dice.js";

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    ctx.hooks.provide("dice.classify", classify);
    ctx.hooks.provide("dice.summary", summaryWith(ctx.plugin.t));
    ctx.registry.diceSystems.register("phasesix", { label: "dice.system", parse, evaluate, initiative });
  },
};
