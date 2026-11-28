// The preview client (js/preview/): which objects it puts on the table with and without
// spoilers, the snapshot sync that changes nothing, and the bar's spoiler switch.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= { documentElement: { lang: "en" } };

const { Access } = await import("../../static/table/js/access.js");
const { PreviewSync } = await import("../../static/table/js/preview/PreviewSync.js");
const { SpoilerSwitch } = await import("../../static/table/js/preview/SpoilerSwitch.js");
const { isSecret, shown, veilOf, VEIL_KIND } = await import("../../static/table/js/preview/veil.js");

const PREVIEW = { user_id: null, is_gm: false, role: "preview" };

/** An object as the server sends it. */
const row = (id, kind, fields = {}) => ({
  id, kind, name: `Name of ${id}`, x: 10, y: 20, width: 64, height: 48, rotation: 15, z: 3, layer: "tokens",
  hidden: false, fogged: false, locked: true, url: `/media/${id}.png`, controlled_by: [7], character_id: 5,
  foe_id: null, character_foe_id: null, character_vehicle_id: null, owner_character_id: null, html: `<p>${id}</p>`, created_by_id: 1,
  data: { text: `Text of ${id}`, border: "red" }, ...fields,
});
const OBJECTS = [
  row("open", "token"),
  row("hidden", "token", { hidden: true }),
  row("fogged", "image", { fogged: true, layer: "objects" }),
  row("info", "gminfo", { hidden: true, layer: "objects" }),
  row("map", "map", { layer: "map", fog: "abc" }),
];
const SECRET = ["hidden", "fogged", "info"];

const snapshot = (objects = OBJECTS) => new PreviewSync({ table: { id: 1, name: "Inn" }, me: PREVIEW, objects, portraitUrl: "/table/1/preview/portrait/{id}/" });
/** Collect what a sync sends. */
const listen = (sync) => {
  const messages = [];
  sync.on("message", (message) => messages.push(message));
  return messages;
};
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

test("a silhouette carries where an object lies and nothing of what it is", () => {
  assert.deepEqual(OBJECTS.filter(isSecret).map((object) => object.id), SECRET);
  for (const object of OBJECTS.filter(isSecret)) {
    const veil = veilOf(object);
    const { id, x, y, width, height, rotation, z } = object;
    assert.deepEqual(
      veil,
      {
        id, kind: VEIL_KIND, name: "", x, y, width, height, rotation, z,
        // GM info is a sealed pin, above everything like GM info itself.
        layer: object.kind === "gminfo" ? "tokens" : object.layer,
        hidden: false, locked: false, url: null, controlled_by: [], character_id: null, foe_id: null,
        character_foe_id: null, character_vehicle_id: null, owner_character_id: null, data: object.kind === "gminfo" ? { sealed: true } : {},
      },
      object.id,
    );
    // Nothing of the object's own words or files is left anywhere in it.
    const text = JSON.stringify(veil);
    for (const secret of [object.name, object.url, object.html, object.data.text]) assert.ok(!text.includes(secret), secret);
  }
  // Without spoilers the secret objects are silhouettes, the others untouched copies; with
  // spoilers everything is as the server sent it.
  const sealed = shown(OBJECTS, false);
  assert.deepEqual(sealed.map((object) => object.kind), ["token", VEIL_KIND, VEIL_KIND, VEIL_KIND, "map"]);
  assert.deepEqual(sealed[0], OBJECTS[0]);
  assert.notEqual(sealed[0], OBJECTS[0]);
  assert.deepEqual(shown(OBJECTS, true), OBJECTS);
});

