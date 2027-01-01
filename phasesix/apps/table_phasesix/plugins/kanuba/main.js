// Kanuba maps on a Taflor table. A map file is a WebP picture that also holds all tiles, places and
// states, so it lies on the table like any picture. This plugin draws the tiles over it and opens it
// in a large window.
import { openCard } from "./card.js";
import { kindOf } from "./file.js";
import { distances, makeNote, noteOf } from "./objects.js";
import { TableMap, layers } from "./table.js";
import { createWindow } from "./window.js";

const REMEMBERED = 40;  // maps whose hidden layers are kept on this device

export default {
  activate(ctx) {
    const { t, assetUrl } = ctx.plugin;
    const known = new Map();  // address of a file: "map", "gm", null for other pictures
    const entries = new Map();  // by id of the object on the table
    const complained = new Set();
    let closeCard = null, button = null, panel = null, opened = null, writing = Promise.resolve(), stopped = false;

    const lang = () => document.documentElement.lang.slice(0, 2);
    const address = object => object?.url ? new URL(object.url, location.href).href : null;
    const isCandidate = object => { const file = address(object); return !!file && /\.webp$/i.test(new URL(file).pathname); };
    const maps = () => [...entries.values()].filter(e => e.kind === "map");
    // The game master's topics are in a file of their own, hidden on the same table. The server
    // never sends it to players.
    const secrets = () => ctx.access.seesHidden ? [...entries.values()].filter(e => e.kind === "gm").map(e => e.file).sort() : [];

    function complain(error) {
      const key = ["not-a-map", "newer-map", "no-file"].includes(error.message) ? "error." + error.message : "error.other";
      ctx.ui.notify(t(key, { text: error.message }), "error");
      ctx.log.warn(error);
    }

    const big = createWindow({ t, assetUrl, onerror: complain });

    /** What the large window shows. It is opened again when the game master changes any of this. */
    function windowOf(entry) {
      const { id } = entry.overlay.object, all = entry.map ? layers(entry.map.map) : [], sees = ctx.access.seesHidden;
      return {
        file: entry.file, gm: secrets(), locked: !sees, state: shared(id).state,
        hidden: sees ? [] : all.filter(l => !isOpen(id, l)).map(l => l.id),
        layers: Object.fromEntries(all.map(l => [l.id, isOn(id, l)]))
      };
    }
    const settled = ({ layers, ...rest }) => JSON.stringify(rest);
    async function openWindow(entry, place) {
      try {
        const told = complained.has(entry.file);
        await load(entry);
        if (!entry.map) await load(entry);  // the game master changed the state meanwhile, or it failed
        if (!entry.map) {  // without its layers, the window would show players the hidden ones
          if (told && entry.error) complain(entry.error);
          return;
        }
        const now = windowOf(entry);
        opened = { entry, now: settled(now) };
        await big.open({ ...now, name: entry.overlay.object.name, lang: lang(), place });
      } catch (e) { complain(e); }
    }

    // ---- Layers, which everyone can hide for themselves

    const chosen = id => ctx.local.get("layers")?.[id] ?? {};
    // What the game master has set for everyone: the state and which layers the players get. It is kept
    // on the map itself, so that a copy of the table has it as well. All players receive it, so topics
    // of the game master must never be in there. Kanuba 0.12.0 kept it on the table.
    const shared = id => ctx.objects.get(id)?.data.ext?.[ctx.plugin.id] ?? ctx.table.ext()?.maps?.[id] ?? {};
    const isOpen = (id, layer) => !layer.gm && (shared(id).layers?.[layer.id] ?? layer.visible !== false);
    const isOn = (id, layer) => ctx.access.seesHidden ? chosen(id)[layer.id] ?? (isOpen(id, layer) || layer.visible !== false)
      : isOpen(id, layer) && chosen(id)[layer.id] !== false;
    function choose(id, layer, on) {
      const { [id]: mine, ...others } = ctx.local.get("layers") ?? {};
      ctx.local.set("layers", Object.fromEntries([...Object.entries(others).slice(1 - REMEMBERED), [id, { ...mine, [layer.id]: on }]]));
      closeCard?.();
      entries.get(id)?.map?.update();
    }

    // One write at a time, each on top of what the last one left.
    const share = (id, change) => writing = writing.then(async () => {
      const old = shared(id);
      await ctx.objects.update(id, { data: { ext: { [ctx.plugin.id]: { ...old, ...change, layers: { ...old.layers, ...change.layers } } } } });
    }).catch(e => { ctx.log.warn(e); ctx.ui.notify(t("share.failed"), "error"); drawPanel(); });

    function drawPanel() {
      if (!panel) return;
      const put = (kind, text, parent, more) => { const e = Object.assign(document.createElement(kind), more); if (text) e.textContent = text; parent.append(e); return e; };
      const held = panel.contains(document.activeElement) ? document.activeElement.dataset.key : null;
      panel.textContent = "";
      if (!maps().length) put("p", t("panel.none"), panel);
      for (const entry of maps()) {
        const { id, name } = entry.overlay.object, box = put("section", "", panel, { className: "p-kanuba-map" });
        put("h3", name || t("window"), box);
        put("button", t("window.open"), box, { type: "button", onclick: () => openWindow(entry) }).dataset.key = id;
        if (!entry.map) { put("p", t("panel.later"), box); continue; }
        const { map } = entry.map, rules = ctx.me.isGm && !ctx.access.readOnly;
        if (rules && map.states.length > 1) {
          const row = put("label", t("panel.state"), box, { className: "p-kanuba-state" });
          const list = put("select", "", row, { onchange: () => share(id, { state: list.value }) });
          for (const s of map.states) put("option", map.word(s.name) || s.id, list, { value: s.id });
          list.value = map.states[map.state].id;
          list.dataset.key = id + "/state";
        }
        for (const layer of layers(map)) {
          if (!ctx.access.seesHidden && !isOpen(id, layer)) continue;
          const row = put("label", "", box);
          put("input", "", row, { type: "checkbox", checked: isOn(id, layer), onchange: e => choose(id, layer, e.target.checked) }).dataset.key = id + "/" + layer.id;
          put("i", "", row).style.backgroundColor = layer.color;
          const text = put("span", map.word(layer.name) || layer.id, row);
          if (layer.gm) put("small", t("panel.gm"), text);
          if (map.word(layer.text)) put("small", map.word(layer.text), text);
          if (rules && !layer.gm) {
            const open = put("label", "", box, { className: "p-kanuba-open" });
            put("input", "", open, { type: "checkbox", checked: isOpen(id, layer), onchange: e => share(id, { layers: { [layer.id]: e.target.checked } }) }).dataset.key = id + "/open/" + layer.id;
            put("span", t("panel.players"), open);
          }
        }
        if (map.tiles.attribution) put("p", map.tiles.attribution, box, { className: "p-kanuba-note" });
      }
      if (held) [...panel.querySelectorAll("[data-key]")].find(e => e.dataset.key === held)?.focus();
    }

    const openPanel = () => ctx.ui.drawer.open({
      id: "maps", label: t("panel"), gate: () => true,
      mount(element) { panel = element; panel.classList.add("p-kanuba-panel"); drawPanel(); return () => { panel = null; }; }
    });

    // ---- Maps on the table

    function changed() {
      if (stopped) return;
      for (const entry of maps()) {
        // Settings of 0.12.0 go to the map, or a copy of the table would be without them.
        const { id } = entry.overlay.object;
        if (ctx.me.isGm && !ctx.access.readOnly && !entry.moved && ctx.table.ext()?.maps?.[id] && !ctx.objects.get(id)?.data.ext?.[ctx.plugin.id]) {
          entry.moved = true;
          share(id, {});
        }
      }
      for (const entry of maps()) if (entry.view?.visible) { load(entry); entry.map?.update(); }
      if (big.isOpen && opened && !opened.entry.gone && settled(windowOf(opened.entry)) !== opened.now) openWindow(opened.entry);
      const any = maps().length > 0;
      if (any && !button) button = ctx.ui.hud.button({ id: "maps", label: t("panel"), icon: "globe", group: "panels", gate: () => true, run: openPanel });
      if (!any && button) { button(); button = null; }
      drawPanel();
    }

    async function find(entry) {
      if (entry.kind !== undefined) return;
      entry.kind = "asked";
      try {
        if (!known.has(entry.file)) known.set(entry.file, kindOf(entry.file));
        const kind = await known.get(entry.file);
        if (entry.gone) return;
        entry.kind = kind;
        const { hidden } = entry.overlay.object;
        if (kind === "gm" && ctx.me.isGm && !hidden) ctx.ui.notify(t("secret.open"), "error");
        if (kind) changed();
      } catch (e) {
        known.delete(entry.file);
        entry.kind = undefined;  // the next movement tries again
        ctx.log.warn(e);
      }
    }

    /** Opens the file of a map, again if something else is to be shown. Resolves once it is open. */
    function load(entry) {
      const gm = secrets(), { state } = shared(entry.overlay.object.id), asked = JSON.stringify([gm, state, ctx.access.seesHidden]);
      if (entry.asked !== asked) {
        entry.asked = asked;
        entry.loading = new Promise(done => show(entry, { gm, state, asked }, done));
      }
      return entry.loading;
    }

    async function show(entry, { gm, state, asked }, opened) {
      try {
        await import("./viewer/shapes.js");
        await import("./viewer/archive.js");
        const map = await KanubaMap.open(entry.file, { gm, state, locked: !ctx.access.seesHidden, lang: lang() });
        if (entry.gone || entry.asked !== asked) return;
        map.word = names => names ? names[map.lang] || names[map.tiles.lang] || Object.values(names)[0] || "" : "";
        const { id } = entry.overlay.object, before = entry.map;
        const now = entry.map = new TableMap(entry.element, map, { on: layer => isOn(id, layer), setPoints: points => entry.overlay.setPoints(points) });
        closeCard?.();
        drawPanel();
        opened();
        await now.update(entry.view);
        await now.drawn();
        before?.destroy();
      } catch (e) {
        if (entry.gone) return;
        entry.asked = null;
        entry.error = e;
        if (complained.has(entry.file)) return;  // it is tried again with every movement
        complained.add(entry.file);
        complain(e);
      } finally { opened(); }
    }

    function showPlace(entry, id) {
      const at = entry.map?.mark(id), place = entry.map?.places.get(id);
      closeCard?.();
      if (!at || !place) return;
      entry.map.mark(id);
      closeCard = openCard({
        poi: place.poi, map: entry.map.map, at, t,
        more: () => openWindow(entry, id),
        note: ctx.me.isGm && !ctx.access.readOnly && { there: !!noteOf(ctx, entry.overlay.object.id, entry.map.map, place.poi), make: () => makeNote(ctx, entry, place).then(() => ctx.ui.notify(t("note.made")), e => { ctx.log.warn(e); ctx.ui.notify(t("note.failed"), "error"); }) },
        onclose: () => { closeCard = null; entry.map?.mark(null); }
      });
    }

    ctx.ui.imageOverlay({
      id: "map",
      match: isCandidate,
      mount(element, overlay) {
        const entry = { element, overlay, file: address(overlay.object), kind: undefined, view: null, map: null }, { id, hidden } = overlay.object;
        entries.set(id, entry);
        if (hidden) find(entry);  // the topics of the game master are needed even if their file is far away
        return {
          update(view) {
            entry.view = view;
            if (!view.visible) return;
            if (entry.kind === undefined) return void find(entry);
            if (entry.kind !== "map") return;
            load(entry);
            entry.map?.update(view);
          },
          click: point => showPlace(entry, point.id),
          hover: point => { if (!closeCard) entry.map?.mark(point?.id); },
          dispose() {
            entry.gone = true;
            entry.map?.destroy();
            if (entries.get(id) === entry) entries.delete(id);
            closeCard?.();
            changed();
          }
        };
      }
    });

    for (const kind of ["map", "image"]) ctx.ui.contextMenu.contribute(kind, target => {
      const entry = entries.get(target.id);
      if (entry?.kind !== "map") return [];
      const items = [{ label: t("open"), action: () => openWindow(entry) }, { label: t("panel.open"), action: openPanel }];
      const grid = ctx.me.isGm && !ctx.access.readOnly && entry.map && distances(ctx.objects.get(target.id), entry.map.map.tiles);
      if (grid) items.push({ label: t("grid", { amount: grid.amount }), action: () => ctx.objects.update(target.id, { data: { grid } }).catch(e => { ctx.log.warn(e); ctx.ui.notify(t("grid.failed"), "error"); }) });
      return items;
    }, { group: "view" });

    const style = Object.assign(document.createElement("link"), { rel: "stylesheet", href: assetUrl("kanuba.css") });
    document.head?.append(style);
    ctx.ui.modal({ id: "window", isOpen: () => big.isOpen });
    ctx.access.on("change", changed);
    ctx.table.on("change", changed);
    ctx.objects.on("state", changed);
    ctx.objects.on("changed", ({ id }) => {
      const entry = entries.get(id), now = entry && JSON.stringify(shared(id));
      if (!entry || entry.shared === now) return;  // moving a map changes it as well
      entry.shared = now;
      changed();
    });
    ctx.dispose(() => { stopped = true; closeCard?.(); big.close(); style.remove(); });
  }
};
