// @ts-check
import { DIE_SIDES, dieMesh, dieOrientation, dieShape, dieTexture } from "../diceModels.js";
import { diceSkinNames } from "../diceSkins.js";

/** Contact sheets of the dice models, see diceModels.html. */

const params = new URLSearchParams(window.location.search);
const cell = Number(params.get("cell")) || 64;
const unit = cell * (Number(params.get("unit")) || 0.75);
const turn = Number(params.get("turn")) || 0;
const lean = Number(params.get("lean")) || 0;
const light = params.get("bg") === "light";
document.body.classList.toggle("is-light", light);

/** Values shown per type on the skins sheet: two-digit numerals, the 6 and 9 marks. */
const SHOWN = { 4: 4, 6: 5, 8: 6, 10: 10, 12: 9, 20: 20 };

/** @type {{label: string, dice: {sides: number, value: number, skin: string}[]}[]} */
let rows;
const valuesOf = params.get("values");
if (valuesOf) {
  rows = DIE_SIDES.map((sides) => ({
    label: `d${sides} ${valuesOf}`,
    dice: Array.from({ length: sides }, (_, index) => ({ sides, value: index + 1, skin: valuesOf })),
  }));
} else {
  const wanted = params.get("skins") || "light,dark,wood,obsidian,gold,glass,clockwork,neon,pixel,jollyroger";
  const skins = wanted === "all" ? diceSkinNames() : wanted.split(",");
  rows = skins.map((skin) => ({ label: skin, dice: DIE_SIDES.map((sides) => ({ sides, value: SHOWN[/** @type {keyof SHOWN} */ (sides)], skin })) }));
}

const THREE = await import("../vendor/three-0.169.0.module.min.js");
// ?atlas=20,wood shows the texture atlas of a type in a skin instead.
const atlasOf = params.get("atlas");
if (atlasOf) {
  const [sides, skin] = atlasOf.split(",");
  const holder = document.createElement("div");
  holder.className = "sheet";
  holder.append(dieTexture(THREE, Number(sides), skin).image);
  document.body.append(holder);
  document.body.dataset.ready = "1";
  throw new Error("atlas shown");
}
// Two cells per die, a label line above each row.
const pitch = cell * 2;
const labelHeight = 16;
const columns = Math.max(...rows.map((row) => row.dice.length));
const width = columns * pitch;
const height = rows.length * (pitch + labelHeight);

const sheet = document.createElement("div");
sheet.className = "sheet";
sheet.style.setProperty("--cell", `${cell}px`);
document.body.append(sheet);
const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(width, height);
renderer.setClearColor(0x000000, 0);
sheet.append(renderer.domElement);

// PropLayer's scene: soft light from above the table, a key light from the upper left.
const scene = new THREE.Scene();
scene.add(new THREE.HemisphereLight(0xf2f0ea, 0x3a3630, 1.6));
const key = new THREE.DirectionalLight(0xfff6e8, 1.6);
key.position.set(-0.6, 0.8, 1);
scene.add(key);
const view = new THREE.OrthographicCamera(0, width, 0, -height, 1, 20000);
view.position.z = 10000;

const shadow = shadowTexture();
const started = performance.now();
/** @type {string[]} */
const timings = [];
rows.forEach((row, rowIndex) => {
  const top = rowIndex * (pitch + labelHeight) + labelHeight;
  const label = document.createElement("div");
  label.className = "sheet__label";
  label.style.top = `${top - labelHeight + 2}px`;
  label.textContent = row.label;
  sheet.append(label);
  row.dice.forEach((die, index) => {
    const x = index * pitch + pitch / 2;
    const y = top + pitch / 2;
    const root = new THREE.Group();
    root.position.set(x, -y, 0);
    // The model's y up towards the camera, its -z up the screen.
    const stand = new THREE.Group();
    stand.rotation.x = Math.PI / 2 - lean;
    root.add(stand);
    const before = performance.now();
    const mesh = dieMesh(THREE, die.sides, die.skin);
    timings.push(`${die.skin} d${die.sides} ${Math.round(performance.now() - before)}`);
    mesh.quaternion.fromArray(dieOrientation(die.sides, die.value, turn * Math.sin(index * 2.3 + rowIndex)));
    mesh.position.y = dieShape(die.sides).inradius;
    stand.add(mesh);
    stand.scale.setScalar(unit);
    const blot = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ map: shadow, transparent: true, depthWrite: false }));
    blot.scale.setScalar(unit * 1.6);
    blot.position.set(unit * 0.06, -unit * 0.08, 0.5);
    root.add(blot);
    scene.add(root);
  });
});
const built = performance.now() - started;
renderer.render(scene, view);
document.body.dataset.ready = "1";
if (params.has("timings")) console.log(timings.join("\n"));
console.log(`dice models: ${rows.length} rows built and painted in ${Math.round(built)} ms`);

/** PropLayer's soft round contact shadow. */
function shadowTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 64;
  const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  const gradient = context.createRadialGradient(32, 32, 0, 32, 32, 32);
  gradient.addColorStop(0, "rgba(0, 0, 0, 0.5)");
  gradient.addColorStop(0.6, "rgba(0, 0, 0, 0.22)");
  gradient.addColorStop(1, "rgba(0, 0, 0, 0)");
  context.fillStyle = gradient;
  context.fillRect(0, 0, 64, 64);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}
