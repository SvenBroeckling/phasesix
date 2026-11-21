// @ts-check
import { effectEnabled, EFFECTS_EVENT, onMotionReducedChange } from "./effectSettings.js";
import { dieMesh, dieOrientation, dieShape, DIE_SIDES } from "./diceModels.js";
import { battlemapAt } from "./objects/grid.js";
import { DIE_LEAN, PropDice } from "./PropDice.js";
import { buildCandle } from "./props/candle.js";
import { buildLamp } from "./props/lamp.js";
import { propLibrary } from "./props/library.js";

/** @typedef {import("./Camera.js").Camera} Camera */
/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */
/** @typedef {import("./types.js").PropDef} PropDef */

/** Loaded on the first prop only, the same modules as the dice. */
const VENDOR = {
  three: "./vendor/three-0.169.0.module.min.js",
  gltf: "./vendor/three-0.169.0-GLTFLoader.js",
};
/**
 * Props lean back this far from straight up (rad): the table is seen from above, a lean shows
 * a candle as a candle rather than a disc. The base stays on the box.
 */
const LEAN = 0.62;
const MAX_DPR = 2;
const THUMB_SIZE = 96;
/** Light radius scale off the battlemaps: a cell of the default grid (64 px) is a metre. */
const DEFAULT_PX_PER_METRE = 64;
/**
 * Flickering lights change this often a second (like the fog styles' steps), on one grid of the
 * page's clock: in the frames between two steps the canvas stays as it is. Every frame was a
 * full-screen 3D render and a repaint of the lit maps (T24).
 */
const FLICKER_STEPS_PER_SECOND = 12;

/**
 * @typedef {Object} Built
 * @property {any} object  the mesh group in metres, standing on y = 0
 * @property {any} anchor  the light's position in the group
 * @property {(n: number) => void} flicker
 * @property {boolean} owned  geometries belong to this instance (procedural), not to a cache
 */

/**
 * @typedef {Object} Entry
 * @property {TableObject} object
 * @property {string} key  what was built: identifier and source
 * @property {any} root  positioned on the box, scaled to px; leans the prop back
 * @property {any} spin  turns the prop around its vertical axis (the box's rotation)
 * @property {Built | null} built  null while a model loads
 * @property {any | null} light
 * @property {HTMLElement | null} pool
 * @property {any} shadow
 * @property {number} phase  of the flicker noise
 */

/**
 * The 3D props of the table, drawn by one shared three.js canvas inside the world between the
 * objects and the tokens layer, so props stand above maps and 2D objects and below tokens. The
 * dice lying on the table (`kind: "die"`) are drawn there too (`PropDice`).
 * The canvas covers exactly the visible world rectangle; an orthographic camera looks straight
 * down on it. Each prop's mesh follows its `PropObject` box (position, size, rotation), which
 * does the hit-testing, selection and handles. Lit props add a point light for the meshes and a
 * soft light pool on the map (a DOM element below the objects layer).
 *
 * It renders on demand (a change, a camera move); only while a visible flickering light is on
 * does it run a loop, in steps of `FLICKER_STEPS_PER_SECOND`, and never while the page is hidden
 * or effects are reduced.
 */
