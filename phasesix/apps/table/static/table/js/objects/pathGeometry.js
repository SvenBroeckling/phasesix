// @ts-check

/**
 * Geometry of a path object: a chain of cubic Bézier segments through `nodes`, all in the
 * object's box-local px (origin top left of the unrotated box). A node's `in`/`out` handles are
 * offsets from the node; a missing handle makes that end of the segment straight.
 */

/** @typedef {import("./pathData.js").PathNode} PathNode */
/** @typedef {{x: number, y: number}} Point */
/** @typedef {[Point, Point, Point, Point]} Cubic  start, first control, second control, end */

/**
 * The curve's segments; a closed path has one more, from the last node back to the first.
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 * @returns {Cubic[]}
 */
export function segments(nodes, closed) {
  /** @type {Cubic[]} */
  const result = [];
  const count = closed && nodes.length > 2 ? nodes.length : nodes.length - 1;
  for (let i = 0; i < count; i++) {
    const a = nodes[i];
    const b = nodes[(i + 1) % nodes.length];
    result.push([
      { x: a.x, y: a.y },
      a.out ? { x: a.x + a.out[0], y: a.y + a.out[1] } : { x: a.x, y: a.y },
      b.in ? { x: b.x + b.in[0], y: b.y + b.in[1] } : { x: b.x, y: b.y },
      { x: b.x, y: b.y },
    ]);
  }
  return result;
}

/**
 * The SVG path data of the curve.
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 */
export function pathD(nodes, closed) {
  if (!nodes.length) return "";
  const parts = [`M${round(nodes[0].x)} ${round(nodes[0].y)}`];
  for (const [, c1, c2, end] of segments(nodes, closed)) {
    parts.push(`C${round(c1.x)} ${round(c1.y)} ${round(c2.x)} ${round(c2.y)} ${round(end.x)} ${round(end.y)}`);
  }
  if (closed && nodes.length > 2) parts.push("Z");
  return parts.join("");
}

/**
 * @param {Cubic} cubic
 * @param {number} t  0…1
 * @returns {Point}
 */
export function cubicPoint([p0, p1, p2, p3], t) {
  const u = 1 - t;
  const a = u * u * u;
  const b = 3 * u * u * t;
  const c = 3 * u * t * t;
  const d = t * t * t;
  return { x: a * p0.x + b * p1.x + c * p2.x + d * p3.x, y: a * p0.y + b * p1.y + c * p2.y + d * p3.y };
}

/**
 * The derivative (direction of travel) at `t`.
 * @param {Cubic} cubic
 * @param {number} t
 * @returns {Point}
 */
export function cubicDerivative([p0, p1, p2, p3], t) {
  const u = 1 - t;
  return {
    x: 3 * u * u * (p1.x - p0.x) + 6 * u * t * (p2.x - p1.x) + 3 * t * t * (p3.x - p2.x),
    y: 3 * u * u * (p1.y - p0.y) + 6 * u * t * (p2.y - p1.y) + 3 * t * t * (p3.y - p2.y),
  };
}

/**
 * Split a cubic at `t` (de Casteljau): both halves trace exactly the original curve.
 * @param {Cubic} cubic
 * @param {number} t
 * @returns {[Cubic, Cubic]}
 */
export function splitCubic([p0, p1, p2, p3], t) {
  const lerp = (/** @type {Point} */ a, /** @type {Point} */ b) => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
  const a = lerp(p0, p1);
  const b = lerp(p1, p2);
  const c = lerp(p2, p3);
  const d = lerp(a, b);
  const e = lerp(b, c);
  const m = lerp(d, e);
  return [
    [p0, a, d, m],
    [m, e, c, p3],
  ];
}

/**
 * Samples the curve by arc length, for stamps, labels and markers. The curve is flattened
 * into short chords; `pointAt`/`tangentAt` interpolate along them.
 */
