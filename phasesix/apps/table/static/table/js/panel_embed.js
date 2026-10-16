// @ts-check
/**
 * Loaded by the pages the table embeds in its character panel (`table:character_panel`,
 * `table:foe_panel`). Keys pressed in the iframe never reach the table's window, so Escape is
 * forwarded to the parent table (same origin only), which closes its topmost layer: the
 * showcase, else the panel. Escape that the page uses itself (an open modal, dropdown or
 * offcanvas) is not forwarded.
 */
(() => {
  if (window.parent === window) return;
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    if (document.querySelector(".modal.show, .offcanvas.show, .dropdown-menu.show")) return;
    window.parent.postMessage({ type: "table-panel-key", key: "Escape" }, window.location.origin);
  });
})();
