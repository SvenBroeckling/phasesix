import { dispatch, sameOriginUrl } from "./common.js";

// How long an iframe in the sidebar may take (load and fonts) before it is shown anyway.
const FRAME_REVEAL_TIMEOUT = 8000;
// How long after a press its refresh may come and still give the pressed control the focus back.
const PRESSED_FOCUS_TIMEOUT = 10000;
// The history state of a level the sidebar pushed (the browser's back button goes back one level).
const HISTORY_KEY = "sidebarRightDepth";

/* The sidebar is a stack: a trigger inside the open sidebar (a skill in the character panel)
   pushes the current sidebar and shows its own on top; the header's back button, the browser's
   back button and `sidebar-right-hide` go back one level. Each level is a `.sidebar-right-level`
   in the body: a parent stays in the page, hidden and inert, so it keeps what was opened in it,
   its htmx refreshes (`refresh-character-*` from a roll in the child) still reach it, and back
   shows it at once with its scroll and focus. Closing (✕, Escape, the backdrop) or a trigger
   outside the sidebar ends the whole stack. Each pushed level is one browser history entry. */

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
        // The parents of the shown sidebar, innermost last (`#snapshot`).
        this.stack = [];
        // History entries the stack pushed and a pending history.go() that unwinds them.
        this.unwinding = false;
        this.setupGlobalListeners();
        this.#setupStack();
    }

    get bodyElement() {
        return this.sidebarElement.querySelector(".offcanvas-body");
    }

    /* The shown level: the content of the sidebar on top (created when there is none). */
    get levelElement() {
        const levels = this.bodyElement.querySelectorAll(":scope > .sidebar-right-level");
        let level = levels[levels.length - 1];
        if (!level) {
            level = document.createElement("div");
            // A form in it renders its answer into its own level (fetch_form.js: the closest container).
            level.className = "sidebar-right-level fetch-form-container";
            this.bodyElement.replaceChildren(level);
        }
        return level;
    }

    get title() {
        return this.sidebarElement.querySelector(".offcanvas-title").innerHTML;
    }

    set title(title) {
        this.sidebarElement.querySelector(".offcanvas-title").innerHTML = title;
    }

    get body() {
        return this.levelElement.innerHTML;
    }

    set body(body) {
        const element = this.levelElement;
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
    #revealFramesWhenReady(level) {
        const element = this.bodyElement;
        const frames = [...level.querySelectorAll("iframe")];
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
       The table's panels do the same (table_phasesix/panel_focus.js). */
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

    get backButton() {
        return this.sidebarElement.querySelector("[data-sidebar-right-back]");
    }

    /* What a level needs to come back: its trigger's data and where the reader was. */
    #snapshot(trigger) {
        return {
            url: this.mostRecentUrl,
            iframe: this.iframe,
            title: this.title,
            sizeClass: this.sizeClass,
            refreshAfter: this.refreshAfter,
            eventAfter: this.eventAfter,
            eventShow: this.eventShow,
            scrollTop: this.bodyElement.scrollTop,
            // The control that opened the child, found again after the parent is fetched anew.
            triggerUrl: trigger?.dataset.sidebarRightUrl,
            triggerId: trigger?.id || "",
        };
    }

    #updateBackButton() {
        const button = this.backButton;
        if (!button) return;
        const parent = this.stack.at(-1);
        button.hidden = !parent;
        if (parent) {
            const label = (button.dataset.labelTemplate || "__TITLE__").replace("__TITLE__", this.#plainTitle(parent.title));
            button.setAttribute("aria-label", label);
            button.title = label;
        }
    }

    #plainTitle(html) {
        const span = document.createElement("span");
        span.innerHTML = html || "";
        return span.textContent.trim();
    }

    /* Show a trigger's sidebar on top of the current one. */
    push(trigger) {
        this.stack.push(this.#snapshot(trigger));
        history.pushState({ [HISTORY_KEY]: this.stack.length }, "");
        const parent = this.levelElement;
        parent.hidden = true;
        parent.inert = true;
        // The pressed control is hidden with its level: the focus goes to the sidebar (its title
        // names the child), where Escape and Tab keep working.
        this.sidebarElement.focus({ preventScroll: true });
        const level = document.createElement("div");
        level.className = "sidebar-right-level fetch-form-container";
        this.bodyElement.append(level);
        this.bodyElement.scrollTop = 0;
        this.fillSidebarFromDataSet(trigger.dataset);
        this.#updateBackButton();
    }

    /* Back one level (the history entry of this level goes too). */
    back() {
        if (!this.stack.length) return;
        history.back(); // popstate pops the level (#popLevel)
    }

    #popLevel() {
        const parent = this.stack.pop();
        if (!parent) return;
        // An answer still on its way for the child is dropped with it.
        this.request += 1;
        this.levelElement.remove();
        const level = this.levelElement;
        level.hidden = false;
        level.inert = false;
        this.#setLoading(false);
        this.title = parent.title;
        this.sizeClassName = parent.sizeClass;
        this.mostRecentUrl = parent.url;
        this.iframe = parent.iframe;
        this.refreshAfter = parent.refreshAfter;
        this.eventAfter = parent.eventAfter;
        this.eventShow = parent.eventShow;
        this.#updateBackButton();
        this.#restoreLevel(parent);
    }

    /* End the stack: forget the parents and drop their history entries. */
    #endStack() {
        if (!this.stack.length) return;
        const depth = this.stack.length;
        this.stack = [];
        // Only the shown level stays; the parents go.
        const shown = this.levelElement;
        for (const level of this.bodyElement.querySelectorAll(":scope > .sidebar-right-level")) {
            if (level !== shown) level.remove();
        }
        this.#updateBackButton();
        this.unwinding = true;
        history.go(-depth);
    }

    #restoreLevel(parent) {
        const body = this.levelElement;
        this.bodyElement.scrollTop = parent.scrollTop || 0;
        let target = parent.triggerId ? document.getElementById(parent.triggerId) : null;
        if (!target && parent.triggerUrl) {
            target = [...body.querySelectorAll("[data-sidebar-right-url]")].find(
                (el) => el.dataset.sidebarRightUrl === parent.triggerUrl,
            );
        }
        if (target && body.contains(target)) target.focus({ preventScroll: true });
        else this.sidebarElement.focus({ preventScroll: true });
    }

    #setupStack() {
        this.backButton?.addEventListener("click", () => this.back());
        window.addEventListener("popstate", () => {
            if (this.unwinding) {
                this.unwinding = false;
                return;
            }
            if (this.stack.length) this.#popLevel();
        });
        // ✕, Escape or the backdrop: the whole stack closes.
        this.sidebarElement.addEventListener("hidden.bs.offcanvas", () => this.#endStack());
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
                e.preventDefault();
                // Opened from inside the shown sidebar: on top of it; from the page: a new stack.
                const inside = this.bodyElement.contains(sidebarTrigger)
                    && this.sidebarElement.classList.contains("show");
                if (inside) {
                    this.push(sidebarTrigger);
                } else {
                    this.#endStack();
                    this.fillSidebarFromDataSet(sidebarTrigger.dataset);
                }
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
            this.#endStack();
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
            // Stacked, an action that ends a sidebar (a roll, a save) goes back to its parent. A
            // modal opened from the sidebar (data-modal-event-show="sidebar-right-hide") closes
            // it all, as before: two focus traps (offcanvas and modal) must not stay open.
            // body.modal-open is set at once by Bootstrap's show(); .show only after the fade.
            const modalOpen = document.body.classList.contains("modal-open")
                || document.querySelector(".modal.show");
            if (this.stack.length && !modalOpen) {
                const eventAfter = this.eventAfter;
                this.back();
                dispatch(eventAfter);
                return;
            }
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
        if (!keepContent) {
            this.levelElement.replaceChildren();
            this.bodyElement.classList.remove("sidebar-right-frames-loading");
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
