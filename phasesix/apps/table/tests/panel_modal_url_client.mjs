// The site modal that the character panel's portrait opens from a sidebar (sidebar_right.js) takes
// only a URL on this site: modals_sidebars/js/common.js `sameOriginUrl`.
import assert from "node:assert/strict";

globalThis.window = { location: { origin: "http://campaign.test", href: "http://campaign.test/campaigns/saga" } };
const { sameOriginUrl } = await import("../../modals_sidebars/static/modals_sidebars/js/common.js");

for (const url of [
  "/campaigns/sidebar/character/7/character_portrait",
  "http://campaign.test/campaigns/sidebar/character/7/character_portrait",
  "sidebar/character/7/character_portrait",
]) {
  assert.equal(sameOriginUrl(url), url, url);
}
for (const url of [
  "//evil.test/x",
  "/\\evil.test/x",
  "https://evil.test/x",
  "http://campaign.test:8080/x",
  "javascript:alert(1)",
  "",
  null,
  undefined,
]) {
  assert.equal(sameOriginUrl(url), null, String(url));
}
