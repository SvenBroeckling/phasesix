// @ts-check
import { chainText, dieClass, rolledDice, successCount } from "./diceResult.js";
import { playDiceEffect, tintColor } from "./DiceEffects.js";
import { motionReduced } from "./effectSettings.js";
import { diceSkin, faceCanvas } from "./diceSkins.js";
import { t } from "./i18n.js";
import { isUserColor, userColor } from "./userColors.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./types.js").DiceRoll} DiceRoll */
/** @typedef {import("./types.js").RolledDie} RolledDie */
/** @typedef {import("./types.js").Player} Player */
/** @typedef {import("./DiceEffects.js").DiceEvent} DiceEvent */

/**
 * @typedef {Object} Pose  position in die edges (x right, y up, z down the screen) and rotation
 * @property {number[]} p  [x, y, z]
 * @property {number[]} q  [x, y, z, w]
 *
 * @typedef {Object} Throw
 * @property {number[]} p
 * @property {number[]} q
 * @property {number[]} v  velocity
 * @property {number[]} w  angular velocity
 *
 * @typedef {Object} Simulation
 * @property {Float32Array} frames  per frame and die: x, y, z, qx, qy, qz, qw
 * @property {number} count  frames
 * @property {number[]} up  index of the box face that ends up on top, per die
 * @property {Pose[]} final
 *
 * @typedef {Object} Die  one rolled value and the meshes of its chain
 * @property {RolledDie} rolled
 * @property {any[]} meshes  one per chain face landed so far
 * @property {Pose[]} poses  final pose per chain face
 * @property {HTMLElement | null} badge
 *
 * @typedef {Object} ActiveRoll
 * @property {DiceRoll} payload
 * @property {string} skin
 * @property {number} size  die edge in px
 * @property {{x: number, y: number, width: number, height: number}} region  layer px
 * @property {{halfWidth: number, halfDepth: number}} tray  in die edges
 * @property {any[]} materials  face materials of this roll: values 1…6, then a blank face
 * @property {Die[]} dice
 * @property {{meshes: any[], sim: Simulation, start: number, done: () => void} | null} playing
 * @property {HTMLElement | null} card
 * @property {number} fadeStart  0 while not fading
 * @property {number} fadeMs
 * @property {boolean} retired  pushed out by newer rolls: skips the rest and fades out quickly
 * @property {Promise<void>} aborted  resolves when retired
 * @property {() => void} abort
 *
 * @typedef {Object} BatchEntry
 * @property {string} name
 * @property {number} total
 * @property {string} rank  the best die's class: megacrit, crit, success or fail
 *
 * @typedef {Object} Batch  one card for the initiative rolls of one request
 * @property {string} id
 * @property {HTMLElement} card
 * @property {HTMLElement} list
 * @property {BatchEntry[]} entries
 * @property {number} timer
 * @property {number} pending  rolls of the batch still being thrown; the card waits for them
 */

/**
 * Vendored libraries, loaded on the first roll only. The paths are not literals so that the
 * type check does not pull the vendored code in; the page's import map versions them.
 */
const VENDOR = {
  three: "./vendor/three-0.169.0.module.min.js",
  cannon: "./vendor/cannon-es-0.20.0.js",
};
/** Dice drawn per roll; the result card still lists all of them. */
const MAX_DICE = 60;
/** Frames per resolution check, the median that counts as slow, and the lowest pixel ratio. */
const ADAPT_FRAMES = 30;
const SLOW_FRAME_MS = 24;
const MIN_PIXEL_RATIO = 0.5;
/** Size of a die thrown beside a token, in world px (tokens are 64–100), and the smallest size on screen. */
const DIE_WORLD_PX = 40;
const MIN_DIE_PX = 16;
/** Trays shown at once; a newer roll retires the oldest early, so roll spam can't pile up. */
const MAX_TRAYS = 4;
/** Fade of a retired roll. */
const RETIRE_FADE_MS = 250;
/** Bigger rolls cast no shadows, which keeps them smooth on weak GPUs. */
const MAX_SHADOW_DICE = 24;
const FPS = 60;
const MAX_FRAMES = 5 * FPS;
/** Frames that ease a die resting on an edge onto its top face. */
const SNAP_FRAMES = 8;
/** In die edges per s², a little floaty so the throw stays readable. */
const GRAVITY = 70;
/** A 6 glows this long before its follow-up die bursts out of it. */
const STAGE_PAUSE_MS = 450;
/** Dice, badges and card stay this long after the last die lands. */
const HOLD_MS = 6500;
const FADE_MS = 700;
const FIELD_OF_VIEW = 30;
/** Height of the tray's invisible lid, in die edges. */
const TRAY_HEIGHT = 9;
/** Pre-simulation gets this many ms per frame (all running throws together), so the page keeps drawing frames. */
const SLICE_MS = 6;
/** Box faces of three's BoxGeometry, in material group order: +x, -x, +y, -y, +z, -z. */
const FACE_AXES = [
  [1, 0, 0],
  [-1, 0, 0],
  [0, 1, 0],
  [0, -1, 0],
  [0, 0, 1],
  [0, 0, -1],
];

/**
 * 3D dice on a transparent WebGL layer above the table, for `dice.rolled` messages. The server
 * has rolled already: the physics is only for the show. Each throw is simulated first, then
 * the faces are numbered so that the server's value ends up on top, and the recorded motion is
 * played back. An exploding die (a 6) glows and a follow-up die bursts out of it; a badge sums
 * the chain. A result card lists the dice and the total.
 */
export class DiceTray {
  /**
   * @param {{root: HTMLElement, viewport: HTMLElement, camera: Camera, store: ObjectStore,
   *   players?: Player[]}} options
   */
  constructor({ root, viewport, camera, store, players = [] }) {
    this.root = root;
    this.viewport = viewport;
    this.camera = camera;
    this.store = store;
    this.players = players;
    this.layer = document.createElement("div");
    this.layer.className = "table-dice";
    this.layer.hidden = true;
    root.append(this.layer);
    /** @type {Promise<void> | null} */
    this._loading = null;
    /** @type {any} three.js, once loaded */
    this.three = null;
    /** @type {any} cannon-es, once loaded */
    this.cannon = null;
    /** @type {any} */
    this.renderer = null;
    /** Canvas pixel ratio, lowered by _adaptResolution() while frames are slow. */
    this._maxPixelRatio = Math.min(window.devicePixelRatio || 1, 2);
    this._pixelRatio = this._maxPixelRatio;
    /** @type {number[]} */
    this._recentFrames = [];
    /** Start of this frame's simulation budget, see _nextSlot(). */
    this._budgetStart = 0;
    /** @type {Promise<void> | null} */
    this._slot = null;
    /** @type {Map<string, any[]>} unused face materials per skin and value, see _material() */
    this._materialPool = new Map();
    /** @type {any} renderer for skin previews, see preview() */
    this._previewRenderer = null;
    /** @type {any} three.js scene objects, set up with the libraries */
    this.scene = null;
    /** @type {any} */
    this.view = null;
    /** @type {any} */
    this.sun = null;
    /** @type {any} */
    this.floor = null;
    /** @type {any} */
    this.geometry = null;
    /** @type {Map<string, any>} face textures per skin and value */
    this._textures = new Map();
    /** Layer size in px. */
    this.width = 1;
    this.height = 1;
    this.distance = 1;
    /** The part of the layer the canvas covers (layer px). */
    this._crop = { x: 0, y: 0, width: 1, height: 1 };
    /** @type {{x: number, y: number, width: number, height: number} | null} the canvas size now */
    this._applied = null;
    /** WebGL could not start: show the result cards only. */
    this.cardsOnly = false;
    /** @type {Set<ActiveRoll>} */
    this.rolls = new Set();
    /** @type {{mesh: any, from: number, start: number, ms: number}[]} */
    this._glows = [];
    this._frame = 0;
    /** Per-frame times of the last rolls (ms), for performance checks. */
    this.frameTimes = /** @type {number[]} */ ([]);
    this._lastFrame = 0;
    /** @type {Map<string, Batch>} cards that sum up batch rolls, by batch id */
    this.batches = new Map();
  }

