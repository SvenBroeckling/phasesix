// Draws a map over the picture on the table: always the tiles that fit the zoom, the realms and
// provinces, and the places one can click on.
const SIZE = 512, MARGIN = .15;  // tiles around the visible part are loaded, too

const make = (kind, css) => { const e = document.createElement(kind); e.style.cssText = css; return e; };

/** Realms, provinces and topics. The map itself is no layer. */
export const layers = map => [...map.tiles.overlays?.layers ?? [], ...map.tiles.topics ?? []];

/** The tiles of one layer. Those of another level stay until the new ones are complete. */
class TileSet {
  constructor(root, layer, find, blend) {
    Object.assign(this, { layer, find, tiles: new Map(), boxes: new Map(), wanted: new Set() });
    this.box = make("div", "position:absolute;left:0;top:0;width:100%;height:100%");
    if (blend) this.box.style.mixBlendMode = blend;
    root.append(this.box);
  }

  show(z, range) {
    this.level = z;
    this.wanted = new Set();
    for (let x = range.x0; x <= range.x1; ++x) for (let y = range.y0; y <= range.y1; ++y) {
      const key = z + "/" + x + "/" + y;
      this.wanted.add(key);
      if (!this.tiles.has(key)) this.#load(key, z, x, y);
    }
    this.#settle();
  }

  /** `size` gives the size of the map in pixels of a level, `view` the size of the object. */
  fit(size, view) {
    this.scale = z => { const s = size(z); return `scale(${view.width / s.width}, ${view.height / s.height})`; };
    for (const [z, box] of this.boxes) box.style.transform = this.scale(z);
  }

  // The tiles of a level lie in a box in their own pixels, which is scaled as a whole. The browser
  // would round the size of single tiles.
  #level(z) {
    if (!this.boxes.has(z)) {
      const box = make("div", "position:absolute;left:0;top:0;width:0;height:0;transform-origin:0 0");
      box.style.transform = this.scale(z);
      this.boxes.set(z, box);
      this.box.append(box);
    }
    return this.boxes.get(z);
  }

  async #load(key, z, x, y) {
    const tile = { ready: false, node: null };
    this.tiles.set(key, tile);
    const needed = () => !this.gone && this.tiles.get(key) === tile && this.wanted.has(key);
    try {
      const node = await this.find(z, x, y, needed);
      if (this.gone || this.tiles.get(key) !== tile) return;
      if (node) {
        node.style.cssText += `;position:absolute;left:${x * SIZE}px;top:${y * SIZE}px;width:${SIZE}px;height:${SIZE}px;max-width:none`;
        this.#level(z).append(tile.node = node);
      }
      tile.ready = true;
    } catch (e) {
      if (this.gone) return;
      this.tiles.delete(key);  // the next movement tries again
      this.wanted.delete(key);
      console.warn("[kanuba]", key, e);
    }
    this.#settle();
  }

  #settle() {
    for (const key of this.wanted) if (!this.tiles.get(key)?.ready) return;
    for (const [key, tile] of this.tiles) if (!this.wanted.has(key)) { tile.node?.remove(); this.tiles.delete(key); }
    for (const [z, box] of this.boxes) if (z !== this.level) { box.remove(); this.boxes.delete(z); }
  }

  get complete() { return this.level !== undefined && [...this.wanted].every(key => this.tiles.get(key)?.ready); }

  clear() {
    this.wanted = new Set();
    this.#settle();
    this.level = undefined;
  }
}

// Painting takes a while, so the page gets a turn before every tile.
let queue = Promise.resolve();
const turn = () => queue = queue.then(() => new Promise(done => setTimeout(done, 0)));

/** One map on the table. `on` tells whether a layer is shown. */
export class TableMap {
  constructor(element, map, { on, setPoints }) {
    Object.assign(this, { map, on, setPoints, places: new Map() });
    this.root = make("div", "position:absolute;left:0;top:0;width:100%;height:100%");
    element.append(this.root);
    const { tiles, state } = map;
    const file = topic => async (z, x, y) => {
      const what = map.tile(topic, state, z, x, y);
      if (!what) return null;
      if (what[0] === "#") {
        const plain = make("div", "");
        plain.style.backgroundColor = what;  // not as a part of cssText, since maps also come from strangers
        return plain;
      }
      const image = document.createElement("img"), url = await map.url(what);
      image.alt = "";
      image.src = url;
      try { await image.decode?.(); } finally { URL.revokeObjectURL(url); }
      return image;
    };
    const paint = (of, what) => async (z, x, y, needed) => {
      const shapes = await map.shapes(state, z);
      if (!KanubaShapes.holds(shapes, of, what, tiles, x, y)) return null;
      await turn();
      if (!needed()) return null;
      const c = document.createElement("canvas");
      c.width = c.height = SIZE * 1.5;  // a tile is shown with up to 1.4 times its pixels
      KanubaShapes.tile(c, shapes, of, what, tiles, z, x, y);
      return c;
    };
    const areas = tiles.overlays?.layers ?? [];
    this.sets = [new TileSet(this.root, null, file(null))];
    for (const o of areas) this.sets.push(new TileSet(this.root, o, paint(o.id, ["areas"]), tiles.overlays.blend));
    for (const o of areas) this.sets.push(new TileSet(this.root, o, paint(o.id, ["lines", "names"])));
    for (const t of tiles.topics) this.sets.push(new TileSet(this.root, t, file(t)));
    this.glow = make("div", "position:absolute;left:0;top:0;width:100%;height:100%");
    this.root.append(this.glow);
  }

