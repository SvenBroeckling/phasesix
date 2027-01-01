// What a place is about, next to the place on the table
export function openCard({ poi, map, at, t, more, note, onclose }) {
  const box = document.createElement("section");
  const put = (kind, text, parent = box, rest = {}) => { const e = Object.assign(document.createElement(kind), rest); e.textContent = text; parent.append(e); return e; };
  const name = map.word(poi.name) || poi.id;
  box.className = "p-kanuba-card";
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-label", name);
  put("button", "×", box, { type: "button", className: "p-kanuba-close", onclick: () => close() }).setAttribute("aria-label", t("close"));
  put("h3", (poi.number ? poi.number + ". " : "") + name);
  const about = map.lang === map.tiles.lang && poi.category || map.word(poi.kind_name);
  if (about) put("small", about);
  if (map.word(poi.text)) put("p", map.word(poi.text));
  const row = put("footer", "");
  if (/^https?:\/\//.test(poi.link || "")) put("a", t("more"), row, { href: poi.link, target: "_blank", rel: "noopener" });
  put("button", t("window.open"), row, { type: "button", onclick: () => { close(); more(); } });
  if (note?.there) put("small", t("note.there"), row);
  else if (note) put("button", t("note"), row, { type: "button", onclick: () => { close(); note.make(); } });
  document.body.append(box);

  const w = box.offsetWidth, h = box.offsetHeight, fit = (v, most) => Math.min(Math.max(8, most - 8), Math.max(8, v));
  const above = at.top - h - 10;
  box.style.left = fit(at.left + at.width / 2 - w / 2, innerWidth - w) + "px";
  box.style.top = fit(above < 8 ? at.bottom + 10 : above, innerHeight - h) + "px";

  // The card does not follow the camera, so it goes away as soon as something else is touched.
  const stop = new AbortController(), options = { capture: true, signal: stop.signal };
  addEventListener("pointerdown", e => box.contains(e.target) || close(), options);
  addEventListener("wheel", e => box.contains(e.target) || close(), options);
  addEventListener("resize", () => close(), options);
  addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); close(); } }, options);
  function close() {
    if (stop.signal.aborted) return;
    stop.abort();
    box.remove();
    onclose?.();
  }
  return close;
}
