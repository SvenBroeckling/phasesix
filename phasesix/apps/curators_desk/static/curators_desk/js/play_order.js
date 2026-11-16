/*
 * The "Play order" modal of the curators desk (curators_desk/fragments/play_order.html).
 *
 * Two lists: the masters with a place in the suggested play order ([data-play-order-list="ordered"]) and those
 * without. A master moves by dragging its handle (mouse, pen and touch through pointer events; with a mouse the
 * whole row drags) or with its buttons (up, down, out of the order, into the order), so the keyboard reaches every
 * move. After each move the places are numbered again, only the inputs of the ordered list stay enabled (they are
 * what the form sends) and a polite live region tells screen readers where the master went.
 *
 * A root with data-play-order-autosave (the world page's "Sort chronicles" sidebar) has no Save button: it posts
 * the order after every move, one request at a time, and shows "Saving…"/"Saved" or the error in
 * [data-play-order-save-status]. Once it saved, closing the sidebar reloads the page, so the chronicles section
 * shows the new order.
 *
 * Event delegation on document, as the modal content arrives after the page has loaded.
 */
(function () {
    "use strict";

    const ROOT = "[data-play-order]";
    const ITEM = "[data-play-order-item]";
    const LIST = "[data-play-order-list]";
    const EDGE = 48; // px from the scroll container's edge where dragging scrolls it
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

    const orderedList = (root) => root.querySelector('[data-play-order-list="ordered"]');
    const unorderedList = (root) => root.querySelector('[data-play-order-list="unordered"]');
    const isOrdered = (item) => item.parentElement.dataset.playOrderList === "ordered";

    function format(template, values) {
        return template.replace(/%\((\w+)\)s/g, (match, key) => (key in values ? values[key] : match));
    }

    /* Places, inputs, buttons and empty hints after a change. */
    function refresh(root) {
        for (const list of root.querySelectorAll(LIST)) {
            const ordered = list.dataset.playOrderList === "ordered";
            const items = [...list.querySelectorAll(":scope > " + ITEM)];
            items.forEach((item, index) => {
                item.querySelector("input[name='plot']").disabled = !ordered;
                item.querySelector("[data-play-order-place]").textContent = ordered ? "№ " + (index + 1) : "";
                const show = {
                    up: ordered && index > 0,
                    down: ordered && index < items.length - 1,
                    out: ordered,
                    in: !ordered,
                };
                for (const button of item.querySelectorAll("[data-play-order-move]")) {
                    button.hidden = !show[button.dataset.playOrderMove];
                }
            });
            const empty = root.querySelector(`[data-play-order-empty="${list.dataset.playOrderList}"]`);
            if (empty) empty.hidden = items.length > 0;
        }
    }

    function announce(root, item) {
        const status = root.querySelector("[data-play-order-status]");
        if (!status) return;
        const name = item.dataset.playOrderName;
        if (isOrdered(item)) {
            const items = [...item.parentElement.children];
            status.textContent = format(root.dataset.playOrderMovedLabel, {
                name,
                place: items.indexOf(item) + 1,
                count: items.length,
            });
        } else {
            status.textContent = format(root.dataset.playOrderRemovedLabel, { name });
        }
    }

    /* Autosave */

    const saving = new WeakMap(); // root -> {running, again}
    let savedSinceOpen = false;
    let lastSave = Promise.resolve();

    function setSaveStatus(root, text, isError = false) {
        const status = root.querySelector("[data-play-order-save-status]");
        if (!status) return;
        status.textContent = text;
        status.classList.toggle("is-error", isError);
    }

    async function save(root) {
        const state = saving.get(root) || { running: false, again: false };
        saving.set(root, state);
        if (state.running) {
            state.again = true;
            return;
        }
        state.running = true;
        setSaveStatus(root, root.dataset.playOrderSavingLabel);
        try {
            do {
                state.again = false;
                const response = await fetch(root.action, {
                    method: "POST",
                    body: new FormData(root),
                    mode: "same-origin",
                    headers: { "X-Requested-With": "XMLHttpRequest" },
                });
                // An expired session answers with the login page (a followed redirect), not the JSON reply.
                const reply = response.ok && !response.redirected ? await response.json().catch(() => null) : null;
                if (reply?.status !== "ok") throw new Error(String(response.status));
            } while (state.again);
            savedSinceOpen = true;
            setSaveStatus(root, root.dataset.playOrderSavedLabel);
        } catch (error) {
            setSaveStatus(root, root.dataset.playOrderErrorLabel, true);
        } finally {
            state.running = false;
        }
    }

    function changed(root) {
        if (!("playOrderAutosave" in root.dataset)) return;
        const running = save(root);
        lastSave = lastSave.then(() => running);
    }

    // Closed after a save: reload once the last save is through, for the new order of the chronicles.
    document.addEventListener("hidden.bs.offcanvas", (event) => {
        if (event.target.id !== "sidebar-right") return;
        lastSave.then(() => {
            if (savedSinceOpen) window.location.reload();
        });
    });

    /* Slide the rows that change position (FLIP): measure, change the DOM, then animate from the old spot. */
    function animateLayout(root, change, skip) {
        if (reducedMotion.matches) {
            change();
            return;
        }
        const items = [...root.querySelectorAll(ITEM)].filter((item) => item !== skip);
        const before = new Map(items.map((item) => [item, item.getBoundingClientRect().top]));
        change();
        for (const item of items) {
            const delta = before.get(item) - item.getBoundingClientRect().top;
            if (!delta) continue;
            item.animate([{ transform: `translateY(${delta}px)` }, { transform: "translateY(0)" }], {
                duration: 160,
                easing: "ease-out",
            });
        }
    }

    function focusAfterMove(item, direction) {
        // Keep focus on the same kind of button; fall back to whichever move is still shown.
        const preferred = {
            up: ["up", "down", "out"],
            down: ["down", "up", "out"],
            out: ["in"],
            in: ["out", "up"],
        }[direction];
        for (const name of preferred) {
            const button = item.querySelector(`[data-play-order-move="${name}"]`);
            if (button && !button.hidden) {
                button.focus();
                return;
            }
        }
    }

    function move(root, item, direction) {
        animateLayout(root, () => {
            if (direction === "up" && item.previousElementSibling) {
                item.parentElement.insertBefore(item, item.previousElementSibling);
            } else if (direction === "down" && item.nextElementSibling) {
                item.parentElement.insertBefore(item.nextElementSibling, item);
            } else if (direction === "out") {
                unorderedList(root).prepend(item);
            } else if (direction === "in") {
                orderedList(root).append(item);
            }
            refresh(root);
        });
        focusAfterMove(item, direction);
        item.scrollIntoView({ block: "nearest" });
        announce(root, item);
        changed(root);
    }

    document.addEventListener("click", (event) => {
        const button = event.target.closest("[data-play-order-move]");
        const root = button?.closest(ROOT);
        if (!root) return;
        event.preventDefault();
        move(root, button.closest(ITEM), button.dataset.playOrderMove);
    });

    /* Dragging */

    let drag = null;

    function scrollContainer(element) {
        for (let node = element.parentElement; node; node = node.parentElement) {
            const style = getComputedStyle(node);
            if (/(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight) return node;
        }
        return document.scrollingElement;
    }

    /* The list under the pointer and the row the dragged one goes before (null: at the end). */
    function dropTarget(root, y) {
        const lists = [...root.querySelectorAll(LIST)];
        let list = lists.find((candidate) => {
            const rect = candidate.getBoundingClientRect();
            return y >= rect.top && y <= rect.bottom;
        });
        if (!list) {
            // Between or beyond the lists: the nearest one.
            list = lists.reduce((best, candidate) => {
                const rect = candidate.getBoundingClientRect();
                const distance = Math.min(Math.abs(y - rect.top), Math.abs(y - rect.bottom));
                return !best || distance < best.distance ? { list: candidate, distance } : best;
            }, null).list;
        }
        const before = [...list.querySelectorAll(":scope > " + ITEM)].find((item) => {
            if (item === drag.item) return false;
            const rect = item.getBoundingClientRect();
            return y < rect.top + rect.height / 2;
        });
        return { list, before: before || null };
    }

    function place() {
        const { item, root, pointerY, grabOffset } = drag;
        const target = dropTarget(root, pointerY);
        const current = { list: item.parentElement, before: item.nextElementSibling };
        if (target.list !== current.list || target.before !== current.before) {
            animateLayout(
                root,
                () => {
                    target.list.insertBefore(item, target.before);
                    refresh(root);
                },
                item,
            );
        }
        // Keep the lifted row under the pointer wherever the DOM put it.
        item.style.transform = "";
        const natural = item.getBoundingClientRect().top;
        item.style.transform = `translateY(${pointerY - grabOffset - natural}px)`;
    }

    function autoScroll() {
        if (!drag) return;
        const container = drag.scroller;
        const bounds =
            container === document.scrollingElement
                ? { top: 0, bottom: window.innerHeight }
                : container.getBoundingClientRect();
        let step = 0;
        if (drag.pointerY < bounds.top + EDGE) step = -Math.ceil((bounds.top + EDGE - drag.pointerY) / 4);
        else if (drag.pointerY > bounds.bottom - EDGE) step = Math.ceil((drag.pointerY - bounds.bottom + EDGE) / 4);
        if (step) {
            container.scrollTop += step;
            place();
        }
        drag.frame = requestAnimationFrame(autoScroll);
    }

    function endDrag(commit) {
        if (!drag) return;
        const { item, root, handle, pointerId, origin } = drag;
        cancelAnimationFrame(drag.frame);
        if (handle.hasPointerCapture(pointerId)) handle.releasePointerCapture(pointerId);
        drag = null;
        if (!commit) {
            origin.list.insertBefore(item, origin.before);
            refresh(root);
        }
        item.style.transform = "";
        item.classList.remove("is-dragging");
        root.classList.remove("is-sorting");
        if (commit && (item.parentElement !== origin.list || item.nextElementSibling !== origin.before)) {
            announce(root, item);
            changed(root);
        }
    }

    document.addEventListener("pointerdown", (event) => {
        if (drag || event.button !== 0) return;
        const item = event.target.closest(ITEM);
        const root = item?.closest(ROOT);
        if (!root) return;
        const onHandle = event.target.closest("[data-play-order-handle]");
        // Touch and pen drag by the handle only, so the list still scrolls under a finger.
        if (!onHandle && (event.pointerType !== "mouse" || event.target.closest("button, a, input"))) return;
        event.preventDefault();
        const handle = onHandle || item;
        handle.setPointerCapture(event.pointerId);
        drag = {
            item,
            root,
            handle,
            pointerId: event.pointerId,
            pointerY: event.clientY,
            grabOffset: event.clientY - item.getBoundingClientRect().top,
            origin: { list: item.parentElement, before: item.nextElementSibling },
            scroller: scrollContainer(item),
            frame: 0,
        };
        item.classList.add("is-dragging");
        root.classList.add("is-sorting");
        drag.frame = requestAnimationFrame(autoScroll);
    });

    document.addEventListener("pointermove", (event) => {
        if (!drag || event.pointerId !== drag.pointerId) return;
        drag.pointerY = event.clientY;
        place();
    });

    document.addEventListener("pointerup", (event) => {
        if (drag && event.pointerId === drag.pointerId) endDrag(true);
    });

    document.addEventListener("pointercancel", (event) => {
        if (drag && event.pointerId === drag.pointerId) endDrag(false);
    });

    document.addEventListener(
        "keydown",
        (event) => {
            if (drag && event.key === "Escape") {
                // Put the row back instead of closing the modal.
                event.preventDefault();
                event.stopPropagation();
                endDrag(false);
            }
        },
        true,
    );

    // Fetched modal content is processed by htmx: set up each form as it arrives.
    document.addEventListener("htmx:load", (event) => {
        const roots = event.target.matches?.(ROOT) ? [event.target] : event.target.querySelectorAll?.(ROOT) || [];
        roots.forEach(refresh);
    });
})();
