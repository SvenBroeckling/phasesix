// The GM's uploads: what the name dialog accepts (UploadDialog.js), what the Uploader sends per
// file, and what SyncClient puts in the request and keeps of the answer.
import assert from "node:assert/strict";
import test from "node:test";

const stored = new Map();
globalThis.window = {
  addEventListener() {},
  removeEventListener() {},
  localStorage: {
    getItem: (key) => stored.get(key) ?? null,
    setItem: (key, value) => stored.set(key, String(value)),
    removeItem: (key) => stored.delete(key),
  },
};
globalThis.document = { documentElement: { lang: "en" }, addEventListener() {}, removeEventListener() {}, visibilityState: "visible" };

const { defaultName, fileKind, MAX_NAME, nameProblem, rememberedKeep, rememberKeep } = await import("../../static/table/js/UploadDialog.js");
const { Uploader } = await import("../../static/table/js/Uploader.js");
const { SyncClient } = await import("../../static/table/js/SyncClient.js");

const file = (name, type, size = 10) => ({ name, type, size });

test("a name is mandatory and at most 120 characters; it starts as the file name", () => {
  assert.equal(nameProblem(""), "upload.nameMissing");
  assert.equal(nameProblem("   "), "upload.nameMissing");
  assert.equal(nameProblem("x".repeat(MAX_NAME + 1)), "upload.nameTooLong");
  assert.equal(nameProblem(` ${"x".repeat(MAX_NAME)} `), null);
  assert.equal(defaultName(file("Old letter.final.png", "image/png"), false), "Old letter.final");
  assert.equal(defaultName(file("README", "image/png"), false), "README");
  // A pasted picture is always "image.png": its name is typed.
  assert.equal(defaultName(file("image.png", "image/png"), true), "");
  assert.equal(defaultName(file(`${"y".repeat(200)}.jpg`, "image/jpeg"), false).length, MAX_NAME);
  assert.deepEqual(["image/webp", "audio/ogg", "video/webm", "application/pdf", ""].map((type) => fileKind({ type })), [
    "image", "audio", "video", "other", "other",
  ]);
});

test("the keep choice is a handout until another one is confirmed, then remembered", () => {
  assert.equal(rememberedKeep(), "handout");
  rememberKeep("location");
  assert.equal(stored.get("table:keep-as"), "location");
  assert.equal(rememberedKeep(), "location");
  rememberKeep("handout");
  assert.equal(stored.has("table:keep-as"), false);
});

/** An Uploader with a fake sync that records each upload; `ask` stands for the dialog. */
function uploader({ ask, fail = new Set() } = {}) {
  const calls = [];
  const uploaded = [];
  const notices = [];
  const errors = [];
  const sync = {
    async upload(f, x, y, options) {
      calls.push({ file: f.name, x, y, ...options });
      if (fail.has(f.name)) throw new Error("The image could not be read");
      return { object: { id: f.name, kind: "image", name: options.name }, notice: f.type.startsWith("audio") ? "not kept" : undefined };
    },
  };
  const element = { addEventListener() {}, classList: { add() {}, remove() {} } };
  const instance = new Uploader({
    viewport: /** @type {any} */ (element),
    camera: /** @type {any} */ ({ center: () => ({ x: 0, y: 0 }) }),
    sync: /** @type {any} */ (sync),
    enabled: () => true,
    onUploaded: (object) => uploaded.push(object),
    onError: (message) => errors.push(message),
    onBusy() {},
    onNotice: (message) => notices.push(message),
    ask,
  });
  return { instance, calls, uploaded, notices, errors };
}

