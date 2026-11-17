// Small things a user would otherwise not be told: fog of war on a map without a grid, and the
// buzz of a touch gesture, which must wait for the user's first tap.
import assert from "node:assert/strict";
import test from "node:test";

await import("./fakes.mjs");
const { MapPanel } = await import("../../static/table/js/MapPanel.js");
const { defaultGrid } = await import("../../static/table/js/objects/grid.js");
const { vibrate } = await import("../../static/table/js/TouchTaps.js");

/** The map panel's own `update` on a panel without the DOM, for one selected battlemap. */
function fogHintFor(data, { gm = true } = {}) {
  const map = { id: "m", kind: "map", data: { id: "m", kind: "map", layer: "map", data } };
  const panel = Object.create(MapPanel.prototype);
  for (const field of ["element", "useButton", "fields", "enabledInput", "snapInput", "sizeInput", "offsetXInput", "offsetYInput",
    "colorInput", "opacityInput", "amountInput", "unitSelect", "fogInput", "fogStyleSelect", "rangeInput", "rangeUnit",
    "resetFogButton", "removeRow"]) panel[field] = {};
  Object.assign(panel, {
    selection: { ids: new Set(["m"]) },
    store: { get: () => map, access: { mayManage: gm, mayEditContent: () => true } },
    target: map,
    fitting: false,
    fogHint: { hidden: true },
    disarmRemove() {},
  });
  panel.update();
  return { hidden: panel.fogHint.hidden, fogTicked: panel.fogInput.checked, gridTicked: panel.enabledInput.checked };
}

test("the map panel says that fog of war needs the grid", () => {
  const grid = defaultGrid();
  // Fog ticked while the grid is off: nothing is hidden, so the panel says why.
  assert.deepEqual(fogHintFor({ grid: { ...grid, enabled: false }, fog: { enabled: true } }), { hidden: false, fogTicked: true, gridTicked: false });
  // A player who edits the map reads it too.
  assert.equal(fogHintFor({ grid: { ...grid, enabled: false }, fog: { enabled: true } }, { gm: false }).hidden, false);
  // With the grid on, without fog, or with neither there is nothing to say.
  assert.equal(fogHintFor({ grid: { ...grid, enabled: true }, fog: { enabled: true } }).hidden, true);
  assert.equal(fogHintFor({ grid: { ...grid, enabled: false }, fog: { enabled: false } }).hidden, true);
  assert.equal(fogHintFor({ grid: { ...grid, enabled: false } }).hidden, true);
  assert.equal(fogHintFor({ grid: { ...grid, enabled: true } }).hidden, true);
});

test("a touch gesture buzzes only once the user has tapped or typed on the page", () => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  const buzzes = [];
  const withNavigator = (value) => { Object.defineProperty(globalThis, "navigator", { value, configurable: true }); vibrate(); };
  try {
    // A held finger as the first touch is no activation yet: Chrome would refuse the buzz and log an error.
    withNavigator({ vibrate: (ms) => buzzes.push(ms), userActivation: { hasBeenActive: false, isActive: false } });
    assert.deepEqual(buzzes, []);
    withNavigator({ vibrate: (ms) => buzzes.push(ms), userActivation: { hasBeenActive: true, isActive: false } });
    assert.equal(buzzes.length, 1);
    assert.ok(buzzes[0] > 0);
    // A browser that does not tell (no userActivation) buzzes as before; one without vibrate does nothing.
    withNavigator({ vibrate: (ms) => buzzes.push(ms) });
    assert.equal(buzzes.length, 2);
    withNavigator({});
    assert.equal(buzzes.length, 2);
  } finally {
    if (original) Object.defineProperty(globalThis, "navigator", original);
    else delete globalThis.navigator;
  }
});