export class PropLayer {
  /**
   * @param {{world: HTMLElement, viewport: HTMLElement, camera: Camera, store: ObjectStore,
   *   before: HTMLElement, poolsBefore: HTMLElement}} options  the canvas goes in front of
   *   `before` (the tokens layer), the light pools in front of `poolsBefore` (the objects layer)
   */
  constructor({ world, viewport, camera, store, before, poolsBefore }) {
    this.world = world;
    this.viewport = viewport;
    this.camera = camera;
    this.store = store;
    this.before = before;
    this.pools = document.createElement("div");
    this.pools.className = "table-prop-lights";
    world.insertBefore(this.pools, poolsBefore);
    /** @type {Map<string, Entry>} */
    this.entries = new Map();
    /** @type {any} */
    this.three = null;
    /** @type {any} */
    this.GLTFLoader = null;
    /** @type {Promise<void> | null} */
    this._loading = null;
    /** @type {Map<string, Promise<any>>} glTF scenes per URL */
    this._models = new Map();
    /** @type {Map<string, Promise<string>>} thumbnails per identifier */
    this._thumbs = new Map();
    this._frame = 0;
    /** The flicker loop while it runs: the frame or the timer that waits for the next step. */
    /** @type {{frame: number, timer: number, step: number} | null} */
    this._loop = null;
    /** Frames drawn, for performance checks. */
    this.renders = 0;
    /** @type {PropDice | null} the dice, once three.js is loaded */
    this.dice = null;
    /** @type {Map<string, Promise<Record<number, string>>>} the dice bag's pictures per skin and size */
    this._dieThumbs = new Map();
    this.size = { width: 0, height: 0 };

    store.on("added", (object) => this.track(object));
    store.on("changed", (object) => this.track(object));
    store.on("moved", (object) => this.track(object));
    store.on("removed", (object) => this.untrack(object.id));
    // A set or rolled die animates to its new value when its upsert follows.
    store.on("die", ({ id, action, value }) => this.dice?.expect(id, { action, value }));
    propLibrary.on("change", () => {
      for (const object of store.all()) this.track(object);
    });
    camera.on("change", () => this._syncCamera());
    new ResizeObserver(() => this._resize()).observe(viewport);
    document.addEventListener("visibilitychange", () => this._updateLoop());
    // The prop lights' switch or "reduce effects", here, in another tab or in the system.
    const update = () => this._updateLoop();
    window.addEventListener(EFFECTS_EVENT, update);
    window.addEventListener("storage", update);
    onMotionReducedChange(update);
  }

  /** @param {TableObject} object  any object; non-props are ignored */
  track(object) {
    if (object.kind === "die") {
      if (this.entries.has(object.id)) this.untrack(object.id);
      if (!this.dice) {
        this._load().then(
          () => {
            if (this.store.get(object.id) === object) this.track(object);
          },
          (error) => this._failed(error),
        );
        return;
      }
      this.dice.track(object);
      this.invalidate();
      return;
    }
    if (this.dice?.entries.has(object.id)) {
      this.dice.untrack(object.id);
      this.invalidate();
    }
    if (object.kind !== "prop") {
      if (this.entries.has(object.id)) this.untrack(object.id);
      // A battlemap's grid sets the props' light radius.
      if (object.data.layer === "map" && this.entries.size) {
        for (const entry of this.entries.values()) {
          const def = propLibrary.get(entry.object.data.data.prop);
          if (def) this._place(entry, def);
        }
        this.invalidate();
      }
      return;
    }
    const def = propLibrary.get(object.data.data.prop);
    if (!def) {
      // Unknown or deleted prop: the box shows a fallback, nothing is drawn.
      this.untrack(object.id);
      return;
    }
    if (!this.three) {
      this._load().then(() => this.track(object), (error) => this._failed(error));
      return;
    }
    let entry = this.entries.get(object.id);
    const key = `${def.identifier}|${def.procedural || def.model_url}`;
    if (entry && entry.key !== key) {
      this.untrack(object.id);
      entry = undefined;
    }
    if (!entry) entry = this._create(object, def, key);
    entry.object = object;
    this._place(entry, def);
    this.invalidate();
  }

  /** @param {string} id */
  untrack(id) {
    if (this.dice?.entries.has(id)) {
      this.dice.untrack(id);
      this.invalidate();
    }
    const entry = this.entries.get(id);
    if (!entry) return;
    this.entries.delete(id);
    this.scene.remove(entry.root);
    entry.pool?.remove();
    if (entry.built) dispose(entry.built.object, entry.built.owned);
    this.invalidate();
    this._updateLoop();
  }