test("the snapshot sync answers once, swaps the secret objects and changes nothing", async () => {
  const sync = snapshot();
  const messages = listen(sync);
  const statuses = [];
  sync.on("status", (status) => statuses.push(status));
  assert.equal(sync.secretCount, 3);

  sync.connect();
  assert.deepEqual(messages, [], "the state comes after connect returned");
  await tick();
  assert.deepEqual(statuses, ["offline"]);
  const [state] = messages;
  assert.equal(messages.length, 1);
  assert.equal(state.type, "state");
  assert.deepEqual(state.me, PREVIEW);
  assert.deepEqual(state.objects, shown(OBJECTS, false));
  assert.deepEqual([state.showcase, state.combat, state.saved_views], [null, null, []]);

  // Spoilers: one upsert per secret object, the real one; again off: its silhouette.
  messages.length = 0;
  sync.setSpoilers(true);
  sync.setSpoilers(true);
  assert.deepEqual(messages.map((message) => [message.type, message.object.id, message.object.kind]), [
    ["object.upserted", "hidden", "token"],
    ["object.upserted", "fogged", "image"],
    ["object.upserted", "info", "gminfo"],
  ]);
  assert.deepEqual(messages[0].object, OBJECTS[1]);
  messages.length = 0;
  sync.setSpoilers(false);
  assert.deepEqual(messages.map((message) => message.object), SECRET.map((id) => veilOf(OBJECTS.find((object) => object.id === id))));

  // Nothing a client could call changes the snapshot or is answered.
  messages.length = 0;
  sync.update("open", { x: 99 });
  sync.preview("open", { x: 99 });
  sync.delete("open");
  sync.updateTable({ name: "Other" });
  sync.setSavedViews([{ id: "a", name: "A", x: 0, y: 0, scale: 1 }]);
  sync.showcase({ character_id: 5 });
  sync.combat({ type: "combat.begin" });
  sync.fogReset("map");
  sync.removeBattlemap("map");
  sync.ping(1, 2);
  assert.equal(await sync.create("note", {}), null);
  assert.deepEqual(await sync.duplicate(["open"], 0, 0), []);
  assert.deepEqual(await sync.convert(["open"], "gminfo"), []);
  for (const refused of [sync.upload(), sync.setCloth(), sync.addFromPlot(), sync.addFromWorld()]) {
    await assert.rejects(refused, { message: "This table is read-only right now, so nothing was changed." });
  }
  await tick();
  assert.deepEqual(messages, []);
  assert.deepEqual(sync.objects, OBJECTS);
});

test("a hidden token has a portrait only with spoilers", async (context) => {
  const requests = [];
  context.mock.method(globalThis, "fetch", async (url) => {
    requests.push(url);
    return { ok: true, status: 200, type: "basic", redirected: false, headers: new Map([["Content-Type", "application/json"]]), json: async () => ({ image_url: "/media/whole.jpg" }) };
  });
  const sync = snapshot();

  assert.equal(await sync.fetchPortrait("hidden"), null);
  assert.equal(await sync.fetchPortrait("unknown"), null);
  assert.deepEqual(requests, []);
  assert.equal(sync.showsSecretPortrait, false);
  assert.equal(await sync.fetchPortrait("open"), "/media/whole.jpg");
  assert.equal(sync.showsSecretPortrait, false);
  sync.setSpoilers(true);
  assert.equal(await sync.fetchPortrait("hidden"), "/media/whole.jpg");
  assert.deepEqual(requests, ["/table/1/preview/portrait/open/", "/table/1/preview/portrait/hidden/"]);
  // The portrait asked for last is a hidden token's: what sealing has to close (main.js).
  assert.equal(sync.showsSecretPortrait, true);
  assert.equal(await sync.fetchPortrait("open"), "/media/whole.jpg");
  assert.equal(sync.showsSecretPortrait, false);
});

/** A bar element as the switch uses it. */
function element(dataset = {}, children = {}) {
  const attributes = new Map();
  const listeners = new Map();
  return {
    hidden: true,
    id: dataset.id || "",
    dataset,
    textContent: "",
    setAttribute: (name, value) => attributes.set(name, value),
    getAttribute: (name) => attributes.get(name) ?? null,
    removeAttribute: (name) => attributes.delete(name),
    addEventListener: (type, handler) => listeners.set(type, handler),
    querySelector: (selector) => children[selector] || null,
    click: () => listeners.get("click")?.(),
  };
}