export class PathSampler {
  /**
   * @param {PathNode[]} nodes
   * @param {boolean} closed
   */
  constructor(nodes, closed) {
    /** @type {Point[]} */
    this.points = [];
    /** Cumulative length at each point. */
    /** @type {number[]} */
    this.lengths = [];
    let total = 0;
    for (const cubic of segments(nodes, closed)) {
      const [p0, p1, p2, p3] = cubic;
      const rough = dist(p0, p1) + dist(p1, p2) + dist(p2, p3);
      const steps = Math.max(4, Math.min(256, Math.ceil(rough / 4)));
      for (let i = this.points.length ? 1 : 0; i <= steps; i++) {
        const point = cubicPoint(cubic, i / steps);
        if (this.points.length) total += dist(this.points[this.points.length - 1], point);
        this.points.push(point);
        this.lengths.push(total);
      }
    }
    if (!this.points.length && nodes.length) {
      this.points.push({ x: nodes[0].x, y: nodes[0].y });
      this.lengths.push(0);
    }
    /** Total arc length in box-local px. */
    this.length = total;
  }

  /**
   * Index of the chord that contains `length`.
   * @param {number} length
   */
  _chord(length) {
    const lengths = this.lengths;
    let low = 0;
    let high = lengths.length - 1;
    while (high - low > 1) {
      const mid = (low + high) >> 1;
      if (lengths[mid] <= length) low = mid;
      else high = mid;
    }
    return low;
  }

  /**
   * The point at arc length `length` (clamped to the curve).
   * @param {number} length
   * @returns {Point}
   */
  pointAt(length) {
    const points = this.points;
    if (points.length < 2) return points[0] || { x: 0, y: 0 };
    const at = Math.min(this.length, Math.max(0, length));
    const i = this._chord(at);
    const span = this.lengths[i + 1] - this.lengths[i] || 1;
    const t = (at - this.lengths[i]) / span;
    return { x: points[i].x + (points[i + 1].x - points[i].x) * t, y: points[i].y + (points[i + 1].y - points[i].y) * t };
  }

  /**
   * The unit direction of travel at arc length `length`.
   * @param {number} length
   * @returns {Point}
   */
  tangentAt(length) {
    const points = this.points;
    if (points.length < 2) return { x: 1, y: 0 };
    const at = Math.min(this.length, Math.max(0, length));
    let i = this._chord(at);
    // Skip zero-length chords (coincident points) to find a direction.
    let a = points[i];
    let b = points[Math.min(i + 1, points.length - 1)];
    while (dist(a, b) < 1e-9 && i + 2 < points.length) {
      i++;
      b = points[i + 1];
    }
    while (dist(a, b) < 1e-9 && i > 0) {
      i--;
      a = points[i];
    }
    const length2 = dist(a, b) || 1;
    return { x: (b.x - a.x) / length2, y: (b.y - a.y) / length2 };
  }
}

/**
 * The point of the curve nearest to `point`: its segment, `t` on it and the distance.
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 * @param {Point} point
 * @returns {{segment: number, t: number, distance: number} | null}
 */
export function nearestOnPath(nodes, closed, point) {
  /** @type {{segment: number, t: number, distance: number} | null} */
  let best = null;
  segments(nodes, closed).forEach((cubic, segment) => {
    // Coarse scan, then refine around the best sample.
    const steps = 64;
    let bestT = 0;
    let bestD = Infinity;
    for (let i = 0; i <= steps; i++) {
      const d = dist(cubicPoint(cubic, i / steps), point);
      if (d < bestD) {
        bestD = d;
        bestT = i / steps;
      }
    }
    let step = 1 / steps;
    for (let round = 0; round < 12; round++) {
      step /= 2;
      for (const t of [bestT - step, bestT + step]) {
        if (t < 0 || t > 1) continue;
        const d = dist(cubicPoint(cubic, t), point);
        if (d < bestD) {
          bestD = d;
          bestT = t;
        }
      }
    }
    if (!best || bestD < best.distance) best = { segment, t: bestT, distance: bestD };
  });
  return best;
}

/**
 * Insert a node at `t` on segment `segment`, keeping the curve's shape (de Casteljau split).
 * The new node is smooth; the neighbours' facing handles are shortened to match.
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 * @param {number} segment
 * @param {number} t
 * @returns {{nodes: PathNode[], index: number}}  the new nodes and the inserted node's index
 */
export function insertNode(nodes, closed, segment, t) {
  const cubic = segments(nodes, closed)[segment];
  const [[p0, a, d, m], [, e, c, p3]] = splitCubic(cubic, t);
  const result = nodes.map(cloneNode);
  const before = result[segment];
  const afterIndex = (segment + 1) % nodes.length;
  const after = result[afterIndex];
  if (before.out) before.out = [a.x - p0.x, a.y - p0.y];
  if (after.in) after.in = [c.x - p3.x, c.y - p3.y];
  const straight = !before.out && !after.in;
  /** @type {PathNode} */
  const node = {
    x: m.x,
    y: m.y,
    in: straight ? null : [d.x - m.x, d.y - m.y],
    out: straight ? null : [e.x - m.x, e.y - m.y],
    type: straight ? "corner" : "smooth",
  };
  result.splice(segment + 1, 0, node);
  return { nodes: result, index: segment + 1 };
}