  /** Draw once on the next frame. */
  invalidate() {
    if (this._frame || !this.renderer) return;
    this._frame = requestAnimationFrame(() => {
      this._frame = 0;
      this._render();
    });
  }

  /**
   * A still picture of a prop for the picker, as a data URL (cached).
   * @param {PropDef} def
   * @returns {Promise<string>}
   */
  thumbnail(def) {
    let thumb = this._thumbs.get(def.identifier);
    if (!thumb) {
      thumb = this._load().then(() => this._renderThumbnail(def));
      this._thumbs.set(def.identifier, thumb);
    }
    return thumb;
  }

  /**
   * Pictures of the six dice in a skin for the dice bag, as data URLs by sides (cached): drawn
   * by this layer's renderer into a texture, so they cost no WebGL context of their own.
   * @param {string} skin
   * @param {number} size  CSS px
   * @returns {Promise<Record<number, string>>}
   */
  dieThumbnails(skin, size) {
    const key = `${skin}:${size}`;
    let thumbs = this._dieThumbs.get(key);
    if (!thumbs) {
      thumbs = this._load().then(() => this._renderDieThumbnails(skin, size));
      this._dieThumbs.set(key, thumbs);
      thumbs.catch(() => this._dieThumbs.delete(key));
    }
    return thumbs;
  }

  /**
   * @param {string} skin
   * @param {number} size
   */
  _renderDieThumbnails(skin, size) {
    const THREE = this.three;
    // Twice the pixels, scaled down on a canvas: a texture has no antialiasing of its own.
    const ratio = Math.min(window.devicePixelRatio || 1, MAX_DPR);
    const px = Math.round(size * ratio);
    const big = px * 2;
    const target = new THREE.WebGLRenderTarget(big, big, { colorSpace: THREE.SRGBColorSpace });
    const scene = new THREE.Scene();
    scene.add(new THREE.HemisphereLight(0xf2f0ea, 0x3a3630, 1.7));
    const key = new THREE.DirectionalLight(0xfff6e8, 1.7);
    key.position.set(-0.6, 0.8, 1);
    scene.add(key);
    const view = new THREE.OrthographicCamera(-0.8, 0.8, 0.8, -0.8, 0.1, 10);
    view.position.z = 5;
    const stand = new THREE.Group();
    // Leaning back further than on the table: the bag shows them as things to pick up.
    stand.rotation.x = Math.PI / 2 - DIE_LEAN * 1.6;
    scene.add(stand);
    const pixels = new Uint8Array(big * big * 4);
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = big;
    const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
    const small = document.createElement("canvas");
    small.width = small.height = px;
    const smallContext = /** @type {CanvasRenderingContext2D} */ (small.getContext("2d"));
    /** @type {Record<number, string>} */
    const thumbs = {};
    const renderer = this.renderer;
    try {
      for (const sides of DIE_SIDES) {
        const mesh = dieMesh(THREE, sides, skin);
        const fit = 1 / (sides === 4 ? 1.45 : 1.15);
        mesh.quaternion.fromArray(dieOrientation(sides, sides, -0.35));
        mesh.position.set(0, dieShape(sides).inradius - 0.5, 0);
        stand.scale.setScalar(fit);
        stand.add(mesh);
        renderer.setRenderTarget(target);
        renderer.setClearColor(0x000000, 0);
        renderer.clear();
        renderer.render(scene, view);
        renderer.readRenderTargetPixels(target, 0, 0, big, big, pixels);
        stand.remove(mesh);
        // WebGL rows run bottom up.
        const image = context.createImageData(big, big);
        for (let row = 0; row < big; row++) {
          image.data.set(pixels.subarray((big - 1 - row) * big * 4, (big - row) * big * 4), row * big * 4);
        }
        context.putImageData(image, 0, 0);
        smallContext.clearRect(0, 0, px, px);
        smallContext.drawImage(canvas, 0, 0, px, px);
        thumbs[sides] = small.toDataURL("image/png");
      }
    } finally {
      renderer.setRenderTarget(null);
      target.dispose();
      this.invalidate();
    }
    return thumbs;
  }

