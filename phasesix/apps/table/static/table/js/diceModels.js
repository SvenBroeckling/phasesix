// @ts-check
import { diceSkin, faceCanvas, numeralExtent, polygonFaceCanvas } from "./diceSkins.js";

/**
 * 3D dice of every type (d4, d6, d8, d10, d12, d20) in every skin, as three.js meshes, and the
 * turn that puts a value on top. The dice tray's d6 is built from the same pieces
 * (`roundedBox`, `faceValues`, `skinMaterial`, `skinTexture`).
 *
 * Model frame: y is up, the die's centre at the origin; a die at rest lies with its centre
 * `inradius` above the table. The value on top reads upright when -z points up the screen, as
 * in the dice tray, and in `PropLayer` once a group turned by +90° about x stands the model's y
 * up towards the camera. One unit is the edge of the d6; every type is about as wide from above
 * (`FOOTPRINT`).
 *
 * The d4 is read at its top corner: each face carries three numerals, one in each corner and
 * pointing at it, and the three faces around the top corner all show its value there.
 *
 * Mesh: the polyhedron with rounded edges and corners (shrunk, then grown again by a sphere of
 * `radius`), one geometry per type, one texture atlas and one material per type and skin, so a
 * die is one draw call. The geometry has a uv, normal and position attribute only; nothing in
 * it depends on the skin.
 *
 * Without three.js the shapes, values and turns (`dieShape`, `dieTop`, `dieOrientation`,
 * `dieValueOnTop`) work in node too.
 */

/** @typedef {[number, number, number]} Vec3 */
/** @typedef {[number, number, number, number]} Quat  x, y, z, w */

/**
 * @typedef {Object} DieFace
 * @property {number[]} corners  vertex indices, counter-clockwise seen from outside
 * @property {Vec3} normal  outwards
 * @property {Vec3} centre  of the corners
 * @property {Vec3} up  in the face's plane: where the top of its numeral points (the d4: its
 *   first corner)
 * @property {number} value  shown when this face is on top; 0 on the d4
 *
 * @typedef {Object} DieShape
 * @property {number} sides
 * @property {Vec3[]} vertices  of the sharp polyhedron (the rounded one stays inside it)
 * @property {DieFace[]} faces  the d6's in the order of three.js's box faces (+x, -x, +y, -y, +z, -z)
 * @property {number[]} vertexValues  the d4's value per vertex; empty for the others
 * @property {number} inradius  from the centre to every face: the centre's height at rest
 * @property {number} radius  of the rounded edges
 * @property {number} cell  px per face in the texture atlas
 */

/** The dice there are. */
export const DIE_SIDES = Object.freeze([4, 6, 8, 10, 12, 20]);

/** Box faces of three's BoxGeometry, in material group order: +x, -x, +y, -y, +z, -z. */
export const BOX_FACE_AXES = Object.freeze(
  /** @type {Vec3[]} */ ([
    [1, 0, 0],
    [-1, 0, 0],
    [0, 1, 0],
    [0, -1, 0],
    [0, 0, 1],
    [0, 0, -1],
  ]),
);

/** The top of each box face's texture, as BoxGeometry lays its UVs (the canvas's top row at v = 1). */
const BOX_TEXT_UP = /** @type {Vec3[]} */ ([
  [0, 1, 0],
  [0, 1, 0],
  [0, 0, -1],
  [0, 0, 1],
  [0, 1, 0],
  [0, 1, 0],
]);

/** Rounding of the tray's d6, of its edge. */
export const D6_RADIUS = 0.12;

/**
 * Width of each die seen from above at rest: the diameter of the circle around its outline. The
 * d4 is the largest: from straight above its top-corner numerals sit on steep faces, squeezed
 * to a third, and can be at most about an eighth of its edge tall.
 */
const FOOTPRINT = { 4: 2, 6: Math.SQRT2, 8: 1.36, 10: 1.36, 12: 1.36, 20: 1.38 };
/** Radius of the rounded edges, in units. */
const RADIUS = { 4: 0.045, 6: D6_RADIUS, 8: 0.06, 10: 0.05, 12: 0.05, 20: 0.045 };
/** Face size in the atlas, px: smaller faces need fewer. */
const CELL = { 4: 256, 6: 256, 8: 224, 10: 192, 12: 192, 20: 176 };
/** Arc steps of a rounded edge (even: each half takes the texture of its own face). */
const ARC_STEPS = 4;
/** The d4's corner numerals are drawn this much taller: seen from above, its faces are steep. */
const D4_STRETCH = 2.5;
/** Of the room a face has, the numeral takes this much, the rest is margin. */
const GLYPH_FILL = { 4: 1, 6: 1, 8: 0.9, 10: 0.88, 12: 0.84, 20: 1 };
/** Room between the numeral's ink and the rounded edge, for glows and outlines (of the ink box). */
const GLYPH_MARGIN = 1.1;
/** Skins from this metalness on reflect `surroundings`, this strongly. */
const METAL = 0.4;
const ENVIRONMENT_INTENSITY = 1;
/** Space around the face in its atlas cell. */
const CELL_PAD = 0.05;
/** Height of the d10's ring vertices above and below its equator, of their radius. */
const D10_RING = 0.105;

const PHI = (1 + Math.sqrt(5)) / 2;

/** @type {Map<number, DieShape>} */
const shapes = new Map();

/**
 * The shape of a die: corners, faces with their values and numeral directions.
 * @param {number} sides  4, 6, 8, 10, 12 or 20
 * @returns {DieShape}
 */
export function dieShape(sides) {
  let shape = shapes.get(sides);
  if (!shape) {
    shape = buildShape(sides);
    shapes.set(sides, shape);
  }
  return shape;
}