/**
 * The tight bounding box of the curve (not of its handles), in box-local px.
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 * @returns {{x: number, y: number, width: number, height: number}}
 */
export function curveBounds(nodes, closed) {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  const take = (/** @type {Point} */ p) => {
    minX = Math.min(minX, p.x);
    minY = Math.min(minY, p.y);
    maxX = Math.max(maxX, p.x);
    maxY = Math.max(maxY, p.y);
  };
  nodes.forEach(take);
  for (const cubic of segments(nodes, closed)) {
    for (const axis of /** @type {const} */ (["x", "y"])) {
      for (const t of extrema(cubic[0][axis], cubic[1][axis], cubic[2][axis], cubic[3][axis])) take(cubicPoint(cubic, t));
    }
  }
  if (!Number.isFinite(minX)) return { x: 0, y: 0, width: 0, height: 0 };
  return { x: minX, y: minY, width: maxX - minX, height: maxY - minY };
}

/**
 * Parameters in (0, 1) where one coordinate of a cubic has a turning point.
 * @param {number} p0
 * @param {number} p1
 * @param {number} p2
 * @param {number} p3
 * @returns {number[]}
 */
function extrema(p0, p1, p2, p3) {
  // Derivative / 3: a t² + b t + c
  const a = -p0 + 3 * p1 - 3 * p2 + p3;
  const b = 2 * (p0 - 2 * p1 + p2);
  const c = p1 - p0;
  /** @type {number[]} */
  const roots = [];
  if (Math.abs(a) < 1e-12) {
    if (Math.abs(b) > 1e-12) roots.push(-c / b);
  } else {
    const disc = b * b - 4 * a * c;
    if (disc >= 0) {
      const sqrt = Math.sqrt(disc);
      roots.push((-b + sqrt) / (2 * a), (-b - sqrt) / (2 * a));
    }
  }
  return roots.filter((t) => t > 0 && t < 1);
}

/** Smallest box side: a straight horizontal or vertical path still has a box. */
export const MIN_BOX_SIDE = 1;

/**
 * Re-fit an object box to its nodes: the box becomes the curve's bounding box and the nodes are
 * rebased into it, without moving the curve on the table (rotation included).
 * @param {{x: number, y: number, width: number, height: number, rotation: number}} box
 * @param {PathNode[]} nodes  in the old box's local px
 * @param {boolean} closed
 * @returns {{box: {x: number, y: number, width: number, height: number}, nodes: PathNode[]}}
 */
export function fitBox(box, nodes, closed) {
  const bounds = curveBounds(nodes, closed);
  const width = Math.max(MIN_BOX_SIDE, bounds.width);
  const height = Math.max(MIN_BOX_SIDE, bounds.height);
  // Centre the curve in a box that had to be widened to the minimum side.
  const offsetX = bounds.x - (width - bounds.width) / 2;
  const offsetY = bounds.y - (height - bounds.height) / 2;
  // The new centre in the old local frame, turned by the rotation into world space.
  const angle = ((box.rotation || 0) * Math.PI) / 180;
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  const dx = offsetX + width / 2 - box.width / 2;
  const dy = offsetY + height / 2 - box.height / 2;
  const centreX = box.x + box.width / 2 + dx * cos - dy * sin;
  const centreY = box.y + box.height / 2 + dx * sin + dy * cos;
  return {
    box: { x: centreX - width / 2, y: centreY - height / 2, width, height },
    nodes: nodes.map((node) => ({ ...cloneNode(node), x: node.x - offsetX, y: node.y - offsetY })),
  };
}

/**
 * Scale nodes and handles, as when the box is resized.
 * @param {PathNode[]} nodes
 * @param {number} sx
 * @param {number} sy
 * @returns {PathNode[]}
 */
export function scaleNodes(nodes, sx, sy) {
  return nodes.map((node) => ({
    x: node.x * sx,
    y: node.y * sy,
    in: node.in ? [node.in[0] * sx, node.in[1] * sy] : null,
    out: node.out ? [node.out[0] * sx, node.out[1] * sy] : null,
    type: node.type,
  }));
}

