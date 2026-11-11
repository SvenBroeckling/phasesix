// @ts-check
/**
 * Loaded by the pages the table embeds in its character panel (`table:character_panel`,
 * `table:foe_panel`). Keys pressed in the iframe never reach the table's window, so Escape is
 * forwarded to the parent table (same origin only), which closes its topmost layer: the
 * showcase, else the panel. Escape that the page uses itself (an open modal, dropdown or
 * offcanvas) is not forwarded. A refused action that sends a reason (`{"error": ...}`) is
 * forwarded too, and the table shows it as a toast.
 */
(() => {
  if (window.parent === window) return;
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    if (document.querySelector(".modal.show, .offcanvas.show, .dropdown-menu.show")) return;
    window.parent.postMessage({ type: "table-panel-key", key: "Escape" }, window.location.origin);
  });
  // A refused action (action_trigger.js) that explains itself shows as a toast on the table.
  document.addEventListener("action-trigger:error", (event) => {
    const message = /** @type {CustomEvent} */ (event).detail?.data?.error;
    if (typeof message !== "string" || !message) return;
    window.parent.postMessage({ type: "table-panel-notice", message }, window.location.origin);
  });
})();
