// LooksPanel: the movement trail is saved like the frame and the ping style, and a trail this
// browser still holds from the time it was a device setting goes to the server once.
import assert from "node:assert/strict";

const storage = new Map();
globalThis.document = { documentElement: { lang: "en" } };
globalThis.window = {
  localStorage: {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: (key) => storage.delete(key),
  },
  addEventListener() {},
};
/** The requests sent, and how the server answers the next ones. */
const requests = [];
let answer = (body) => ({ status: 200, body: { ...SERVER, ...body } });
let SERVER = { token_frame: "classic", ping_style: "ripple", color: "", cursor_style: "arrow", trail_style: "steps" };
globalThis.fetch = async (url, init = {}) => {
  const sent = init.body ? JSON.parse(init.body) : null;
  requests.push({ url, method: init.method || "GET", body: sent, csrf: init.headers?.["X-CSRFToken"] });
  const { status, body } = answer(sent);
  if (status === 200) SERVER = body;
  return {
    ok: status === 200, status, statusText: "", type: "basic", redirected: false,
    headers: { get: () => "application/json" },
    json: async () => body,
  };
};

const { LEGACY_TOKEN_TRAIL_STYLE_KEY: KEY } = await import("../static/table/js/effectSettings.js");
const { LooksPanel } = await import("../static/table/js/LooksPanel.js");

/**
 * The panel's real methods on a panel without the DOM: what it shows and tells is recorded.
 * @param {{url?: string, trail?: string}} [options]
 */
function panel({ url = "/table/preferences/", trail = "steps" } = {}) {
  const fake = Object.create(LooksPanel.prototype);
  Object.assign(fake, {
    url,
    csrfToken: "token",
    saved: { token_frame: "classic", ping_style: "ripple", color: "", cursor_style: "arrow", trail_style: trail },
    _queue: Promise.resolve(),
    _pending: 0,
    shown: [],
    told: [],
    statuses: [],
    notices: [],
    onFrame() {},
    onPingStyle() {},
    onColor() {},
    onTrailStyle: (style) => fake.told.push(style),
    notify: (message) => fake.notices.push(message),
    _show: (prefs) => fake.shown.push(prefs.trail_style),
    _setStatus: (text, state) => fake.statuses.push(state),
  });
  return fake;
}
const reset = (trail = "steps") => {
  requests.length = 0;
  SERVER = { ...SERVER, trail_style: trail };
  answer = (body) => ({ status: 200, body: { ...SERVER, ...body } });
};

// A choice of the Appearance panel: shown for the user's own moves at once, saved on the server
// with the same status as the frame and the ping style.
reset();
let looks = panel();
await looks._save({ trail_style: "sparks" });
assert.deepEqual(requests, [{ url: "/table/preferences/", method: "POST", body: { trail_style: "sparks" }, csrf: "token" }]);
assert.deepEqual(looks.told, ["sparks"]);
assert.deepEqual(looks.statuses, ["busy", "ok"]);
assert.equal(looks.saved.trail_style, "sparks");
assert.deepEqual(looks.shown, ["sparks"]);
// A failed save says so and puts the trail back, on the tile and for the user's moves.
answer = () => ({ status: 400, body: { error: "Unknown trail style." } });
await looks._save({ trail_style: "wake" });
assert.deepEqual(looks.told, ["sparks", "wake", "sparks"]);
assert.deepEqual(looks.statuses.slice(-2), ["busy", "error"]);
assert.equal(looks.notices.length, 1);
assert.match(looks.notices[0], /Unknown trail style\./);
assert.equal(looks.saved.trail_style, "sparks");
assert.equal(looks.shown.at(-1), "sparks");
// Without a url (the sandbox) the choice lasts for the page: nothing is sent.
reset();
looks = panel({ url: "" });
await looks._save({ trail_style: "rainbow" });
assert.equal(requests.length, 0);
assert.deepEqual(looks.told, ["rainbow"]);
assert.equal(looks.saved.trail_style, "rainbow");
assert.equal(storage.size, 0, "the browser keeps no trail");

