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

/** The arrange actions in menu order, in groups (align, distribute, formations). */
export const ARRANGE_GROUPS = /** @type {const} */ ([
  ["left", "right", "top", "bottom", "centerX", "centerY"],
  ["distributeX", "distributeY"],
  ["lineX", "lineY", "circle", "rectangle"],
]);
/** @typedef {typeof ARRANGE_GROUPS[number][number]} ArrangeAction */
/** @type {readonly ArrangeAction[]} */
export const ARRANGE_ACTIONS = ARRANGE_GROUPS.flat();

/** How many objects an arrange action needs: distributing needs one between two others.
 * @param {ArrangeAction} action
 */
export function minCount(action) {
  return action.startsWith("distribute") ? 3 : 2;
}

/** Position selected objects without changing their dimensions, rotation or layers.
 * @param {Placeable[]} objects
 * @param {ArrangeAction} action
 * @returns {Map<string, {x: number, y: number}>}
 */
export function arrangePositions(objects, action) {
  const items = entries(objects);
  const result = new Map();
  if (items.length < minCount(action)) return result;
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
  // A horizontal line keeps the left-to-right order, the others top to bottom.
  const ordered = action === "lineX"
    ? [...items].sort((a, b) => a.box.cx - b.box.cx || a.box.cy - b.box.cy)
    : [...items].sort((a, b) => a.box.cy - b.box.cy || a.box.cx - b.box.cx);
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

/** @typedef {ReturnType<typeof rotatedBounds>} Bounds */
/** @typedef {{at: number, from: number, to: number}} GuideSegment  a guide line at `at`, drawn
 *  from `from` to `to` across the other axis (world units) */

/**
 * The guide a free drag snaps to on one axis: an edge of the moved box meeting an edge of a
 * reference, or the centres meeting. Only the `nearest` references (box to box) count, and
 * only within `band` of the moved box.
 * @param {Bounds} box
 * @param {Bounds[]} references
 * @param {number} threshold
 * @param {number} band
 * @param {number} nearest
 * @param {boolean} vertical  a vertical guide (x positions meet) or a horizontal one
 */
function axisSnap(box, references, threshold, band, nearest, vertical) {
  /** @param {Bounds} b */
  const along = (b) => vertical ? [b.minX, b.cx, b.maxX] : [b.minY, b.cy, b.maxY];
  /** @param {Bounds} b */
  const across = (b) => vertical ? [b.minY, b.maxY] : [b.minX, b.maxX];
  const [from, to] = across(box);
  const [min, centre, max] = along(box);
  const near = references
    .map((reference) => {
      const [refFrom, refTo] = across(reference);
      const [refMin, , refMax] = along(reference);
      const gap = Math.max(0, refFrom - to, from - refTo);
      // Nearest first: the distance between both boxes.
      return { reference, gap, distance: Math.hypot(gap, Math.max(0, refMin - max, min - refMax)) };
    })
    .filter(({ gap }) => gap <= band)
    .sort((a, b) => a.distance - b.distance)
    .slice(0, nearest);
  /** @type {{delta: number, at: number, reference: Bounds} | null} */
  let best = null;
  for (const { reference } of near) {
    const [refMin, refCentre, refMax] = along(reference);
    for (const [anchor, at] of [[min, refMin], [min, refMax], [max, refMin], [max, refMax], [centre, refCentre]]) {
      const delta = at - anchor;
      if (Math.abs(delta) <= threshold && (!best || Math.abs(delta) < Math.abs(best.delta))) best = { delta, at, reference };
    }
  }
  return best;
}

/**
 * Snap a free drag to nearby objects, as Miro or Canva do: edges meet edges and centres meet
 * centres, per axis against the few nearest references only. `threshold` and `band` are world
 * units; `references` are the candidates' bounds, computed once per drag.
 * @param {Transform} moved
 * @param {Bounds[]} references
 * @param {number} threshold
 * @param {{band?: number, nearest?: number}} [options]  `band`: how far across the axis a
 *   reference may be; `nearest`: how many references per axis count
 * @returns {{x: number, y: number, guideX?: GuideSegment, guideY?: GuideSegment} | null}  the
 *   snapped position, with each guide as a segment spanning the moved box and its reference
 */
export function guideSnap(moved, references, threshold, { band = Infinity, nearest = 4 } = {}) {
  const box = rotatedBounds(moved);
  const x = axisSnap(box, references, threshold, band, nearest, true);
  const y = axisSnap(box, references, threshold, band, nearest, false);
  if (!x && !y) return null;
  const dx = x?.delta || 0;
  const dy = y?.delta || 0;
  return {
    x: moved.x + dx,
    y: moved.y + dy,
    guideX: x ? { at: x.at, from: Math.min(box.minY + dy, x.reference.minY), to: Math.max(box.maxY + dy, x.reference.maxY) } : undefined,
    guideY: y ? { at: y.at, from: Math.min(box.minX + dx, y.reference.minX), to: Math.max(box.maxX + dx, y.reference.maxX) } : undefined,
  };
}

/**
 * Screen positions for `count` round controls beside an object's rotated screen bounds, in a row
 * along the first side (right, left, above, below) where they fit into the viewport, `gap` px
 * from the bounds. When no side fits (zoomed in, a large token on a phone), the side that
 * overflows least is clamped into the viewport, so the controls stay reachable even if they
 * cover the object then.
 *
 * `cross` (the half width of touch step arrows centred on each side, 0: none) moves the controls
 * into the corners instead, as a row outside the arrows: right of the upper and lower arrow, and
 * above or below the side arrows.
 * @param {{cx: number, cy: number, halfW: number, halfH: number}} bounds  screen px
 * @param {{width: number, height: number}} viewport
 * @param {number} count
 * @param {{size?: number, gap?: number, spacing?: number, margin?: number, cross?: number}} [options]
 * @returns {{left: number, top: number}[]}
 */
export function controlSlots(bounds, viewport, count, { size = 36, gap = 10, spacing = 6, margin = 4, cross = 0 } = {}) {
  const run = count * size + (count - 1) * spacing;
  /** @param {number} centre @param {number} limit */
  const centred = (centre, limit) => Math.max(margin, Math.min(centre - run / 2, limit - run - margin));
  const { cx, cy, halfW, halfH } = bounds;
  const right = Math.max(halfW, cross) + gap;
  const below = Math.max(halfH, cross) + gap;
  const candidates = cross > 0
    ? [
      { left: cx + right, top: cy - below - size, column: false },
      { left: cx + right, top: cy + below, column: false },
      { left: cx - right - run, top: cy - below - size, column: false },
      { left: cx - right - run, top: cy + below, column: false },
    ]
    : [
      { left: cx + halfW + gap, top: centred(cy, viewport.height), column: true },
      { left: cx - halfW - gap - size, top: centred(cy, viewport.height), column: true },
      { left: centred(cx, viewport.width), top: cy - halfH - gap - size, column: false },
      { left: centred(cx, viewport.width), top: cy + halfH + gap, column: false },
    ];
  const sides = candidates.map((side) => {
    const width = side.column ? size : run;
    const height = side.column ? run : size;
    const overflow = Math.max(0, margin - side.left) + Math.max(0, side.left + width - viewport.width + margin) +
      Math.max(0, margin - side.top) + Math.max(0, side.top + height - viewport.height + margin);
    return { ...side, width, height, overflow };
  });
  const side = sides.reduce((best, candidate) => candidate.overflow < best.overflow ? candidate : best);
  const left = Math.max(margin, Math.min(side.left, viewport.width - side.width - margin));
  const top = Math.max(margin, Math.min(side.top, viewport.height - side.height - margin));
  const step = size + spacing;
  return Array.from({ length: count }, (_, index) =>
    side.column ? { left, top: top + index * step } : { left: left + index * step, top });
}