/**
 * Automatic handles of a smooth node, Catmull-Rom style: along the line from its previous to
 * its next neighbour, each a third of the way to that neighbour. An end node of an open path
 * has one handle, pointing at its only neighbour.
 * @param {PathNode[]} nodes
 * @param {number} index
 * @param {boolean} closed
 * @returns {{in: [number, number] | null, out: [number, number] | null}}
 */
export function autoHandles(nodes, index, closed) {
  const count = nodes.length;
  const node = nodes[index];
  const prev = index > 0 ? nodes[index - 1] : closed && count > 2 ? nodes[count - 1] : null;
  const next = index < count - 1 ? nodes[index + 1] : closed && count > 2 ? nodes[0] : null;
  const from = prev || node;
  const to = next || node;
  let dx = to.x - from.x;
  let dy = to.y - from.y;
  const length = Math.hypot(dx, dy) || 1;
  dx /= length;
  dy /= length;
  const reach = (/** @type {PathNode | null} */ other) => (other ? Math.hypot(other.x - node.x, other.y - node.y) / 3 : 0);
  const back = reach(prev);
  const ahead = reach(next);
  return {
    in: back ? [round(-dx * back), round(-dy * back)] : null,
    out: ahead ? [round(dx * ahead), round(dy * ahead)] : null,
  };
}

/**
 * Every node smooth with automatic handles (`autoHandles`).
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 * @returns {PathNode[]}
 */
export function smoothAll(nodes, closed) {
  return nodes.map((node, index) => ({ ...cloneNode(node), ...autoHandles(nodes, index, closed), type: "smooth" }));
}

/**
 * Every node a corner without handles: straight segments.
 * @param {PathNode[]} nodes
 * @returns {PathNode[]}
 */
export function cornerAll(nodes) {
  return nodes.map((node) => ({ x: node.x, y: node.y, in: null, out: null, type: "corner" }));
}

/**
 * Nodes rounded to 2 decimals, as the server stores them.
 * @param {PathNode[]} nodes
 * @returns {PathNode[]}
 */
export function roundNodes(nodes) {
  return nodes.map((node) => ({
    x: round(node.x),
    y: round(node.y),
    in: node.in ? [round(node.in[0]), round(node.in[1])] : null,
    out: node.out ? [round(node.out[0]), round(node.out[1])] : null,
    type: node.type,
  }));
}

/**
 * @param {PathNode} node
 * @returns {PathNode}
 */
export function cloneNode(node) {
  return {
    x: node.x,
    y: node.y,
    in: node.in ? [node.in[0], node.in[1]] : null,
    out: node.out ? [node.out[0], node.out[1]] : null,
    type: node.type,
  };
}

/**
 * @param {Point} a
 * @param {Point} b
 */
function dist(a, b) {
  return Math.hypot(b.x - a.x, b.y - a.y);
}

/** @param {number} value */
function round(value) {
  return Math.round(value * 100) / 100;
}

/**
 * Arc-length sampler of the curve (see `PathSampler`).
 * @param {PathNode[]} nodes
 * @param {boolean} closed
 */
export function createSampler(nodes, closed) {
  return new PathSampler(nodes, closed);
}

/**
 * A deterministic random generator seeded by a string (the object id), so every client draws
 * the same stamps: mulberry32 over a 32-bit FNV-1a hash of the seed.
 * @param {string} seed
 * @returns {() => number}  values in [0, 1)
 */
export function seededRandom(seed) {
  let hash = 0x811c9dc5;
  for (let i = 0; i < seed.length; i++) {
    hash ^= seed.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  let state = hash >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * Arc lengths for stamps every `step` px along a curve of `length`, starting at `start`. The
 * step is widened so that there are at most `max` stamps.
 * @param {number} length
 * @param {number} step
 * @param {{max?: number, start?: number}} [options]
 * @returns {number[]}
 */
export function stampOffsets(length, step, { max = 600, start } = {}) {
  if (!(length > 0) || !(step > 0)) return [];
  const spacing = Math.max(step, length / max);
  /** @type {number[]} */
  const offsets = [];
  for (let at = start ?? spacing / 2; at <= length && offsets.length < max; at += spacing) offsets.push(at);
  return offsets;
}