  /** The 3D libraries have been loaded. */
  get loaded() {
    return !!this.three;
  }

  /**
   * Show a roll from the server. Resolves when its dice and card are gone again.
   * @param {DiceRoll} payload
   */
  async roll(payload) {
    const all = rolledDice(payload);
    if (!all.length) return;
    try {
      await this._load();
    } catch (error) {
      console.warn("table: dice cannot be drawn, showing the result only", error);
      this.cardsOnly = true;
    }
    this.layer.hidden = false;
    const batch = payload.batch ? this._batch(payload.batch) : null;
    if (batch) batch.pending += 1;
    let counted = false;
    const live = [...this.rolls].filter((other) => !other.retired);
    for (const old of live.slice(0, Math.max(0, live.length + 1 - MAX_TRAYS))) this._retire(old);
    /** @type {ActiveRoll} */
    const roll = this._createRoll(payload, all.slice(0, MAX_DICE));
    this.rolls.add(roll);
    this._updateCrop();
    try {
      if (!this.cardsOnly) await this._throw(roll);
      // The rolls of a batch (the GM's "all NPCs") share one card, so cards don't pile up;
      // a roll pushed out by newer ones still gets its line there.
      if (batch) {
        counted = true;
        this._addToBatch(batch, payload, all);
      } else if (!roll.retired) this._showCard(roll, all);
      if (!roll.retired) await Promise.race([sleep(HOLD_MS), roll.aborted]);
      roll.fadeStart = performance.now();
      roll.card?.classList.add("is-leaving");
      for (const die of roll.dice) die.badge?.classList.add("is-leaving");
      this._wake();
      await sleep(roll.fadeMs);
    } finally {
      if (batch && !counted) {
        batch.pending -= 1;
        this._holdBatch(batch);
      }
      this._dispose(roll);
    }
  }

  /**
   * A still picture of two dice in a skin, drawn with the tray's dice (for the preferences).
   * Uses a small renderer of its own, so the table's dice layer is not disturbed; free it with
   * `disposePreviews()`. Resolves to null when WebGL is not available.
   * @param {string} skin
   * @param {number} width  CSS px
   * @param {number} height
   * @returns {Promise<HTMLCanvasElement | null>}
   */
  async preview(skin, width, height) {
    try {
      await this._load();
    } catch {
      return null;
    }
    const THREE = this.three;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    if (!this._previewRenderer) {
      this._previewRenderer = new THREE.WebGLRenderer({ alpha: true, antialias: true });
      this._previewRenderer.setClearColor(0x000000, 0);
    }
    const renderer = this._previewRenderer;
    renderer.setPixelRatio(ratio);
    renderer.setSize(width, height, false);
    const scene = new THREE.Scene();
    scene.add(new THREE.AmbientLight(0xffffff, 1.1));
    const sun = new THREE.DirectionalLight(0xfff4e0, 2.4);
    sun.position.set(-2, 4, 3);
    scene.add(sun);
    const view = new THREE.PerspectiveCamera(30, width / height, 0.1, 50);
    view.position.set(0, 2.6, 3.4);
    view.lookAt(0, 0.1, 0);
    const materials = this._materials(skin);
    // A 6 and a 5 on top, turned so that two side faces show as well.
    for (const [value, x, turn, tilt] of [[6, -0.72, 0.5, 0.12], [5, 0.72, -0.35, -0.1]]) {
      const mesh = new THREE.Mesh(this.geometry, faceValues(2, value).map((face) => materials[face - 1]));
      mesh.position.set(x, 0, 0);
      mesh.rotation.set(tilt, turn, 0);
      scene.add(mesh);
    }
    renderer.render(scene, view);
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    // Copy right after rendering, while the drawing buffer still holds the picture.
    canvas.getContext("2d")?.drawImage(renderer.domElement, 0, 0, canvas.width, canvas.height);
    for (const material of materials) this._release(material);
    return canvas;
  }

  /** Free the preview renderer (its WebGL context). */
  disposePreviews() {
    this._previewRenderer?.dispose();
    this._previewRenderer?.forceContextLoss();
    this._previewRenderer = null;
  }

  /**
   * End a roll early: its throw stops where it is and it fades out quickly.
   * @param {ActiveRoll} roll
   */
  _retire(roll) {
    if (roll.retired) return;
    roll.retired = true;
    roll.fadeMs = RETIRE_FADE_MS;
    roll.abort();
    const playing = roll.playing;
    roll.playing = null;
    playing?.done();
  }

  /** Load three.js and cannon-es and set up the scene (once). */
  _load() {
    this._loading ??= (async () => {
      const [three, cannon] = await Promise.all([import(VENDOR.three), import(VENDOR.cannon)]);
      this.three = three;
      this.cannon = cannon;
      this._setUpScene();
    })();
    return this._loading;
  }

