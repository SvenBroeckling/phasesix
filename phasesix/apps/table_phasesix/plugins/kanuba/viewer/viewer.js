"use strict";
const asked = new URLSearchParams(frameElement.dataset.ask);
KanubaMap.open(asked.get("map"), { gm: asked.getAll("gm"), state: asked.get("state"), locked: asked.has("locked"), hidden: JSON.parse(asked.get("hidden") || "[]"), lang: asked.get("lang") }).then(async source => {
source.place = asked.get("place");
const { tiles, data } = source, chosen = JSON.parse(asked.get("layers") || "{}");
for (const l of [...tiles.topics, ...tiles.overlays?.layers ?? []]) l.visible = chosen[l.id] ?? l.visible;
for (const name of ["title", "text"]) await source.read(name + ".ttf").then(b => new FontFace(name, b).load()).then(f => document.fonts.add(f)).catch(() => {});

// Colours of the page come from the style of the map.
const look = tiles.look || {}, $ = id => document.getElementById(id);
for (const c of ["paper", "light", "ink", "accent"]) if (/^#[0-9a-f]{3,8}$/i.test(look[c])) document.documentElement.style.setProperty("--" + c, look[c]);

// Maps also come from strangers. Leaflet takes this text as HTML, so only links stay something else than text.
const credits = text => String(text || "").split(/(https?:\/\/[^\s"'<>]*[^\s"'<>.,;:!?)])/).map((part, i) => {
  const safe = part.replace(/[&<>"']/g, c => "&#" + c.charCodeAt(0) + ";");
  return i % 2 ? '<a href="' + safe + '" target="_blank" rel="noopener">' + safe + "</a>" : safe;
}).join("");

// The names on the map are part of the tiles. The texts of this page can be read in any language the map has.
let lang = source && source.lang || tiles.lang;
const texts = {
  de: { search: "Ort suchen", none: "Nichts gefunden", legend: "Legende", info: "Infoebenen", more: "Mehr dazu", copy: "Link kopieren", copied: "Kopiert", menu: "Menü", realm: "Gebiet", province: "Region", mile: "Meilen", km: "Kilometer", m: "Meter" },
  en: { search: "Search for a place", none: "Nothing found", legend: "Legend", info: "Map layers", more: "Read more", copy: "Copy link", copied: "Copied", menu: "Menu", realm: "Territory", province: "Region", mile: "miles", km: "kilometres", m: "metres" }
};
const say = key => (texts[lang] || texts.en)[key] || key;
const one = kind => word((tiles.words || {})[kind]) || say(kind);
const word = names => names ? names[lang] || names[tiles.lang] || Object.values(names)[0] || "" : "";

// The states of the map. The first one is what the tiles in the main folder show.
const states = tiles.states || [{ id: tiles.state, tiles: tiles.tiles, overlays: tiles.overlays && tiles.overlays.file }];
let state = source ? source.state : 0;
const now = f => !states[state].id || !f.states || f.states.includes(states[state].id);

// Positions are [y, x] in units of the map. On level 0 one unit is this many pixels wide.
const k = tiles.pixels_per_unit;
const crs = L.extend({}, L.CRS.Simple, { transformation: new L.Transformation(k, 0, k, 0) });
const bounds = [[0, 0], [tiles.height, tiles.width]];
const last = tiles.levels[tiles.levels.length - 1];
const map = L.map("map", { crs, minZoom: tiles.levels[0], maxZoom: last + 1, maxBounds: L.latLngBounds(bounds).pad(0.3), zoomControl: false });
L.control.zoom({ position: "bottomright" }).addTo(map);
map.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
// A tile out of the map file
function sourceTile(name, done) {
  const tile = element("img");
  tile.alt = "";
  source.url(name).then(url => {
    tile.onload = () => { URL.revokeObjectURL(url); done(null, tile); };
    tile.src = url;
  }).catch(e => done(e, tile));
  return tile;
}
// On scaled displays browsers leave a hairline between tiles. One pixel of overlap hides it.
const TileLayer = L.TileLayer.extend({
  // Tiles of a state that look like those of another one, or have only one colour, are not written again.
  createTile(at, done) {
    const key = at.z + "/" + at.x + "/" + at.y, other = states[this.options.state].changed || {};
    const where = key in other ? other[key] : (tiles.empty || {})[key] || 0;
    this._from = typeof where === "number" ? states[where].tiles : null;
    if (source && this._from) return sourceTile(L.Util.template(this._from, at), done);
    const tile = L.TileLayer.prototype.createTile.call(this, at, done);
    if (!this._from) tile.style.backgroundColor = where;
    return tile;
  },
  getTileUrl(at) { return this._from ? L.Util.template(this._from, at) : L.Util.emptyImageUrl; },
  _initTile(tile) {
    L.TileLayer.prototype._initTile.call(this, tile);
    if (devicePixelRatio % 1) {
      tile.style.width = tile.style.height = tiles.tile_size + 1 + "px";
      tile.style.mixBlendMode = "normal";  // Leaflet adds overlapping tiles up otherwise
    }
  }
});

// Topics are info layers: sets of transparent tiles, each with its own switch.
const topics = (tiles.topics || []).map(t => ({ ...t, on: t.visible !== false })), topicOn = id => !id || topics.some(t => t.id === id && t.on);
const TopicLayer = L.TileLayer.extend({
  createTile(at, done) {
    const of = this.options.topic.states[this.options.state], what = of.filled[at.z + "/" + at.x + "/" + at.y];
    this._from = what === 1 ? of.tiles : null;
    if (source && this._from) return sourceTile(L.Util.template(this._from, at), done);
    const tile = L.TileLayer.prototype.createTile.call(this, at, done);
    if (typeof what === "string") tile.style.backgroundColor = what;
    return tile;
  },
  getTileUrl(at) { return this._from ? L.Util.template(this._from, at) : L.Util.emptyImageUrl; }
});
topics.forEach((t, i) => { const p = map.createPane("topic-" + i); p.style.zIndex = 250 + i; p.style.pointerEvents = "none"; });
function drawTopics() {
  topics.forEach((t, i) => {
    if (t.layer) t.layer.remove();
    t.layer = new TopicLayer("", { topic: t, state, pane: "topic-" + i, tileSize: tiles.tile_size, bounds, minNativeZoom: tiles.levels[0], maxNativeZoom: last, maxZoom: last + 1, noWrap: true });
    if (t.on) t.layer.addTo(map);
  });
}

let ground;
function drawGround() {
  const old = ground;
  ground = new TileLayer(tiles.tiles, { state, tileSize: tiles.tile_size, bounds, minNativeZoom: tiles.levels[0], maxNativeZoom: last, maxZoom: last + 1, noWrap: true, attribution: credits(tiles.attribution) });
  if (old) ground.once("load", () => old.remove());  // no gap while the new ones load
  ground.addTo(map);
}
drawGround();
map.fitBounds(bounds);
if (source) map.setView(L.latLngBounds(bounds).getCenter(), Math.min(last, map.getZoom() + 1), { animate: false });  // frames are small

function element(kind, text, parent) { const e = document.createElement(kind); if (text) e.textContent = text; if (parent) parent.append(e); return e; }
function popup(id, title, kind, text, link) {
  const box = element("div");
  element("h2", title, box);
  if (kind) element("small", kind, box);
  if (text) element("p", text, box);
  if (link && /^(https?:)?\/\/|^[^:]*$/.test(link)) Object.assign(element("a", say("more"), box), { href: link, target: "_blank", rel: "noopener" });
  if (navigator.clipboard && !source) {
    const b = element("button", say("copy"), box);
    b.onclick = () => navigator.clipboard.writeText(location.href.split("#")[0] + "#" + address(id)).then(() => b.textContent = say("copied"));
  }
  return box;
}

// Realms and provinces come as shapes, one file per level, and are drawn here.
const shapes = {}, waiting = {};
function overlayLoaded(d) {
  const key = d.state + "/" + d.level, s = shapes[key] = KanubaShapes.decode(d);
  (waiting[key] || []).forEach(f => f(s));
  delete waiting[key];
}
function withShapes(of, z, f) {
  const key = of + "/" + z;
  if (shapes[key]) return f(shapes[key]);
  if (waiting[key]) return waiting[key].push(f);
  waiting[key] = [f];
  if (source) return source.shapes(of, z).then(s => { shapes[key] = s; waiting[key].forEach(f => f(s)); delete waiting[key]; });
  document.head.appendChild(document.createElement("script")).src = states[of].overlays.replace("{z}", z).replace(".json", ".js");
}
const Shapes = L.GridLayer.extend({
  // While the browser is busy drawing, Leaflet can miss the moment to take the tiles of the last level away.
  onAdd(m) {
    L.GridLayer.prototype.onAdd.call(this, m);
    this.on("load", () => setTimeout(() => { if (this._map) { this._updateOpacity(); this._pruneTiles(); } }, 500));
  },
  createTile(at, done) {
    const tile = L.DomUtil.create("canvas"), size = tiles.tile_size, k = Math.min(3, Math.max(1, devicePixelRatio)) * (map.getZoom() > last ? 2 : 1);
    tile.width = tile.height = Math.round(size * k);
    withShapes(this.options.state, at.z, s => {
      KanubaShapes.tile(tile, s, this.options.of, this.options.paint, tiles, at.z, at.x, at.y);
      setTimeout(() => done(null, tile), 0);
    });
    return tile;
  }
});
// What can be switched on and off: one group per overlay, with its shapes and the areas to click on
const overlays = tiles.overlays ? tiles.overlays.layers : [], groups = {};
const pane = (name, z) => { const p = map.createPane(name); p.style.zIndex = z; p.style.pointerEvents = "none"; return name; };
function switchGroup(id, on) { const g = groups[id]; g.on = on; for (const l of [g.shapes, g.clicks]) on ? l.addTo(map) : l.remove(); }
overlays.forEach((o, i) => {
  map.getPane(pane(o.id + "-areas", 210 + i)).style.mixBlendMode = tiles.overlays.blend;
  pane(o.id + "-names", 230 + i);
  groups[o.id] = { shapes: L.layerGroup(), clicks: L.layerGroup(), on: false };
  switchGroup(o.id, o.visible !== false);
});
function drawShapes() {
  for (const o of overlays) {
    const common = { of: o.id, state, tileSize: tiles.tile_size, bounds, minNativeZoom: tiles.levels[0], maxNativeZoom: last, maxZoom: last + 1, noWrap: true };
    groups[o.id].shapes.clearLayers()
      .addLayer(new Shapes({ ...common, pane: o.id + "-areas", paint: ["areas"] }))
      .addLayer(new Shapes({ ...common, pane: o.id + "-names", paint: ["lines", "names"] }));
  }
}

// Areas to click on, each on the levels on which it can be seen
const glow = { stroke: false, fillColor: getComputedStyle(document.documentElement).getPropertyValue("--accent"), fillOpacity: 0 };
const areas = [];
for (const [id, key] of [["realm", "borders"], ["province", "provinces"]]) {
  const found = data.layers && data.layers[key];
  if (!found) continue;
  const g = groups[id] || (groups[id] = { shapes: L.layerGroup(), clicks: L.layerGroup().addTo(map), on: true });
  map.createPane(id + "-clicks").style.zIndex = id === "realm" ? 401 : 402;
  const renderer = L.svg({ pane: id + "-clicks" });
  L.geoJSON(found, {
    pane: id + "-clicks", renderer, style: glow,
    coordsToLatLng: c => L.latLng(c[1], c[0]),
    onEachFeature: (f, l) => {
      const a = { id: f.id, kind: id, name: f.properties.name, states: f.properties.states, topic: f.properties.topic, level: f.properties.level, layer: l, group: g };
      l.bindPopup(() => popup(a.id, word(a.name) || a.id, one(id)));
      l.on("mouseover", () => l.setStyle({ fillOpacity: .12 })).on("mouseout", () => l.setStyle({ fillOpacity: 0 }));
      l.on("popupopen", () => picked = a.id);
      areas.push(a);
    }
  });
}

// Places are clicked on where their picture and their name are drawn.
map.createPane("places").style.zIndex = 450;
const marks = L.layerGroup().addTo(map), marker = L.svg({ pane: "places" });
const pois = data.pois || [], byId = Object.fromEntries(pois.map(p => [p.id, p]));
let picked = null, marked = null;
// The category is written in the language of the map. In others the page names the kind of place.
const about = p => lang === tiles.lang && p.category || word(p.kind_name);
const place = p => popup(p.id, word(p.name) || p.id, about(p), word(p.text), p.link);
function mark(p, shapes) {
  const g = L.featureGroup(shapes);
  g.on("mouseover", () => g.setStyle({ fillOpacity: .14 })).on("mouseout", () => g.setStyle({ fillOpacity: 0 }));
  g.on("click", e => { L.DomEvent.stop(e); open(p, g.getLayers()[0].getBounds ? [g.getLayers()[0].getBounds().getNorth(), g.getLayers()[0].getBounds().getCenter().lng] : null); });
  marks.addLayer(g);
}
function open(p, at) {
  picked = p.id;
  L.popup({ autoPanPaddingTopLeft: innerWidth > 640 ? [300, 20] : [10, 90] }).setLatLng(at || [p.at[1], p.at[0]]).setContent(place(p)).openOn(map);
}
function drawMarks() {
  const z = Math.min(map.getZoom(), last), per = k * 2 ** z, asked = state + "/" + map.getZoom();
  marked = asked;
  const fill = s => {
    if (marked !== asked) return;
    marks.clearLayers();
    if (s) for (const { id, boxes } of s.places) { if (byId[id] && topicOn(byId[id].topic)) mark(byId[id], boxes.map(b => L.rectangle([[b[1] / per, b[0] / per], [b[3] / per, b[2] / per]], { ...glow, pane: "places", renderer: marker }))); }
    else for (const p of pois) if (now(p) && topicOn(p.topic) && z >= p.level) mark(p, [L.circleMarker([p.at[1], p.at[0]], { pane: "places", renderer: marker, radius: 7, stroke: false, fillColor: glow.fillColor, fillOpacity: .9 })]);
  };
  if (tiles.overlays) withShapes(state, z, fill); else fill(null);
}
function show() {
  for (const a of areas) now(a) && topicOn(a.topic) && map.getZoom() >= a.level ? a.group.clicks.addLayer(a.layer) : a.group.clicks.removeLayer(a.layer);
  drawMarks();
}
function setState(n) {
  if (n === state || !states[n]) return;
  state = n;
  map.closePopup();
  drawGround(); drawTopics(); drawShapes(); show(); drawPanel(); keep();
}

// The address holds place and state, so that a view can be linked to. #<id> alone goes to a place, too.
const address = id => [map.getZoom(), ...[map.getCenter().lng, map.getCenter().lat].map(v => Math.round(v * 10) / 10), states[state].id || "", id || "", topics.length || overlays.length ? "+" + [...topics.filter(t => t.on), ...overlays.filter(o => groups[o.id].on)].map(t => t.id).join("+") : ""].map(encodeURIComponent).join("/").replace(/\/+$/, "");
function keep() { if (!source) try { history.replaceState(null, "", "#" + address(picked)); } catch (e) { /* not allowed everywhere */ } }
function go(id, zoom) {
  const p = byId[id], a = p || areas.find(x => x.id === id);
  if (!a) return;
  const own = topics.find(t => t.id === a.topic);
  if (!p && !a.topic && overlays.some(o => o.id === a.kind) && !groups[a.kind].on) { switchGroup(a.kind, true); drawPanel(); }
  if (own && !own.on) { own.on = true; drawTopics(); drawPanel(); }
  if (!now(a)) setState(states.findIndex(s => (a.states || []).includes(s.id)));
  const at = p ? L.latLng(p.at[1], p.at[0]) : a.layer.getBounds().getCenter();
  if (!p && zoom === undefined) map.fitBounds(a.layer.getBounds(), { animate: false });
  else map.setView(at, zoom === undefined ? Math.min(last, Math.max(a.level + 1, map.getZoom())) : zoom, { animate: false });
  show();
  if (p) open(p); else if (map.hasLayer(a.layer)) a.layer.openPopup();
}
function read() {
  if (source) return source.place && go(source.place);
  let part;
  try { part = location.hash.slice(1).split("/").map(decodeURIComponent); } catch (e) { return; }
  if (part.length === 1) return part[0] && go(part[0]);
  const [z, x, y] = part.map(Number);
  if (![z, x, y].every(Number.isFinite)) return;
  const chosen = part.find((s, i) => i > 3 && s[0] === "+");
  if (chosen !== undefined) { const ids = chosen.slice(1).split("+"); topics.forEach(t => t.on = ids.includes(t.id)); overlays.forEach(o => switchGroup(o.id, ids.includes(o.id))); drawTopics(); drawPanel(); }
  setState(Math.max(0, states.findIndex(s => s.id === part[3])));
  map.setView([y, x], z, { animate: false });
  const p = byId[part[4]];
  if (p && now(p)) open(p);
}

// The panel with title, search, states and switches
const input = document.querySelector("#search input"), hits = $("hits");
const plain = t => t.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
const places = [...pois, ...areas].filter(p => p.name);
function find() {
  hits.textContent = "";
  const q = plain(input.value.trim());
  if (!q) return;
  const seen = new Set(), found = [];
  // Those of the current state first, and names that begin with the text before others
  for (const p of [...places].sort((a, b) => now(b) - now(a))) {
    const names = Object.values(p.name).map(plain), at = Math.min(...names.map(n => n.indexOf(q)).map(i => i < 0 ? 1e9 : i));
    const same = p.kind + word(p.name);
    if (at === 1e9 || (seen.has(same) && !now(p))) continue;
    seen.add(same);
    found.push({ p, at: at ? 1 : 0 });
  }
  found.sort((a, b) => a.at - b.at);
  for (const { p } of found.slice(0, 12)) {
    const b = element("button", word(p.name), element("li", "", hits)), other = now(p) ? null : states.find(s => (p.states || []).includes(s.id));
    element("small", [p.layer ? one(p.kind) : about(p), other && word(other.name)].filter(Boolean).join(", "), b);
    b.onclick = () => { input.value = ""; find(); if (innerWidth <= 640) fold(true); go(p.id); };
  }
  if (!found.length) element("li", say("none"), hits).style.padding = "6px 9px";
}
input.oninput = find;
$("search").onkeydown = e => {
  const all = [...hits.querySelectorAll("button")], at = all.indexOf(document.activeElement);
  if (e.key === "Escape") { input.value = ""; find(); input.focus(); }
  else if (e.key === "Enter" && e.target === input && all[0]) all[0].click();
  else if (e.key === "ArrowDown" && all[at + 1]) all[at + 1].focus();
  else if (e.key === "ArrowUp" && at >= 0) (all[at - 1] || input).focus();
  else return;
  e.preventDefault();
};
function fold(yes) { $("panel").classList.toggle("folded", yes); $("fold").setAttribute("aria-expanded", !yes); }
$("fold").onclick = () => fold(!$("panel").classList.contains("folded"));
if (innerWidth <= 640) fold(true);
function choice(parent, text, on, act) { const b = element("button", text, parent); b.className = on ? "on" : ""; b.setAttribute("aria-pressed", on); b.onclick = act; }
function toggle(text, on, act, about, color) {
  const l = element("label", "", $("layers")), c = element("input", "", l);
  c.type = "checkbox"; c.checked = on; c.onchange = () => act(c.checked);
  if (color) element("i", "", l).style.backgroundColor = color;
  const t = element("span", text, l);
  if (about) element("small", about, t);
}
function info(open) { $("layers").hidden = !open; $("info-button").setAttribute("aria-expanded", open); }
$("info-button").onclick = () => info($("layers").hidden);
if (topics.length && innerWidth > 640) info(true);
let withLegend = false;
function drawPanel() {
  document.documentElement.lang = lang;
  document.querySelector("h1").textContent = tiles.name;
  const longest = Math.max(...tiles.name.split(/[ -]/).map(w => w.length));
  document.querySelector("h1").style.fontSize = Math.min(34, 34 * 9.5 / longest) + "px";
  input.placeholder = say("search"); input.setAttribute("aria-label", say("search"));
  $("fold").textContent = say("menu");
  for (const id of ["lang", "states", "layers"]) $(id).textContent = "";
  const all = (data.languages || []).filter(l => texts[l]);
  if (all.length > 1) for (const l of all) choice($("lang"), l.toUpperCase(), l === lang, () => { lang = l; map.closePopup(); drawPanel(); drawScale(); find(); });
  const order = (data.states || []).map(s => s.id), rank = s => order.indexOf(s.id);
  if (states.length > 1 && !(source && source.locked)) for (const s of [...states].sort((a, b) => rank(a) - rank(b))) choice($("states"), word(s.name) || s.id, s === states[state], () => setState(states.indexOf(s)));
  $("info-button").querySelector("span").textContent = say("info"); $("info-button").setAttribute("aria-label", say("info"));
  for (const t of topics) toggle(word(t.name), t.on, on => { t.on = on; on ? t.layer.addTo(map) : t.layer.remove(); map.closePopup(); show(); keep(); }, word(t.text), t.color);
  for (const o of overlays) toggle(word(o.name), groups[o.id].on, on => { switchGroup(o.id, on); keep(); }, word(o.text), o.color);
  if (look.legend) toggle(say("legend"), withLegend, on => { $("legend").hidden = !(withLegend = on); if (on) info(false); });
  $("info").hidden = !$("layers").children.length;
}
if (look.legend) source ? source.url(look.legend).then(url => document.querySelector("#legend img").src = url) : document.querySelector("#legend img").src = look.legend;

const scale = L.control({ position: "bottomleft" });
scale.onAdd = () => { const d = element("div"); d.id = "scale"; element("span", "", d); element("i", "", d); return d; };
scale.addTo(map);
function drawScale() {
  const per = k * 2 ** map.getZoom(), most = 150 / per, ten = 10 ** Math.floor(Math.log10(most)), n = [5, 2, 1].map(f => f * ten).find(v => v <= most) || ten;
  const d = $("scale");
  d.firstChild.textContent = +n.toPrecision(2) + " " + say(tiles.unit);
  d.lastChild.style.width = Math.round(n * per) + "px";
}

map.on("zoomend", () => { show(); drawScale(); });
map.on("popupclose", () => { picked = null; keep(); });
map.on("moveend popupopen", keep);
drawTopics(); drawShapes(); drawPanel(); show(); drawScale(); read();
addEventListener("hashchange", read);
}).catch(e => { frameElement.dispatchEvent(new CustomEvent("kanuba-failed", { detail: e })); });
