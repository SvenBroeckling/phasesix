// @ts-check
import { setReduceEffects } from "../effectSettings.js";
import { tossLandings } from "../PropMotion.js";

/**
 * Tosses without the gesture: the landings come from `tossLandings` (as the Transformer's
 * release will compute them), the flights from injected `object.upserted` messages with
 * `fling` (what every other client gets) or from the thrower's path (`PropLayer.fling` at the
 * release, the echo with the value later). `window.toss` is there for scripted checks.
 */

const { table, sync } = /** @type {any} */ (window);
const params = new URLSearchParams(window.location.search);

/** The dice of the harness: one d20 on its own, twelve of every type in a block. */
const SOLO = { x: -224, y: 288, sides: 20, skin: "light" };
const BLOCK = Array.from({ length: 12 }, (_, i) => ({
  x: -416 + (i % 4) * 64,
  y: -352 + Math.floor(i / 4) * 64,
  sides: [4, 6, 8, 10, 12, 20][i % 6],
  skin: ["light", "galaxy", "bronze", "wood"][Math.floor(i / 3) % 4],
}));
const CRATE = "prop-crate";

/** @type {string[]} */
const blockIds = [];
let soloId = "";
/** Where the harness's objects started (box top left), for "Back". */
/** @type {Map<string, {x: number, y: number}>} */
const home = new Map();

const ready = new Promise((resolve) => table.store.on("state", resolve));
ready.then(async () => {
  soloId = await sync.create("die", { x: SOLO.x, y: SOLO.y, width: 64, height: 64, data: { sides: SOLO.sides, skin: SOLO.skin, value: 20 } });
  for (const die of BLOCK) {
    blockIds.push(await sync.create("die", { x: die.x, y: die.y, width: 64, height: 64, data: { sides: die.sides, skin: die.skin } }));
  }
  for (const id of [soloId, ...blockIds, CRATE]) {
    const object = sync.objects.get(id);
    if (object) home.set(id, { x: object.x, y: object.y });
  }
  document.body.dataset.tossReady = "1";
});

/** Release velocity in screen px/s by the panel's direction and speed. */
function velocity() {
  const [dx, dy] = /** @type {Record<string, [number, number]>} */ ({
    right: [1, 0],
    left: [-1, 0],
    up: [0, -1],
    down: [0, 1],
    "up-right": [Math.SQRT1_2, -Math.SQRT1_2],
    "down-left": [-Math.SQRT1_2, Math.SQRT1_2],
  })[directionSelect.value];
  const speed = Number(speedSelect.value);
  return { x: dx * speed, y: dy * speed };
}

/**
 * Landings for these objects, as the thrower's client would compute them.
 * @param {string[]} ids
 * @param {{x: number, y: number}} [throwVelocity]
 */
function landings(ids, throwVelocity = velocity()) {
  const objects = ids.map((id) => table.store.get(id)).filter(Boolean);
  return tossLandings(
    objects.map((/** @type {any} */ object) => ({ id: object.id, kind: object.kind, ...object.data })),
    {
      velocity: throwVelocity,
      scale: table.camera.scale,
      view: table.camera.viewRect(),
      cell: 64,
      snap: (/** @type {any} */ object, /** @type {any} */ box) => table._snap(table.store.get(object.id), { ...box, rotation: 0 }),
    },
  );
}

/**
 * Store a landing in the offline "server" and send what every other client hears.
 * @param {{id: string, x: number, y: number, ms: number}} landing
 * @param {{roll?: boolean, fling?: boolean}} [options]
 */
function upsert(landing, { roll = false, fling = true } = {}) {
  const object = sync.objects.get(landing.id);
  object.x = landing.x;
  object.y = landing.y;
  /** @type {Record<string, any>} */
  const message = { type: "object.upserted", object: structuredClone(object), by: 1 };
  if (roll && object.kind === "die") {
    object.data = { ...object.data, value: 1 + Math.floor(Math.random() * object.data.sides) };
    message.object = structuredClone(object);
    message.die = { action: "roll", value: object.data.value };
  }
  if (fling) message.fling = { ms: landing.ms };
  sync.emit("message", message);
  return message;
}

/**
 * Someone else's toss: the upserts arrive with `fling` (and `die` when rolled).
 * @param {string[]} ids
 * @param {{roll?: boolean}} [options]
 */
function remote(ids, options = {}) {
  return landings(ids).map((landing) => upsert(landing, options));
}

/**
 * The thrower's toss: the flights start at the release with the faces the dice show, the store
 * takes the landings, and the echo with the server's values comes `late` ms later (after the
 * landing it rolls the dice in place).
 * @param {string[]} ids
 * @param {number} late
 */
function thrower(ids, late) {
  const all = landings(ids);
  for (const landing of all) {
    table.propLayer.fling(landing.id, { ms: landing.ms, to: { x: landing.x, y: landing.y }, roll: true });
    table.store.patchLocal(landing.id, { x: landing.x, y: landing.y });
  }
  window.setTimeout(() => all.forEach((landing) => upsert(landing, { roll: true })), late);
  return all;
}

/** Everything back where it started, without flying. */
function back() {
  for (const [id, at] of home) upsert({ id, ...at, ms: 0 }, { fling: false });
}

const panel = document.createElement("div");
panel.className = "toss-dev";
panel.hidden = params.get("panel") === "0";
const directionSelect = select(["right", "up-right", "up", "left", "down-left", "down"]);
const speedSelect = select(["1200", "2400", "4000", "8000"], "2400");
const tossBox = checkbox((checked) => (table.propLayer.tossEnabled = () => checked), true);
panel.append(
  label("Direction", directionSelect),
  label("Release speed (px/s)", speedSelect),
  button("Crate (prop)", () => remote([CRATE])),
  button("d20, rolled", () => remote([soloId], { roll: true })),
  button("d20, slides (not rolled)", () => remote([soloId])),
  button("12 dice, value 300 ms late", () => thrower(blockIds, 300)),
  button("12 dice, value after landing", () => thrower(blockIds, 1400)),
  button("12 dice, someone else's", () => remote(blockIds, { roll: true })),
  button("Back", back),
  label("Tosses fly", tossBox),
  label("Reduce effects", checkbox((checked) => setReduceEffects(checked))),
);
document.body.append(panel);

Object.assign(window, {
  toss: { remote, thrower, back, landings, velocity, ids: () => ({ solo: soloId, block: [...blockIds], crate: CRATE }), directionSelect, speedSelect, ready },
});

/**
 * @param {string[]} options
 * @param {string} [selected]
 */
function select(options, selected) {
  const element = document.createElement("select");
  for (const option of options) element.append(new Option(option, option, false, option === selected));
  return element;
}

/**
 * @param {string} text
 * @param {HTMLElement} control
 */
function label(text, control) {
  const element = document.createElement("label");
  element.append(`${text} `, control);
  return element;
}

/**
 * @param {string} text
 * @param {() => void} onClick
 */
function button(text, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = text;
  element.addEventListener("click", onClick);
  return element;
}

/**
 * @param {(checked: boolean) => void} onChange
 * @param {boolean} [checked]
 */
function checkbox(onChange, checked = false) {
  const element = document.createElement("input");
  element.type = "checkbox";
  element.checked = checked;
  element.addEventListener("change", () => onChange(element.checked));
  return element;
}