/**
 * The direction in the model that points up when `value` is on top: its face's normal, on the
 * d4 its corner.
 * @param {number} sides
 * @param {number} value  1…sides
 * @returns {Vec3}
 */
export function dieTop(sides, value) {
  return topOf(dieShape(sides), value);
}

/**
 * The turn of the model that puts `value` on top and its numeral upright (top towards -z), then
 * `turn` rad about the vertical (counter-clockwise seen from above).
 * @param {number} sides
 * @param {number} value
 * @param {number} [turn]
 * @returns {Quat}
 */
export function dieOrientation(sides, value, turn = 0) {
  const rest = orient(dieShape(sides), value);
  if (!turn) return rest;
  return multiply([0, Math.sin(turn / 2), 0, Math.cos(turn / 2)], rest);
}

/**
 * @param {DieShape} shape
 * @param {number} value
 * @returns {Vec3}
 */
function topOf(shape, value) {
  if (shape.sides === 4) {
    const vertex = shape.vertexValues.indexOf(value);
    if (vertex < 0) throw new RangeError(`a d4 has no ${value}`);
    return normalize(shape.vertices[vertex]);
  }
  const face = shape.faces.find((one) => one.value === value);
  if (!face) throw new RangeError(`a d${shape.sides} has no ${value}`);
  return face.normal;
}

/**
 * @param {DieShape} shape
 * @param {number} value
 * @returns {Quat}
 */
function orient(shape, value) {
  const top = topOf(shape, value);
  let reading;
  if (shape.sides === 4) {
    // A face around the top corner, turned towards the viewer: its numeral there reads upright.
    const vertex = shape.vertexValues.indexOf(value);
    const face = /** @type {DieFace} */ (shape.faces.find((one) => one.corners.includes(vertex)));
    reading = scale(face.normal, -1);
  } else {
    reading = /** @type {DieFace} */ (shape.faces.find((one) => one.value === value)).up;
  }
  // Rows of the rotation: the model directions that become x, y (top) and z (down the screen).
  const z = normalize(sub(scale(top, dot(reading, top)), reading));
  return fromRows(cross(top, z), top, z);
}

/**
 * The value on top of a die turned by `quaternion` (the one whose top points most upwards).
 * @param {number} sides
 * @param {Quat | number[]} quaternion
 */
export function dieValueOnTop(sides, quaternion) {
  let best = 0;
  let bestY = -Infinity;
  for (let value = 1; value <= sides; value++) {
    const y = rotate(quaternion, dieTop(sides, value))[1];
    if (y > bestY) {
      bestY = y;
      best = value;
    }
  }
  return best;
}

/**
 * Numbers for the six box faces so that `value` is on `upFace`, opposite faces add up to 7 and
 * the die is a right-handed (Western) one: 1, 2 and 3 run counter-clockwise around their corner.
 * @param {number} upFace
 * @param {number} value
 */
export function faceValues(upFace, value) {
  const values = Array(6).fill(0);
  values[upFace] = value;
  values[upFace ^ 1] = 7 - value;
  const rest = [0, 1, 2, 3, 4, 5].filter((face) => face !== upFace && face !== (upFace ^ 1));
  const others = [1, 2, 3, 4, 5, 6].filter((face) => face !== value && face !== 7 - value);
  const first = others[0];
  const second = others.find((face) => face !== first && face !== 7 - first) || 0;
  values[rest[0]] = first;
  values[rest[1]] = 7 - first;
  values[rest[2]] = second;
  values[rest[3]] = 7 - second;
  if (handedness(values) < 0) [values[rest[0]], values[rest[1]]] = [values[rest[1]], values[rest[0]]];
  return values;
}

/**
 * +1 when the faces 1, 2, 3 run counter-clockwise around their corner (seen from outside),
 * -1 for the mirror image: the sign of (n1 × n2) · n3.
 * @param {number[]} values  per box face
 */
function handedness(values) {
  const [a, b, c] = [1, 2, 3].map((value) => BOX_FACE_AXES[values.indexOf(value)]);
  return Math.sign(dot(cross(a, b), c));
}

/**
 * @param {number} sides
 * @returns {DieShape}
 */