  /**
   * three.js could not load or WebGL could not start: the dice show flat in their boxes
   * (`DieObject`), props as their boxes. Said once.
   * @param {unknown} error
   */
  _failed(error) {
    if (this.world.classList.contains("is-without-3d")) return;
    this.world.classList.add("is-without-3d");
    console.warn("[table] 3D objects cannot be drawn", error);
  }

  /** Load three.js and the glTF loader, and set up the renderer (once). */
  _load() {
    if (!this._loading) {
      this._loading = Promise.all([import(VENDOR.three), import(VENDOR.gltf)]).then(([three, gltf]) => {
        this.three = three;
        this.GLTFLoader = gltf.GLTFLoader;
        this._setup();
      });
    }
    return this._loading;
  }

  _setup() {
    const THREE = this.three;
    this.renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, powerPreference: "low-power" });
    this.renderer.setClearColor(0x000000, 0);
    this.canvas = this.renderer.domElement;
    this.canvas.className = "table-props";
    this.canvas.setAttribute("aria-hidden", "true");
    this.world.insertBefore(this.canvas, this.before);
    this.scene = new THREE.Scene();
    // Soft light from above the table, a key light from the upper left.
    this.scene.add(new THREE.HemisphereLight(0xf2f0ea, 0x3a3630, 1.6));
    const key = new THREE.DirectionalLight(0xfff6e8, 1.6);
    key.position.set(-0.6, 0.8, 1);
    this.scene.add(key);
    this.view = new THREE.OrthographicCamera(0, 1, 0, -1, 1, 20000);
    this.view.position.z = 10000;
    this._shadowTexture = shadowTexture(THREE);
    this.dice = new PropDice({ three: THREE, scene: this.scene, shadowTexture: this._shadowTexture, render: () => this._render() });
    this._resize();
  }

  /**
   * @param {TableObject} object
   * @param {PropDef} def
   * @param {string} key
   * @returns {Entry}
   */
  _create(object, def, key) {
    const THREE = this.three;
    const root = new THREE.Group();
    const spin = new THREE.Group();
    // y up in the model → towards the viewer, leaning back so the top shows up-screen.
    spin.rotation.x = Math.PI / 2 - LEAN;
    root.add(spin);
    const shadow = new THREE.Mesh(
      new THREE.PlaneGeometry(1, 1),
      new THREE.MeshBasicMaterial({ map: this._shadowTexture, transparent: true, depthWrite: false }),
    );
    shadow.renderOrder = -1;
    root.add(shadow);
    this.scene.add(root);
    /** @type {Entry} */
    const entry = { object, key, root, spin, built: null, light: null, pool: null, shadow, phase: Math.random() * 100 };
    this.entries.set(object.id, entry);
    this._build(def).then(
      (built) => {
        if (this.entries.get(object.id) !== entry) {
          dispose(built.object, built.owned);
          return;
        }
        entry.built = built;
        spin.add(built.object);
        this._place(entry, def);
        this.invalidate();
        this._updateLoop();
      },
      (error) => console.warn("[table] prop model failed", def.identifier, error),
    );
    return entry;
  }

  /**
   * @param {PropDef} def
   * @returns {Promise<Built>}
   */
  async _build(def) {
    const THREE = this.three;
    if (def.procedural === "candle") return { ...buildCandle(THREE), owned: true };
    if (def.procedural === "lamp") return { ...buildLamp(THREE), owned: true };
    if (!def.model_url) throw new Error("prop without a model");
    const scene = await this._model(def.model_url);
    const object = scene.clone(true);
    // Own materials per instance (they fade when hidden); geometry and textures stay shared.
    object.traverse((/** @type {any} */ child) => {
      if (child.isMesh) {
        child.material = Array.isArray(child.material) ? child.material.map((/** @type {any} */ m) => m.clone()) : child.material.clone();
      }
    });
    // Fit: the longest horizontal extent becomes `size` metres, standing on y = 0, centred.
    const box = new THREE.Box3().setFromObject(object);
    const extent = Math.max(box.max.x - box.min.x, box.max.z - box.min.z) || 1;
    const scale = def.size / extent;
    const fitted = new THREE.Group();
    object.position.set(-(box.min.x + box.max.x) / 2, -box.min.y, -(box.min.z + box.max.z) / 2);
    fitted.add(object);
    fitted.scale.setScalar(scale);
    const height = (box.max.y - box.min.y) * scale;
    return { object: fitted, anchor: new THREE.Vector3(0, height * 0.9, 0), flicker: () => {}, owned: false };
  }

  /**
   * A glTF model, loaded once per URL with its textures.
   * @param {string} url
   */
  _model(url) {
    const cached = this._models.get(url);
    if (cached) return cached;
    const loader = new this.GLTFLoader();
    /** @type {Promise<any>} */
    const model = loader.loadAsync(url).then((/** @type {any} */ gltf) => gltf.scene);
    this._models.set(url, model);
    model.catch(() => this._models.delete(url));
    return model;
  }

  /**
   * Follow the box: centre, rotation, px per metre; light and pool.
   * @param {Entry} entry
   * @param {PropDef} def
   */
  _place(entry, def) {
    const { x, y, width, height, rotation, hidden, data } = entry.object.data;
    // The mesh fills its box (which may be bigger than the prop, see the server's minimum).
    const pxPerMetre = Math.min(width, height) / (def.size || 1);
    entry.root.position.set(x + width / 2, -(y + height / 2), 0);
    entry.root.scale.setScalar(pxPerMetre);
    entry.spin.rotation.y = (-rotation * Math.PI) / 180;
    entry.shadow.scale.setScalar(def.size * 1.25);
    entry.shadow.position.set(0, def.size * 0.12, 0.001);
    setOpacity(entry.root, hidden ? 0.45 : 1);

    const lit = !!def.light && data.light !== false && !!entry.built;
    if (lit && def.light) {
      const THREE = this.three;
      if (!entry.light) {
        entry.light = new THREE.PointLight(def.light.color, 1, 1, 0);
        entry.spin.add(entry.light);
      }
      entry.light.color.set(def.light.color);
      entry.light.position.copy(/** @type {Built} */ (entry.built).anchor);
      // The light's radius in metres on the grid under the prop.
      const radius = def.light.radius * this._gridScale(x + width / 2, y + height / 2);
      entry.light.distance = radius;
      entry.light.userData.base = def.light.intensity * 1.6;
      entry.light.intensity = entry.light.userData.base;
      if (!entry.pool) {
        entry.pool = document.createElement("div");
        entry.pool.className = "table-prop-light";
        this.pools.append(entry.pool);
      }
      Object.assign(entry.pool.style, {
        width: `${radius * 2}px`,
        height: `${radius * 2}px`,
        transform: `translate(${x + width / 2 - radius}px, ${y + height / 2 - radius}px)`,
      });
      entry.pool.style.setProperty("--light-color", def.light.color);
      entry.pool.style.setProperty("--light-strength", String(Math.min(1, 0.35 + def.light.intensity * 0.4)));
      entry.pool.classList.toggle("is-hidden", hidden);
      entry.pool.classList.toggle("is-flickering", def.light.flicker);
    } else {
      if (entry.light) {
        entry.light.removeFromParent();
        entry.light.dispose?.();
        entry.light = null;
      }
      entry.pool?.remove();
      entry.pool = null;
    }
    this._updateLoop();
  }

  /**
   * World px per metre at a point: the grid of the battlemap there (feet converted), else the
   * default grid's.
   * @param {number} x
   * @param {number} y
   */
  _gridScale(x, y) {
    const grid = battlemapAt(
      this.store.all().map((object) => object.data),
      x,
      y,
    )?.grid;
    if (!grid) return DEFAULT_PX_PER_METRE;
    const metres = grid.unit === "ft" ? grid.amount * 0.3048 : grid.amount;
    return grid.size / metres;
  }

  _resize() {
    const width = this.viewport.clientWidth;
    const height = this.viewport.clientHeight;
    this.size = { width, height };
    if (!this.renderer) return;
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, MAX_DPR));
    this.renderer.setSize(width, height, false);
    this._syncCamera();
  }

  /** The canvas covers the visible world rectangle; the camera frames it. */
  _syncCamera() {
    if (!this.renderer) return;
    const { x, y, scale } = this.camera;
    const { width, height } = this.size;
    const left = -x / scale;
    const top = -y / scale;
    const w = width / scale;
    const h = height / scale;
    Object.assign(this.canvas.style, {
      width: `${w}px`,
      height: `${h}px`,
      transform: `translate(${left}px, ${top}px)`,
    });
    Object.assign(this.view, { left, right: left + w, top: -top, bottom: -(top + h) });
    this.view.updateProjectionMatrix();
    // In the same frame as the world's transform, so props never lag behind a pan.
    if (this.entries.size || this.dice?.entries.size) this._render();
    this._updateLoop();
  }

  _render() {
    if (!this.renderer) return;
    if (this._frame) {
      cancelAnimationFrame(this._frame);
      this._frame = 0;
    }
    this.renderer.render(this.scene, this.view);
    this.renders += 1;
  }

  /** Whether a visible flickering light needs every frame. */
  _needsLoop() {
    if (document.hidden || !effectEnabled("prop-lights")) return false;
    const view = this.camera.viewRect();
    for (const entry of this.entries.values()) {
      if (!entry.light || !propLibrary.get(entry.object.data.data.prop)?.light?.flicker) continue;
      const { x, y, width, height } = entry.object.data;
      const reach = entry.light.distance;
      if (x + width + reach >= view.x && x - reach <= view.x + view.width && y + height + reach >= view.y && y - reach <= view.y + view.height) {
        return true;
      }
    }
    return false;
  }

  _updateLoop() {
    const needed = this._needsLoop();
    if (needed && !this._loop) {
      const loop = { frame: 0, timer: 0, step: -1 };
      const tick = (/** @type {number} */ time) => {
        loop.frame = 0;
        if (!this._needsLoop()) {
          this._loop = null;
          this._still();
          return;
        }
        const step = Math.floor((time * FLICKER_STEPS_PER_SECOND) / 1000);
        if (step !== loop.step) {
          loop.step = step;
          this._flicker(step / FLICKER_STEPS_PER_SECOND);
          this._render();
        }
        // Wake up for the frame of the next step; nothing is drawn in between.
        const wait = ((step + 1) * 1000) / FLICKER_STEPS_PER_SECOND - performance.now();
        loop.timer = window.setTimeout(() => {
          loop.timer = 0;
          loop.frame = requestAnimationFrame(tick);
        }, Math.max(0, wait - 4));
      };
      loop.frame = requestAnimationFrame(tick);
      this._loop = loop;
    } else if (!needed && this._loop) {
      cancelAnimationFrame(this._loop.frame);
      window.clearTimeout(this._loop.timer);
      this._loop = null;
      this._still();
    }
  }

  /** @param {number} seconds */
  _flicker(seconds) {
    for (const entry of this.entries.values()) {
      if (!entry.light || !propLibrary.get(entry.object.data.data.prop)?.light?.flicker) continue;
      const n = noise(seconds * 1.7 + entry.phase);
      entry.light.intensity = entry.light.userData.base * (0.86 + n * 0.14);
      entry.built?.flicker(n);
      // Not the pool's own opacity: that one fades (hidden props), and a fade restarted on every
      // step would animate the pool in every frame.
      if (entry.pool) entry.pool.style.setProperty("--light-flicker", String(0.88 + n * 0.12));
    }
  }

  /** Flames and pools at rest (reduced motion, hidden page, off screen). */
  _still() {
    for (const entry of this.entries.values()) {
      entry.built?.flicker(0);
      if (entry.light) entry.light.intensity = entry.light.userData.base;
      if (entry.pool) entry.pool.style.removeProperty("--light-flicker");
    }
    this.invalidate();
  }

  /**
   * @param {PropDef} def
   * @returns {Promise<string>}
   */
  async _renderThumbnail(def) {
    const THREE = this.three;
    const built = await this._build(def);
    const ratio = Math.min(window.devicePixelRatio || 1, MAX_DPR);
    const renderer = this._thumbRenderer || (this._thumbRenderer = new THREE.WebGLRenderer({ alpha: true, antialias: true }));
    renderer.setPixelRatio(ratio);
    renderer.setSize(THUMB_SIZE, THUMB_SIZE, false);
    renderer.setClearColor(0x000000, 0);
    const scene = new THREE.Scene();
    scene.add(new THREE.HemisphereLight(0xf2f0ea, 0x3a3630, 1.8));
    const key = new THREE.DirectionalLight(0xfff6e8, 1.8);
    key.position.set(-1, 2, 2);
    scene.add(key);
    scene.add(built.object);
    if (def.light) {
      const light = new THREE.PointLight(def.light.color, def.light.intensity * 2, def.size * 6, 1.2);
      light.position.copy(built.anchor);
      scene.add(light);
    }
    const box = new THREE.Box3().setFromObject(built.object);
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const view = new THREE.PerspectiveCamera(28, 1, sphere.radius / 20, sphere.radius * 20);
    const distance = sphere.radius / Math.sin((28 * Math.PI) / 360) * 1.05;
    view.position.set(sphere.center.x + distance * 0.35, sphere.center.y + distance * 0.55, sphere.center.z + distance * 0.76);
    view.lookAt(sphere.center);
    renderer.render(scene, view);
    const url = renderer.domElement.toDataURL("image/png");
    dispose(built.object, built.owned);
    return url;
  }
}

