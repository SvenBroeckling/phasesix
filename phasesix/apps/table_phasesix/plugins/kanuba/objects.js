// What the plugin writes to the table when the game master asks for it: notes and the grid
const PIN = 32;  // the size of a GM info in px of the table

const title = (map, poi) => (map.word(poi.name) || poi.id).slice(0, 100);

/** The note about a place, known by its name: Taflor 1.11 refuses data of a plugin in a GM info. */
export const noteOf = (ctx, map, poi) => ctx.objects.all({ kind: "gminfo:gminfo" }).find(o => o.name === title(map, poi));

/** Puts a GM info on a place. Players never receive those. */
export async function makeNote(ctx, { overlay, map: { map } }, { poi, boxes }) {
  const o = ctx.objects.get(overlay.object.id) ?? overlay.object, b = boxes[0], turn = o.rotation * Math.PI / 180;
  const x = (b.x + b.width / 2 - .5) * o.width, y = (b.y + b.height / 2 - .5) * o.height;
  const text = [map.word(poi.text)];
  if (/^https?:\/\//.test(poi.link || "")) text.push(`[${ctx.plugin.t("more")}](${poi.link.replace(/[()\s]/g, c => "%" + c.charCodeAt(0).toString(16))})`);
  await ctx.objects.create("gminfo:gminfo", {
    name: title(map, poi),
    x: o.x + o.width / 2 + x * Math.cos(turn) - y * Math.sin(turn) - PIN / 2,
    y: o.y + o.height / 2 + x * Math.sin(turn) + y * Math.cos(turn) - PIN / 2,
    data: { text: text.filter(Boolean).join("\n\n") }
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
