// @ts-check
/**
 * The pack's note papers, each with the font it is written in until the note names another, and the
 * names of its fonts and inks. How they look is in `dystopia-b.css`, where the fonts' faces are too
 * (`fonts/README.md` names their sources).
 */

/** @type {Record<string, {font: string}>} */
export const PAPERS = {
  decree: { font: "dystopia-pack:stencil" },
  dossier: { font: "dystopia-pack:typewriter" },
  terminal: { font: "dystopia-pack:terminal" },
  charredpage: { font: "dystopia-pack:typewriter" },
  bountyscreen: { font: "dystopia-pack:terminal" },
};

export const FONTS = ["terminal", "stencil", "typewriter", "propaganda", "glitch"];

export const INKS = ["neonpink", "neoncyan", "phosphor", "stampred", "ash"];