function buildShape(sides) {
  /** @type {Vec3[]} */
  let vertices;
  /** @type {number[][]} */
  let sets;
  if (sides === 10) {
    // A pentagonal trapezohedron: two poles and a zigzag ring; the poles' height makes each
    // kite flat.
    const cos36 = Math.cos(Math.PI / 5);
    const pole = (D10_RING * (1 + cos36)) / (1 - cos36);
    vertices = [[0, pole, 0], [0, -pole, 0]];
    for (let k = 0; k < 10; k++) {
      const angle = (k * Math.PI) / 5;
      vertices.push([Math.cos(angle), k % 2 ? -D10_RING : D10_RING, Math.sin(angle)]);
    }
    const ring = (/** @type {number} */ k) => 2 + (((k % 10) + 10) % 10);
    sets = [];
    for (let k = 0; k < 10; k += 2) sets.push([0, ring(k), ring(k + 1), ring(k + 2)]);
    for (let k = 1; k < 10; k += 2) sets.push([1, ring(k), ring(k + 1), ring(k + 2)]);
  } else {
    /** @type {Vec3[]} */
    let normals;
    if (sides === 4) {
      vertices = [[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]];
      // Face i lies opposite vertex i.
      normals = vertices.map((vertex) => scale(vertex, -1));
    } else if (sides === 6) {
      vertices = signs([1, 1, 1]);
      normals = [...BOX_FACE_AXES];
    } else if (sides === 8) {
      vertices = [...BOX_FACE_AXES];
      normals = signs([1, 1, 1]);
    } else if (sides === 12) {
      vertices = dodecahedron();
      normals = icosahedron();
    } else if (sides === 20) {
      vertices = icosahedron();
      normals = dodecahedron();
    } else {
      throw new RangeError(`there is no d${sides}`);
    }
    sets = normals.map((normal) => {
      const reach = Math.max(...vertices.map((vertex) => dot(vertex, normal)));
      return vertices.flatMap((vertex, index) => (dot(vertex, normal) > reach - 1e-6 ? [index] : []));
    });
  }
  /** @type {DieFace[]} */
  const faces = sets.map((set) => {
    const corners = aroundFace(vertices, set);
    const [a, b, c] = corners.map((index) => vertices[index]);
    const normal = normalize(cross(sub(b, a), sub(c, a)));
    const centre = scale(corners.reduce((sum, index) => add(sum, vertices[index]), /** @type {Vec3} */ ([0, 0, 0])), 1 / corners.length);
    return { corners, normal, centre, up: [0, 1, 0], value: 0 };
  });
  numberFaces(sides, vertices, faces);
  /** @type {DieShape} */
  const shape = {
    sides,
    vertices,
    faces,
    vertexValues: sides === 4 ? [1, 2, 3, 4] : [],
    inradius: dot(faces[0].normal, vertices[faces[0].corners[0]]),
    radius: RADIUS[/** @type {keyof RADIUS} */ (sides)],
    cell: CELL[/** @type {keyof CELL} */ (sides)],
  };
  // Grow or shrink to the type's width from above.
  const rest = orient(shape, 1);
  const across = 2 * Math.max(...vertices.map((vertex) => Math.hypot(rotate(rest, vertex)[0], rotate(rest, vertex)[2])));
  const factor = FOOTPRINT[/** @type {keyof FOOTPRINT} */ (sides)] / across;
  shape.vertices = vertices.map((vertex) => scale(vertex, factor));
  for (const face of faces) face.centre = scale(face.centre, factor);
  shape.inradius *= factor;
  return shape;
}

/**
 * Values and numeral directions. Opposite faces add up to sides + 1; the d10 has its odd
 * numbers around one pole and the even ones around the other.
 * @param {number} sides
 * @param {Vec3[]} vertices
 * @param {DieFace[]} faces
 */
function numberFaces(sides, vertices, faces) {
  const towards = (/** @type {DieFace} */ face, /** @type {number} */ corner) => normalize(sub(vertices[corner], face.centre));
  if (sides === 4) {
    for (const face of faces) face.up = towards(face, face.corners[0]);
    return;
  }
  if (sides === 6) {
    const values = faceValues(2, 1);
    faces.forEach((face, index) => {
      face.value = values[index];
      face.up = BOX_TEXT_UP[index];
    });
    return;
  }
  const opposite = (/** @type {DieFace} */ face) => /** @type {DieFace} */ (faces.find((other) => dot(other.normal, face.normal) < -0.999));
  if (sides === 10) {
    // The first five kites meet at the upper pole (vertex 0), in order around it.
    faces.forEach((face, index) => {
      const pole = face.corners.find((corner) => corner < 2) ?? face.corners[0];
      face.up = towards(face, pole);
      if (index < 5) {
        face.value = 2 * index + 1;
        opposite(face).value = 10 - 2 * index;
      }
    });
    return;
  }
  // Highest faces first, then around: the numbers alternate between the hemispheres.
  const order = [...faces].sort((a, b) => b.normal[1] - a.normal[1] || Math.atan2(a.normal[2], a.normal[0]) - Math.atan2(b.normal[2], b.normal[0]));
  let next = 1;
  for (const face of order) {
    if (face.value) continue;
    const other = opposite(face);
    const low = next++;
    const [here, there] = low % 2 ? [low, sides + 1 - low] : [sides + 1 - low, low];
    face.value = here;
    other.value = there;
  }
  for (const face of faces) face.up = towards(face, face.corners[0]);
}

/**
 * The vertices of a face in order, counter-clockwise seen from outside.
 * @param {Vec3[]} vertices
 * @param {number[]} set
 */
function aroundFace(vertices, set) {
  const centre = scale(set.reduce((sum, index) => add(sum, vertices[index]), /** @type {Vec3} */ ([0, 0, 0])), 1 / set.length);
  const out = normalize(centre);
  const [e1, e2] = basis(out);
  const angle = (/** @type {number} */ index) => {
    const offset = sub(vertices[index], centre);
    return Math.atan2(dot(offset, e2), dot(offset, e1));
  };
  return [...set].sort((a, b) => angle(a) - angle(b));
}

/** @param {Vec3} signs  all sign combinations of it */
function signs([x, y, z]) {
  /** @type {Vec3[]} */
  const all = [];
  for (const sx of [1, -1]) for (const sy of [1, -1]) for (const sz of [1, -1]) all.push([sx * x, sy * y, sz * z]);
  return all;
}

/** @returns {Vec3[]}  the dual of `dodecahedron()`: its corners point at the middle of the faces */
function icosahedron() {
  /** @type {Vec3[]} */
  const points = [];
  for (const a of [1, -1]) {
    for (const b of [PHI, -PHI]) points.push([0, b, a], [b, a, 0], [a, 0, b]);
  }
  return points;
}

/** @returns {Vec3[]} */
function dodecahedron() {
  /** @type {Vec3[]} */
  const points = signs([1, 1, 1]);
  for (const a of [1 / PHI, -1 / PHI]) {
    for (const b of [PHI, -PHI]) points.push([0, a, b], [a, b, 0], [b, 0, a]);
  }
  return points;
}

// Vectors and quaternions, plain arrays.