  _setUpScene() {
    const THREE = this.three;
    const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true });
    renderer.setPixelRatio(this._pixelRatio);
    renderer.setClearColor(0x000000, 0);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.domElement.className = "table-dice__canvas";
    this.renderer = renderer;
    this.layer.prepend(renderer.domElement);

    this.scene = new THREE.Scene();
    this.view = new THREE.PerspectiveCamera(FIELD_OF_VIEW, 1, 1, 10000);
    this.scene.add(new THREE.AmbientLight(0xffffff, 1.1));
    const sun = new THREE.DirectionalLight(0xfff4e0, 2.4);
    sun.castShadow = true;
    sun.shadow.mapSize.set(1024, 1024);
    sun.shadow.bias = -0.0005;
    this.sun = sun;
    this.scene.add(sun, sun.target);
    // An invisible floor that only takes the dice shadows.
    this.floor = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShadowMaterial({ opacity: 0.35 }));
    this.floor.rotation.x = -Math.PI / 2;
    this.floor.receiveShadow = true;
    this.scene.add(this.floor);
    this.geometry = roundedBox(THREE, 0.12);
    this._resize();
    new ResizeObserver(() => this._resize()).observe(this.root);
  }

  /**
   * A straight-down camera whose floor plane (y = 0) maps 1:1 onto layer pixels: x → x, z → y.
   */
  _resize() {
    if (!this.renderer) return;
    const width = Math.max(1, this.root.clientWidth);
    const height = Math.max(1, this.root.clientHeight);
    this.width = width;
    this.height = height;
    const distance = height / 2 / Math.tan(((FIELD_OF_VIEW / 2) * Math.PI) / 180);
    this.distance = distance;
    const view = this.view;
    view.aspect = width / height;
    view.near = distance * 0.3;
    view.far = distance * 1.5;
    view.position.set(width / 2, distance, height / 2);
    view.up.set(0, 0, -1);
    view.lookAt(width / 2, 0, height / 2);
    view.updateProjectionMatrix();
    this.floor.position.set(width / 2, 0, height / 2);
    this.floor.scale.set(width * 2, height * 2, 1);
    this._applied = null;
    this._updateCrop();
  }

  /**
   * Size the canvas to the part of the layer the active rolls can reach (their trays up to the
   * lid, in perspective) and render only that window of the full view: drawing and compositing
   * a viewport-sized canvas every frame is what makes big rolls slow on weak GPUs.
   */
  _updateCrop() {
    if (!this.renderer) return;
    const view = this.view;
    const previous = this._applied;
    view.clearViewOffset();
    this._crop = { x: 0, y: 0, width: this.width, height: this.height };
    let left = Infinity;
    let top = Infinity;
    let right = -Infinity;
    let bottom = -Infinity;
    for (const roll of this.rolls) {
      const { x, y, width, height } = roll.region;
      const pad = roll.size * 1.5;
      for (const lift of [0, TRAY_HEIGHT * roll.size]) {
        for (const [px, pz] of [[x, y], [x + width, y], [x, y + height], [x + width, y + height]]) {
          const point = this._project(px, lift, pz);
          left = Math.min(left, point.x - pad);
          top = Math.min(top, point.y - pad);
          right = Math.max(right, point.x + pad);
          bottom = Math.max(bottom, point.y + pad);
        }
      }
    }
    if (left === Infinity) return;
    // Several trays at once (busy table, roll spam): take the whole layer in one step instead of
    // growing the canvas tray by tray.
    if ([...this.rolls].filter((roll) => !roll.retired).length > 1) {
      left = 0;
      top = 0;
      right = this.width;
      bottom = this.height;
    }
    const crop = {
      x: Math.max(0, Math.floor(left)),
      y: Math.max(0, Math.floor(top)),
      width: 0,
      height: 0,
    };
    crop.width = Math.max(1, Math.min(this.width, Math.ceil(right)) - crop.x);
    crop.height = Math.max(1, Math.min(this.height, Math.ceil(bottom)) - crop.y);
    // Keep the canvas while it still covers the trays and isn't much too big: resizing it
    // reallocates the drawing buffer, which roll after roll would stutter.
    const kept = previous;
    if (
      kept &&
      kept.x <= crop.x &&
      kept.y <= crop.y &&
      kept.x + kept.width >= crop.x + crop.width &&
      kept.y + kept.height >= crop.y + crop.height &&
      kept.width * kept.height <= 2 * crop.width * crop.height
    ) {
      this._crop = kept;
      view.setViewOffset(this.width, this.height, kept.x, kept.y, kept.width, kept.height);
      return;
    }
    this._crop = crop;
    this._applied = crop;
    this.renderer.setSize(crop.width, crop.height, false);
    Object.assign(this.renderer.domElement.style, {
      left: `${crop.x}px`,
      top: `${crop.y}px`,
      width: `${crop.width}px`,
      height: `${crop.height}px`,
    });
    view.setViewOffset(this.width, this.height, crop.x, crop.y, crop.width, crop.height);
    // The sun keeps its direction; its shadow camera covers only the cropped part.
    const sun = this.sun;
    const centreX = crop.x + crop.width / 2;
    const centreZ = crop.y + crop.height / 2;
    sun.target.position.set(centreX, 0, centreZ);
    sun.position.set(centreX - this.width * 0.2, this.distance * 0.8, centreZ - this.height * 0.6);
    const reach = Math.hypot(crop.width, crop.height) / 2 + 50;
    Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 1, far: this.distance * 3 });
    sun.shadow.camera.updateProjectionMatrix();
    this._wake();
  }

  /**
   * @param {DiceRoll} payload
   * @param {RolledDie[]} dice
   * @returns {ActiveRoll}
   */
  _createRoll(payload, dice) {
    const { name: skin } = diceSkin(payload.skin);
    const width = this._freeWidth();
    const height = this.root.clientHeight;
    // A tray with about two die edges of room per die, fitted into the view.
    const columns = Math.ceil(Math.sqrt(dice.length * 1.5));
    const rows = Math.ceil(dice.length / columns);
    const halfWidth = Math.max(4, columns + 1);
    const halfDepth = Math.max(3, rows + 1);
    let preferred = dice.length <= 6 ? 46 : dice.length <= 12 ? 40 : dice.length <= 24 ? 32 : 26;
    // Dice thrown beside a token are sized like things on the board, so at a low zoom they
    // don't spill over the neighbouring tokens.
    if (this._tokenBox(payload)) preferred = clamp(DIE_WORLD_PX * this.camera.scale, MIN_DIE_PX, preferred);
    const size = Math.max(12, Math.min(preferred, (width - 32) / (halfWidth * 2), (height * 0.55) / (halfDepth * 2)));
    const region = this._placeRegion(payload, halfWidth * 2 * size, halfDepth * 2 * size);
    /** @type {() => void} */
    let abort = () => {};
    /** @type {Promise<void>} */
    const aborted = new Promise((resolve) => (abort = () => resolve(undefined)));
    return {
      payload,
      skin,
      size,
      region,
      tray: { halfWidth, halfDepth },
      materials: this.cardsOnly ? [] : this._materials(skin),
      dice: dice.map((rolled) => ({ rolled, meshes: [], poses: [], badge: null })),
      playing: null,
      card: null,
      fadeStart: 0,
      fadeMs: FADE_MS,
      retired: false,
      aborted,
      abort,
    };
  }

  /**
   * Where the dice land (layer px): beside the roller's token when it is on screen, otherwise
   * at the bottom centre; moved aside when another roll is still there.
   * @param {DiceRoll} payload
   * @param {number} width
   * @param {number} height
   */
  _placeRegion(payload, width, height) {
    const layerWidth = this._freeWidth();
    const layerHeight = this.root.clientHeight;
    const token = this._tokenBox(payload);
    /** @type {{x: number, y: number}[]} */
    const centres = [];
    if (token) {
      const right = token.x + token.width + 12 + width / 2;
      const left = token.x - 12 - width / 2;
      const middle = token.y + token.height / 2;
      if (right + width / 2 <= layerWidth - 8) centres.push({ x: right, y: middle });
      if (left - width / 2 >= 8) centres.push({ x: left, y: middle });
      centres.push({ x: token.x + token.width / 2, y: token.y + token.height + 12 + height / 2 });
    }
    const bottom = { x: layerWidth / 2, y: layerHeight - 90 - height / 2 };
    centres.push(bottom, { x: bottom.x - width - 16, y: bottom.y }, { x: bottom.x + width + 16, y: bottom.y }, { x: bottom.x, y: bottom.y - height - 16 });
    const boxes = centres.map(({ x, y }) => ({
      x: clamp(x - width / 2, 8, layerWidth - width - 8),
      y: clamp(y - height / 2, 8, layerHeight - height - 8),
      width,
      height,
    }));
    const taken = [...this.rolls].filter((roll) => !roll.retired).map((roll) => roll.region);
    return boxes.find((box) => !taken.some((other) => overlaps(box, other))) || boxes[0];
  }

  /**
   * Width of the layer not covered by a side panel (the character or foe fly-in on a wide
   * screen): dice and cards stay left of it. A full-width panel (phone) does not count, the
   * dice are drawn over it.
   */
  _freeWidth() {
    const width = this.root.clientWidth;
    const panel = this.root.querySelector(".table-character-panel.is-open");
    if (!panel) return width;
    const left = panel.getBoundingClientRect().left - this.root.getBoundingClientRect().left;
    return left > width * 0.4 ? left : width;
  }

  /**
   * The roller's token on screen, in layer px, or null when it is not on the table or out of view.
   * @param {DiceRoll} payload
   */
  _tokenBox(payload) {
    const object = this._token(payload);
    if (!object) return null;
    const { x, y, width, height } = object.data;
    const scale = this.camera.scale;
    const topLeft = this.camera.worldToScreen(x, y);
    const viewport = this.viewport.getBoundingClientRect();
    const root = this.root.getBoundingClientRect();
    const box = {
      x: topLeft.x + viewport.left - root.left,
      y: topLeft.y + viewport.top - root.top,
      width: width * scale,
      height: height * scale,
    };
    const centreX = box.x + box.width / 2;
    const centreY = box.y + box.height / 2;
    const visible = centreX >= 0 && centreY >= 0 && centreX <= this._freeWidth() && centreY <= root.height;
    return visible ? box : null;
  }

  /** @param {DiceRoll} payload */
  _token(payload) {
    // Initiative rolls name their token: two tokens of one foe each get their own dice.
    if (payload.token_id) {
      const token = this.store.get(payload.token_id);
      if (token) return token;
    }
    // A pet's roll is rolled as its owner's character but lands on the pet.
    const pet = payload.character_foe_id;
    if (pet != null) {
      const token = this.store.all().find((object) => object.data.kind === "token" && object.data.character_foe_id === pet);
      if (token) return token;
    }
    // A foe's roll from the GM's foe panel names the foe token itself.
    if (payload.foe_token_id) return this.store.get(payload.foe_token_id) || null;
    const character = payload.character_id;
    if (character == null) return null;
    return (
      this.store.all().find((object) => object.data.kind === "token" && object.data.character_id === character) || null
    );
  }

  /** @param {DiceRoll} payload */
  _rollerName(payload) {
    const token = this._token(payload);
    if (token?.data.name) return token.data.name;
    return this.players.find((player) => player.user_id === payload.by_user_id)?.name || "";
  }

  /**
   * The face materials of a skin (index = value - 1, then the blank face), new for each roll so
   * that a roll can fade out on its own.
   * @param {string} skin
   */
  _materials(skin) {
    return [1, 2, 3, 4, 5, 6, 0].map((value) => this._material(skin, value));
  }

  /**
   * A face material from the pool. Materials are reused instead of disposed: disposing the last
   * user of a shader program frees it, and compiling it again stalls the next roll. They are
   * always transparent (opacity 1 until a fade), so no other shader variant is ever needed.
   * @param {string} skin
   * @param {number} value  1…6, 0 for blank
   */
  _material(skin, value) {
    const key = `${skin}:${value}`;
    const pooled = this._materialPool.get(key)?.pop();
    if (pooled) return pooled;
    const look = diceSkin(skin).skin;
    const params = {
      map: this._texture(skin, value),
      roughness: look.roughness,
      metalness: look.metalness,
      emissive: 0x000000,
      transparent: true,
    };
    // A lacquer or glass layer needs the physical material; plain skins keep the cheaper one.
    const material = look.clearcoat
      ? new this.three.MeshPhysicalMaterial({
          ...params,
          clearcoat: look.clearcoat,
          clearcoatRoughness: look.clearcoatRoughness ?? 0.1,
        })
      : new this.three.MeshStandardMaterial(params);
    material.userData.pool = { skin, value };
    return material;
  }

  /** @param {any} material  back into the pool, reset */
  _release(material) {
    const { skin, value } = material.userData.pool;
    material.opacity = 1;
    material.emissive.setHex(0x000000);
    material.emissiveIntensity = 1;
    const key = `${skin}:${value}`;
    const pool = this._materialPool.get(key) || [];
    pool.push(material);
    this._materialPool.set(key, pool);
  }

  /**
   * @param {string} skin
   * @param {number} value
   */
  _texture(skin, value) {
    const key = `${skin}:${value}`;
    let texture = this._textures.get(key);
    if (!texture) {
      texture = new this.three.CanvasTexture(faceCanvas(skin, value));
      texture.colorSpace = this.three.SRGBColorSpace;
      texture.anisotropy = 4;
      this._textures.set(key, texture);
    }
    return texture;
  }

  /**
   * Throw the dice, then let every 6 burst into its follow-up die until all chains are complete.
   * @param {ActiveRoll} roll
   */
  async _throw(roll) {
    const longest = Math.max(...roll.dice.map((die) => die.rolled.chain.length));
    for (let stage = 0; stage < longest; stage++) {
      const dice = roll.dice.filter((die) => die.rolled.chain.length > stage);
      const throws = stage === 0 ? this._initialThrows(roll, dice.length) : dice.map((die) => burstFrom(die.poses[stage - 1], roll.tray));
      const statics = roll.dice.flatMap((die) => die.poses);
      const sim = await this._simulate(roll.tray, statics, throws, () => roll.retired);
      if (roll.retired) return;
      const meshes = dice.map((die, index) => {
        const mesh = this._dieMesh(roll, sim.up[index], die.rolled.chain[stage]);
        die.meshes.push(mesh);
        die.poses.push(sim.final[index]);
        return mesh;
      });
      if (stage > 0) {
        for (const die of dice) this._effect(roll, die, stage - 1, "explode");
      }
      await this._play(roll, meshes, sim);
      if (roll.retired) return;
      for (const die of dice) this._landed(roll, die, stage);
      if (stage < longest - 1) await Promise.race([sleep(STAGE_PAUSE_MS), roll.aborted]);
      if (roll.retired) return;
    }
  }

  /**
   * A die of a chain came to rest: update its badge, light a 6, play the events.
   * @param {ActiveRoll} roll
   * @param {Die} die
   * @param {number} stage
   */
  _landed(roll, die, stage) {
    const { chain, value } = die.rolled;
    const face = chain[stage];
    const done = stage === chain.length - 1;
    if (stage === 0 && face === 1) this._effect(roll, die, stage, "one");
    if (!done) {
      // The die exploded (a 6 for a d6): it keeps a soft glow so the follow-up's origin stays visible.
      const mesh = die.meshes[stage];
      mesh.userData.baseGlow = 0.35;
      this._glow(mesh, 0.9, 500, "six", effectTint(roll.payload));
      this._effect(roll, die, stage, "six");
    }
    // Faces above 6 (other dice than d6) show blank on the d6 mesh, so the badge names them.
    if (chain.length > 1 || chain.some((one) => one > 6)) this._badge(roll, die, chainText(chain.slice(0, stage + 1), done));
    if (done && value >= 17) this._effect(roll, die, stage, "megacrit");
    else if (done && value >= 11) this._effect(roll, die, stage, "crit");
  }

  /**
   * @param {ActiveRoll} roll
   * @param {Die} die
   * @param {number} stage  the chain face the effect plays at
   * @param {DiceEvent} event
   */
  _effect(roll, die, stage, event) {
    const name = roll.payload.effects?.[event];
    if (!name || name === "none") return;
    const mesh = die.meshes[stage];
    const point = this._project(mesh.position.x, mesh.position.y, mesh.position.z);
    playDiceEffect(name, {
      event,
      layer: this.layer,
      shakeTarget: this.viewport,
      x: point.x,
      y: point.y,
      size: roll.size,
      tint: effectTint(roll.payload),
      glowDie: (intensity, ms) => this._glow(mesh, intensity, ms, event, effectTint(roll.payload)),
    });
  }

  /**
   * Start positions along one side of the tray, thrown towards the middle.
   * @param {ActiveRoll} roll
   * @param {number} count
   * @returns {Throw[]}
   */
  _initialThrows(roll, count) {
    const { halfWidth, halfDepth } = roll.tray;
    const fromLeft = Math.random() < 0.5;
    const perColumn = Math.max(1, Math.floor((halfDepth * 2 - 1) / 1.3));
    return Array.from({ length: count }, (_, index) => {
      const column = Math.floor(index / perColumn);
      const row = index % perColumn;
      const rowsInColumn = Math.min(perColumn, count - column * perColumn);
      const x = -halfWidth + 0.9 + column * 1.3;
      const z = (row - (rowsInColumn - 1) / 2) * 1.3;
      const direction = fromLeft ? 1 : -1;
      return {
        p: [x * direction, 1.2 + Math.random() * 1.5, z],
        q: randomQuaternion(),
        v: [direction * (12 + Math.random() * 8), 2 + Math.random() * 4, (Math.random() - 0.5) * 8],
        w: [0, 0, 0].map(() => (Math.random() - 0.5) * 36),
      };
    });
  }

  /**
   * Run the physics ahead of time, in slices between animation frames, and record the motion.
   * @param {{halfWidth: number, halfDepth: number}} tray
   * @param {Pose[]} statics  dice already lying in the tray
   * @param {Throw[]} throws
   * @param {() => boolean} [stopped]  give up early (the roll was retired)
   * @returns {Promise<Simulation>}
   */
  async _simulate(tray, statics, throws, stopped = () => false) {
    const C = this.cannon;
    const world = new C.World({ gravity: new C.Vec3(0, -GRAVITY, 0), allowSleep: true });
    world.broadphase = new C.SAPBroadphase(world);
    world.defaultContactMaterial.friction = 0.3;
    world.defaultContactMaterial.restitution = 0.3;
    const floor = new C.Body({ mass: 0, shape: new C.Plane() });
    floor.quaternion.setFromEuler(-Math.PI / 2, 0, 0);
    world.addBody(floor);
    const ceiling = new C.Body({ mass: 0, shape: new C.Plane(), position: new C.Vec3(0, TRAY_HEIGHT, 0) });
    ceiling.quaternion.setFromEuler(Math.PI / 2, 0, 0);
    world.addBody(ceiling);
    const { halfWidth, halfDepth } = tray;
    for (const [x, z, sx, sz] of [
      [-halfWidth - 1, 0, 1, halfDepth + 2],
      [halfWidth + 1, 0, 1, halfDepth + 2],
      [0, -halfDepth - 1, halfWidth + 2, 1],
      [0, halfDepth + 1, halfWidth + 2, 1],
    ]) {
      world.addBody(new C.Body({ mass: 0, shape: new C.Box(new C.Vec3(sx, 6, sz)), position: new C.Vec3(x, 5, z) }));
    }
    const cube = new C.Box(new C.Vec3(0.5, 0.5, 0.5));
    for (const pose of statics) {
      world.addBody(
        new C.Body({ mass: 0, shape: cube, position: new C.Vec3(...pose.p), quaternion: new C.Quaternion(...pose.q) }),
      );
    }
    const bodies = throws.map((start) => {
      const body = new C.Body({
        mass: 1,
        shape: cube,
        position: new C.Vec3(...start.p),
        quaternion: new C.Quaternion(...start.q),
        velocity: new C.Vec3(...start.v),
        angularVelocity: new C.Vec3(...start.w),
        linearDamping: 0.1,
        angularDamping: 0.15,
        sleepSpeedLimit: 0.25,
        sleepTimeLimit: 0.2,
      });
      world.addBody(body);
      return body;
    });

    const stride = bodies.length * 7;
    let frames = new Float32Array(stride * (MAX_FRAMES + SNAP_FRAMES + 1));
    let count = 0;
    const record = () => {
      bodies.forEach((body, index) => {
        const offset = count * stride + index * 7;
        frames.set([body.position.x, body.position.y, body.position.z, body.quaternion.x, body.quaternion.y, body.quaternion.z, body.quaternion.w], offset);
      });
      count += 1;
    };
    record();
    for (let frame = 0; frame < MAX_FRAMES; frame++) {
      while (performance.now() - this._budgetStart > SLICE_MS) await this._nextSlot();
      if (stopped()) break;
      world.step(1 / (FPS * 2));
      world.step(1 / (FPS * 2));
      record();
      if (frame > 20 && bodies.every((body) => body.sleepState === C.Body.SLEEPING)) break;
    }

    // Settle every die flat on its most upward face, and remember which face that is.
    const THREE = this.three;
    const current = new THREE.Quaternion();
    const turn = new THREE.Quaternion();
    const axis = new THREE.Vector3();
    const up = new THREE.Vector3(0, 1, 0);
    const last = (count - 1) * stride;
    /** @type {number[]} */
    const ups = [];
    /** @type {Pose[]} */
    const final = [];
    const targets = bodies.map((_, index) => {
      const offset = last + index * 7;
      current.fromArray(frames, offset + 3);
      let best = 0;
      let bestY = -2;
      FACE_AXES.forEach((face, faceIndex) => {
        axis.fromArray(face).applyQuaternion(current);
        if (axis.y > bestY) {
          bestY = axis.y;
          best = faceIndex;
        }
      });
      axis.fromArray(FACE_AXES[best]).applyQuaternion(current);
      turn.setFromUnitVectors(axis, up);
      const target = turn.clone().multiply(current).normalize();
      const y = frames[offset + 1];
      const p = [frames[offset], y < 1 ? 0.5 : y, frames[offset + 2]];
      ups.push(best);
      final.push({ p, q: target.toArray() });
      return { offset, p, q: target.toArray() };
    });
    const from = frames.slice(last, last + stride);
    for (let step = 1; step <= SNAP_FRAMES; step++) {
      const amount = step / SNAP_FRAMES;
      targets.forEach((target, index) => {
        const base = index * 7;
        const offset = count * stride + base;
        for (let k = 0; k < 3; k++) frames[offset + k] = from[base + k] + (target.p[k] - from[base + k]) * amount;
        THREE.Quaternion.slerpFlat(frames, offset + 3, from, base + 3, target.q, 0, amount);
      });
      count += 1;
    }
    frames = frames.slice(0, count * stride);
    return { frames, count, up: ups, final };
  }

  /**
   * Wait for the next frame's simulation budget (shared by every running throw). Falls back to a
   * timer when frames don't come (hidden tab).
   * @returns {Promise<void>}
   */
  _nextSlot() {
    this._slot ??= new Promise((resolve) => {
      const done = () => {
        this._slot = null;
        this._budgetStart = performance.now();
        resolve(undefined);
      };
      const timer = window.setTimeout(() => {
        cancelAnimationFrame(frame);
        done();
      }, 50);
      const frame = requestAnimationFrame(() => {
        window.clearTimeout(timer);
        done();
      });
    });
    return this._slot;
  }

  /**
   * A die mesh whose faces are numbered so that `value` is on the face that lands on top; a
   * value above 6 (another die than d6) lands on a blank face.
   * @param {ActiveRoll} roll
   * @param {number} upFace  box face index on top at the end
   * @param {number} value
   */
  _dieMesh(roll, upFace, value) {
    const materials = faceValues(upFace, value > 6 ? 1 : value).map((face) => roll.materials[face - 1]);
    if (value > 6) materials[upFace] = roll.materials[BLANK];
    const mesh = new this.three.Mesh(this.geometry, materials);
    mesh.scale.setScalar(roll.size);
    mesh.castShadow = roll.dice.length <= MAX_SHADOW_DICE;
    mesh.visible = false;
    mesh.userData.baseGlow = 0;
    this.scene.add(mesh);
    return mesh;
  }

  /**
   * Play a recorded simulation (or jump to its end with reduced motion).
   * @param {ActiveRoll} roll
   * @param {any[]} meshes
   * @param {Simulation} sim
   */
  _play(roll, meshes, sim) {
    return new Promise((resolve) => {
      const start = motionReduced() ? performance.now() - (sim.count / FPS) * 1000 : performance.now();
      roll.playing = { meshes, sim, start, done: () => resolve(undefined) };
      for (const mesh of meshes) mesh.visible = true;
      this._place(roll, performance.now());
      this._wake();
    });
  }

  /**
   * Move the meshes of a playing simulation to the given time.
   * @param {ActiveRoll} roll
   * @param {number} now
   */
  _place(roll, now) {
    const playing = roll.playing;
    if (!playing) return;
    const { meshes, sim, start } = playing;
    const position = Math.min(sim.count - 1, ((now - start) / 1000) * FPS);
    const index = Math.floor(position);
    const next = Math.min(sim.count - 1, index + 1);
    const amount = position - index;
    const stride = meshes.length * 7;
    const { x: left, y: top, width, height } = roll.region;
    const centreX = left + width / 2;
    const centreZ = top + height / 2;
    meshes.forEach((mesh, die) => {
      const a = index * stride + die * 7;
      const b = next * stride + die * 7;
      const f = sim.frames;
      mesh.position.set(
        centreX + (f[a] + (f[b] - f[a]) * amount) * roll.size,
        (f[a + 1] + (f[b + 1] - f[a + 1]) * amount) * roll.size,
        centreZ + (f[a + 2] + (f[b + 2] - f[a + 2]) * amount) * roll.size,
      );
      this.three.Quaternion.slerpFlat(QUATERNION_SCRATCH, 0, f, a + 3, f, b + 3, amount);
      mesh.quaternion.fromArray(QUATERNION_SCRATCH);
    });
    if (position >= sim.count - 1) {
      roll.playing = null;
      playing.done();
    }
  }

  /**
   * Light up a die and let it fade back to its resting glow.
   * @param {any} mesh
   * @param {number} intensity
   * @param {number} ms
   * @param {DiceEvent} [event]  its colour
   * @param {string | null} [tint]  the roller's colour, shaded for the event instead
   */
  _glow(mesh, intensity, ms, event = "six", tint = null) {
    if (!mesh.userData.ownMaterials) {
      mesh.material = mesh.material.map((/** @type {any} */ material) => this._material(material.userData.pool.skin, material.userData.pool.value));
      mesh.userData.ownMaterials = true;
    }
    const color = tint ? tintColor(tint, event) : getComputedStyle(this.layer).getPropertyValue(`--dice-${event}`).trim() || "#f2c14e";
    for (const material of mesh.material) material.emissive.set(color);
    this._glows = this._glows.filter((glow) => glow.mesh !== mesh);
    this._glows.push({ mesh, from: intensity, start: performance.now(), ms });
    this._wake();
  }

  /**
   * @param {ActiveRoll} roll
   * @param {Die} die
   * @param {string} text
   */
  _badge(roll, die, text) {
    if (!die.badge) {
      die.badge = document.createElement("div");
      die.badge.className = "dice-badge";
      this.layer.append(die.badge);
    }
    die.badge.textContent = text;
    die.badge.classList.toggle("is-done", !text.endsWith("…"));
    const mesh = die.meshes[0];
    const point = this._project(mesh.position.x, mesh.position.y + roll.size * 0.6, mesh.position.z);
    die.badge.style.transform = `translate(${Math.round(point.x)}px, ${Math.round(point.y - roll.size * 0.55)}px) translate(-50%, -100%)`;
  }

  /**
   * Layer px of a scene point.
   * @param {number} x
   * @param {number} y
   * @param {number} z
   */
  _project(x, y, z) {
    const point = new this.three.Vector3(x, y, z).project(this.view);
    const crop = this._crop;
    return { x: crop.x + ((point.x + 1) / 2) * crop.width, y: crop.y + ((1 - point.y) / 2) * crop.height };
  }

  /**
   * @param {ActiveRoll} roll
   * @param {RolledDie[]} dice  all dice of the roll
   */
  _showCard(roll, dice) {
    const { payload } = roll;
    const minimum = Number(payload.minimum_roll) || 0;
    const classes = dice.map((die) => dieClass(die.value, minimum));
    const successes = successCount(dice, minimum);
    const card = document.createElement("div");
    card.className = "dice-card";
    card.setAttribute("role", "status");
    card.dataset.skin = roll.skin;
    if (classes.includes("megacrit")) card.classList.add("is-megacrit");
    else if (classes.includes("crit")) card.classList.add("is-crit");
    else if (!successes) card.classList.add("is-fail");

    const head = element("div", "dice-card__head");
    head.append(element("span", "dice-card__header", payload.header || payload.roll_string || ""));
    const name = this._rollerName(payload);
    if (name) {
      const who = element("span", "dice-card__who", name);
      // The roller's colour, as on their pings.
      if (payload.by_user_id != null) {
        who.classList.add("has-color");
        who.style.setProperty("--user-color", userColor(payload.by_user_id));
      }
      head.append(who);
    }
    const row = element("div", "dice-card__dice");
    dice.forEach((die, index) => {
      const chip = element("span", `dice-chip is-${classes[index]}`, String(die.value));
      if (die.chain.length > 1) chip.title = die.chain.join(" + ");
      row.append(chip);
    });
    const foot = element("div", "dice-card__foot");
    foot.append(element("span", "dice-card__successes", t("dice.successes", { count: successes, minimum })));
    const modifier = Number(payload.modifier) || 0;
    const total = Number.isFinite(Number(payload.total)) ? Number(payload.total) : dice.reduce((sum, die) => sum + die.value, 0) + modifier;
    foot.append(
      element(
        "span",
        "dice-card__total",
        modifier ? t("dice.totalModifier", { total, modifier: modifier > 0 ? `+${modifier}` : String(modifier) }) : t("dice.total", { total }),
      ),
    );
    const tag = classes.includes("megacrit") ? t("dice.megacrit") : classes.includes("crit") ? t("dice.crit") : "";
    if (tag) head.append(element("span", "dice-card__tag", tag));
    card.append(head, row, foot);
    if (payload.description) card.append(element("div", "dice-card__description", payload.description));
    card.addEventListener("click", () => card.classList.add("is-leaving"));
    card.style.visibility = "hidden";
    this.layer.append(card);
    roll.card = card;
    this._placeCard(roll);
    card.style.visibility = "";
  }

  /**
   * Add a landed roll to its batch's card: one line per roller with the total, best first.
   * @param {Batch} batch
   * @param {DiceRoll} payload
   * @param {RolledDie[]} dice
   */
  _addToBatch(batch, payload, dice) {
    batch.pending -= 1;
    const minimum = Number(payload.minimum_roll) || 0;
    const classes = dice.map((die) => dieClass(die.value, minimum));
    /** @type {import("./diceResult.js").DieClass[]} */
    const ranks = ["megacrit", "crit", "success"];
    const rank = ranks.find((name) => classes.includes(name)) || "fail";
    const total = Number.isFinite(Number(payload.total)) ? Number(payload.total) : dice.reduce((sum, die) => sum + die.value, 0);
    batch.entries.push({ name: this._rollerName(payload) || payload.header || "", total, rank });
    batch.entries.sort((a, b) => b.total - a.total);
    batch.list.replaceChildren(
      ...batch.entries.map((entry) => {
        const row = element("li", "dice-batch__row");
        const name = element("span", "dice-batch__name", entry.name);
        name.title = entry.name;
        row.append(name, element("span", `dice-chip is-${entry.rank}`, String(entry.total)));
        return row;
      }),
    );
    batch.card.classList.toggle("is-crit", batch.entries.some((entry) => entry.rank === "crit" || entry.rank === "megacrit"));
    if (!batch.card.isConnected) this.layer.append(batch.card);
    this._placeBatch(batch);
    batch.card.style.visibility = "";
    this._holdBatch(batch);
  }

  /**
   * The card of a batch, made on its first roll and shown once a roll has landed.
   * @param {string} id
   * @returns {Batch}
   */
  _batch(id) {
    let batch = this.batches.get(id);
    if (batch) return batch;
    const card = element("div", "dice-card dice-card--batch");
    card.setAttribute("role", "status");
    card.dataset.batch = id;
    const head = element("div", "dice-card__head");
    head.append(element("span", "dice-card__header", t("combat.initiative")));
    const list = element("ol", "dice-batch");
    card.append(head, list);
    card.style.visibility = "hidden";
    const created = { id, card, list, entries: [], timer: 0, pending: 0 };
    card.addEventListener("click", () => this._endBatch(created));
    this.batches.set(id, created);
    return created;
  }

  /**
   * Keep the card HOLD_MS after its newest line, and as long as rolls of it are in the air.
   * @param {Batch} batch
   */
  _holdBatch(batch) {
    window.clearTimeout(batch.timer);
    if (batch.pending > 0) return;
    if (!batch.entries.length) {
      this._endBatch(batch);
      return;
    }
    batch.timer = window.setTimeout(() => this._endBatch(batch), HOLD_MS);
  }

  /**
   * Bottom centre of the free part of the layer, above the HUD.
   * @param {Batch} batch
   */
  _placeBatch(batch) {
    const { card } = batch;
    const x = clamp((this._freeWidth() - card.offsetWidth) / 2, 16, this._freeWidth() - card.offsetWidth - 16);
    const y = clamp(this.root.clientHeight - card.offsetHeight - 72, 16, this.root.clientHeight - card.offsetHeight - 16);
    card.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
  }

  /** @param {Batch} batch */
  _endBatch(batch) {
    window.clearTimeout(batch.timer);
    if (this.batches.get(batch.id) === batch) this.batches.delete(batch.id);
    batch.card.classList.add("is-leaving");
    window.setTimeout(() => {
      batch.card.remove();
      if (!this.rolls.size && !this.batches.size) this.layer.hidden = true;
    }, FADE_MS);
  }

  /**
   * Below the dice when there is room, else above; never on another roll's card.
   * @param {ActiveRoll} roll
   */
  _placeCard(roll) {
    const card = /** @type {HTMLElement} */ (roll.card);
    const width = card.offsetWidth;
    const height = card.offsetHeight;
    const layerWidth = this._freeWidth();
    const layerHeight = this.root.clientHeight;
    const region = roll.region;
    let x = clamp(region.x + region.width / 2 - width / 2, 16, layerWidth - width - 16);
    let y = region.y + region.height + 10;
    if (y + height > layerHeight - 64) y = region.y - height - 10;
    const others = [
      ...[...this.rolls].filter((other) => other !== roll && other.card).map((other) => boxOf(/** @type {HTMLElement} */ (other.card))),
      ...[...this.batches.values()].map((batch) => boxOf(batch.card)),
    ];
    for (let attempt = 0; attempt < others.length; attempt++) {
      const blocking = others.find((other) => overlaps({ x, y, width, height }, other));
      if (!blocking) break;
      y = blocking.y - height - 8;
    }
    y = clamp(y, 16, layerHeight - height - 16);
    card.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
  }

  /** @param {ActiveRoll} roll */
  _dispose(roll) {
    this.rolls.delete(roll);
    for (const die of roll.dice) {
      die.badge?.remove();
      for (const mesh of die.meshes) {
        this.scene?.remove(mesh);
        if (mesh.userData.ownMaterials) for (const material of mesh.material) this._release(material);
      }
    }
    this._glows = this._glows.filter((glow) => !roll.dice.some((die) => die.meshes.includes(glow.mesh)));
    for (const material of roll.materials) this._release(material);
    roll.card?.remove();
    if (this.rolls.size) {
      this._updateCrop();
    } else {
      // A batch's card outlives its rolls.
      if (!this.batches.size) this.layer.hidden = true;
      // Idle: the next roll starts at full resolution again.
      if (this.renderer && this._pixelRatio !== this._maxPixelRatio) {
        this._pixelRatio = this._maxPixelRatio;
        this.renderer.setPixelRatio(this._pixelRatio);
      }
    }
    this._wake();
  }

  /** Draw frames while something moves. */
  _wake() {
    if (this._frame || !this.renderer) return;
    this._lastFrame = 0;
    this._frame = requestAnimationFrame((now) => this._tick(now));
  }

  /**
   * Lower the canvas resolution while frames are slow (a weak GPU, many trays at once): the cost
   * of a frame grows with the canvas pixels. It goes back to full resolution when idle.
   * @param {number} delta  ms since the previous frame
   */
  _adaptResolution(delta) {
    this._recentFrames.push(delta);
    if (this._recentFrames.length < ADAPT_FRAMES) return;
    const sorted = this._recentFrames.sort((a, b) => a - b);
    const median = sorted[sorted.length >> 1];
    this._recentFrames = [];
    if (median <= SLOW_FRAME_MS || this._pixelRatio <= MIN_PIXEL_RATIO) return;
    // The cost follows the pixel count, so scale the ratio by the root of the needed speed-up.
    this._pixelRatio = Math.max(MIN_PIXEL_RATIO, this._pixelRatio * Math.min(0.85, Math.sqrt(15 / median)));
    this.renderer.setPixelRatio(this._pixelRatio);
  }

  /** @param {number} now */
  _tick(now) {
    this._frame = 0;
    if (this._lastFrame) {
      this.frameTimes.push(now - this._lastFrame);
      if (this.frameTimes.length > 2000) this.frameTimes.splice(0, 1000);
      this._adaptResolution(now - this._lastFrame);
    }
    this._lastFrame = now;
    const time = performance.now();
    let busy = false;
    for (const roll of this.rolls) {
      if (roll.playing) {
        this._place(roll, time);
        busy = true;
      }
      if (roll.fadeStart) {
        const opacity = Math.max(0, 1 - (time - roll.fadeStart) / roll.fadeMs);
        for (const die of roll.dice) {
          for (const mesh of die.meshes) {
            for (const material of mesh.material) {
              material.opacity = opacity;
            }
          }
        }
        busy = busy || opacity > 0;
      }
    }
    this._glows = this._glows.filter((glow) => {
      const progress = Math.min(1, (time - glow.start) / glow.ms);
      const base = glow.mesh.userData.baseGlow || 0;
      const intensity = base + (glow.from - base) * (1 - progress) * (1 - progress);
      for (const material of glow.mesh.material) material.emissiveIntensity = intensity;
      return progress < 1;
    });
    busy = busy || this._glows.length > 0;
    this.renderer.render(this.scene, this.view);
    if (busy) this._frame = requestAnimationFrame((next) => this._tick(next));
  }
}

