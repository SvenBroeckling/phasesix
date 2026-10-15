// @ts-check

/** @typedef {import("./types.js").SyncStatus} SyncStatus */

const STATUS_LABELS = {
  connecting: "Connecting…",
  open: "Connected",
  closed: "Connection lost – reconnecting…",
  offline: "Offline",
};
const TOAST_MS = 4000;

/**
 * The minimal chrome on top of the table: table name, connection status, zoom controls and
 * short notifications.
 */
export class Hud {
  /**
   * @param {HTMLElement} root
   * @param {{onZoomIn: () => void, onZoomOut: () => void, onFit: () => void}} actions
   */
  constructor(root, actions) {
    this.element = document.createElement("div");
    this.element.className = "table-hud";

    this.title = document.createElement("div");
    this.title.className = "table-hud__title";

    const bar = document.createElement("div");
    bar.className = "table-hud__bar";
    this.status = document.createElement("span");
    this.status.className = "table-hud__status";
    this.status.setAttribute("role", "status");
    this.zoom = document.createElement("button");
    this.zoom.type = "button";
    this.zoom.className = "table-hud__zoom";
    this.zoom.title = "Show everything (Home)";
    this.zoom.addEventListener("click", actions.onFit);
    bar.append(
      this.status,
      button("−", "Zoom out", actions.onZoomOut),
      this.zoom,
      button("+", "Zoom in", actions.onZoomIn),
    );

    this.toasts = document.createElement("div");
    this.toasts.className = "table-hud__toasts";
    this.toasts.setAttribute("aria-live", "polite");

    this.element.append(this.title, bar, this.toasts);
    root.append(this.element);
  }

  /** @param {string} name */
  setTitle(name) {
    this.title.textContent = name;
    this.title.hidden = !name;
  }

  /** @param {SyncStatus} status */
  setStatus(status) {
    this.status.dataset.status = status;
    this.status.textContent = STATUS_LABELS[status] || status;
  }

  /** @param {number} scale */
  setZoom(scale) {
    this.zoom.textContent = `${Math.round(scale * 100)}%`;
  }

  /**
   * @param {string} message
   * @param {"info" | "error"} [level]
   * @param {boolean} [sticky]  stays until the returned function is called
   * @returns {() => void} removes the toast
   */
  notify(message, level = "info", sticky = false) {
    const toast = document.createElement("div");
    toast.className = `table-toast table-toast--${level}`;
    toast.textContent = message;
    this.toasts.append(toast);
    const remove = () => toast.remove();
    if (!sticky) window.setTimeout(remove, TOAST_MS);
    return remove;
  }
}

/**
 * @param {string} label
 * @param {string} title
 * @param {() => void} onClick
 */
function button(label, title, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = label;
  element.title = title;
  element.setAttribute("aria-label", title);
  element.addEventListener("click", onClick);
  return element;
}
