import { dispatch, sameOriginUrl } from "./common.js";

// How long an iframe in the sidebar may take (load and fonts) before it is shown anyway.
const FRAME_REVEAL_TIMEOUT = 8000;

class SidebarRight {
    constructor() {
        this.sidebarElement = document.getElementById("sidebar-right");
        this.offcanvas = new bootstrap.Offcanvas(this.sidebarElement);
        this.mostRecentUrl = undefined;
        this.iframe = undefined;
        // Counts the fetches, so only the answer to the latest one fills the sidebar.
        this.request = 0;
        this.sizeClass = undefined;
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

    setupGlobalListeners() {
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
                if (request === this.request) this.body = text;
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
