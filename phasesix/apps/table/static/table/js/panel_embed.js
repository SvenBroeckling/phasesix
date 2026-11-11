// @ts-check
/**
 * Loaded by the pages the table embeds in its character panel (`table:character_panel`,
 * `table:foe_panel`). Keys pressed in the iframe never reach the table's window, so Escape is
 * forwarded to the parent table (same origin only), which closes its topmost layer: the
 * showcase, else the panel. Escape that the page uses itself (an open modal, dropdown or
 * offcanvas) is not forwarded. A refused action that sends a reason (`{"error": ...}`) is
 * forwarded too, and the table shows it as a toast.
 *
 * The portrait button (`[data-panel-portrait]`) asks the host to show the portrait large: the
 * table opens it in its private portrait viewer (`name`, `imageUrl`), a page with the panel in
 * its sidebar opens `modal` (the button's `data-modal-*`) in its site modal (sidebar_right.js).
 * Opened on its own, the panel page shows the modal itself (`data-modal-url`, modals.js).
 */
(() => {
  if (window.parent === window) return;
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    if (document.querySelector(".modal.show, .offcanvas.show, .dropdown-menu.show")) return;
    window.parent.postMessage({ type: "table-panel-key", key: "Escape" }, window.location.origin);
  });
  // Capturing, so the page's own modal (modals.js listens for data-modal-url) stays shut.
  document.addEventListener(
    "click",
    (event) => {
      const target = /** @type {Element | null} */ (event.target);
      const button = target?.closest?.("[data-panel-portrait]");
      if (!(button instanceof HTMLElement)) return;
      event.preventDefault();
      event.stopPropagation();
      const data = button.dataset;
      window.parent.postMessage(
        {
          type: "table-panel-portrait",
          characterId: Number(data.characterId),
          name: data.portraitName || "",
          imageUrl: data.portraitImage || "",
          modal: { modalUrl: data.modalUrl, modalTitle: data.modalTitle, modalSizeClass: data.modalSizeClass },
        },
        window.location.origin,
      );
    },
    true,
  );
  // A refused action (action_trigger.js) that explains itself shows as a toast on the table.
  document.addEventListener("action-trigger:error", (event) => {
    const message = /** @type {CustomEvent} */ (event).detail?.data?.error;
    if (typeof message !== "string" || !message) return;
    window.parent.postMessage({ type: "table-panel-notice", message }, window.location.origin);
  });
})();