test("the spoiler switch seals the table by default and opens it on request", () => {
  const sync = snapshot();
  const access = new Access({ role: "preview", me: PREVIEW });
  const hidden = { data: { hidden: true } };
  // Before the page seals it, a preview sees the GM's content (the dev harness's `?preview`).
  assert.equal(access.seesHidden, true);
  const label = element();
  const button = element({ labelShow: "Show spoilers", labelHide: "Hide spoilers" }, { "[data-preview-spoilers-label]": label });
  const count = element();
  const hint = element({ id: "hint" }, { "[data-preview-count]": count });
  /** What happened, in order: the seal and the objects must not cross. */
  const log = [];
  access.on("change", () => log.push(`sealed:${access.sealed}`));
  sync.on("message", (message) => log.push(message.object.kind === VEIL_KIND ? "veil" : "real"));

  const spoilers = new SpoilerSwitch({ button, hint, access, sync });

  const look = () => ({
    shown: !button.hidden, pressed: button.getAttribute("aria-pressed"), label: label.textContent,
    hint: !hint.hidden, described: button.getAttribute("aria-describedby"),
    seesHidden: access.seesHidden, sees: access.sees(hidden), readOnly: access.readOnly, spoilers: sync.spoilers,
  });
  const OFF = { shown: true, pressed: "false", label: "Show spoilers", hint: true, described: "hint", seesHidden: false, sees: false, readOnly: true, spoilers: false };
  const ON = { shown: true, pressed: "true", label: "Hide spoilers", hint: false, described: null, seesHidden: true, sees: true, readOnly: true, spoilers: true };
  assert.equal(spoilers.available, true);
  assert.deepEqual(look(), OFF);
  // The silhouettes say nothing themselves; the hint, the switch's description, counts them.
  assert.equal(count.textContent, "Hidden elements: 3.");
  assert.deepEqual(log, ["sealed:true"]);

  // On: the seal opens before the real objects arrive.
  log.length = 0;
  button.click();
  assert.deepEqual(look(), ON);
  assert.deepEqual(log, ["sealed:false", "real", "real", "real"]);
  // Off again: the real objects go before the seal closes.
  log.length = 0;
  button.click();
  assert.deepEqual(look(), OFF);
  assert.deepEqual(log, ["veil", "veil", "veil", "sealed:true"]);

  // A table with nothing hidden has no switch and no hint, and nothing to reveal.
  const plain = snapshot([OBJECTS[0], OBJECTS[4]]);
  const none = new SpoilerSwitch({ button: element(), hint: element(), access: new Access({ role: "preview", me: PREVIEW }), sync: plain });
  assert.equal(none.available, false);
  assert.deepEqual([none.button.hidden, none.hint.hidden], [true, true]);
  none.set(true);
  assert.equal(plain.spoilers, false);

  // The seal is the access object's: whoever would see the GM's content does not while sealed,
  // and it changes nothing else. Without a button the switch still seals.
  const gm = new Access({ me: { user_id: 1, is_gm: true } });
  gm.setSealed(true);
  assert.deepEqual([gm.seesHidden, gm.sees(hidden), gm.mayManage, gm.readOnly], [false, false, true, false]);
  const bare = new Access({ role: "preview", me: PREVIEW });
  new SpoilerSwitch({ button: null, access: bare, sync: snapshot() });
  assert.equal(bare.seesHidden, false);
});

test("sealing closes a hidden token's open portrait and leaves a visible token's open", async (context) => {
  context.mock.method(globalThis, "fetch", async () => (
    { ok: true, status: 200, type: "basic", redirected: false, headers: new Map([["Content-Type", "application/json"]]), json: async () => ({ image_url: "/media/whole.jpg" }) }
  ));
  /** The table's portrait viewer, as far as the switch uses it. */
  const viewer = () => {
    const showcase = { isModal: false, closed: 0, close() { this.closed += 1; this.isModal = false; } };
    return showcase;
  };
  for (const [name, token, open, closed] of [
    ["a hidden token's portrait closes", "hidden", true, 1],
    ["a visible token's portrait stays", "open", true, 0],
    ["a hidden token's portrait that was closed again is not closed twice", "hidden", false, 0],
  ]) {
    const sync = snapshot();
    const showcase = viewer();
    const spoilers = new SpoilerSwitch({ button: element(), access: new Access({ role: "preview", me: PREVIEW }), sync, showcase });
    spoilers.set(true);
    // The table opens the portrait it asked the sync for.
    assert.equal(await sync.fetchPortrait(token), "/media/whole.jpg", name);
    showcase.isModal = open;
    spoilers.set(false);
    assert.equal(showcase.closed, closed, name);
    assert.equal(showcase.isModal, open && closed === 0, name);
  }
});
