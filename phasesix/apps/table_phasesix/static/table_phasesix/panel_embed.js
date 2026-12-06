// @ts-check
/**
 * Loaded by the sheet and panel pages the table frames (`table:character_panel`, `table:foe_panel`,
 * `table:pet_panel`, `table:vehicle_panel`; the page config's `host.sheets`). It talks to the table
 * in two dialects:
 *
 * - Sheet protocol v1 (Taflor SPEC §7.14): once the table sends `hello` (`{proto: "taflor-sheet",
 *   v: 1, type: "hello", ref, ...}`), the page answers `ready {v: 1, caps: ["refresh"]}` and from
 *   then on sends `key`, `notice` and `portrait` in that envelope, to the origin of the `hello`.
 * - Until then, and with a table that never says `hello` (Taflor 0.6.0's `CharacterPanel.js`), the
 *   same-origin messages that protocol replaces: `table-panel-key`, `table-panel-notice`,
 *   `table-panel-portrait` and, from the table, `table-panel-refresh`.
 *
 * What it forwards:
 *
 * - Escape: keys pressed in the iframe never reach the table's window, so Escape goes to the table,
 *   which closes its topmost layer. Escape the page uses itself (an open modal, dropdown or
 *   offcanvas) is not forwarded.
 * - A refused action that explains itself (`{"error": ...}`, action_trigger.js) shows as a toast
 *   on the table.
 * - A write refused by the CSRF check (`csrf.failed`, or a 403 without a reason: Django's own
 *   failure page) means the page's token is stale (a login or logout in another tab). The table
 *   says so, and the page reloads itself for a new token.
 * - The portrait button (`[data-panel-portrait]`) asks the table to show the portrait large: the
 *   table opens it in its private portrait viewer, a page with the panel in its sidebar opens
 *   `modal` (the button's `data-modal-*`) in its site modal (sidebar_right.js). Opened on its own,
 *   the panel page shows the modal itself (`data-modal-url`, modals.js).
 *
 * The table asks the page to reload its health card (`refresh`, `table-panel-refresh`) when the
 * token's health or protection changed elsewhere: every `[data-panel-refresh]` element's event is
 * sent on the document, as Damage and Heal send it after a click (`panels/_panel_vitals.html`).
 *
 * Sheet rolls don't go through `roll.request` yet: the roll buttons roll over the campaign's own
 * socket (campaign_socket.js), whose rolls reach every table of the campaign (SPEC §7.14, "A
 * host's existing sheets keep rolling over their own socket").
 */
(() => {
  if (window.parent === window) return;
  const PROTO = "taflor-sheet";
  const CSRF_FAILED = "csrf.failed";
  const NOTICE_MAX = 300;
  /** The table's origin and the frame's ref once the table said `hello` (protocol v1). */
  let sheet = /** @type {{origin: string, ref: any} | null} */ (null);

  /**
   * Send a message to the table: in protocol v1 once it said `hello`, else the legacy message.
   * @param {string} type  the v1 type
   * @param {Record<string, unknown>} payload
   * @param {Record<string, unknown>} legacy  the same-origin message of Taflor 0.6.0
   */
  function send(type, payload, legacy) {
    if (sheet) {
      window.parent.postMessage({ proto: PROTO, v: 1, type, ...payload }, sheet.origin);
    } else {
      window.parent.postMessage(legacy, window.location.origin);
    }
  }

  /** @param {string} message */
  function notice(message) {
    const text = message.slice(0, NOTICE_MAX);
    send("notice", { message: text }, { type: "table-panel-notice", message: text });
  }

  /** Reload the health cards: the table says the token changed elsewhere. */
  function refresh() {
    for (const card of document.querySelectorAll("[data-panel-refresh]")) {
      const name = /** @type {HTMLElement} */ (card).dataset.panelRefresh;
      if (name) document.dispatchEvent(new Event(name));
    }
  }

  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    if (document.querySelector(".modal.show, .offcanvas.show, .dropdown-menu.show")) return;
    send("key", { key: "Escape" }, { type: "table-panel-key", key: "Escape" });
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
      const name = data.portraitName || "";
      const imageUrl = data.portraitImage || "";
      send(
        "portrait",
        // The frame's own ref: the table refuses any other.
        { actorRef: sheet?.ref, name, imageUrl: new URL(imageUrl, window.location.href).href },
        {
          type: "table-panel-portrait",
          characterId: Number(data.characterId),
          name,
          imageUrl,
          modal: { modalUrl: data.modalUrl, modalTitle: data.modalTitle, modalSizeClass: data.modalSizeClass },
        },
      );
    },
    true,
  );

  window.addEventListener("message", (event) => {
    if (event.source !== window.parent) return;
    const data = event.data;
    if (data?.proto === PROTO) {
      if (data.v !== 1) return;
      if (data.type === "hello" && !sheet) {
        const versions = Array.isArray(data.versions) ? data.versions : [];
        if (!versions.includes(1)) return;
        sheet = { origin: event.origin, ref: data.ref ?? null };
        window.parent.postMessage({ proto: PROTO, v: 1, type: "ready", caps: ["refresh"] }, sheet.origin);
        return;
      }
      if (!sheet || event.origin !== sheet.origin) return;
      if (data.type === "refresh") refresh();
      return;
    }
    if (event.origin === window.location.origin && data?.type === "table-panel-refresh") refresh();
  });

  document.addEventListener("action-trigger:error", (event) => {
    const detail = /** @type {CustomEvent} */ (event).detail || {};
    const answer = detail.data;
    const message = typeof answer?.error === "string" ? answer.error : "";
    if (answer?.code === CSRF_FAILED || (detail.status === 403 && !message)) {
      notice(document.body.dataset.panelStaleText || message || "");
      window.location.reload();
      return;
    }
    if (message) notice(message);
  });
})();
