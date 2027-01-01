// Reads the map files that Kanuba exports for virtual tabletops: a WebP picture with two more
// blocks, KNBI with the packed list of the files and KNBD with the files themselves. Only the parts
// that are needed are loaded.
"use strict";
globalThis.KanubaMap = (() => {
const CACHE = 48e6;  // bytes of packed tiles that are kept

class Archive {
  constructor(address) { this.address = address; this.waiting = []; this.cache = new Map(); this.held = 0; }

  static async open(address) {
    const a = new Archive(address);
    let head = await a.bytes(0, 262144);
    const text = (b, at) => String.fromCharCode(...new Uint8Array(b, at, 4));
    if (head.byteLength < 20 || text(head, 0) !== "RIFF" || text(head, 8) !== "WEBP") throw new Error("not-a-map");
    for (let at = 12, i = 0; i < 40; ++i) {
      if (at + 8 > head.byteLength) {
        const more = await a.bytes(at, at + 262144).catch(() => null);
        if (!more || more.byteLength < 8) break;
        head = join(head.slice(0, at), more);
      }
      const size = new DataView(head).getUint32(at + 4, true), next = at + 8 + size + size % 2;
      if (text(head, at) === "KNBI") {
        const packed = at + 8 + size <= head.byteLength ? head.slice(at + 8, at + 8 + size) : await a.bytes(at + 8, at + 8 + size);
        const list = JSON.parse(await new Response(new Blob([packed]).stream().pipeThrough(new DecompressionStream("deflate"))).text());
        if (list.format !== 1) throw new Error("newer-map");
        a.files = list.files;
        a.start = next + 8;
        const picture = head.slice(0, a.pictureEnd);
        new DataView(picture).setUint32(4, picture.byteLength - 8, true);  // without the other blocks
        a.picture = new Blob([picture], { type: "image/webp" });
        return a;
      }
      a.pictureEnd = next;
      if (next > head.byteLength) head = join(head, await a.bytes(head.byteLength, next + 262144));
      at = next;
    }
    throw new Error("not-a-map");
  }

  async bytes(from, to) {
    if (this.whole) return this.whole.slice(from, to);
    const r = await fetch(this.address, { headers: { Range: `bytes=${from}-${to - 1}` } });
    if (!r.ok) throw new Error(r.status === 404 ? "no-file" : "http-" + r.status);
    // A new export under the same name puts everything in other places.
    const tag = r.headers.get("etag") || r.headers.get("last-modified");
    if (this.tag === undefined) this.tag = tag; else if (tag !== this.tag) throw new Error("changed");
    const got = await r.arrayBuffer();
    if (r.status === 206) return got;
    this.whole = got;  // a server that cannot send parts
    return got.slice(from, to);
  }

  has(name) { return name in this.files; }

  read(name) {
    const known = this.cache.get(name);
    if (known) { this.cache.delete(name); this.cache.set(name, known); return known; }
    if (!this.has(name)) return Promise.reject(new Error("no-part " + name));
    const wanted = new Promise((done, failed) => {
      this.waiting.push({ at: this.files[name][0], size: this.files[name][1], done, failed });
      if (this.waiting.length === 1) setTimeout(() => this.fetchWaiting(), 12);
    });
    this.cache.set(name, wanted);
    this.held += this.files[name][1];
    for (const old of this.cache.keys()) {
      if (this.held <= CACHE || old === name) break;
      this.cache.delete(old);
      this.held -= this.files[old][1];
    }
    wanted.catch(() => { if (this.cache.delete(name)) this.held -= this.files[name][1]; });
    return wanted;
  }

  // Parts that lie next to each other are fetched in one go.
  fetchWaiting() {
    const all = this.waiting.sort((a, b) => a.at - b.at);
    this.waiting = [];
    for (let i = 0; i < all.length;) {
      const from = all[i].at, group = [];
      let to = from;
      while (i < all.length && all[i].at <= to + 32768 && (all[i].at + all[i].size - from < 1.5e6 || !group.length)) { to = Math.max(to, all[i].at + all[i].size); group.push(all[i++]); }
      this.bytes(this.start + from, this.start + to).then(b => group.forEach(g => g.done(b.slice(g.at - from, g.at - from + g.size))), e => group.forEach(g => g.failed(e)));
    }
  }

  async json(name) { return JSON.parse(new TextDecoder().decode(await this.read(name))); }
}

function join(a, b) { const o = new Uint8Array(a.byteLength + b.byteLength); o.set(new Uint8Array(a)); o.set(new Uint8Array(b), a.byteLength); return o.buffer; }
const fill = (name, z, x, y) => name.replace("{z}", z).replace("{x}", x).replace("{y}", y);

/**
 * Opens a map. Options:
 * gm      address of the file with the topics of the game master, or several to choose from: the first
 *         one that belongs to the map is used
 * state   id of the state to show
 * locked  the state cannot be changed, and what only other states have is left out
 * hidden  ids of topics that are left out
 * lang    language for the texts next to the map
 */
async function open(address, { gm, state, locked = false, hidden = [], lang } = {}) {
  const main = await Archive.open(address), tiles = await main.json("tiles.json"), data = await main.json("pois.json");
  let secret = null, problem = null;
  for (const from of [gm].flat().filter(Boolean)) {
    try {
      secret = await Archive.open(from);
      const t = await secret.json("tiles.json"), places = (await secret.json("pois.json")).pois, ids = x => JSON.stringify((x.states || []).map(s => s.id));
      if (t.width !== tiles.width || t.height !== tiles.height || ids(t) !== ids(tiles)) throw new Error("other-map");
      tiles.topics = [...tiles.topics || [], ...(t.topics || []).map(x => ({ ...x, gm: true, states: x.states.map(s => ({ ...s, tiles: "gm:" + s.tiles })) }))];
      data.pois = [...data.pois, ...places];
      problem = null;
      break;
    } catch (e) { secret = null; problem = e; }
  }
  const states = tiles.states || [{ id: tiles.state, tiles: tiles.tiles, overlays: tiles.overlays && tiles.overlays.file }];
  const shown = Math.max(0, states.findIndex(s => s.id === state));
  const stays = (f, topic) => !hidden.includes(topic) && !(locked && states[shown].id && f && !f.includes(states[shown].id));
  // Realms and provinces only count as layers if the map has some.
  const has = id => !data.layers || data.layers[id === "realm" ? "borders" : "provinces"].features.length;
  if (tiles.overlays) tiles.overlays.layers = tiles.overlays.layers.filter(o => has(o.id));
  tiles.topics = (tiles.topics || []).filter(t => !hidden.includes(t.id));
  data.pois = data.pois.filter(p => stays(p.states, p.topic));
  if (tiles.overlays) tiles.overlays.layers = tiles.overlays.layers.filter(o => !hidden.includes(o.id));
  for (const [key, id] of [["borders", "realm"], ["provinces", "province"]]) {
    const l = data.layers && data.layers[key];
    if (l) l.features = hidden.includes(id) ? [] : l.features.filter(f => stays(f.properties.states, f.properties.topic));
  }
  const of = name => name.startsWith("gm:") ? [secret, name.slice(3)] : [main, name];
  const drawn = new Map();
  const map = {
    tiles, data, states, state: shown, locked, problem, picture: main.picture,
    lang: (data.languages || []).includes(lang) ? lang : tiles.lang,
    read(name) { const [a, n] = of(name); return a.read(n); },
    async blob(name, type = "image/webp") { return new Blob([await map.read(name)], { type }); },
    async url(name) { return URL.createObjectURL(await map.blob(name)); },
    /// What a tile shows: the name of a file, a colour or null. `topic` is null for the map itself.
    tile(topic, state, z, x, y) {
      const key = z + "/" + x + "/" + y;
      if (topic) {
        const s = topic.states[state] || topic.states[0], what = s.filled[key];
        return what === 1 ? fill(s.tiles, z, x, y) : what || null;
      }
      const other = states[state].changed || {}, where = key in other ? other[key] : (tiles.empty || {})[key] || 0;
      return typeof where === "number" ? fill(states[where].tiles, z, x, y) : where === "transparent" ? null : where;
    },
    /// Realms, provinces and the boxes of the places on one level
    shapes(state, z) {
      const key = state + "/" + z;
      if (!drawn.has(key)) {
        const name = fill(states[state].overlays, z);
        drawn.set(key, Promise.all([main.json(name), secret && secret.has(name) ? secret.json(name) : null]).then(([d, more]) => {
          if (more) d.places = [...d.places, ...more.places];
          return KanubaShapes.decode(d);
        }));
        drawn.get(key).catch(() => drawn.delete(key));
        if (drawn.size > 6) drawn.delete(drawn.keys().next().value);
      }
      return drawn.get(key);
    }
  };
  return map;
}
return { open, Archive };
})();
