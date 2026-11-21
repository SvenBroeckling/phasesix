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
/** Just enough DOM for the dialogs: elements with children, attributes, classes and listeners. */
class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parent = null;
    this.attributes = {};
    this.dataset = {};
    this.style = { setProperty() {} };
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this.readOnly = false;
    this.value = "";
    this.textContent = "";
    const classes = new Set();
    this.classList = {
      add: (...names) => names.forEach((name) => classes.add(name)),
      remove: (...names) => names.forEach((name) => classes.delete(name)),
      toggle: (name, on) => (on ?? !classes.has(name) ? classes.add(name) : classes.delete(name)),
      contains: (name) => classes.has(name),
    };
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  append(...nodes) { for (const node of nodes) { node.parent = this; this.children.push(node); } }
  prepend(...nodes) { for (const node of nodes) node.parent = this; this.children.unshift(...nodes); }
  after(node) { node.parent = this.parent; this.parent.children.splice(this.parent.children.indexOf(this) + 1, 0, node); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  replaceWith(node) { this.parent.children[this.parent.children.indexOf(this)] = node; }
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  focus() { globalThis.document.activeElement = this; }
  select() {}
  scrollIntoView() {}
  getClientRects() { return [{}]; }
  querySelectorAll() { return []; }
}
globalThis.document = {
  documentElement: { lang: "en" },
  activeElement: null,
  addEventListener() {},
  removeEventListener() {},
  visibilityState: "visible",
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
};
globalThis.HTMLElement = Element;
// Previews: object URLs of the fake files, revoked when the dialog closes.
const revoked = [];
URL.createObjectURL = (blob) => `blob:${blob.name}`;
URL.revokeObjectURL = (url) => revoked.push(url);

const { defaultName, fileKind, keepHint, MAX_NAME, nameProblem, rememberedKeep, rememberKeep, UploadDialog } = await import(
  "../../static/table/js/UploadDialog.js"
);
const { guardFileDrops, Uploader } = await import("../../static/table/js/Uploader.js");
const { SyncClient } = await import("../../static/table/js/SyncClient.js");

const file = (name, type, size = 10) => ({ name, type, size });

