// A map in a large window: the page that Kanuba writes for websites, in a frame of its own
export function createWindow({ t, assetUrl, onerror }) {
  let shown = null, page = null;

  function close() {
    shown?.dialog.remove();
    shown?.before?.focus?.();
    shown = null;
  }

  async function open({ file, name, gm, locked, lang, place, layers, hidden, state }) {
    page ??= fetch(assetUrl("viewer/page.txt")).then(r => { if (!r.ok) throw new Error("http-" + r.status); return r.text(); });
    const text = await page.catch(e => { page = null; throw e; });
    close();

    const make = (kind, parent, more) => { const e = Object.assign(document.createElement(kind), more); parent?.append(e); return e; };
    const dialog = make("dialog", null, { className: "p-kanuba-window" });
    const head = make("header", dialog);
    make("h2", head, { textContent: name || t("window") });
    make("button", head, { type: "button", textContent: "×", onclick: close }).setAttribute("aria-label", t("close"));
    const frame = make("iframe", dialog, { title: t("window") });

    const ask = new URLSearchParams({ map: file, lang });
    for (const g of gm) ask.append("gm", g);
    if (locked) ask.set("locked", "1");
    if (place) ask.set("place", place);
    if (state) ask.set("state", state);
    ask.set("hidden", JSON.stringify(hidden));
    ask.set("layers", JSON.stringify(layers));  // what this user has switched on or off
    frame.dataset.ask = ask;
    frame.addEventListener("kanuba-failed", e => { close(); onerror(e.detail); });
    frame.onload = () => {
      // Keys pressed in the frame do not reach the dialog. A search or an open place comes first.
      const w = frame.contentWindow;
      w.addEventListener("keydown", e => {
        if (e.key === "Escape" && !w.document.activeElement?.value && !w.document.querySelector(".leaflet-popup")) close();
      }, true);
    };
    const part = name => new URL(assetUrl("viewer/" + name), location.href).href.replace(/&/g, "&amp;");
    frame.srcdoc = text.replace(/ (src|href)="([\w.-]+)"/g, (_, key, name) => ` ${key}="${part(name)}"`);

    shown = { dialog, before: document.activeElement };
    dialog.addEventListener("cancel", e => { e.preventDefault(); close(); });
    document.body.append(dialog);
    dialog.showModal();
  }

  return { open, close, get isOpen() { return !!shown; } };
}
