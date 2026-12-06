// The skin-phasesix plugin's tests, through @taflor/testkit (Taflor SPEC §7.15): the four brand
// skins start as the page's loader starts them, their tokens pass the core's checks, and their
// stylesheets only reach for fonts of the plugin and class names Taflor's table still has.
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { CLIENT_JS, fromTaflor, taflorDir } from "../../_testing/taflor.mjs";

const { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } = await fromTaflor("testkit/index.js");
const { skinDefProblem } = await fromTaflor(`${CLIENT_JS}plugins/skinDefs.js`);

const dir = join(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = readManifest(dir);
const BRANDS = ["phasesix", "nexus", "tirakan", "sternlos"];
const skins = JSON.parse(readFileSync(join(dir, "skins.json"), "utf8"));
const labels = (lang) => JSON.parse(readFileSync(join(dir, "i18n", `${lang}.json`), "utf8"));

test("the manifest is valid; it registers the four brand skins as skin-phasesix:<brand>", async () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  const mounted = await mountPlugin(manifest, { dir, bundled: true });
  assertRegisteredAsDeclared(mounted.registry, { ...manifest, bundled: true });
  assertOwnNamespace({ registries: mounted.registry, calls: mounted.sync.calls }, { ...manifest, bundled: true });
  const registry = mounted.registry.registry("skins");
  for (const brand of BRANDS) {
    const def = registry.get(`skin-phasesix:${brand}`);
    assert.ok(def, brand);
    assert.deepEqual(def.tokens, skins[brand].tokens, brand);
    assert.match(def.stylesheet, new RegExp(`${brand}\\.css`), brand);
  }
  assert.equal(registry.has("phasesix"), false, "a bare name is the core's");
  assert.deepEqual(mounted.reports, []);
  await mounted.unmount();
  assert.equal(registry.get("skin-phasesix:phasesix"), undefined);
});

test("every skin's tokens pass the core's checks, and every skin has a label in both languages", () => {
  assert.deepEqual(Object.keys(skins), BRANDS);
  for (const brand of BRANDS) {
    assert.equal(skinDefProblem(skins[brand]), null, brand);
    for (const lang of ["en", "de"]) assert.equal(typeof labels(lang)[skins[brand].label], "string", `${brand} ${lang}`);
  }
});

test("the stylesheets load only the plugin's own fonts, all of which exist", () => {
  const used = new Set();
  for (const brand of BRANDS) {
    const css = readFileSync(join(dir, skins[brand].stylesheet), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    assert.doesNotMatch(css, /data-table-brand|@import|https?:/, brand);
    for (const [, url] of css.matchAll(/url\("([^"]+)"\)/g)) {
      assert.match(url, /^fonts\/[\w.-]+\.woff2$/, `${brand}: ${url}`);
      assert.ok(existsSync(join(dir, url)), `${brand}: ${url}`);
      used.add(url.slice("fonts/".length));
    }
    // The brand's heading face comes with its stylesheet.
    const heading = skins[brand].tokens["--table-heading-font"].split(", ")[0];
    assert.match(css, new RegExp(`font-family: ${heading};`), brand);
  }
  const shipped = readdirSync(join(dir, "fonts")).filter((name) => name.endsWith(".woff2"));
  assert.deepEqual(shipped.filter((name) => !used.has(name)), [], "no font file is shipped unused");
});

test("every rule but the fonts applies only to a table in its skin (Taflor's data-skin)", () => {
  for (const brand of BRANDS) {
    const scope = `.table-root[data-skin="skin-phasesix--${brand}"]`;
    const css = readFileSync(join(dir, skins[brand].stylesheet), "utf8")
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .replace(/@font-face\s*\{[^}]*\}/g, "");
    const selectors = [...css.matchAll(/([^{};]+)\{/g)].map(([, head]) => head.trim()).filter((head) => !head.startsWith("@"));
    assert.ok(selectors.length > 0, brand);
    for (const selector of selectors.flatMap((head) => head.split(","))) {
      assert.ok(selector.trim().startsWith(scope), `${brand}: ${selector.trim()}`);
    }
  }
});

test("every class the stylesheets style still exists in Taflor's table", () => {
  const roots = [join(taflorDir(), "server/taflor_server/static/table/css"), join(taflorDir(), "server/taflor_server/plugins")];
  const taflorCss = roots
    .flatMap((root) => readdirSync(root, { recursive: true }).filter((name) => String(name).endsWith(".css") && !String(name).includes("_bundle")).map((name) => join(root, String(name))))
    .map((path) => readFileSync(path, "utf8"))
    .join("\n");
  for (const brand of BRANDS) {
    const css = readFileSync(join(dir, skins[brand].stylesheet), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    for (const [, name] of css.matchAll(/\.(table-[\w-]+)/g)) {
      assert.ok(taflorCss.includes(`.${name}`), `${brand}: .${name} is not in Taflor's CSS`);
    }
  }
});
