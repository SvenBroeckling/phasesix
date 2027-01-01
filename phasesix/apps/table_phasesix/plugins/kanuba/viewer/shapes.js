// Realms and provinces come as shapes, one file per level. This draws them like Kanuba does.
"use strict";
globalThis.KanubaShapes = (() => {
function decode(d) {
  const points = t => { const o = new Float64Array(t.length); let x = 0, y = 0; for (let i = 0; i < t.length; i += 2) { o[i] = (x += t[i]) / 10; o[i + 1] = (y += t[i + 1]) / 10; } return o; };
  const outline = rings => { const p = new Path2D(); for (const r of rings) { for (let i = 0; i < r.length; i += 2) i ? p.lineTo(r[i], r[i + 1]) : p.moveTo(r[i], r[i + 1]); p.closePath(); } return p; };
  const box = (l, b = [1e9, 1e9, -1e9, -1e9]) => { for (let i = 0; i < l.length; i += 2) { b[0] = Math.min(b[0], l[i]); b[1] = Math.min(b[1], l[i + 1]); b[2] = Math.max(b[2], l[i]); b[3] = Math.max(b[3], l[i + 1]); } return b; };
  const s = { land: outline(d.land.map(points).concat(d.lakes.map(points))), glyphs: {}, overlays: d.overlays };
  for (const [id, n] of Object.entries(d.glyphs)) {
    const p = s.glyphs[id] = new Path2D();
    for (let i = 0; i < n.length;) {
      const op = n[i++], v = n.slice(i, i += [2, 2, 4, 6][op]);
      if (op === 0) { p.closePath(); p.moveTo(...v); } else if (op === 1) p.lineTo(...v); else if (op === 2) p.quadraticCurveTo(...v); else p.bezierCurveTo(...v);
    }
    p.closePath();
  }
  for (const o of Object.values(s.overlays)) {
    for (const a of o.areas) { a.rings = a.rings.map(points); a.path = outline(a.rings); a.box = [1e9, 1e9, -1e9, -1e9]; a.rings.forEach(r => box(r, a.box)); }
    for (const l of o.lines) l.parts = l.parts.map(points).map(p => ({ points: p, box: box(p) }));
  }
  s.places = d.places || [];
  return s;
}
const meets = (b, x, y, size, by) => b[0] < x + size + by && b[2] > x - by && b[1] < y + size + by && b[3] > y - by;
const paint = {
  // The colour is strongest at the border and fades inwards, made of strokes on top of each other.
  areas(c, s, o, x, y, size) {
    c.clip(s.land, "evenodd");
    const reach = o.band * 2.4, steps = 24, wanted = (d, fill) => o.strength * (fill + (1 - fill) * Math.exp(-1.5 * Math.pow(d / o.band, 1.4)));
    for (const a of o.areas) {
      if (!meets(a.box, x, y, size, 0)) continue;
      c.save();
      c.clip(a.path, "evenodd");
      const [k, n] = a.stripe ?? [], striped = k >= 0 && k < n;
      const fill = striped ? o.stripe_fill : o.fill;
      if (striped) {  // land of several realms, each has every nth stripe
        const w = 9 * Math.SQRT2, own = new Path2D();
        for (let i = Math.floor((x + y) / w / n) - 1; (i * n + k) * w < x + y + 2 * size; ++i) {
          const from = (i * n + k) * w;  // the stripe lies between x + y = from and from + w
          own.moveTo(from - y, y); own.lineTo(from + w - y, y); own.lineTo(from + w - y - size, y + size); own.lineTo(from - y - size, y + size); own.closePath();
        }
        c.clip(own);
      }
      c.fillStyle = c.strokeStyle = a.color;
      let so_far = o.strength * fill;
      c.globalAlpha = so_far;
      c.fillRect(x, y, size, size);
      // Only the stretches close to this tile
      const edge = new Path2D();
      for (const r of a.rings) for (let i = 0, on = false; i < r.length; i += 2) {
        const j = (i + 2) % r.length;
        if (Math.max(r[i], r[j]) < x - reach || Math.min(r[i], r[j]) > x + size + reach || Math.max(r[i + 1], r[j + 1]) < y - reach || Math.min(r[i + 1], r[j + 1]) > y + size + reach) { on = false; continue; }
        if (!on) edge.moveTo(r[i], r[i + 1]);
        edge.lineTo(r[j], r[j + 1]);
        on = true;
      }
      c.lineJoin = "round";
      for (let i = steps; i > 0; --i) {
        const now = wanted(reach * (i - .5) / steps, fill);
        c.globalAlpha = Math.max(0, 1 - (1 - now) / (1 - so_far));
        c.lineWidth = 2 * reach * i / steps;
        c.stroke(edge);
        so_far = now;
      }
      c.restore();
    }
  },
  lines(c, s, o, x, y, size) {
    c.clip(s.land, "evenodd");
    c.lineCap = c.lineJoin = "round";
    for (const l of o.lines) for (const p of l.parts) {
      if (!meets(p.box, x, y, size, 20)) continue;
      c.beginPath();
      for (let i = 0; i < p.points.length; i += 2) c.lineTo(p.points[i], p.points[i + 1]);
      if (l.casing_width > 0) { c.setLineDash([]); c.strokeStyle = l.casing; c.lineWidth = l.width + 2 * l.casing_width; c.stroke(); }
      c.setLineDash(l.dash); c.strokeStyle = l.color; c.lineWidth = l.width; c.stroke();
    }
  },
  names(c, s, o, x, y, size) {
    c.lineJoin = "round";
    for (const n of o.names) {
      if (!meets(n.box, x, y, size, 20)) continue;
      for (const halo of [true, false]) for (const [id, gx, gy, angle, em, color] of n.letters) {
        c.save();
        c.translate(gx, gy);
        c.rotate(angle);
        c.scale(em / 1000, em / 1000);
        if (halo) { c.strokeStyle = n.halo; c.lineWidth = 2 * n.halo_width * 1000 / em; c.stroke(s.glyphs[id]); }
        else { c.fillStyle = color; c.fill(s.glyphs[id]); }
        c.restore();
      }
    }
  }
};

// One tile of an overlay, painted into a canvas. `what` lists the parts: areas, lines or names.
function tile(canvas, shapes, of, what, tiles, z, x, y) {
  const size = tiles.tile_size, c = canvas.getContext("2d"), o = shapes.overlays[of], per = tiles.pixels_per_unit * 2 ** z;
  for (const part of what) {
    c.save();
    c.scale(canvas.width / size, canvas.height / size);
    c.translate(-x * size, -y * size);
    c.beginPath(); c.rect(0, 0, tiles.width * per, tiles.height * per); c.clip();  // nothing beyond the edge of the map
    paint[part](c, shapes, o, x * size, y * size, size);
    c.restore();
  }
}
// Whether a tile of an overlay holds anything
function holds(shapes, of, what, tiles, x, y) {
  const o = shapes.overlays[of], size = tiles.tile_size, at = [x * size, y * size, size];
  return what.some(part => part === "areas" ? o.areas.some(a => meets(a.box, ...at, 0))
    : part === "lines" ? o.lines.some(l => l.parts.some(p => meets(p.box, ...at, 20))) : o.names.some(n => meets(n.box, ...at, 20)));
}
return { decode, tile, holds };
})();