test("each confirmed file goes up with its name and keep choice; the server's notice stays apart", async () => {
  const files = [file("map.png", "image/png"), file("letter.jpg", "image/jpeg"), file("drone.ogg", "audio/ogg")];
  const results = [];
  const { instance, calls, uploaded, notices } = uploader({
    ask: async (asked, pasted, upload) => {
      assert.deepEqual(asked.map((f) => f.name), ["map.png", "letter.jpg", "drone.ogg"]);
      assert.equal(pasted, false);
      const entries = [
        { file: asked[0], name: "Cellar", keepAs: "location" },
        { file: asked[1], name: "Old letter", keepAs: "handout" },
        { file: asked[2], name: "Drone", keepAs: "none" },
      ];
      for (const [index, entry] of entries.entries()) results.push(await upload(entry, index).then(() => "ok", (error) => error.message));
      return true;
    },
  });
  await instance.uploadFiles(files, { x: 100, y: 50 });
  assert.deepEqual(calls, [
    { file: "map.png", x: 100, y: 50, name: "Cellar", keepAs: "location" },
    { file: "letter.jpg", x: 132, y: 82, name: "Old letter", keepAs: "handout" },
    { file: "drone.ogg", x: 164, y: 114, name: "Drone", keepAs: "none" },
  ]);
  assert.deepEqual(results, ["ok", "ok", "ok"]);
  assert.deepEqual(uploaded.map((object) => object.name), ["Cellar", "Old letter", "Drone"]);
  assert.ok(uploaded.every((object) => !("notice" in object)));
  assert.deepEqual(notices, ["not kept"]);
});

test("a failing file reports to the dialog; files above the limit never reach it", async () => {
  const seen = [];
  const { instance, errors } = uploader({
    fail: new Set(["broken.png"]),
    ask: async (asked, pasted, upload) => {
      assert.equal(pasted, true);
      for (const [index, f] of asked.entries()) {
        seen.push(await upload({ file: f, name: "Screenshot", keepAs: "handout" }, index).then(() => "ok", (error) => error.message));
      }
      return true;
    },
  });
  await instance.uploadFiles([file("broken.png", "image/png"), file("huge.png", "image/png", 51 * 1024 * 1024), file("image.png", "image/png")], { x: 0, y: 0 }, true);
  assert.deepEqual(seen, ["The image could not be read", "ok"]);
  assert.equal(errors.length, 1);
  assert.match(errors[0], /huge\.png is too large/);
});

test("without the dialog (sandbox, offline) files go up as before, without name or keep choice", async () => {
  const { instance, calls } = uploader();
  await instance.uploadFiles([file("a.png", "image/png")], { x: 0, y: 0 });
  assert.deepEqual(calls, [{ file: "a.png", x: 0, y: 0, name: "", keepAs: "none" }]);
});

test("SyncClient sends name and keep_as only when given and drops the notice from the object", async () => {
  const requests = [];
  globalThis.fetch = async (url, init) => {
    requests.push({ url, fields: Object.fromEntries([...init.body.entries()].map(([key, value]) => [key, typeof value === "string" ? value : "<file>"])) });
    const json = url.includes("keep-as")
      ? { error: "This image is already the handout “Letter”.", code: "already", plot_item: { kind: "handout", id: 4, name: "Letter", url: "/c/" } }
      : { id: "o1", name: "Drone", notice: "Only images are kept" };
    return {
      ok: !url.includes("keep-as"),
      status: url.includes("keep-as") ? 409 : 201,
      type: "basic",
      redirected: false,
      headers: { get: () => "application/json" },
      json: async () => json,
    };
  };
  const client = new SyncClient({ upload_url: "/up/", keep_as_url: "/t/1/objects/{id}/keep-as/", csrf_token: "x" });
  const blob = new Blob(["x"], { type: "audio/ogg" });
  const answer = await client.upload(blob, 1.4, 2.6, { name: " Drone ", keepAs: "handout" });
  assert.deepEqual(answer, { object: { id: "o1", name: "Drone" }, notice: "Only images are kept" });
  await client.upload(blob, 0, 0);
  assert.deepEqual(requests.map((request) => request.fields), [
    { file: "<file>", x: "1", y: "3", name: "Drone", keep_as: "handout" },
    { file: "<file>", x: "0", y: "0" },
  ]);
  assert.equal(client.canKeep, true);
  await assert.rejects(client.keepAs("abc", "handout", "Letter"), (error) => {
    assert.equal(error.code, "already");
    assert.equal(error.body.plot_item.name, "Letter");
    return true;
  });
  assert.equal(requests.at(-1).url, "/t/1/objects/abc/keep-as/");
  assert.equal(new SyncClient({ upload_url: "/up/" }).canKeep, false);
});