test("a name is mandatory and at most 120 characters; it starts as the file name", () => {
  assert.equal(nameProblem(""), "upload.nameMissing");
  assert.equal(nameProblem("   "), "upload.nameMissing");
  assert.equal(nameProblem("x".repeat(MAX_NAME + 1)), "upload.nameTooLong");
  assert.equal(nameProblem(` ${"x".repeat(MAX_NAME)} `), null);
  assert.equal(defaultName(file("Old letter.final.png", "image/png"), false), "Old letter.final");
  assert.equal(defaultName(file("README", "image/png"), false), "README");
  // A pasted picture is always "image.png": its name is typed, like one whose name says nothing.
  assert.equal(defaultName(file("image.png", "image/png"), true), "");
  // Clipboards, screenshot tools, cameras, phones and messengers: the name is typed.
  for (const name of [
    "image.png", "image (1).png", "Bild 3.png", "Screenshot 2026-11-21 at 10.22.33.png", "Screen Shot 2020-01-01 at 1.02.03 PM.png",
    "Bildschirmfoto vom 2026-11-21 um 10.22.33.png", "Screenshot from 2026-11-21 10-22-33.png", "IMG_0042.JPG", "DSC01234.jpg",
    "untitled.webp", "Unbenannt.png", "IMG_20231121_101010.jpg", "PXL_20231121_101010123.jpg", "MVIMG_20231121_101010.jpg",
    "IMG-20231121-WA0001.jpg", "Screenshot_20231121-101010.png", "Screenshot_2023-11-21-10-10-10-123_com.android.chrome.jpg",
    "Screenshot_20231121_101010_com.whatsapp.png", "WhatsApp Image 2023-11-21 at 10.10.10.jpeg", "WhatsApp Image 2023-11-21 at 10.10.10 (1).jpeg",
  ]) {
    assert.equal(defaultName(file(name, "image/png"), false), "", name);
  }
  for (const name of ["Imagery of the vale", "Photo of the inn", "Scan of the letter", "Bild Taverne", "Bild am Meer", "Bild_Taverne.final", "Foto_hafen.v2", "map 3", "Handout 1", "Screenshot of the map", "img_taverne"]) {
    assert.equal(defaultName(file(`${name}.png`, "image/png"), false), name);
  }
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

/** A promise and the functions that settle it. */
function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((ok, fail) => {
    resolve = ok;
    reject = fail;
  });
  return { promise, resolve, reject };
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

test("more files while the dialog is open join it; while it uploads they are refused", async () => {
  const dialog = new UploadDialog({ root: new Element("div") });
  const sent = [];
  const upload = (batch) => async (entry, index) => sent.push(`${batch}:${entry.name}:${index}`);
  const first = dialog.open([file("Cellar.png", "image/png")], {}, upload("drop"));
  // A paste before "Add": the pasted picture is a row of its own, its name empty and focused.
  const second = dialog.open([file("image.png", "image/png")], { pasted: true }, upload("paste"));
  assert.equal(first, second);
  assert.deepEqual(dialog.rows.map((row) => row.input.value), ["Cellar", ""]);
  assert.equal(document.activeElement, dialog.rows[1].input);
  dialog.rows[1].input.value = "Sketch";
  await dialog._confirm();
  assert.deepEqual(sent, ["drop:Cellar:0", "paste:Sketch:0"]);
  assert.equal(await first, "done");
  assert.equal(dialog.isOpen, false);
  assert.deepEqual(revoked, ["blob:Cellar.png", "blob:image.png"]);

  // While its files are on their way, another batch is refused and the dialog stays as it is.
  const slow = deferred();
  const running = dialog.open([file("Hall.png", "image/png")], {}, () => slow.promise);
  const run = dialog._confirm();
  assert.equal(dialog.phase, "running");
  assert.equal(await dialog.open([file("image.png", "image/png")], { pasted: true }, upload("late")), "busy");
  assert.equal(dialog.rows.length, 1);
  slow.resolve();
  await run;
  assert.equal(await running, "done");
  assert.deepEqual(sent, ["drop:Cellar:0", "paste:Sketch:0"]);
});

test("a run that ends late never changes a newer dialog", async () => {
  const dialog = new UploadDialog({ root: new Element("div") });
  const slow = deferred();
  const old = dialog.open([file("Hall.png", "image/png")], {}, () => slow.promise);
  const run = dialog._confirm();
  // The dialog is closed under the running upload (only a run could, so force it) and opened
  // again for other files.
  dialog._finish("cancelled");
  assert.equal(await old, "cancelled");
  const fresh = dialog.open([file("Crypt.png", "image/png")], {}, async () => {});
  slow.reject(new Error("too late"));
  await run;
  assert.equal(dialog.isOpen, true);
  assert.equal(dialog.phase, "editing");
  assert.deepEqual(dialog.rows.map((row) => [row.input.value, row.state, row.status.hidden]), [["Crypt", "new", true]]);
  dialog.cancel();
  assert.equal(await fresh, "cancelled");
});

test("failed files are tried again alone; Close says not everything arrived; other files are left out", async () => {
  const dialog = new UploadDialog({ root: new Element("div") });
  const sent = [];
  let broken = true;
  const upload = async (entry) => {
    sent.push(entry.name);
    if (entry.name === "Scan" && broken) throw new Error("The image could not be read");
  };
  const result = dialog.open([file("Map.png", "image/png"), file("Scan.png", "image/png"), file("notes.pdf", "application/pdf")], {}, upload);
  assert.deepEqual(dialog.rows.map((row) => row.state), ["new", "new", "refused"]);
  await dialog._confirm();
  assert.deepEqual(sent, ["Map", "Scan"]);
  assert.equal(dialog.phase, "failed");
  assert.equal(dialog.okButton.textContent, "Try again");
  broken = false;
  await dialog._confirm();
  assert.deepEqual(sent, ["Map", "Scan", "Scan"]);
  // All that could go arrived, the PDF could never go: the caller hears "done".
  assert.equal(await result, "done");

  const failing = dialog.open([file("Scan.png", "image/png")], {}, async () => { throw new Error("no"); });
  await dialog._confirm();
  dialog.cancel();
  assert.equal(await failing, "failed");
  await flush();
});

test("the hint names what happens to the pictures, also when their choices differ", () => {
  assert.match(keepHint(["handout", "handout"], "campaign"), /^Handouts go to the campaign's register/);
  assert.match(keepHint(["location"], "adventure"), /^Maps go to the adventure's register/);
  assert.match(keepHint(["handout", "location", "none"], "campaign"), /^Handouts and maps go to the campaign's/);
  assert.equal(keepHint(["none", "none"], "campaign"), "The pictures stay on the table only.");
});

test("a file dropped anywhere on the page but the board or the dialog is ignored; the table's own drags pass", () => {
  const listeners = {};
  guardFileDrops(/** @type {any} */ ({ addEventListener: (type, listener) => (listeners[type] ??= []).push(listener) }));
  const drag = (type, types, defaultPrevented = false) => {
    const event = { type, defaultPrevented, dataTransfer: { types, dropEffect: "move" }, prevented: false, preventDefault() { this.prevented = true; } };
    for (const listener of listeners[type]) listener(event);
    return event;
  };
  // A file over a panel, the HUD or another modal: not opened by the browser, refused.
  for (const type of ["dragover", "drop"]) {
    const event = drag(type, ["Files"]);
    assert.equal(event.prevented, true, type);
    assert.equal(event.dataTransfer.dropEffect, "none", type);
  }
  // The board took it already: its "copy" stays.
  const taken = drag("dragover", ["Files"], true);
  assert.equal(taken.dataTransfer.dropEffect, "move");
  // A die, a token or a prop being dragged: untouched.
  const die = drag("dragover", ["application/x-table-die"]);
  assert.deepEqual([die.prevented, die.dataTransfer.dropEffect], [false, "move"]);
});

test("a picture pasted into the upload dialog's name field joins it; a text paste stays text", async () => {
  const asked = [];
  const { instance } = uploader({ ask: async (files, pasted) => asked.push({ files: files.map((f) => f.name), pasted }) });
  const field = (inDialog) => Object.assign(new Element("input"), { closest: (selector) => (inDialog && selector === ".table-upload-dialog" ? {} : null) });
  const paste = (target, files, text = "") => {
    const event = { target, clipboardData: { files, getData: () => text }, prevented: false, preventDefault() { this.prevented = true; } };
    instance._onPaste(event);
    return event;
  };
  const shot = file("image.png", "image/png");
  assert.equal(paste(field(true), [shot]).prevented, true);
  await flush();
  assert.deepEqual(asked, [{ files: ["image.png"], pasted: true }]);
  // Text into the dialog's field, and a picture into another text field (the chat, a note): left alone.
  assert.equal(paste(field(true), [], "Taverne").prevented, false);
  assert.equal(paste(field(false), [shot]).prevented, false);
  await flush();
  assert.equal(asked.length, 1);
});