// An old device choice goes to the server once, quietly, while the server has the default.
reset();
storage.set(KEY, "wake");
looks = panel();
looks._adoptLegacyTrail();
await looks._queue;
assert.deepEqual(requests, [{ url: "/table/preferences/", method: "POST", body: { trail_style: "wake" }, csrf: "token" }]);
assert.equal(storage.has(KEY), false, "the key is dropped once the server has it");
assert.equal(looks.saved.trail_style, "wake");
assert.deepEqual(looks.told, ["wake"]);
assert.deepEqual(looks.shown, ["wake"]);
assert.deepEqual(looks.statuses, [], "nobody asked for a save: no status");
// The next page finds no key and sends nothing.
requests.length = 0;
looks = panel({ trail: "wake" });
looks._adoptLegacyTrail();
await looks._queue;
assert.equal(requests.length, 0);

// A trail chosen on the server since wins; the old default and a retired name are just dropped.
for (const [legacy, trail] of [["wake", "sparks"], ["wake", "none"], ["steps", "steps"], ["obsolete", "steps"], ["", "steps"]]) {
  reset(trail);
  storage.set(KEY, legacy);
  looks = panel({ trail });
  looks._adoptLegacyTrail();
  await looks._queue;
  assert.equal(requests.length, 0, `${legacy} over ${trail} is not sent`);
  assert.equal(storage.has(KEY), false);
  assert.equal(looks.saved.trail_style, trail);
  assert.deepEqual(looks.told, []);
}

// A failed upload (offline, logged out) keeps the choice for the next visit and stays quiet.
reset();
storage.set(KEY, "stars");
answer = () => ({ status: 403, body: { error: "Forbidden" } });
looks = panel();
looks._adoptLegacyTrail();
await looks._queue;
assert.equal(requests.length, 1);
assert.equal(storage.get(KEY), "stars");
assert.equal(looks.saved.trail_style, "steps");
assert.deepEqual([looks.told, looks.statuses, looks.notices], [[], [], []]);
// The sandbox has no server: the choice waits for a real table.
reset();
looks = panel({ url: "" });
looks._adoptLegacyTrail();
await looks._queue;
assert.equal(requests.length, 0);
assert.equal(storage.get(KEY), "stars");
// A save the user makes meanwhile is not overwritten on the tile by the upload's answer.
reset();
looks = panel();
looks._adoptLegacyTrail();
const saving = looks._save({ trail_style: "rainbow" });
await saving;
assert.deepEqual(requests.map((request) => request.body.trail_style), ["stars", "rainbow"]);
assert.equal(looks.saved.trail_style, "rainbow");
assert.deepEqual(looks.shown, ["rainbow"], "only the user's own save shows");
assert.equal(looks.told.at(-1), "rainbow");
assert.equal(storage.has(KEY), false);


// The frame section's hint for a game master whose frame the GM's tokens do not wear here (the
// second game master of a master plot's table): shown whenever the panel shows the preferences.
{
  const hint = { hidden: true };
  const shown = (foreign) => {
    const fake = Object.create(LooksPanel.prototype);
    Object.assign(fake, {
      frameInputs: new Map(), pingInputs: new Map(), _sectionShows: [],
      frameSection: { current: {} }, pingSection: { current: {} },
      frameOwnerHint: hint, foreignGmFrame: () => foreign,
      _showColor() {}, _recolorPings() {}, _showTrail() {},
    });
    fake._show({ token_frame: "neon", ping_style: "ripple", color: "", cursor_style: "arrow", trail_style: "steps" });
    return hint.hidden;
  };
  assert.equal(shown(true), false, "the other game master reads why their frame does not show here");
  assert.equal(shown(false), true, "the table's owner and players read no hint");
}