/** @param {Vec3} a @param {Vec3} b @returns {Vec3} */
function add(a, b) {
  return [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
}

/** @param {Vec3} a @param {Vec3} b @returns {Vec3} */
function sub(a, b) {
  return [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
}

/** @param {Vec3} a @param {number} factor @returns {Vec3} */
function scale(a, factor) {
  return [a[0] * factor, a[1] * factor, a[2] * factor];
}

/** @param {Vec3} a @param {Vec3} b */
function dot(a, b) {
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

/** @param {Vec3} a @param {Vec3} b @returns {Vec3} */
function cross(a, b) {
  return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
}

/** @param {Vec3} a @returns {Vec3} */
function normalize(a) {
  const length = Math.hypot(a[0], a[1], a[2]) || 1;
  return [a[0] / length, a[1] / length, a[2] / length];
}

/**
 * Two unit vectors at right angles to `normal`, with e1 × e2 = normal.
 * @param {Vec3} normal
 * @returns {[Vec3, Vec3]}
 */
function basis(normal) {
  const helper = /** @type {Vec3} */ (Math.abs(normal[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0]);
  const e1 = normalize(cross(helper, normal));
  return [e1, cross(normal, e1)];
}

/**
 * Spherical interpolation between two unit vectors (not opposite).
 * @param {Vec3} a
 * @param {Vec3} b
 * @param {number} t
 * @returns {Vec3}
 */
function slerp(a, b, t) {
  const angle = Math.acos(Math.min(1, Math.max(-1, dot(a, b))));
  if (angle < 1e-6) return a;
  const sin = Math.sin(angle);
  return add(scale(a, Math.sin((1 - t) * angle) / sin), scale(b, Math.sin(t * angle) / sin));
}

/**
 * The rotation whose matrix has these rows, as a quaternion.
 * @param {Vec3} x
 * @param {Vec3} y
 * @param {Vec3} z
 * @returns {Quat}
 */
function fromRows(x, y, z) {
  const [m00, m01, m02] = x;
  const [m10, m11, m12] = y;
  const [m20, m21, m22] = z;
  const trace = m00 + m11 + m22;
  /** @type {Quat} */
  let q;
  if (trace > 0) {
    const s = 0.5 / Math.sqrt(trace + 1);
    q = [(m21 - m12) * s, (m02 - m20) * s, (m10 - m01) * s, 0.25 / s];
  } else if (m00 > m11 && m00 > m22) {
    const s = 2 * Math.sqrt(1 + m00 - m11 - m22);
    q = [0.25 * s, (m01 + m10) / s, (m02 + m20) / s, (m21 - m12) / s];
  } else if (m11 > m22) {
    const s = 2 * Math.sqrt(1 + m11 - m00 - m22);
    q = [(m01 + m10) / s, 0.25 * s, (m12 + m21) / s, (m02 - m20) / s];
  } else {
    const s = 2 * Math.sqrt(1 + m22 - m00 - m11);
    q = [(m02 + m20) / s, (m12 + m21) / s, 0.25 * s, (m10 - m01) / s];
  }
  const length = Math.hypot(...q);
  return /** @type {Quat} */ (q.map((part) => part / length));
}

/**
 * @param {Quat | number[]} a
 * @param {Quat | number[]} b
 * @returns {Quat}  a after b
 */
function multiply(a, b) {
  const [ax, ay, az, aw] = a;
  const [bx, by, bz, bw] = b;
  return [
    aw * bx + ax * bw + ay * bz - az * by,
    aw * by - ax * bz + ay * bw + az * bx,
    aw * bz + ax * by - ay * bx + az * bw,
    aw * bw - ax * bx - ay * by - az * bz,
  ];
}

/**
 * @param {Quat | number[]} q
 * @param {Vec3} v
 * @returns {Vec3}
 */
function rotate(q, v) {
  const [x, y, z, w] = q;
  const u = /** @type {Vec3} */ ([x, y, z]);
  const t = scale(cross(u, v), 2);
  return add(add(v, scale(t, w)), cross(u, t));
}

// three.js: meshes, textures and materials. `THREE` is the vendored module, passed in by the
// layer that loaded it.

/**
 * @typedef {Object} FaceFrame  where a face's texture lies in the atlas
 * @property {Vec3} centre
 * @property {Vec3} right  in the face's plane
 * @property {Vec3} up
 * @property {number} x  middle of its cell, atlas px
 * @property {number} y
 * @property {number} offsetX  middle of the face's outline in face units, so it sits centred
 * @property {number} offsetY
 * @property {number} extent  of the outline, the larger of width and height, face units
 *
 * @typedef {Object} Atlas
 * @property {number} width  px
 * @property {number} height
 * @property {number} cell
 * @property {number} scale  px per unit
 * @property {FaceFrame[]} frames  per face
 */

/**
 * @typedef {Object} Caches  per three.js module
 * @property {Map<number, any>} geometries
 * @property {Map<string, any>} textures
 * @property {Map<string, any>} materials
 * @property {any} [environment]  see `surroundings`
 */

/** @type {WeakMap<object, Caches>} */
const caches = new WeakMap();

/** @param {any} THREE */
function cachesOf(THREE) {
  let found = caches.get(THREE);
  if (!found) {
    found = { geometries: new Map(), textures: new Map(), materials: new Map() };
    caches.set(THREE, found);
  }
  return found;
}

/**
 * A die of one type in a skin, centred on the origin (see the module's comment for the frame).
 * Its geometry and material are shared with every die of its type and skin: to fade one die,
 * give it a clone of the material (the texture stays shared). Free nothing of it; that is
 * `disposeDieModels`' job.
 * @param {any} THREE
 * @param {number} sides
 * @param {string | null | undefined} skin  unknown skins draw the default one
 */
export function dieMesh(THREE, sides, skin) {
  const mesh = new THREE.Mesh(dieGeometry(THREE, sides), dieMaterial(THREE, sides, skin));
  mesh.userData.die = { sides, skin: diceSkin(skin).name };
  return mesh;
}

/**
 * The geometry of a die type (cached): its UVs point into the type's atlas.
 * @param {any} THREE
 * @param {number} sides
 */
export function dieGeometry(THREE, sides) {
  const { geometries } = cachesOf(THREE);
  let geometry = geometries.get(sides);
  if (!geometry) {
    geometry = sides === 6 ? atlasBox(THREE) : roundedPolyhedron(THREE, dieShape(sides));
    geometries.set(sides, geometry);
  }
  return geometry;
}

/**
 * The material of a die type in a skin (cached).
 * @param {any} THREE
 * @param {number} sides
 * @param {string | null | undefined} skin
 */
export function dieMaterial(THREE, sides, skin) {
  const { materials } = cachesOf(THREE);
  const { name } = diceSkin(skin);
  const key = `${sides}:${name}`;
  let material = materials.get(key);
  if (!material) {
    material = skinMaterial(THREE, name, dieTexture(THREE, sides, name));
    // Metal shows its colour only in what it reflects: lit from straight above by a few lights,
    // a gold die was nearly black and its numerals lost.
    if (material.metalness >= METAL) {
      material.envMap = surroundings(THREE);
      material.envMapIntensity = ENVIRONMENT_INTENSITY;
    }
    materials.set(key, material);
  }
  return material;
}

/**
 * The texture atlas of a die type in a skin (cached): every face in its cell.
 * @param {any} THREE
 * @param {number} sides
 * @param {string | null | undefined} skin
 */
export function dieTexture(THREE, sides, skin) {
  const { textures } = cachesOf(THREE);
  const { name } = diceSkin(skin);
  const key = `${sides}:${name}`;
  let texture = textures.get(key);
  if (!texture) {
    texture = skinTexture(THREE, atlasCanvas(sides, name));
    textures.set(key, texture);
  }
  return texture;
}

/**
 * A soft, bright room around the dice for metal skins to reflect (cached), as an equirectangular
 * texture: light from above, a warm band around, a dim floor, a few brighter patches so the
 * rounded edges catch something. Nearly the same in every direction, so it fits the tray's
 * y-up world as well as the props layer's z-up one.
 * @param {any} THREE
 */
function surroundings(THREE) {
  const found = cachesOf(THREE);
  if (found.environment) return found.environment;
  const canvas = document.createElement("canvas");
  canvas.width = 128;
  canvas.height = 64;
  const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  const sky = context.createLinearGradient(0, 0, 0, 64);
  sky.addColorStop(0, "#fffaf0");
  sky.addColorStop(0.45, "#d9cfbf");
  sky.addColorStop(0.6, "#9c9284");
  sky.addColorStop(1, "#5a544c");
  context.fillStyle = sky;
  context.fillRect(0, 0, 128, 64);
  for (const [x, y, r] of [[20, 22, 14], [70, 30, 18], [108, 18, 12]]) {
    const glow = context.createRadialGradient(x, y, 0, x, y, r);
    glow.addColorStop(0, "rgba(255, 252, 240, 0.85)");
    glow.addColorStop(1, "rgba(255, 252, 240, 0)");
    context.fillStyle = glow;
    context.fillRect(0, 0, 128, 64);
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.mapping = THREE.EquirectangularReflectionMapping;
  texture.colorSpace = THREE.SRGBColorSpace;
  found.environment = texture;
  return texture;
}

/**
 * Free every cached geometry, texture and material of the dice models.
 * @param {any} THREE
 */
export function disposeDieModels(THREE) {
  const found = caches.get(THREE);
  if (!found) return;
  for (const cache of [found.geometries, found.textures, found.materials]) {
    for (const item of cache.values()) item.dispose();
    cache.clear();
  }
  found.environment?.dispose();
  found.environment = null;
}

/**
 * A material for dice in a skin: its roughness and metal, and a lacquer or glass layer where the
 * skin has one (the physical material; plain skins keep the cheaper standard one).
 * @param {any} THREE
 * @param {string} skin
 * @param {any} map
 * @param {Record<string, any>} [extra]  further material parameters
 */
export function skinMaterial(THREE, skin, map, extra = {}) {
  const look = diceSkin(skin).skin;
  const params = { map, roughness: look.roughness, metalness: look.metalness, ...extra };
  return look.clearcoat
    ? new THREE.MeshPhysicalMaterial({ ...params, clearcoat: look.clearcoat, clearcoatRoughness: look.clearcoatRoughness ?? 0.1 })
    : new THREE.MeshStandardMaterial(params);
}

/**
 * A texture of a painted dice canvas.
 * @param {any} THREE
 * @param {HTMLCanvasElement} canvas
 */
export function skinTexture(THREE, canvas) {
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 4;
  return texture;
}

/**
 * A unit cube with rounded edges; the material groups and UVs of three's BoxGeometry stay, so
 * each face keeps its own texture. The grid has one big cell per face and two thin rows along
 * each edge, which the rounding bends into an arc (about 300 triangles per die).
 * @param {any} THREE
 * @param {number} radius
 */
export function roundedBox(THREE, radius) {
  // Grid lines per axis, from -0.5 to 0.5: the edge, a step into the arc, the flat face.
  const lines = [-0.5, -0.5 + radius * 0.3, -0.5 + radius, 0.5 - radius, 0.5 - radius * 0.3, 0.5];
  const segments = lines.length - 1;
  const geometry = new THREE.BoxGeometry(1, 1, 1, segments, segments, segments);
  const place = (/** @type {number} */ u) => lines[Math.round((u + 0.5) * segments)];
  const position = geometry.attributes.position;
  const normal = geometry.attributes.normal;
  const uv = geometry.attributes.uv;
  const inner = 0.5 - radius;
  const point = new THREE.Vector3();
  const core = new THREE.Vector3();
  for (let index = 0; index < position.count; index++) {
    point.set(place(position.getX(index)), place(position.getY(index)), place(position.getZ(index)));
    uv.setXY(index, 0.5 + place(uv.getX(index) - 0.5), 0.5 + place(uv.getY(index) - 0.5));
    core.set(clamp(point.x, -inner, inner), clamp(point.y, -inner, inner), clamp(point.z, -inner, inner));
    const out = point.sub(core);
    if (out.lengthSq() < 1e-12) continue;
    out.normalize();
    position.setXYZ(index, core.x + out.x * radius, core.y + out.y * radius, core.z + out.z * radius);
    normal.setXYZ(index, out.x, out.y, out.z);
  }
  geometry.computeBoundingSphere();
  return geometry;
}

/**
 * The tray's d6 with one material: each box face's UVs moved into its atlas cell.
 * @param {any} THREE
 */
function atlasBox(THREE) {
  const geometry = roundedBox(THREE, D6_RADIUS);
  const { width, height, cell } = atlasSize(6);
  const columns = width / cell;
  const uv = geometry.attributes.uv;
  const index = geometry.index;
  // A pixel in from the cell's border, so filtering never takes the neighbouring face.
  const inset = 1.5 / cell;
  for (const group of geometry.groups) {
    const column = group.materialIndex % columns;
    const row = Math.floor(group.materialIndex / columns);
    const done = new Set();
    for (let i = group.start; i < group.start + group.count; i++) {
      const vertex = index.getX(i);
      if (done.has(vertex)) continue;
      done.add(vertex);
      const u = inset + uv.getX(vertex) * (1 - 2 * inset);
      const v = inset + uv.getY(vertex) * (1 - 2 * inset);
      uv.setXY(vertex, ((column + u) * cell) / width, 1 - ((row + 1 - v) * cell) / height);
    }
  }
  geometry.clearGroups();
  return geometry;
}

/**
 * The rectangle of a face's cell in its type's atlas, as UVs [u0, v0, u1, v1] (v grows upwards,
 * towards the canvas's top row).
 * @param {number} sides
 * @param {number} face  index in `dieShape(sides).faces`
 * @returns {[number, number, number, number]}
 */
export function dieAtlasCell(sides, face) {
  const { width, height, cell, columns } = atlasSize(sides);
  const x = (face % columns) * cell;
  const y = Math.floor(face / columns) * cell;
  return [x / width, 1 - (y + cell) / height, (x + cell) / width, 1 - y / height];
}

/**
 * Columns and rows of a type's atlas.
 * @param {number} sides
 */
function atlasSize(sides) {
  const cell = dieShape(sides).cell;
  const columns = Math.ceil(Math.sqrt(sides));
  const rows = Math.ceil(sides / columns);
  return { width: columns * cell, height: rows * cell, cell, columns };
}

/** @type {Map<number, Atlas>} */
const atlases = new Map();

/**
 * Where each face of a type (not the d6) lies in its atlas: one cell per face, the face's
 * sharp outline centred in it.
 * @param {number} sides
 * @returns {Atlas}
 */
function atlasOf(sides) {
  let atlas = atlases.get(sides);
  if (atlas) return atlas;
  const shape = dieShape(sides);
  const { width, height, cell, columns } = atlasSize(sides);
  const frames = shape.faces.map((face, index) => {
    const right = cross(face.up, face.normal);
    const points = face.corners.map((corner) => {
      const offset = sub(shape.vertices[corner], face.centre);
      return [dot(offset, right), dot(offset, face.up)];
    });
    const xs = points.map(([x]) => x);
    const ys = points.map(([, y]) => y);
    return {
      centre: face.centre,
      right,
      up: face.up,
      x: ((index % columns) + 0.5) * cell,
      y: (Math.floor(index / columns) + 0.5) * cell,
      offsetX: (Math.min(...xs) + Math.max(...xs)) / 2,
      offsetY: (Math.min(...ys) + Math.max(...ys)) / 2,
      extent: Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)),
    };
  });
  const extent = Math.max(...frames.map((frame) => frame.extent));
  atlas = { width, height, cell, scale: (cell * (1 - 2 * CELL_PAD)) / extent, frames };
  atlases.set(sides, atlas);
  return atlas;
}

/**
 * A point of the die, laid onto a face's plane: px in the face's cell.
 * @param {Atlas} atlas
 * @param {number} face
 * @param {Vec3} point
 */
function cellPoint(atlas, face, point) {
  const frame = atlas.frames[face];
  const offset = sub(point, frame.centre);
  return [
    atlas.cell / 2 + (dot(offset, frame.right) - frame.offsetX) * atlas.scale,
    atlas.cell / 2 - (dot(offset, frame.up) - frame.offsetY) * atlas.scale,
  ];
}

/**
 * A point of the die as UV of a face's texture.
 * @param {Atlas} atlas
 * @param {number} face
 * @param {Vec3} point
 * @returns {[number, number]}
 */
function atlasUv(atlas, face, point) {
  const [x, y] = cellPoint(atlas, face, point);
  const frame = atlas.frames[face];
  return [(frame.x - atlas.cell / 2 + x) / atlas.width, 1 - (frame.y - atlas.cell / 2 + y) / atlas.height];
}

/**
 * The corners of the rounded die's flat part of a face.
 * @param {DieShape} shape
 * @param {DieFace} face
 * @returns {Vec3[]}
 */
function flatCorners(shape, face) {
  const shrink = (shape.inradius - shape.radius) / shape.inradius;
  return face.corners.map((corner) => add(scale(shape.vertices[corner], shrink), scale(face.normal, shape.radius)));
}

/**
 * The rounded polyhedron: flat faces, edges bent around a cylinder, corners on a sphere (the
 * shrunk polyhedron grown by `radius`). Each edge and corner piece takes the texture of the
 * face it is nearest to, laid onto that face's plane, so the face's rim runs over the edge.
 * @param {any} THREE
 * @param {DieShape} shape
 */
function roundedPolyhedron(THREE, shape) {
  const atlas = atlasOf(shape.sides);
  const { faces, radius } = shape;
  const shrink = (shape.inradius - radius) / shape.inradius;
  const core = shape.vertices.map((vertex) => scale(vertex, shrink));
  /** @type {number[]} */
  const positions = [];
  /** @type {number[]} */
  const normals = [];
  /** @type {number[]} */
  const uvs = [];
  /**
   * One triangle, wound outwards, textured from `face`.
   * @param {number} face
   * @param {[Vec3, Vec3][]} corners  position and normal
   */
  const triangle = (face, corners) => {
    const [[a], [b], [c]] = corners;
    const facing = cross(sub(b, a), sub(c, a));
    if (dot(facing, facing) < 1e-14) return;
    const outward = corners.reduce((sum, [, normal]) => add(sum, normal), /** @type {Vec3} */ ([0, 0, 0]));
    const ordered = dot(facing, outward) < 0 ? [corners[0], corners[2], corners[1]] : corners;
    for (const [position, normal] of ordered) {
      positions.push(...position);
      normals.push(...normal);
      uvs.push(...atlasUv(atlas, face, position));
    }
  };
  /** @type {Map<string, Vec3[]>} */
  const arcs = new Map();
  /**
   * Normals from face a's to face b's, ARC_STEPS + 1 of them, the same numbers both ways.
   * @param {number} a
   * @param {number} b
   */
  const arc = (a, b) => {
    const [low, high] = a < b ? [a, b] : [b, a];
    const key = `${low}:${high}`;
    let steps = arcs.get(key);
    if (!steps) {
      const from = faces[low].normal;
      const to = faces[high].normal;
      steps = Array.from({ length: ARC_STEPS + 1 }, (_, step) => (step === 0 ? from : step === ARC_STEPS ? to : normalize(slerp(from, to, step / ARC_STEPS))));
      arcs.set(key, steps);
    }
    return a === low ? steps : [...steps].reverse();
  };
  const at = (/** @type {number} */ vertex, /** @type {Vec3} */ normal) => /** @type {[Vec3, Vec3]} */ ([add(core[vertex], scale(normal, radius)), normal]);

  faces.forEach((face, index) => {
    for (let i = 1; i + 1 < face.corners.length; i++) {
      triangle(index, [face.corners[0], face.corners[i], face.corners[i + 1]].map((corner) => at(corner, face.normal)));
    }
  });
  // Edges: the two faces that share each one.
  /** @type {Map<string, {a: number, b: number, faces: number[]}>} */
  const edges = new Map();
  faces.forEach((face, index) => {
    face.corners.forEach((a, i) => {
      const b = face.corners[(i + 1) % face.corners.length];
      const key = a < b ? `${a}:${b}` : `${b}:${a}`;
      const edge = edges.get(key) || { a, b, faces: [] };
      edge.faces.push(index);
      edges.set(key, edge);
    });
  });
  for (const { a, b, faces: [first, second] } of edges.values()) {
    const steps = arc(first, second);
    for (let step = 0; step < ARC_STEPS; step++) {
      const owner = step < ARC_STEPS / 2 ? first : second;
      const [n0, n1] = [steps[step], steps[step + 1]];
      triangle(owner, [at(a, n0), at(b, n0), at(b, n1)]);
      triangle(owner, [at(a, n0), at(b, n1), at(a, n1)]);
    }
  }
  // Corners: a fan from the corner's own direction out to the arcs of its edges.
  shape.vertices.forEach((vertex, index) => {
    const out = normalize(vertex);
    const [e1, e2] = basis(out);
    const around = faces
      .flatMap((face, faceIndex) => (face.corners.includes(index) ? [faceIndex] : []))
      .sort((p, q) => {
        const angle = (/** @type {number} */ f) => Math.atan2(dot(faces[f].normal, e2), dot(faces[f].normal, e1));
        return angle(p) - angle(q);
      });
    const middle = normalize(around.reduce((sum, f) => add(sum, faces[f].normal), /** @type {Vec3} */ ([0, 0, 0])));
    around.forEach((face, i) => {
      const next = around[(i + 1) % around.length];
      const steps = arc(face, next);
      for (let step = 0; step < ARC_STEPS; step++) {
        const owner = step < ARC_STEPS / 2 ? face : next;
        triangle(owner, [at(index, middle), at(index, steps[step]), at(index, steps[step + 1])]);
      }
    });
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute("normal", new THREE.Float32BufferAttribute(normals, 3));
  geometry.setAttribute("uv", new THREE.Float32BufferAttribute(uvs, 2));
  geometry.computeBoundingSphere();
  return geometry;
}

/**
 * Paint every face of a type in a skin into its atlas.
 * @param {number} sides
 * @param {string} skin
 */
function atlasCanvas(sides, skin) {
  const canvas = document.createElement("canvas");
  if (sides === 6) {
    const { width, height, cell, columns } = atlasSize(6);
    canvas.width = width;
    canvas.height = height;
    const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
    dieShape(6).faces.forEach((face, index) => {
      context.drawImage(faceCanvas(skin, face.value, cell), (index % columns) * cell, Math.floor(index / columns) * cell);
    });
    return canvas;
  }
  const atlas = atlasOf(sides);
  canvas.width = atlas.width;
  canvas.height = atlas.height;
  const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  // The faces' outer parts in the edge colour, so that the far mip levels blend nothing else.
  context.fillStyle = diceSkin(skin).skin.edge;
  context.fillRect(0, 0, atlas.width, atlas.height);
  faceLayouts(sides).forEach((layout, index) => {
    const frame = atlas.frames[index];
    const face = polygonFaceCanvas(skin, { ...layout, seed: `${skin}:d${sides}:${index}` });
    context.drawImage(face, frame.x - atlas.cell / 2, frame.y - atlas.cell / 2);
  });
  return canvas;
}

/** @type {Map<number, Omit<import("./diceSkins.js").FaceLayout, "seed">[]>} */
const layouts = new Map();

/**
 * Outline, flat part and numerals of each face of a type, in px of its cell. Every numeral of a
 * type has the same size: the largest at which its widest one still fits the face.
 * @param {number} sides
 */
function faceLayouts(sides) {
  let found = layouts.get(sides);
  if (found) return found;
  const shape = dieShape(sides);
  const atlas = atlasOf(sides);
  const texts = Array.from({ length: sides }, (_, index) => numeralExtent(String(index + 1)));
  const inkWidth = Math.max(...texts.map((extent) => extent.right - extent.left)) * GLYPH_MARGIN;
  const inkHeight = Math.max(...texts.map((extent) => extent.bottom - extent.top)) * GLYPH_MARGIN;
  const fill = GLYPH_FILL[/** @type {keyof GLYPH_FILL} */ (sides)];
  found = shape.faces.map((face, index) => {
    const outline = face.corners.map((corner) => cellPoint(atlas, index, shape.vertices[corner]));
    const flat = flatCorners(shape, face).map((point) => cellPoint(atlas, index, point));
    /** @type {{value: number, room: number[][], up: number[], from: number[]}[]} */
    const spots = [];
    if (sides === 4) {
      // A numeral in each corner, pointing at it, in the corner's third of the flat face.
      const middle = average(flat);
      flat.forEach((corner, i) => {
        const previous = flat[(i + flat.length - 1) % flat.length];
        const next = flat[(i + 1) % flat.length];
        const room = [corner, average([corner, next]), middle, average([corner, previous])];
        const up = unit2([corner[0] - middle[0], corner[1] - middle[1]]);
        spots.push({ value: shape.vertexValues[face.corners[i]], room, up, from: corner });
      });
    } else {
      spots.push({ value: face.value, room: flat, up: [0, -1], from: average(flat) });
    }
    return {
      size: atlas.cell,
      outline,
      flat,
      glyphs: spots.map(({ value, room, up, from }) => {
        const stretch = sides === 4 ? D4_STRETCH : 1;
        const fit = fitGlyph(room, from, up, inkWidth, inkHeight * stretch, sides === 4);
        return { value, x: fit.x, y: fit.y, size: fit.size * fill, angle: Math.atan2(up[0], -up[1]), stretch };
      }),
    };
  });
  // One size for every numeral of the type.
  const size = Math.min(...found.flatMap((layout) => layout.glyphs.map((glyph) => glyph.size)));
  for (const layout of found) for (const glyph of layout.glyphs) glyph.size = size;
  layouts.set(sides, found);
  return found;
}

/**
 * The biggest numeral box (`width` × `height` per unit of size, its top towards `up`) that fits
 * into a convex polygon, its middle somewhere on the line through `from` along `up` (from the
 * corner inwards when `inwards`).
 * @param {number[][]} polygon  px
 * @param {number[]} from
 * @param {number[]} up  unit, px (y down)
 * @param {number} width
 * @param {number} height
 * @param {boolean} inwards
 */
function fitGlyph(polygon, from, up, width, height, inwards) {
  const reach = Math.max(...polygon.map(([x, y]) => Math.hypot(x - from[0], y - from[1])));
  const side = [-up[1], up[0]];
  let best = { size: 0, x: from[0], y: from[1] };
  for (let step = 0; step <= 24; step++) {
    const t = inwards ? -(step / 24) * reach : ((step - 12) / 12) * reach * 0.4;
    const x = from[0] + up[0] * t;
    const y = from[1] + up[1] * t;
    let low = 0;
    let high = reach * 4;
    for (let round = 0; round < 24; round++) {
      const size = (low + high) / 2;
      const w = (width * size) / 2;
      const h = (height * size) / 2;
      const corners = [
        [x + side[0] * w + up[0] * h, y + side[1] * w + up[1] * h],
        [x - side[0] * w + up[0] * h, y - side[1] * w + up[1] * h],
        [x - side[0] * w - up[0] * h, y - side[1] * w - up[1] * h],
        [x + side[0] * w - up[0] * h, y + side[1] * w - up[1] * h],
      ];
      if (corners.every((point) => insideConvex(polygon, point))) low = size;
      else high = size;
    }
    if (low > best.size) best = { size: low, x, y };
  }
  return best;
}

/**
 * @param {number[][]} polygon  convex, either way round
 * @param {number[]} point
 */
function insideConvex(polygon, point) {
  let sign = 0;
  for (let i = 0; i < polygon.length; i++) {
    const [ax, ay] = polygon[i];
    const [bx, by] = polygon[(i + 1) % polygon.length];
    const side = (bx - ax) * (point[1] - ay) - (by - ay) * (point[0] - ax);
    if (Math.abs(side) < 1e-9) continue;
    if (!sign) sign = Math.sign(side);
    else if (Math.sign(side) !== sign) return false;
  }
  return true;
}

/** @param {number[][]} points */
function average(points) {
  return [points.reduce((sum, [x]) => sum + x, 0) / points.length, points.reduce((sum, [, y]) => sum + y, 0) / points.length];
}

/** @param {number[]} vector */
function unit2([x, y]) {
  const length = Math.hypot(x, y) || 1;
  return [x / length, y / length];
}

/**
 * @param {number} value
 * @param {number} min
 * @param {number} max
 */
function clamp(value, min, max) {
  return Math.min(Math.max(value, min), max);
}
