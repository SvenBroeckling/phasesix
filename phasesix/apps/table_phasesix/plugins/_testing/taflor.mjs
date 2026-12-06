// Where the host plugins' tests find Taflor: @taflor/testkit is not published yet, so it is imported
// from a Taflor checkout (docs/how-to/testing.md). TAFLOR_DIR names the checkout; without it the
// first `taflor/` beside one of this file's parent folders is taken (~/…/python/phasesix and
// ~/…/python/taflor side by side). The folder starts with `_`, so the server never loads or
// serves it as a plugin.
//
// Run the tests from the Django project folder (phasesix/):
//   node --test 'apps/table_phasesix/plugins/*/tests/test_*.mjs'
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

/** The Taflor checkout the tests run against. */
export function taflorDir() {
  const named = process.env.TAFLOR_DIR;
  if (named) {
    if (!existsSync(join(named, "testkit", "index.js"))) throw new Error(`TAFLOR_DIR=${named} holds no testkit/index.js`);
    return resolve(named);
  }
  for (let folder = dirname(fileURLToPath(import.meta.url)); ; folder = dirname(folder)) {
    const candidate = join(folder, "taflor");
    if (existsSync(join(candidate, "testkit", "index.js"))) return candidate;
    if (dirname(folder) === folder) break;
  }
  throw new Error("no Taflor checkout found: set TAFLOR_DIR to one");
}

/**
 * A module of the Taflor checkout, by its path in it.
 * @param {string} path  e.g. "testkit/index.js"
 */
export function fromTaflor(path) {
  return import(pathToFileURL(join(taflorDir(), path)).href);
}

/** The table client's module folder, as the testkit's client modules are. */
export const CLIENT_JS = "server/taflor_server/static/table/js/";
