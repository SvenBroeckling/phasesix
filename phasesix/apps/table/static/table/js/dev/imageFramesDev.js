// @ts-check
import { createFrameLayer, drawImageFrame, frameThickness, getImageFrame, imageFrameList } from "../objects/imageFrames.js";
import { IMAGE_FRAMES_SET4 } from "../objects/imageFramesSet4.js";

/**
 * Every image frame on boxes from a 64 px image to a big battlemap, on the table background,
 * drawn like ImageObject draws them: the frame layer is the last child of the image's content.
 */

const params = new URLSearchParams(location.search);
const zoom = Number(params.get("scale")) || 1;

/** @param {string} svg */
const svgUrl = (svg) => `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;

const IMAGES = {
  face: svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64">
  <rect width="64" height="64" fill="#6b7f99"/><circle cx="32" cy="26" r="13" fill="#e2c1a0"/>
  <path d="M8 64c2-16 12-22 24-22s22 6 24 22z" fill="#5a3b2a"/></svg>`),
  portrait: svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="200" height="280">
  <defs><linearGradient id="s" x2="0" y2="1"><stop offset="0" stop-color="#7a5b8a"/><stop offset="1" stop-color="#221b26"/></linearGradient></defs>
  <rect width="200" height="280" fill="url(#s)"/><circle cx="100" cy="100" r="42" fill="#d8b896"/>
  <path d="M20 280c6-70 40-100 80-100s74 30 80 100z" fill="#3d2a4a"/>
  <text x="100" y="262" font-size="18" text-anchor="middle" fill="#fff" fill-opacity=".8" font-family="serif">Sir Aldric</text></svg>`),
  vista: svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="360" height="220">
  <defs><linearGradient id="s" x2="0" y2="1"><stop offset="0" stop-color="#3b5b7a"/><stop offset="1" stop-color="#111"/></linearGradient></defs>
  <rect width="360" height="220" fill="url(#s)"/><path d="M0 160l70-40 50 22 80-62 70 50 90-34v124H0z" fill="#2c3a24"/>
  <text x="180" y="204" font-size="20" text-anchor="middle" fill="#fff" fill-opacity=".8" font-family="serif">Village square</text></svg>`),
  map: svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="3200" height="2000">
  <defs><pattern id="t" width="128" height="128" patternUnits="userSpaceOnUse">
  <rect width="128" height="128" fill="#5b5448"/><path d="M0 64h128M64 0v64M32 64v64M96 64v64" stroke="#3e3a33" stroke-width="5"/></pattern></defs>
  <rect width="3200" height="2000" fill="url(#t)"/>
  <path d="M320 320h960v640h640V320h960v1280H1920V1280h-640v320H320z" fill="none" stroke="#1d1b18" stroke-width="64"/>
  <circle cx="1600" cy="1100" r="160" fill="#2e4e66"/></svg>`),
};

/** @type {{label: string, width: number, height: number, scale: number, image: keyof typeof IMAGES, grid?: boolean}[]} */
const BOXES = [
  { label: "64 × 64", width: 64, height: 64, scale: 1, image: "face" },
  { label: "portrait 200 × 280", width: 200, height: 280, scale: 1, image: "portrait" },
  { label: "landscape 360 × 220", width: 360, height: 220, scale: 1, image: "vista" },
  { label: "battlemap 3200 × 2000 at 10 %", width: 3200, height: 2000, scale: 0.1, image: "map", grid: true },
];

document.body.classList.add(`bg-${params.get("bg") || "table"}`);
const root = /** @type {HTMLElement} */ (document.getElementById("image-frames-dev"));

const controls = /** @type {HTMLElement} */ (document.getElementById("image-frames-dev-controls"));
const reduce = document.createElement("label");
const reduceBox = document.createElement("input");
reduceBox.type = "checkbox";
reduceBox.checked = params.has("reduce");
reduce.append(reduceBox, " Reduce effects");
const applyReduce = () => root.classList.toggle("is-effects-reduced", reduceBox.checked);
reduceBox.addEventListener("change", applyReduce);
applyReduce();
controls.append(reduce);
for (const [label, key, value] of /** @type {const} */ ([
  ["Table", "bg", ""],
  ["Parchment", "bg", "parchment"],
  ["Grass", "bg", "grass"],
  ["×2", "scale", "2"],
])) {
  const link = document.createElement("a");
  const next = new URLSearchParams(params);
  if (value && next.get(key) !== value) next.set(key, value);
  else next.delete(key);
  link.href = `?${next}`;
  link.textContent = label;
  link.style.color = "inherit";
  controls.append(link);
}

const only = params.get("frame");
// Set 4 straight from its module too, while the registry may not list it yet.
const frames = [...imageFrameList(), ...IMAGE_FRAMES_SET4.filter((frame) => !getImageFrame(frame.name))];
for (const frame of frames) {
  if (only && only !== frame.name) continue;
  const row = document.createElement("div");
  row.className = "image-frames-dev__row";
  row.dataset.frame = frame.name;
  const name = document.createElement("div");
  name.textContent = `${frame.name} (${frame.placement}${frame.animated ? ", animated" : ""})`;
  const boxes = document.createElement("div");
  boxes.className = "image-frames-dev__boxes";
  for (const box of BOXES) {
    const scale = box.scale * zoom;
    // Room for what an outer frame draws past the image.
    const margin = frameThickness(box.width, box.height) * 1.7 * scale;
    const cell = document.createElement("div");
    cell.className = "image-frames-dev__cell";
    cell.style.width = `${box.width * scale}px`;
    cell.style.height = `${box.height * scale}px`;
    cell.style.margin = `${margin}px`;
    cell.style.setProperty("--caption-gap", `${margin + 4}px`);
    const world = document.createElement("div");
    world.className = "image-frames-dev__world";
    world.style.transform = `scale(${scale})`;
    const object = document.createElement("div");
    object.className = "table-object";
    object.dataset.kind = "image";
    object.style.width = `${box.width}px`;
    object.style.height = `${box.height}px`;
    const content = document.createElement("div");
    content.className = "table-object__content";
    const img = document.createElement("img");
    img.className = "table-object__image";
    img.alt = "";
    img.src = IMAGES[box.image];
    content.append(img);
    if (box.grid) {
      const grid = document.createElement("div");
      grid.className = "table-grid";
      grid.style.setProperty("--grid-size", "128px");
      grid.style.setProperty("--grid-color", "#000000");
      grid.style.setProperty("--grid-opacity", "0.35");
      content.append(grid);
    }
    const layer = createFrameLayer();
    content.append(layer);
    drawImageFrame(layer, frame, box.width, box.height, { url: IMAGES[box.image] });
    object.append(content);
    world.append(object);
    const caption = document.createElement("div");
    caption.className = "image-frames-dev__caption";
    caption.textContent = box.label;
    cell.append(world, caption);
    boxes.append(cell);
  }
  row.append(name, boxes);
  root.append(row);
}

// Every SVG id must be unique on the page, however many framed images there are.
const ids = [...document.querySelectorAll("[id]")].map((element) => element.id);
const duplicates = ids.filter((id, i) => ids.indexOf(id) !== i);
if (duplicates.length) console.error("Duplicate ids", duplicates);
else console.info(`image frames: ${ids.length} ids, all unique`);
