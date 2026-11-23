import { dispatch, sameOriginUrl } from "./common.js";

// How long an iframe in the sidebar may take (load and fonts) before it is shown anyway.
const FRAME_REVEAL_TIMEOUT = 8000;
// How long after a press its refresh may come and still give the pressed control the focus back.
const PRESSED_FOCUS_TIMEOUT = 10000;

class SidebarRight {
    constructor() {
        this.sidebarElement = document.getElementById("sidebar-right");
        this.offcanvas = new bootstrap.Offcanvas(this.sidebarElement);
        this.mostRecentUrl = undefined;
        this.iframe = undefined;
        // Counts the fetches, so only the answer to the latest one fills the sidebar.
        this.request = 0;
        this.sizeClass = undefined;
        // The id of the last pressed `data-panel-keep-focus` control, for a refresh it causes,
        // and when it was pressed: a refresh much later was caused by something else.
        this.pressedId = null;
        this.pressedAt = 0;
        this.setupGlobalListeners();
    }

    get bodyElement() {
        return this.sidebarElement.querySelector(".offcanvas-body");
    }

    get title() {
        return this.sidebarElement.querySelector(".offcanvas-title").innerHTML;
    }

    set title(title) {
        this.sidebarElement.querySelector(".offcanvas-title").innerHTML = title;
    }

    get body() {
        return this.sidebarElement.querySelector(".offcanvas-body").innerHTML;
    }

    set body(body) {
        const element = this.bodyElement;
        element.innerHTML = body;
        htmx.process(element);
        this.#setLoading(false);
        this.#revealFramesWhenReady(element);
        dispatch(this.eventShow);
    }

    /* A width class for the sidebar (`data-sidebar-right-size-class`), set before the content
       arrives so the sidebar keeps its width while it loads; the previous one is removed. */
    set sizeClassName(value) {
        if (this.sizeClass) this.sidebarElement.classList.remove(this.sizeClass);
        this.sizeClass = value || undefined;
        if (this.sizeClass) this.sidebarElement.classList.add(this.sizeClass);
    }