/** Smooth noise in about -1…1 from a few unrelated sines (cheap, no state). */
function noise(/** @type {number} */ t) {
  return (Math.sin(t * 6.1) * 0.5 + Math.sin(t * 13.7 + 1.3) * 0.3 + Math.sin(t * 23.3 + 4.1) * 0.2) * 0.95;
}

/**
 * Fade every material of an object (hidden props show faintly to the GM).
 * @param {any} object
 * @param {number} opacity
 */
function setOpacity(object, opacity) {
  object.traverse((/** @type {any} */ child) => {
    if (!child.isMesh) return;
    for (const material of Array.isArray(child.material) ? child.material : [child.material]) {
      if (material.userData.opacity === undefined) {
        material.userData.opacity = material.opacity;
        material.userData.transparent = material.transparent;
      }
      material.opacity = material.userData.opacity * opacity;
      const transparent = material.userData.transparent || opacity < 1;
      if (material.transparent !== transparent) {
        material.transparent = transparent;
        // Blending is part of the compiled shader: three.js rebuilds it only when told.
        material.needsUpdate = true;
      }
    }
  });
}

/**
 * @param {any} object
 * @param {boolean} geometries  also free the geometries (they are not shared)
 */
function dispose(object, geometries) {
  object.traverse((/** @type {any} */ child) => {
    if (!child.isMesh) return;
    if (geometries) child.geometry.dispose();
    for (const material of Array.isArray(child.material) ? child.material : [child.material]) material.dispose();
  });
}

/**
 * A soft round contact shadow, drawn once.
 * @param {any} THREE
 */
function shadowTexture(THREE) {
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
