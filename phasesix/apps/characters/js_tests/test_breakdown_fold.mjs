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
const STORAGE_KEY = "phasesix.breakdown-folds";

/** A closed fold remembered under `name` (its `data-breakdown-fold`). */
function fold(name) {
  return {
    open: false,
    isConnected: true,
    dataset: { breakdownFold: name },
    matches: (selector) => selector === FOLD,
  };
}

/** The folds still in the page. */
const connected = (folds) => folds.filter((item) => item.isConnected);

/** A container of folds: the sidebar body, or the page at load. */
function container(folds = []) {
  const box = { folds };
  box.querySelectorAll = (selector) => (selector === FOLD ? connected(box.folds) : []);
  return box;
}

/**
 * A page with the script loaded. `stored`: the storage's starting value for the key (a string),
 * or "blocked" for a localStorage that throws (as in a sandboxed or private window). `folds`:
 * the folds already on the page at load.
 */
function page({ stored, folds = [] } = {}) {
  const listeners = [];
  const observers = [];
  const writes = [];
  const storage = new Map(stored === undefined || stored === "blocked" ? [] : [[STORAGE_KEY, stored]]);
  const sidebar = container();
  const atLoad = container(folds);
  const document = {
    readyState: "complete",
    addEventListener: (type, handler, capture) => listeners.push({ type, handler, capture }),
    querySelectorAll: (selector) =>
      selector === ".offcanvas-body" ? [sidebar] : atLoad.querySelectorAll(selector),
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
    setItem: (key, value) => {
      writes.push(value);
      storage.set(key, String(value));
    },
  };
  const window = {};
  Object.defineProperty(window, "localStorage", {
    get() {
      if (stored === "blocked") throw new Error("SecurityError: storage is blocked");
      return localStorage;
    },
  });
  vm.runInNewContext(SCRIPT, { window, document, MutationObserver });

  /** The browser fires `toggle` after every change of `open`, also one made by script. */
  function fireToggle(item) {
    for (const { type, handler } of listeners) {
      if (type === "toggle") handler({ target: item });
    }
  }

  return {
    listeners,
    writes,
    stored: () => JSON.parse(storage.get(STORAGE_KEY) ?? "{}"),
    /**
     * Fills the sidebar with new folds by name, as sidebar_right.js does after a fetch or a
     * refresh; the script opens the remembered ones, and their toggle events follow.
     */
    swap(...names) {
      sidebar.folds.forEach((item) => (item.isConnected = false));
      sidebar.folds = names.map(fold);
      for (const observer of observers) {
        if (observer.target === sidebar) observer.callback([{ target: sidebar }, { target: sidebar }]);
      }
      sidebar.folds.filter((item) => item.open).forEach(fireToggle);
      return sidebar.folds;
    },
    /** The reader opens or closes a fold. */
    toggle(item, open) {
      item.open = open;
      fireToggle(item);
    },
  };
}

const states = (folds) => folds.map((item) => item.open);

test("the toggle listener captures, because toggle does not bubble", () => {
  const { listeners } = page();
  assert.equal(listeners.find(({ type }) => type === "toggle").capture, true);
});

test("folds start closed while the reader has opened none", () => {
  const p = page();
  assert.deepEqual(states(p.swap("evasion", "actions", "combat_values")), [false, false, false]);
});

test("a refresh keeps each fold as the reader left it, and siblings are independent", () => {
  const p = page();
  const [evasion] = p.swap("evasion", "actions");
  p.toggle(evasion, true);
  // A stepper in the sidebar refreshes it: evasion stays open, actions stays closed.
  let folds = p.swap("evasion", "actions");
  assert.deepEqual(states(folds), [true, false]);
  p.toggle(folds[1], true);
  folds = p.swap("evasion", "actions");
  assert.deepEqual(states(folds), [true, true]);
  // Closing one of two open folds closes only that one.
  p.toggle(folds[0], false);
  assert.deepEqual(states(p.swap("evasion", "actions")), [false, true]);
  assert.deepEqual(p.stored(), { actions: true });
});

test("a ledger opened in one sidebar is open in the next sidebar of its kind", () => {
  const p = page();
  const [strength] = p.swap("attribute");
  p.toggle(strength, true);
  // Another attribute, then a skill: the attribute ledger opens, the skill ledger does not.
  assert.deepEqual(states(p.swap("attribute")), [true]);
  assert.deepEqual(states(p.swap("skill")), [false]);
});

test("the choice survives a page load", () => {
  const folds = [fold("evasion"), fold("actions"), fold("dice_values")];
  page({ stored: JSON.stringify({ evasion: true, dice_values: true }), folds });
  assert.deepEqual(states(folds), [true, false, true]);
});

test("opening a remembered fold stores nothing again", () => {
  const p = page({ stored: JSON.stringify({ evasion: true }) });
  p.swap("evasion", "actions");
  assert.deepEqual(p.writes, []);
});

test("a fold swapped out of the sidebar does not change the choice", () => {
  const p = page({ stored: JSON.stringify({ evasion: true }) });
  const [old] = p.swap("evasion");
  p.swap("evasion");
  p.toggle(old, false);
  assert.deepEqual(p.stored(), { evasion: true });
});

test("the earlier single open/closed value and broken JSON count as nothing open", () => {
  for (const stored of ["open", "closed", "{broken", "[1]", "null"]) {
    const p = page({ stored });
    const folds = p.swap("evasion");
    assert.deepEqual(states(folds), [false], stored);
    p.toggle(folds[0], true);
    assert.deepEqual(p.stored(), { evasion: true }, stored);
  }
});

test("with storage blocked the folds start closed and toggling does not throw", () => {
  const p = page({ stored: "blocked" });
  const folds = p.swap("evasion", "actions");
  assert.deepEqual(states(folds), [false, false]);
  assert.doesNotThrow(() => p.toggle(folds[0], true));
  assert.equal(folds[0].open, true);
  assert.deepEqual(states(p.swap("evasion", "actions")), [false, false]);
});
