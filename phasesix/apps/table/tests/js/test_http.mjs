// fetchJson (http.js): which failures of fetch() become the translated "could not be reached"
// and which stay as they are.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= /** @type {any} */ ({ documentElement: { lang: "en" } });
globalThis.window ??= /** @type {any} */ ({ addEventListener() {}, removeEventListener() {} });
const { fetchJson } = await import("../../static/table/js/http.js");
const { t } = await import("../../static/table/js/i18n.js");

/** Let the next fetch() reject with `error`. */
function failWith(error) {
  globalThis.fetch = async () => {
    throw error;
  };
}

test("a network failure (fetch's TypeError) reads as the server not being reached", async () => {
  const failure = new TypeError("Failed to fetch");
  failWith(failure);
  await assert.rejects(fetchJson("/t/1/"), (error) => {
    assert.equal(error.message, t("request.failed"));
    assert.equal(error.cause, failure);
    return true;
  });
});

test("an abort stays an abort, also with a reason of its own", async () => {
  const abort = new DOMException("The operation was aborted.", "AbortError");
  failWith(abort);
  await assert.rejects(fetchJson("/t/1/"), (error) => error === abort);

  // abort(reason) rejects fetch with the reason, a TypeError too if the caller chose one.
  const controller = new AbortController();
  const reason = new TypeError("superseded");
  controller.abort(reason);
  failWith(reason);
  await assert.rejects(fetchJson("/t/1/", { signal: controller.signal }), (error) => error === reason);
});

test("any other error is not hidden behind the network text", async () => {
  const bug = new RangeError("bad header");
  failWith(bug);
  await assert.rejects(fetchJson("/t/1/"), (error) => error === bug);
});

test("a JSON answer is the result", async () => {
  globalThis.fetch = async () => ({
    ok: true,
    status: 200,
    type: "basic",
    redirected: false,
    headers: { get: () => "application/json" },
    json: async () => ({ status: "ok" }),
  });
  assert.deepEqual(await fetchJson("/t/1/"), { status: "ok" });
});