  /** The size of the map in pixels of a level */
  size = z => { const t = this.map.tiles, per = t.pixels_per_unit * 2 ** z; return { width: t.width * per, height: t.height * per }; };

  /** The level whose pixels are closest to those of the screen */
  level(view) {
    const all = this.map.tiles.levels, wanted = Math.round(Math.log2(view.width * view.scale * view.pixelRatio / this.size(0).width) + .2);
    return Math.min(all.at(-1), Math.max(all[0], wanted));
  }

  update(view = this.view) {
    this.view = view;
    if (this.gone || !view?.visible) return;
    const z = this.level(view), size = this.size(z), v = view.visible;
    const range = (from, length, pixels) => {
      const last = Math.ceil(pixels / SIZE - 1e-9) - 1, tile = f => Math.min(last, Math.max(0, Math.floor(f * pixels / SIZE)));
      return [tile(from - length * MARGIN), tile(from + length * (1 + MARGIN))];
    };
    const [x0, x1] = range(v.x, v.width, size.width), [y0, y1] = range(v.y, v.height, size.height);
    for (const s of this.sets) {
      s.fit(this.size, view);
      if (!s.layer || this.on(s.layer)) s.show(z, { x0, y0, x1, y1 }); else s.clear();
    }
    return this.#findPlaces(z);
  }

  /** Waits until everything is drawn, but not for long */
  async drawn() {
    for (let i = 0; i < 40 && !this.gone; ++i) {
      if (this.sets.every(s => s.level === undefined || s.complete)) return;
      await new Promise(done => setTimeout(done, 100));
    }
  }

  async #findPlaces(z) {
    const { map } = this, state = map.states[map.state], shown = new Set(layers(map).filter(l => this.on(l)).map(l => l.id));
    const key = [z, ...shown].join(" ");
    if (key === this.known) return;
    this.known = key;
    const { width, height } = this.size(z), topics = new Set(map.tiles.topics.map(t => t.id)), inside = v => Math.min(1, Math.max(0, v));
    const pois = new Map(map.data.pois.filter(p => (!state.id || !p.states || p.states.includes(state.id)) && (!topics.has(p.topic) || shown.has(p.topic))).map(p => [p.id, p]));
    const point = p => ({ id: p.id, x: inside(p.at[0] / map.tiles.width), y: inside(p.at[1] / map.tiles.height), label: map.word(p.name) || p.id });
    let points;
    if (map.tiles.overlays) {
      const shapes = await map.shapes(map.state, z).catch(e => { this.known = null; console.warn("[kanuba]", e); });
      if (!shapes || this.gone || this.known !== key) return;
      points = shapes.places.filter(p => pois.has(p.id)).reverse()  // the topics lie on top
        .map(({ id, boxes }) => ({ ...point(pois.get(id)), boxes: boxes.slice(0, 16).map(b => ({ x: b[0] / width, y: b[1] / height, width: (b[2] - b[0]) / width, height: (b[3] - b[1]) / height })) }));
    } else points = [...pois.values()].filter(p => p.level <= z).map(point);
    points = points.filter((p, i) => points.findIndex(o => o.id === p.id) === i).slice(0, 2000);
    this.places = new Map(points.map(p => [p.id, { poi: pois.get(p.id), boxes: p.boxes ?? [{ x: p.x, y: p.y, width: 0, height: 0 }] }]));
    this.setPoints(points);
  }

  /** Marks a place. Returns where it is on the screen. */
  mark(id) {
    this.glow.textContent = "";
    const place = this.places.get(id);
    if (!place) return null;
    for (const b of place.boxes) {
      const box = make("div", `position:absolute;left:${b.x * 100}%;top:${b.y * 100}%;width:${b.width * 100}%;height:${b.height * 100}%;background-color:#9a1f18;opacity:.16`);
      if (this.map.tiles.look?.accent) box.style.backgroundColor = this.map.tiles.look.accent;  // ignored unless it is a colour
      this.glow.append(box);
    }
    return this.glow.firstChild?.getBoundingClientRect() ?? null;
  }

  destroy() {
    this.gone = true;
    for (const s of this.sets) s.gone = true;
    this.root.remove();
  }
}
