// @ts-check

/** @typedef {import("./types.js").Transform} Transform */
/** @typedef {{id: string, data: Transform}} Placeable */

/** The visible axis-aligned extent of a rotated object in world coordinates.
 * @param {Transform} box
 */
export function rotatedBounds(box) {
  const angle = (box.rotation * Math.PI) / 180;
  const halfW = (Math.abs(Math.cos(angle)) * box.width + Math.abs(Math.sin(angle)) * box.height) / 2;
  const halfH = (Math.abs(Math.sin(angle)) * box.width + Math.abs(Math.cos(angle)) * box.height) / 2;
  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  return { minX: cx - halfW, maxX: cx + halfW, minY: cy - halfH, maxY: cy + halfH, cx, cy,
    width: halfW * 2, height: halfH * 2 };
}

/** @param {Placeable[]} objects */
function entries(objects) {
  return objects.map((object) => ({ object, box: rotatedBounds(object.data) }));
}

/** @param {ReturnType<typeof entries>} items */
function extent(items) {
  return {
    minX: Math.min(...items.map(({ box }) => box.minX)),
    maxX: Math.max(...items.map(({ box }) => box.maxX)),
    minY: Math.min(...items.map(({ box }) => box.minY)),
    maxY: Math.max(...items.map(({ box }) => box.maxY)),
  };
}

/** Position selected objects without changing their dimensions, rotation or layers.
 * @param {Placeable[]} objects
 * @param {"left" | "right" | "top" | "bottom" | "centerX" | "centerY" | "distributeX" | "distributeY" |
 *   "lineX" | "lineY" | "circle" | "rectangle"} action
 * @returns {Map<string, {x: number, y: number}>}
 */
export function arrangePositions(objects, action) {
  const items = entries(objects);
  const result = new Map();
  if (items.length < (action.startsWith("distribute") ? 3 : 2)) return result;
  const outer = extent(items);
  const centerX = (outer.minX + outer.maxX) / 2;
  const centerY = (outer.minY + outer.maxY) / 2;
  /** @param {typeof items[number]} item @param {number} cx @param {number} cy */
  const place = (item, cx, cy) => result.set(item.object.id, {
    x: Math.round((cx - item.object.data.width / 2) * 1000) / 1000,
    y: Math.round((cy - item.object.data.height / 2) * 1000) / 1000,
  });
  if (["left", "right", "top", "bottom", "centerX", "centerY"].includes(action)) {
    for (const item of items) {
      const { box } = item;
      const cx = action === "left" ? box.cx + outer.minX - box.minX
        : action === "right" ? box.cx + outer.maxX - box.maxX
          : action === "centerX" ? centerX : box.cx;
      const cy = action === "top" ? box.cy + outer.minY - box.minY
        : action === "bottom" ? box.cy + outer.maxY - box.maxY
          : action === "centerY" ? centerY : box.cy;
      place(item, cx, cy);
    }
    return result;
  }
  if (action === "distributeX" || action === "distributeY") {
    const horizontal = action === "distributeX";
    const ordered = [...items].sort((a, b) => horizontal ? a.box.minX - b.box.minX : a.box.minY - b.box.minY);
    const first = ordered[0].box;
    const last = ordered.at(-1).box;
    const middle = ordered.slice(1, -1);
    const span = horizontal ? last.minX - first.maxX : last.minY - first.maxY;
    const occupied = middle.reduce((sum, { box }) => sum + (horizontal ? box.width : box.height), 0);
    const gap = (span - occupied) / (ordered.length - 1);
    let next = (horizontal ? first.maxX : first.maxY) + gap;
    for (const item of middle) {
      const { box } = item;
      place(item, horizontal ? next + box.width / 2 : box.cx, horizontal ? box.cy : next + box.height / 2);
      next += (horizontal ? box.width : box.height) + gap;
    }
    return result;
  }
  const ordered = [...items].sort((a, b) => a.box.cy - b.box.cy || a.box.cx - b.box.cx);
  const GAP = 16;
  if (action === "lineX" || action === "lineY") {
    const horizontal = action === "lineX";
    const lengths = ordered.map(({ box }) => horizontal ? box.width : box.height);
    let cursor = (horizontal ? centerX : centerY) - (lengths.reduce((a, b) => a + b, 0) + GAP * (items.length - 1)) / 2;
    ordered.forEach((item, index) => {
      const at = cursor + lengths[index] / 2;
      place(item, horizontal ? at : centerX, horizontal ? centerY : at);
      cursor += lengths[index] + GAP;
    });
  } else if (action === "circle") {
    const diameter = Math.max(...items.map(({ box }) => Math.hypot(box.width, box.height)));
    const radius = (diameter + GAP) / (2 * Math.sin(Math.PI / items.length));
    ordered.forEach((item, index) => {
      const angle = -Math.PI / 2 + (2 * Math.PI * index) / items.length;
      place(item, centerX + radius * Math.cos(angle), centerY + radius * Math.sin(angle));
    });
  } else if (action === "rectangle") {
    const columns = Math.ceil(Math.sqrt(items.length));
    const rows = Math.ceil(items.length / columns);
    const stepX = Math.max(...items.map(({ box }) => box.width)) + GAP;
    const stepY = Math.max(...items.map(({ box }) => box.height)) + GAP;
    ordered.forEach((item, index) => {
      const row = Math.floor(index / columns);
      const count = Math.min(columns, items.length - row * columns);
      const col = index % columns;
      place(item, centerX + (col - (count - 1) / 2) * stepX, centerY + (row - (rows - 1) / 2) * stepY);
    });
  }
  if (!result.size) return result;
  // Differently sized objects can shift a formation's visible extent; put that extent back on
  // the previous selection centre.
  const placed = entries(objects.map((object) => ({ ...object, data: { ...object.data, ...result.get(object.id) } })));
  const now = extent(placed);
  const dx = centerX - (now.minX + now.maxX) / 2;
  const dy = centerY - (now.minY + now.maxY) / 2;
  for (const [id, point] of result) result.set(id, { x: Math.round((point.x + dx) * 1000) / 1000,
    y: Math.round((point.y + dy) * 1000) / 1000 });
  return result;
}

/** Nearby matching edges or centres for a free drag. `threshold` is world units.
 * @param {Transform} moved
 * @param {Transform[]} others
 * @param {number} threshold
 */
export function guideSnap(moved, others, threshold) {
  const box = rotatedBounds(moved);
  /** @type {{delta: number, at: number} | null} */
  let x = null;
  /** @type {{delta: number, at: number} | null} */
  let y = null;
  for (const other of others) {
    const reference = rotatedBounds(other);
    for (const anchor of [box.minX, box.cx, box.maxX]) for (const at of [reference.minX, reference.cx, reference.maxX]) {
      const delta = at - anchor;
      if (Math.abs(delta) <= threshold && (!x || Math.abs(delta) < Math.abs(x.delta))) x = { delta, at };
    }
    for (const anchor of [box.minY, box.cy, box.maxY]) for (const at of [reference.minY, reference.cy, reference.maxY]) {
      const delta = at - anchor;
      if (Math.abs(delta) <= threshold && (!y || Math.abs(delta) < Math.abs(y.delta))) y = { delta, at };
    }
  }
  return x || y ? { x: moved.x + (x?.delta || 0), y: moved.y + (y?.delta || 0), guideX: x?.at, guideY: y?.at } : null;
}
