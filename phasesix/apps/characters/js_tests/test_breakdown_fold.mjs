// The remembered fold state of the sidebar ledgers (static/js/breakdown_fold.js), run with
// `node --test` by apps.characters.tests.BreakdownFoldScriptTests. The script is a classic
// browser script, so it runs in a small fake of the page: a document, the sidebar body that
// sidebar_right.js fills, localStorage and MutationObserver.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const SCRIPT = readFileSync(new URL("../static/js/breakdown_fold.js", import.meta.url), "utf8");
const FOLD = "details[data-breakdown-fold]";

function fold() {
  return { open: false, isConnected: true, matches: (selector) => selector === FOLD };
}

/** The folds still in the page. */
const connected = (folds) => folds.filter((item) => item.isConnected);

/** A container whose folds are swapped in, like the sidebar body. */
function container(folds = []) {
  return { folds, querySelectorAll: (selector) => (selector === FOLD ? connected(folds) : []) };
}

/**
 * A page with the script loaded. `storage`: a Map, or "blocked" for a localStorage that
 * throws (as in a sandboxed or private window).
 */
function page({ storage = new Map(), folds = [] } = {}) {
  const listeners = [];
  const observers = [];
  const sidebar = container();
  const documentFolds = container(folds);
  const document = {
    readyState: "complete",
    addEventListener: (type, handler, capture) => listeners.push({ type, handler, capture }),
    querySelectorAll: (selector) =>
      selector === ".offcanvas-body" ? [sidebar] : documentFolds.querySelectorAll(selector),
  };
  class MutationObserver {
    constructor(callback) {
      this.callback = callback;
      observers.push(this);
    }
    observe(target, options) {
      this.target = target;
      this.options = options;
    }
  }
  const localStorage = {
    getItem: (key) => (storage.has(key) ? storage.get(key) : null),
    setItem: (key, value) => storage.set(key, String(value)),
  };
  const window = {};
  Object.defineProperty(window, "localStorage", {
    get() {
      if (storage === "blocked") throw new Error("SecurityError: storage is blocked");
      return localStorage;
    },
  });
  vm.runInNewContext(SCRIPT, { window, document, MutationObserver });
  return {
    storage,
    listeners,
    /** Fills the sidebar with new folds, as sidebar_right.js does after a fetch. */
    swap(count) {
      sidebar.folds.forEach((item) => (item.isConnected = false));
      sidebar.folds = Array.from({ length: count }, fold);
      sidebar.querySelectorAll = (selector) => (selector === FOLD ? connected(sidebar.folds) : []);
      for (const observer of observers) {
        if (observer.target === sidebar) observer.callback([{ target: sidebar }, { target: sidebar }]);
      }
      return sidebar.folds;
    },
    /** The reader opens or closes a fold: the browser sets `open` and fires `toggle`. */
    toggle(item, open) {
      item.open = open;
      for (const { type, handler } of listeners) {
        if (type === "toggle") handler({ target: item });
      }
    },
  };
}

test("the toggle listener captures, because toggle does not bubble", () => {
  const { listeners } = page();
  const toggle = listeners.find(({ type }) => type === "toggle");
  assert.equal(toggle.capture, true);
});

test("folds start closed while the reader has not opened one", () => {
  const p = page();
  assert.deepEqual(p.swap(3).map((item) => item.open), [false, false, false]);
});

test("opening a fold opens the folds of the next sidebar", () => {
  const p = page();
  const [first] = p.swap(2);
  p.toggle(first, true);
  assert.equal(p.storage.get("phasesix.breakdown-folds"), "open");
  assert.deepEqual(p.swap(3).map((item) => item.open), [true, true, true]);
});

test("closing a fold again lets the next sidebar start closed", () => {
  const p = page({ storage: new Map([["phasesix.breakdown-folds", "open"]]) });
  const folds = p.swap(2);
  assert.deepEqual(folds.map((item) => item.open), [true, true]);
  p.toggle(folds[0], false);
  assert.equal(p.storage.get("phasesix.breakdown-folds"), "closed");
  assert.deepEqual(p.swap(2).map((item) => item.open), [false, false]);
});

test("the choice survives a page load: folds already on the page open at start", () => {
  const folds = [fold(), fold()];
  page({ storage: new Map([["phasesix.breakdown-folds", "open"]]), folds });
  assert.deepEqual(folds.map((item) => item.open), [true, true]);
});

test("a fold swapped out of the sidebar does not change the choice", () => {
  const p = page({ storage: new Map([["phasesix.breakdown-folds", "open"]]) });
  const [old] = p.swap(1);
  p.swap(1);
  p.toggle(old, false);
  assert.equal(p.storage.get("phasesix.breakdown-folds"), "open");
});

test("with storage blocked the folds start closed and toggling does not throw", () => {
  const p = page({ storage: "blocked" });
  const folds = p.swap(2);
  assert.deepEqual(folds.map((item) => item.open), [false, false]);
  assert.doesNotThrow(() => p.toggle(folds[0], true));
  assert.equal(folds[0].open, true);
});