    /* While loading, the body is busy: CSS dims old content and fades in a spinner only after a
       moment, so a fast answer never flashes it. */
    #setLoading(loading) {
        const element = this.bodyElement;
        element.classList.toggle("sidebar-right-loading", loading);
        if (loading) element.setAttribute("aria-busy", "true");
        else if (!element.classList.contains("sidebar-right-frames-loading")) element.removeAttribute("aria-busy");
    }

    /* Iframes in the new content (the GM's character sidebar embeds the character panel page)
       stay invisible until their page has loaded and its fonts are ready, so the page appears
       complete instead of blank first, then without its icons. */
    #revealFramesWhenReady(element) {
        const frames = [...element.querySelectorAll("iframe")];
        if (!frames.length) return;
        element.classList.add("sidebar-right-frames-loading");
        element.setAttribute("aria-busy", "true");
        let waiting = frames.length;
        for (const frame of frames) {
            frame.classList.add("sidebar-right-frame-pending");
            let done = false;
            const reveal = () => {
                if (done) return;
                done = true;
                frame.classList.remove("sidebar-right-frame-pending");
                waiting -= 1;
                if (waiting === 0 && element.contains(frame)) {
                    element.classList.remove("sidebar-right-frames-loading");
                    element.removeAttribute("aria-busy");
                }
            };
            frame.addEventListener("load", () => {
                let fonts;
                try {
                    fonts = frame.contentDocument?.fonts?.ready;
                } catch {
                    fonts = undefined; // another origin: its fonts can't be awaited
                }
                Promise.resolve(fonts).then(reveal, reveal);
            });
            frame.addEventListener("error", reveal);
            setTimeout(reveal, FRAME_REVEAL_TIMEOUT);
        }
    }

    /* A refresh replaces the control that caused it (a protection token spent from a companion's
       sidebar), and action_trigger.js disabled it meanwhile, which drops the focus to the page.
       A pressed control marked `data-panel-keep-focus` (with an id) gets the focus back from its
       replacement; if that one is gone or disabled now, the first enabled marked control does.
       The table's panels do the same (table/js/panel_focus.js). */
    #restoreFocus() {
        const id = this.pressedId;
        this.pressedId = null;
        if (!id || Date.now() - this.pressedAt > PRESSED_FOCUS_TIMEOUT) return;
        const active = document.activeElement;
        if (active && active !== document.body && !this.bodyElement.contains(active)) return;
        const enabled = (el) => el && !el.disabled;
        let target = document.getElementById(id);
        if (!enabled(target) || !this.bodyElement.contains(target)) {
            target = this.bodyElement.querySelector("[data-panel-keep-focus]:not(:disabled)");
        }
        target?.focus();
    }

    #showError(own) {
        const message = typeof own === "string" && own ? own : this.sidebarElement.dataset.actionErrorMessage || "";
        if (!message || typeof Toast === "undefined") return;
        // The toaster sets the message as HTML: escape it.
        const span = document.createElement("span");
        span.textContent = message;
        Toast.setPlacement(TOAST_PLACEMENT.BOTTOM_LEFT);
        Toast.create({
            title: this.sidebarElement.dataset.actionErrorTitle || "",
            message: span.innerHTML,
            status: TOAST_STATUS.DANGER,
            timeout: 8000,
        });
    }

    setupGlobalListeners() {
        this.sidebarElement.addEventListener(
            "click",
            (e) => {
                const control = e.target instanceof Element ? e.target.closest("[data-panel-keep-focus]") : null;
                if (control?.id) {
                    this.pressedId = control.id;
                    this.pressedAt = Date.now();
                }
            },
            true,
        );
        // A refused click refreshes nothing: forget it, so a later refresh leaves the focus alone.
        // A click in the sidebar may be refused because what it shows is stale (a companion's
        // protection spent at the table meanwhile): the sidebar reloads, and a toast says why,
        // with the view's {"error": "..."} or the sidebar's own text. On the campaign page
        // campaign_feedback.js shows the toast for triggers inside the page; this is the rest.
        document.addEventListener("action-trigger:error", (event) => {
            const trigger = event.detail?.trigger;
            if (trigger?.id === this.pressedId) this.pressedId = null;
            if (!(trigger instanceof Element) || !this.bodyElement.contains(trigger)) return;
            dispatch("sidebar-right-refresh");
            this.#showError(event.detail?.data?.error);
        });

        document.addEventListener("click", (e) => {
            let sidebarTrigger = e.target.closest("[data-sidebar-right-url]");
            // A link inside a trigger, such as a wiki link in a note card, is followed.
            let link = e.target.closest("a[href]");
            if (link && sidebarTrigger && link !== sidebarTrigger && sidebarTrigger.contains(link)) {
                return;
            }
            if (sidebarTrigger) {
                this.fillSidebarFromDataSet(sidebarTrigger.dataset);
                e.preventDefault();
                this.offcanvas.show();
            }
        });

        document.addEventListener("sidebar-right-show", (event) => {
            this.offcanvas.show();
        });

        document.addEventListener("sidebar-right-refresh", (event) => {
            // The current content stays (dimmed if it takes a moment) until the new one is there.
            this.#fetch({ keepContent: true });
        });

        document.addEventListener("sidebar-right-fetch-and-show", (event) => {
            this.fillSidebarFromDataSet(event.detail);
            this.offcanvas.show();
        });

        // A page embedded in the sidebar (the table's character panel, panel_embed.js) forwards
        // Escape, which never reaches this window from inside the iframe, and its portrait clicks.
        window.addEventListener("message", (event) => {
            if (event.origin !== window.location.origin) return;
            const frames = [...this.sidebarElement.querySelectorAll("iframe")];
            if (!frames.some((frame) => frame.contentWindow === event.source)) return;
            if (event.data?.type === "table-panel-key" && event.data.key === "Escape") {
                this.offcanvas.hide();
            }
            // Its portrait opens large in this page's site modal (a URL on this site only).
            const modal = event.data?.type === "table-panel-portrait" ? event.data.modal : null;
            const modalUrl = modal ? sameOriginUrl(modal.modalUrl) : null;
            if (modalUrl) {
                document.dispatchEvent(new CustomEvent("modal-fetch-and-show", {
                    detail: {
                        modalUrl,
                        modalTitle: String(modal.modalTitle || ""),
                        modalSizeClass: modal.modalSizeClass === "modal-xl" ? "modal-xl" : "modal-lg",
                    },
                }));
            }
        });

        document.addEventListener("sidebar-right-hide", (event) => {
            this.offcanvas.hide();
            if (this.refreshAfter) {
                window.location.reload();
            }
            dispatch(this.eventAfter);
        });
    }

    fillSidebarFromDataSet(dataset) {
        // New content: an answer still on its way for the previous trigger is dropped.
        this.request += 1;
        if (dataset.sidebarRightTitle !== undefined) {
            this.title = dataset.sidebarRightTitle;
        }
        if (dataset.sidebarRightBody) {
            this.body = dataset.sidebarRightBody;
        }
        this.sizeClassName = dataset.sidebarRightSizeClass;
        if (dataset.sidebarRightBodyFromId) {
            this.body = document.querySelector(
                dataset.sidebarRightBodyFromId,
            ).innerHTML;
        }
        if (dataset.sidebarRightUrl) {
            this.mostRecentUrl = dataset.sidebarRightUrl;
            this.iframe = dataset.sidebarRightIframe;
            this.#fetch();
        }
        this.refreshAfter = dataset.sidebarRightRefreshAfter;
        this.eventAfter = dataset.sidebarRightEventAfter;
        this.eventShow = dataset.sidebarRightEventShow;
    }

    /* Fetches the most recent url. The previous sidebar's content is removed at once, so it
       never shows under the new title, unless `keepContent` (a refresh of the same content). */
    #fetch({ keepContent = false } = {}) {
        const request = ++this.request;
        if (this.iframe !== undefined && this.iframe === "true") {
            this.body = `<iframe style="width: 100%; height: 100%" src="${this.mostRecentUrl}"></iframe>`;
            return;
        }
        const element = this.bodyElement;
        if (!keepContent) {
            element.replaceChildren();
            element.classList.remove("sidebar-right-frames-loading");
        }
        this.#setLoading(true);
        fetch(this.mostRecentUrl)
            .then((response) => response.text())
            .then((text) => {
                if (request !== this.request) return;
                this.body = text;
                if (keepContent) this.#restoreFocus();
            })
            .catch(() => {
                if (request === this.request) this.#setLoading(false);
            });
    }
}

window.addEventListener("DOMContentLoaded", (event) => {
    let sidebarRight = new SidebarRight();
    window.sidebarRight = sidebarRight;
});
