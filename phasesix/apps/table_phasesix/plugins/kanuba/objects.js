// What the plugin writes to the table when the game master asks for it: notes and the grid
const PIN = 32;  // the size of a GM info in px of the table

const title = (map, poi) => (map.word(poi.name) || poi.id).slice(0, 100);

/**
 * The note about a place of a map, also after it was renamed or turned into a normal note. Kanuba
 * 0.12.0 made notes without the ids, they are known by their name. On a copy of a table the map has a
 * new id, and the one in the note leads nowhere.
 */
export function noteOf(ctx, id, map, poi) {
  const own = o => o.data?.ext?.[ctx.plugin.id];
  return ctx.objects.all().find(o => own(o)?.map === id && own(o).place === poi.id)
    ?? ctx.objects.all().find(o => own(o)?.place === poi.id && !ctx.objects.get(own(o).map))
    ?? ctx.objects.all({ kind: "gminfo:gminfo" }).find(o => !own(o) && o.name === title(map, poi));
}

/** Puts a GM info on a place. Players never receive those. */
export async function makeNote(ctx, { overlay, map: { map } }, { poi, boxes }) {
  const o = ctx.objects.get(overlay.object.id) ?? overlay.object, b = boxes[0], turn = o.rotation * Math.PI / 180;
  const x = (b.x + b.width / 2 - .5) * o.width, y = (b.y + b.height / 2 - .5) * o.height;
  const text = [map.word(poi.text)];
  if (/^https?:\/\//.test(poi.link || "")) text.push(`[${ctx.plugin.t("more")}](${poi.link.replace(/[()\s]/g, c => "%" + c.charCodeAt(0).toString(16))})`);
  // Only the game master receives the ids (dataPolicies in the manifest), since they can tell the name.
  await ctx.objects.create("gminfo:gminfo", {
    name: title(map, poi),
    x: o.x + o.width / 2 + x * Math.cos(turn) - y * Math.sin(turn) - PIN / 2,
    y: o.y + o.height / 2 + x * Math.sin(turn) + y * Math.cos(turn) - PIN / 2,
    data: { text: text.filter(Boolean).join("\n\n"), ext: { [ctx.plugin.id]: { map: overlay.object.id, place: poi.id } } }
  });
}

/**
 * The grid that measures the distances of the map, with a round number of metres per cell and cells
 * close to 64 px. Null if Taflor cannot do that: it knows metres and feet, and at most 1000 per cell.
 */
export function distances(object, tiles) {
  const metres = { m: 1, km: 1000 }[tiles.unit];
  if (!object?.data.grid || !metres) return null;  // only a battlemap has a grid
  const per = tiles.width * metres / object.width, off = a => Math.abs(Math.log(a / per / 64));
  const amount = [1, 10, 100, 1000].flatMap(n => [n, 2 * n, 5 * n]).filter(a => a <= 1000).reduce((a, b) => off(b) < off(a) ? b : a);
  const size = Math.round(amount / per * 100) / 100;
  return size < 8 ? null : { ...object.data.grid, size, offsetX: 0, offsetY: 0, unit: "m", amount };
}