const QUATERNION_SCRATCH = [0, 0, 0, 1];
/** Index of the blank face in a roll's materials. */
const BLANK = 6;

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
export function handedness(values) {
  const [a, b, c] = [1, 2, 3].map((value) => FACE_AXES[values.indexOf(value)]);
  const cross = [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  return Math.sign(cross[0] * c[0] + cross[1] * c[1] + cross[2] * c[2]);
}

/**
 * A follow-up die bursting up out of the exploded one.
 * @param {Pose} from
 * @param {{halfWidth: number, halfDepth: number}} tray
 * @returns {Throw}
 */
function burstFrom(from, tray) {
  const angle = Math.random() * Math.PI * 2;
  // Mostly up, so the follow-up lands near the die it came from.
  const speed = 2 + Math.random() * 2.5;
  return {
    p: [clamp(from.p[0], -tray.halfWidth + 0.6, tray.halfWidth - 0.6), Math.min(8, from.p[1] + 1.3), clamp(from.p[2], -tray.halfDepth + 0.6, tray.halfDepth - 0.6)],
    q: randomQuaternion(),
    v: [Math.cos(angle) * speed, 9 + Math.random() * 4, Math.sin(angle) * speed],
    w: [0, 0, 0].map(() => (Math.random() - 0.5) * 40),
  };
}

/** A uniformly random rotation as [x, y, z, w]. */
function randomQuaternion() {
  const u = Math.random();
  const v = Math.random() * Math.PI * 2;
  const w = Math.random() * Math.PI * 2;
  const a = Math.sqrt(1 - u);
  const b = Math.sqrt(u);
  return [a * Math.sin(v), a * Math.cos(v), b * Math.sin(w), b * Math.cos(w)];
}

/**
 * A unit cube with rounded edges; the material groups and UVs of three's BoxGeometry stay, so
 * each face keeps its own texture. The grid has one big cell per face and two thin rows along
 * each edge, which the rounding bends into an arc (about 300 triangles per die).
 * @param {any} THREE
 * @param {number} radius
 */
function roundedBox(THREE, radius) {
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
 * @param {number} value
 * @param {number} min
 * @param {number} max
 */
function clamp(value, min, max) {
  return Math.min(Math.max(value, min), Math.max(min, max));
}

/**
 * @typedef {{x: number, y: number, width: number, height: number}} Box
 * @param {Box} a
 * @param {Box} b
 */
function overlaps(a, b) {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
}

/** @param {HTMLElement} element  positioned by a translate() in the layer */
function boxOf(element) {
  const match = /translate\(([-\d.]+)px, ([-\d.]+)px\)/.exec(element.style.transform);
  return { x: Number(match?.[1] || 0), y: Number(match?.[2] || 0), width: element.offsetWidth, height: element.offsetHeight };
}

/**
 * @param {string} tag
 * @param {string} className
 * @param {string} [text]
 */
function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/** @param {number} ms */
function sleep(ms) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

/**
 * The colour a roll's effects take: the roller's (the colour sent with the roll, else their
 * colour here), or null for the events' own colours, also for rolls without the field.
 * @param {DiceRoll} payload
 */
export function effectTint(payload) {
  if (payload.effect_tint !== "player") return null;
  if (isUserColor(payload.player_color)) return payload.player_color;
  return payload.by_user_id == null ? null : userColor(payload.by_user_id);
}
