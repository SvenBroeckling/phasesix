/*
 * Ordering content warnings by dragging, on top of buttons that work without it.
 *
 * - The campaign widget's editor ([data-content-warnings-sortable], content_warnings/campaign/_editor_body.html):
 *   its up and down buttons are htmx forms. Dragging a row by its handle posts the new order to the list's URL
 *   (warnings/order) and swaps the editor body like the buttons do.
 * - The master plot's "Edit details" ([data-ordered-warnings], content_warnings/widgets/ordered_warnings.html):
 *   without JavaScript the position fields set the order. Here the buttons and the handles move the rows and write
 *   the position fields; a ticked topic of the catalogue joins the ordered list at its end.
 *
 * In both, the first three are marked: list cards show only those. A handle drags with mouse, pen and touch
 * (pointer events); with a mouse the whole row drags too. Escape puts a dragged row back, and a drag whose
 * release got lost ends where it is at the next pointer move. When the campaign's server refuses or cannot be reached, the rows go back
 * to their order before the drag and a message says so (a toast, and the editor's status line for screen readers).
 * Event delegation on document, since both lists arrive after the page has loaded (htmx, modal).
 */
(function () {
    "use strict";

    const ON_CARDS = 3;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

    function format(template, values) {
        return (template || "").replace(/%\((\w+)\)s/g, (match, key) => (key in values ? values[key] : match));
    }

    /* Slide the rows that change place (FLIP). */
    function animateLayout(list, change, skip) {
        if (reducedMotion.matches) {
            change();
            return;
        }
        const items = [...list.children].filter((item) => item !== skip);
        const before = new Map(items.map((item) => [item, item.getBoundingClientRect().top]));
        change();
        for (const item of items) {
            const delta = before.get(item) - item.getBoundingClientRect().top;
            if (delta) {
                item.animate([{ transform: `translateY(${delta}px)` }, { transform: "translateY(0)" }], {
                    duration: 160,
                    easing: "ease-out",
                });
            }
        }
    }

    /* Dragging -------------------------------------------------------------------------------------------- */

    const SORTABLE = "[data-content-warnings-sortable], [data-ordered-warnings-chosen]";
    let drag = null;

    function place() {
        const { item, list, pointerY, grabOffset } = drag;
        const before =
            [...list.children].find((other) => {
                if (other === item) return false;
                const rect = other.getBoundingClientRect();
                return pointerY < rect.top + rect.height / 2;
            }) || null;
        if (before !== item.nextElementSibling && before !== item) {
            animateLayout(list, () => list.insertBefore(item, before), item);
        }
        item.style.transform = "";
        const natural = item.getBoundingClientRect().top;
        item.style.transform = `translateY(${pointerY - grabOffset - natural}px)`;
    }

    function endDrag(commit) {
        if (!drag) return;
        const { item, list, handle, pointerId, origin, original } = drag;
        if (handle.hasPointerCapture(pointerId)) handle.releasePointerCapture(pointerId);
        drag = null;
        if (!commit) list.insertBefore(item, origin);
        item.style.transform = "";
        item.classList.remove("is-dragging");
        list.classList.remove("is-sorting");
        if (commit && item.nextElementSibling !== origin) {
            list.dispatchEvent(new CustomEvent("content-warnings:sorted", { bubbles: true, detail: { item, original } }));
        }
    }

    document.addEventListener("pointerdown", (event) => {
        if (drag || event.button !== 0) return;
        const list = event.target.closest(SORTABLE);
        const item = list && event.target.closest("li");
        if (!item || item.parentElement !== list) return;
        // One order at a time: while a dropped order is saving, the list takes no new drag.
        if (list.classList.contains("is-saving")) return;
        const onHandle = event.target.closest("[data-content-warnings-handle]");
        // Touch and pen drag by the handle only, so the list still scrolls under a finger.
        if (!onHandle && (event.pointerType !== "mouse" || event.target.closest("button, a, input, label"))) return;
        if (onHandle && onHandle.hidden) return;
        event.preventDefault();
        const handle = onHandle || item;
        handle.setPointerCapture(event.pointerId);
        drag = {
            item,
            list,
            handle,
            pointerId: event.pointerId,
            pointerY: event.clientY,
            grabOffset: event.clientY - item.getBoundingClientRect().top,
            origin: item.nextElementSibling,
            original: [...list.children],
        };
        item.classList.add("is-dragging");
        list.classList.add("is-sorting");
    });

    document.addEventListener("pointermove", (event) => {
        if (!drag || event.pointerId !== drag.pointerId) return;
        // No button down any more: the release never reached us (a lost pointerup). Not lostpointercapture: moving
        // the row in the DOM drops the capture in the middle of every drag.
        if (event.buttons === 0) {
            endDrag(true);
            return;
        }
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
                event.preventDefault();
                event.stopPropagation();
                endDrag(false);
            }
        },
        true,
    );

    /* The campaign widget's editor ------------------------------------------------------------------------ */

    function setUpEditor(list) {
        for (const handle of list.querySelectorAll("[data-content-warnings-handle]")) handle.hidden = false;
        list.classList.add("is-draggable");
    }

    document.addEventListener("content-warnings:sorted", (event) => {
        const list = event.target;
        if (!list.matches("[data-content-warnings-sortable]") || typeof htmx === "undefined") return;
        const body = list.closest("[data-content-warnings-editor-body]");
        const values = [...list.children].map((item) => item.dataset.contentWarning);
        const status = body.querySelector("[data-content-warnings-order-status]");
        if (status) status.textContent = "";
        // While it saves, the list takes no drag (pointerdown) and its buttons no click, so no second change races
        // this one: a success swaps the whole editor body, a failure puts the rows back and frees the buttons.
        list.classList.add("is-saving");
        list.setAttribute("aria-busy", "true");
        // Disabling a focused button drops the focus to the page: remember it for a failure.
        const focused = document.activeElement;
        const buttons = [...list.querySelectorAll("button:not([disabled])")];
        for (const button of buttons) button.disabled = true;
        // A refusal (4xx, 5xx) or no connection swaps nothing: put the rows back and say so.
        const original = event.detail.original;
        let settled = false;
        const settle = (event) => {
            if (settled || event.target !== body) return;
            settled = true;
            body.removeEventListener("htmx:afterRequest", settle);
            body.removeEventListener("htmx:sendError", settle);
            if (event.type === "htmx:afterRequest" && event.detail.successful) return;
            list.replaceChildren(...original);
            list.classList.remove("is-saving");
            list.removeAttribute("aria-busy");
            for (const button of buttons) button.disabled = false;
            if (focused && focused !== document.body && focused.isConnected) focused.focus();
            orderFailed(list, status);
        };
        body.addEventListener("htmx:afterRequest", settle);
        body.addEventListener("htmx:sendError", settle);
        // The editor body is the source: hx-include (the loaded parts) and the CSRF header come from its ancestors.
        htmx.ajax("POST", list.dataset.contentWarningsSortable, {
            source: body,
            target: body,
            swap: "outerHTML",
            values: { value: values },
        }).catch(() => {}); // A failed request is handled through the events above.
    });

    /* A failed save of the order: a toast like the page's other messages (a danger toast is an assertive alert, so
       screen readers hear it once), and the status line in the editor for the eye, which is no live region. */
    function orderFailed(list, status) {
        const message = list.dataset.errorLabel;
        if (status) status.textContent = message;
        if (typeof Toast !== "undefined" && typeof TOAST_STATUS !== "undefined") {
            // The toaster puts the message in as HTML: pass it escaped, so a translation stays text.
            const text = document.createElement("span");
            text.textContent = message;
            Toast.create({ title: list.dataset.errorTitle, message: text.innerHTML, status: TOAST_STATUS.DANGER, timeout: 6000 });
        }
    }

    /* The master plot's "Edit details" -------------------------------------------------------------------- */

    function chosenItems(root) {
        return [...root.querySelectorAll("[data-ordered-warnings-chosen] > li")];
    }

    function renumber(root) {
        let place = 0;
        const items = chosenItems(root);
        items.forEach((item, index) => {
            const checkbox = item.querySelector("input[type=checkbox]");
            const on = checkbox.checked;
            item.classList.toggle("is-off", !on);
            if (on) place += 1;
            item.querySelector("input[type=number]").value = index + 1;
            item.querySelector("[data-ordered-warnings-place]").textContent = on ? place : "";
            item.classList.toggle("is-on-cards", on && place <= ON_CARDS);
            const up = item.querySelector('[data-ordered-warnings-move="up"]');
            const down = item.querySelector('[data-ordered-warnings-move="down"]');
            if (up) up.disabled = index === 0;
            if (down) down.disabled = index === items.length - 1;
        });
        const empty = root.querySelector("[data-ordered-warnings-empty]");
        if (empty) empty.hidden = items.length > 0;
        // Each catalogue group counts the topics still in it.
        for (const group of root.querySelectorAll("[data-ordered-warnings-group]")) {
            const count = group.querySelector("[data-ordered-warnings-count]");
            if (count) count.textContent = group.querySelectorAll("input[type=checkbox]").length;
        }
    }

    function controls(root, item) {
        const template = root.querySelector("template[data-ordered-warnings-controls]");
        const checkbox = item.querySelector("input[type=checkbox]");
        const name = item.querySelector("label").textContent.trim();
        const fragment = template.content.cloneNode(true);
        for (const element of fragment.querySelectorAll("[data-label]")) {
            element.setAttribute(element.dataset.labelAttribute || "aria-label", format(element.dataset.label, { name }));
        }
        const position = fragment.querySelector("input[type=number]");
        position.name = `${checkbox.name}-position-${checkbox.value}`;
        position.id = `${checkbox.id}-position`;
        return fragment;
    }

    function setUpMasterForm(root) {
        if (root.classList.contains("is-enhanced")) return;
        root.classList.add("is-enhanced");
        renumber(root);
    }

    function announce(root, item) {
        const status = root.querySelector("[data-ordered-warnings-status]");
        if (!status) return;
        const name = item.querySelector("label").textContent.trim();
        const place = item.querySelector("[data-ordered-warnings-place]").textContent;
        status.textContent = place ? format(root.dataset.movedLabel, { name, place }) : "";
    }

    document.addEventListener("click", (event) => {
        const button = event.target.closest("[data-ordered-warnings-move]");
        const root = button?.closest("[data-ordered-warnings]");
        if (!root) return;
        event.preventDefault();
        const item = button.closest("li");
        const list = item.parentElement;
        animateLayout(list, () => {
            if (button.dataset.orderedWarningsMove === "up" && item.previousElementSibling) {
                list.insertBefore(item, item.previousElementSibling);
            } else if (button.dataset.orderedWarningsMove === "down" && item.nextElementSibling) {
                list.insertBefore(item.nextElementSibling, item);
            }
            renumber(root);
        });
        // Keep the focus on the button pressed; at the end of the list, on the other one.
        const other = button.dataset.orderedWarningsMove === "up" ? "down" : "up";
        (button.disabled ? item.querySelector(`[data-ordered-warnings-move="${other}"]`) : button).focus();
        announce(root, item);
    });

    document.addEventListener("change", (event) => {
        const checkbox = event.target;
        const root = checkbox.closest?.("[data-ordered-warnings]");
        if (!root || !root.classList.contains("is-enhanced") || checkbox.type !== "checkbox") return;
        const group = checkbox.closest("[data-ordered-warnings-group]");
        if (group && checkbox.checked) {
            // A topic of the catalogue joins the ordered list at its end, with its own controls.
            const row = checkbox.closest(".form-check");
            const item = document.createElement("li");
            item.className = "ordered-warnings-item";
            item.append(controls(root, row));
            item.querySelector("[data-ordered-warnings-topic]").append(row);
            root.querySelector("[data-ordered-warnings-chosen]").append(item);
            renumber(root);
            announce(root, item);
            checkbox.focus();
            return;
        }
        renumber(root);
    });

    document.addEventListener("content-warnings:sorted", (event) => {
        const root = event.target.closest("[data-ordered-warnings]");
        if (!root) return;
        renumber(root);
        announce(root, event.detail.item);
    });

    /* Set-up as parts arrive ------------------------------------------------------------------------------ */

    function setUp(scope) {
        if (!scope.querySelectorAll) return;
        const find = (selector) => [...(scope.matches?.(selector) ? [scope] : []), ...scope.querySelectorAll(selector)];
        find("[data-content-warnings-sortable]").forEach(setUpEditor);
        find("[data-ordered-warnings]").forEach(setUpMasterForm);
    }

    document.addEventListener("htmx:load", (event) => setUp(event.target));
    // Modal content is not always processed by htmx: catch the master form when it appears.
    new MutationObserver((records) => {
        for (const record of records) for (const node of record.addedNodes) if (node.nodeType === 1) setUp(node);
    }).observe(document.documentElement, { childList: true, subtree: true });
    setUp(document);
})();
