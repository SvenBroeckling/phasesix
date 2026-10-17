// Campaign dramaturgy: collapsible plot spine and the register that marks
// where its cast and material appear. The fragment is swapped in by HTMX, so
// every handler is delegated and state is restored after each swap.
(function () {
    // Parts are rendered collapsed. The viewer's choices are stored per node
    // as { "<id>": true (open) | false (collapsed) }, so both directions stick.
    function readOpenState(storageKey) {
        let stored = null;
        try {
            stored = JSON.parse(localStorage.getItem(storageKey));
        } catch (e) {
            return {};
        }
        if (Array.isArray(stored)) {
            // The old format listed the collapsed nodes; every other node was open.
            return { collapsed: stored.map(String) };
        }
        return stored && typeof stored === "object" ? stored : {};
    }

    function writeOpenState(storageKey, state) {
        try {
            localStorage.setItem(storageKey, JSON.stringify(state));
        } catch (e) {
            // Storage may be unavailable (private mode); collapse still works.
        }
    }

    // A collapsed node keeps only its title row: its texts, chips and
    // children are hidden, and the title row shows what it holds.
    function setNodeOpen(node, open) {
        node.classList.toggle("is-collapsed", !open);
        const toggle = node.querySelector(":scope > .spine-node-main [data-spine-collapse]");
        if (toggle) {
            toggle.setAttribute("aria-expanded", open ? "true" : "false");
        }
    }

    function syncCollapseToggles(root) {
        root.querySelectorAll(".spine-node").forEach(function (node) {
            setNodeOpen(node, !node.classList.contains("is-collapsed"));
        });
    }

    function restore(root) {
        const storageKey = root.dataset.dramaturgyStorageKey;
        const state = readOpenState(storageKey);
        collapsibleNodes(root).forEach(function (node) {
            const id = node.dataset.spineNode;
            let open;
            if (state.collapsed) {
                open = !state.collapsed.includes(id);
            } else if (Object.prototype.hasOwnProperty.call(state, id)) {
                open = Boolean(state[id]);
            } else {
                return;
            }
            setNodeOpen(node, open);
        });
        if (state.collapsed) {
            saveState(root);
        }
        syncCollapseToggles(root);
    }

    function restoreAll() {
        document.querySelectorAll("[data-dramaturgy]").forEach(restore);
    }

    function saveState(root) {
        const storageKey = root.dataset.dramaturgyStorageKey;
        const state = readOpenState(storageKey);
        if (state.collapsed) {
            delete state.collapsed;
        }
        // Nodes not rendered right now (e.g. hidden in the player preview)
        // keep their stored state.
        collapsibleNodes(root).forEach(function (node) {
            state[node.dataset.spineNode] = !node.classList.contains("is-collapsed");
        });
        writeOpenState(storageKey, state);
    }

    function collapsibleNodes(root) {
        return Array.from(root.querySelectorAll(".spine-node")).filter(function (node) {
            return node.querySelector(":scope > .spine-node-main [data-spine-collapse]");
        });
    }

    function setAll(root, open) {
        collapsibleNodes(root).forEach(function (node) {
            setNodeOpen(node, open);
        });
        saveState(root);
        clampAll();
    }

    function openAncestors(node) {
        let parent = node.parentElement.closest(".spine-node");
        while (parent) {
            setNodeOpen(parent, true);
            parent = parent.parentElement.closest(".spine-node");
        }
    }

    function clearMarks(root) {
        root.querySelectorAll(".spine-node.is-marked").forEach(function (node) {
            node.classList.remove("is-marked");
        });
        root.querySelectorAll("[data-plot-register-entry]").forEach(function (entry) {
            entry.setAttribute("aria-pressed", "false");
        });
    }

    function mark(root, entry) {
        const wasPressed = entry.getAttribute("aria-pressed") === "true";
        clearMarks(root);
        if (wasPressed) {
            return;
        }
        entry.setAttribute("aria-pressed", "true");

        const ids = (entry.dataset.plotRegisterElements || "")
            .split(" ")
            .filter(Boolean);
        let first = null;
        ids.forEach(function (id) {
            const node = root.querySelector('[data-spine-node="' + id + '"]');
            if (!node) {
                return;
            }
            node.classList.add("is-marked");
            first = first || node;
            // Open the node and every node above it so the mark is visible.
            setNodeOpen(node, true);
            openAncestors(node);
        });
        saveState(root);
        clampAll();

        if (first) {
            const rect = first.getBoundingClientRect();
            if (rect.top < 0 || rect.bottom > window.innerHeight) {
                first.scrollIntoView({
                    block: "center",
                    behavior: window.matchMedia("(prefers-reduced-motion: reduce)")
                        .matches
                        ? "auto"
                        : "smooth",
                });
            }
        }
    }

    document.addEventListener("click", function (event) {
        const collapseToggle = event.target.closest("[data-spine-collapse]");
        if (collapseToggle) {
            const node = collapseToggle.closest(".spine-node");
            const root = collapseToggle.closest("[data-dramaturgy]");
            setNodeOpen(node, node.classList.contains("is-collapsed"));
            if (root) {
                saveState(root);
            }
            clampAll();
            return;
        }
        const entry = event.target.closest("[data-plot-register-entry]");
        const expand = event.target.closest("[data-dramaturgy-expand-all]");
        const collapse = event.target.closest("[data-dramaturgy-collapse-all]");
        const trigger = entry || expand || collapse;
        if (!trigger) {
            return;
        }
        const root = trigger.closest("[data-dramaturgy]");
        if (!root) {
            return;
        }
        if (entry) {
            mark(root, entry);
        } else {
            setAll(root, Boolean(expand));
        }
    });

    // Keyboard: one tab stop per spine node -------------------------------
    //
    // Tab reaches each node once, on its title. Left/right (and Home/End)
    // move through the node's own buttons and links, up/down move between
    // the visible nodes. Each node remembers which of its items holds the stop.

    const NODE_ITEMS = [
        ".spine-node-title",
        ".spine-part-eye",
        ".spine-node-controls button",
        ".spine-collapse-toggle",
        ".spine-clamp-toggle",
        ".spine-node-content button",
    ].join(",");

    function nodeItems(main) {
        return Array.from(main.querySelectorAll(NODE_ITEMS)).filter(function (item) {
            if (item.closest(".dropdown-menu")) {
                // A menu's own keyboard handling moves through its entries.
                return false;
            }
            return item.matches(".spine-node-title") || item.offsetParent !== null;
        });
    }

    function setRovingItem(main, current) {
        nodeItems(main).forEach(function (item) {
            const isCurrent = item === current;
            item.tabIndex = isCurrent ? 0 : -1;
            item.toggleAttribute("data-roving-current", isCurrent);
        });
    }

    function initRoving(scope) {
        (scope || document).querySelectorAll(".spine-node-main").forEach(function (main) {
            const items = nodeItems(main);
            const current =
                items.find(function (item) {
                    return item.hasAttribute("data-roving-current");
                }) || main.querySelector(".spine-node-title");
            setRovingItem(main, current);
        });
    }

    function focusItem(main, item) {
        setRovingItem(main, item);
        item.focus();
    }

    function focusEditButton(elementId) {
        const edit = document.querySelector('[data-spine-edit="' + elementId + '"]');
        if (edit) {
            focusItem(edit.closest(".spine-node-main"), edit);
        }
    }

    function visibleNodeTitles(spine) {
        return Array.from(spine.querySelectorAll(".spine-node-main .spine-node-title")).filter(
            function (title) {
                return title.offsetParent !== null;
            },
        );
    }

    document.addEventListener("keydown", function (event) {
        const item = event.target;
        if (
            !item.matches ||
            !item.matches(NODE_ITEMS) ||
            item.closest(".dropdown-menu") ||
            event.altKey ||
            event.ctrlKey ||
            event.metaKey
        ) {
            return;
        }
        const main = item.closest(".spine-node-main");
        const spine = item.closest(".dramaturgy-spine");
        if (!main || !spine) {
            return;
        }
        const items = nodeItems(main);
        const index = items.indexOf(item);
        let next = null;
        if (event.key === "ArrowRight") {
            next = items[Math.min(index + 1, items.length - 1)];
        } else if (event.key === "ArrowLeft") {
            next = items[Math.max(index - 1, 0)];
        } else if (event.key === "Home") {
            next = items[0];
        } else if (event.key === "End") {
            next = items[items.length - 1];
        } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            const titles = visibleNodeTitles(spine);
            const position = titles.indexOf(main.querySelector(".spine-node-title"));
            next = titles[position + (event.key === "ArrowDown" ? 1 : -1)];
            event.preventDefault();
            if (next) {
                focusItem(next.closest(".spine-node-main"), next);
            }
            return;
        } else {
            return;
        }
        event.preventDefault();
        if (next) {
            focusItem(main, next);
        }
    });

    // Escape closes a drawer and hands focus back to its edit button.
    document.addEventListener("keydown", function (event) {
        if (event.key !== "Escape" || !event.target.closest) {
            return;
        }
        const drawer = event.target.closest("[data-spine-drawer]");
        if (!drawer || event.target.closest(".modal")) {
            return;
        }
        event.preventDefault();
        const elementId = drawer.id.replace("spine-drawer-", "");
        closeDrawer(elementId);
        focusEditButton(elementId);
    });

    // Long texts and long register groups ------------------------------

    function clampAll() {
        document.querySelectorAll("[data-spine-clamp]").forEach(function (clamp) {
            if (clamp.dataset.clampReady || !clamp.offsetParent) {
                return;
            }
            clamp.dataset.clampReady = "1";
            if (clamp.scrollHeight <= clamp.clientHeight + 4) {
                clamp.classList.add("is-short");
                return;
            }
            const toggle = document.createElement("button");
            toggle.type = "button";
            toggle.className = "spine-clamp-toggle";
            toggle.setAttribute("aria-expanded", "false");
            toggle.textContent = clamp.dataset.moreLabel;
            // Reached with the arrow keys inside its node, not with Tab.
            toggle.tabIndex = -1;
            toggle.addEventListener("click", function () {
                const open = clamp.classList.toggle("is-expanded");
                toggle.setAttribute("aria-expanded", open ? "true" : "false");
                toggle.textContent = open
                    ? clamp.dataset.lessLabel
                    : clamp.dataset.moreLabel;
            });
            clamp.after(toggle);
        });
    }

    function filterRegister(input) {
        const group = input.closest("[data-register-group]");
        const query = input.value.trim().toLowerCase();
        group.classList.toggle("is-filtering", query !== "");
        group.querySelectorAll("[data-register-name]").forEach(function (item) {
            item.hidden = query !== "" && !item.dataset.registerName.includes(query);
        });
    }

    document.addEventListener("input", function (event) {
        if (event.target.matches("[data-register-filter]")) {
            filterRegister(event.target);
        }
    });

    document.addEventListener("click", function (event) {
        const more = event.target.closest("[data-register-more]");
        if (!more) {
            return;
        }
        const group = more.closest("[data-register-group]");
        const open = group.classList.toggle("is-expanded");
        more.setAttribute("aria-expanded", open ? "true" : "false");
        more.textContent = open ? more.dataset.lessLabel : more.dataset.moreLabel;
    });

    // Game master editing ------------------------------------------------

    // Drawers that should be open after the whole plot was re-rendered.
    let drawersToOpen = [];

    function csrfToken() {
        return document.body.dataset.csrfToken;
    }

    function drawerFor(elementId) {
        return document.getElementById("spine-drawer-" + elementId);
    }

    function syncEditButtons(elementId, open) {
        document
            .querySelectorAll('[data-spine-edit="' + elementId + '"]')
            .forEach(function (button) {
                button.setAttribute("aria-expanded", open ? "true" : "false");
            });
    }

    function openDrawer(elementId, focus) {
        const drawer = drawerFor(elementId);
        if (!drawer) {
            return;
        }
        const show = function () {
            drawer.closest("[data-spine-node]").classList.add("is-editing");
            bootstrap.Collapse.getOrCreateInstance(drawer, { toggle: false }).show();
            syncEditButtons(elementId, true);
            if (focus) {
                const input = drawer.querySelector('input[name="name"]');
                if (input) {
                    input.focus();
                    input.select();
                }
            }
        };
        if (drawer.dataset.loaded) {
            show();
            return;
        }
        htmx.ajax("GET", drawer.dataset.drawerUrl, {
            target: drawer,
            swap: "innerHTML",
        }).then(function () {
            drawer.dataset.loaded = "1";
            show();
        });
    }

    function closeDrawer(elementId) {
        const drawer = drawerFor(elementId);
        if (drawer) {
            bootstrap.Collapse.getOrCreateInstance(drawer, { toggle: false }).hide();
            drawer.closest("[data-spine-node]").classList.remove("is-editing");
        }
        syncEditButtons(elementId, false);
        clampAll();
    }

    function postReorder(root, list) {
        const ids = Array.from(list.children)
            .filter(function (child) {
                return child.matches("[data-spine-node]");
            })
            .map(function (child) {
                return child.dataset.spineNode;
            });
        if (!ids.length) {
            return Promise.resolve();
        }
        const body = new FormData();
        body.append("parent_id", list.dataset.parentId);
        ids.forEach(function (id) {
            body.append("element_ids[]", id);
        });
        return fetch(root.dataset.dramaturgyReorderUrl, {
            method: "POST",
            body: body,
            headers: { "X-CSRFToken": csrfToken() },
        });
    }

    function rememberOpenDrawers(root) {
        drawersToOpen = Array.from(
            root.querySelectorAll("[data-spine-drawer].show"),
        ).map(function (drawer) {
            return drawer.id.replace("spine-drawer-", "");
        });
    }

    function refreshPlot(root) {
        rememberOpenDrawers(root);
        document.dispatchEvent(new CustomEvent("refresh-campaign-plot"));
    }

    function moveNode(root, elementId, direction) {
        const node = root.querySelector('[data-spine-node="' + elementId + '"]');
        if (!node) {
            return;
        }
        const sibling =
            direction === "up"
                ? node.previousElementSibling
                : node.nextElementSibling;
        if (!sibling || !sibling.matches("[data-spine-node]")) {
            return;
        }
        if (direction === "up") {
            node.parentElement.insertBefore(node, sibling);
        } else {
            node.parentElement.insertBefore(sibling, node);
        }
        postReorder(root, node.parentElement).then(function () {
            refreshPlot(root);
        });
    }

    // Drag to reorder a node among its siblings. While dragging, the sibling
    // list shrinks to title rows so every drop position is close at hand.

    let drag = null;
    // After a reorder re-renders the plot, the moved node gets focus back.
    let focusAfterRefresh = null;

    function siblingNodes(list) {
        return Array.from(list.children).filter(function (child) {
            return child.matches(".spine-node");
        });
    }

    function startDrag(event, handle) {
        const root = handle.closest("[data-dramaturgy]");
        if (!root || !root.dataset.dramaturgyReorderUrl) {
            return;
        }
        const node = handle.closest(".spine-node");
        const list = node.parentElement;
        if (siblingNodes(list).length < 2) {
            return;
        }
        event.preventDefault();
        const top = node.getBoundingClientRect().top;
        list.classList.add("is-sorting");
        node.classList.add("is-dragging");
        // Shrinking the list moves the node; keep it under the pointer.
        window.scrollBy({ top: node.getBoundingClientRect().top - top, behavior: "instant" });
        drag = {
            root: root,
            node: node,
            list: list,
            handle: handle,
            original: siblingNodes(list),
        };
        handle.setPointerCapture(event.pointerId);
    }

    function moveDrag(event) {
        const y = event.clientY;
        const others = siblingNodes(drag.list).filter(function (sibling) {
            return sibling !== drag.node;
        });
        const before = others.find(function (sibling) {
            const rect = sibling.getBoundingClientRect();
            return y < rect.top + rect.height / 2;
        });
        if (before) {
            if (drag.node.nextElementSibling !== before) {
                drag.list.insertBefore(drag.node, before);
            }
        } else if (others.length && drag.list.lastElementChild !== drag.node) {
            others[others.length - 1].after(drag.node);
        }
        if (y < 60) {
            window.scrollBy({ top: -12, behavior: "instant" });
        } else if (y > window.innerHeight - 60) {
            window.scrollBy({ top: 12, behavior: "instant" });
        }
    }

    function endDrag(cancel) {
        const current = drag;
        drag = null;
        current.list.classList.remove("is-sorting");
        current.node.classList.remove("is-dragging");
        const order = siblingNodes(current.list);
        const changed = order.some(function (node, index) {
            return node !== current.original[index];
        });
        if (cancel) {
            current.original.forEach(function (node) {
                current.list.append(node);
            });
            return;
        }
        if (changed) {
            focusAfterRefresh = current.node.dataset.spineNode;
            postReorder(current.root, current.list).then(function () {
                refreshPlot(current.root);
            });
        }
        current.node.scrollIntoView({ block: "nearest" });
    }

    document.addEventListener("pointerdown", function (event) {
        const handle = event.target.closest(".spine-drag-handle");
        if (handle && event.button === 0 && !drag) {
            startDrag(event, handle);
        }
    });

    document.addEventListener("pointermove", function (event) {
        if (drag) {
            moveDrag(event);
        }
    });

    ["pointerup", "pointercancel"].forEach(function (eventName) {
        document.addEventListener(eventName, function (event) {
            if (drag) {
                endDrag(event.type === "pointercancel");
            }
        });
    });

    document.addEventListener("keydown", function (event) {
        if (drag && event.key === "Escape") {
            event.preventDefault();
            endDrag(true);
        }
    });

    // Keyboard reordering: Alt + up/down on any item of a node.
    document.addEventListener("keydown", function (event) {
        if (!event.altKey || (event.key !== "ArrowUp" && event.key !== "ArrowDown")) {
            return;
        }
        const main = event.target.closest && event.target.closest(".spine-node-main");
        const root = main && main.closest("[data-dramaturgy]");
        if (!root || !root.dataset.dramaturgyReorderUrl) {
            return;
        }
        event.preventDefault();
        const node = main.closest(".spine-node");
        focusAfterRefresh = node.dataset.spineNode;
        moveNode(root, node.dataset.spineNode, event.key === "ArrowUp" ? "up" : "down");
    });

    document.addEventListener("click", function (event) {
        const edit = event.target.closest("[data-spine-edit]");
        if (edit) {
            const id = edit.dataset.spineEdit;
            const drawer = drawerFor(id);
            if (drawer && drawer.classList.contains("show")) {
                closeDrawer(id);
            } else {
                openDrawer(id, true);
            }
            return;
        }
        const close = event.target.closest("[data-spine-drawer-close]");
        if (close) {
            closeDrawer(close.dataset.spineDrawerClose);
            focusEditButton(close.dataset.spineDrawerClose);
            return;
        }
        const move = event.target.closest("[data-spine-move]");
        if (move) {
            const root = move.closest("[data-dramaturgy]");
            if (root) {
                moveNode(root, move.dataset.spineMoveElement, move.dataset.spineMove);
            }
        }
    });

    // Visibility toggles patch the spine in place instead of re-rendering it,
    // so the game master keeps their place. The response lists the toggled
    // part and its ancestors (``parts``: visible, title-only or hidden) and,
    // for a link, the link and its register entry.
    const PART_EYE_ICONS = {
        visible: "fa-eye",
        "title-only": "fa-low-vision",
        hidden: "fa-eye-slash",
    };

    function setIcon(button, icon) {
        // Font Awesome's script has replaced the <i> with an <svg>; a new <i>
        // is turned into the matching icon by its DOM watcher.
        const glyph = button.querySelector(":scope > i.fas, :scope > svg.svg-inline--fa");
        if (glyph) {
            const replacement = document.createElement("i");
            replacement.className = "fas " + icon;
            replacement.setAttribute("aria-hidden", "true");
            glyph.replaceWith(replacement);
        }
    }

    function applyPartState(root, elementId, state) {
        const main = root.querySelector(
            '[data-spine-node="' + elementId + '"] > .spine-node-main',
        );
        if (!main) {
            return;
        }
        main.classList.toggle("is-veiled", state === "hidden");
        const summary = main.querySelector(".spine-node-summary");
        if (summary) {
            summary.classList.toggle("is-veiled", state !== "visible");
        }
        const eye = main.querySelector("[data-part-eye]");
        if (!eye) {
            return;
        }
        eye.classList.toggle("is-visible", state === "visible");
        eye.classList.toggle("is-title-only", state === "title-only");
        eye.setAttribute("aria-pressed", state === "visible" ? "true" : "false");
        eye.title = eye.dataset[
            {
                visible: "titleVisible",
                "title-only": "titleTitleOnly",
                hidden: "titleHidden",
            }[state]
        ];
        setIcon(eye, PART_EYE_ICONS[state]);
        const note = eye.querySelector("[data-part-eye-note]");
        if (note) {
            note.hidden = state !== "title-only";
        }
    }

    function applyLinkState(root, data) {
        const key = data.element_id + "-" + data.kind + "-" + data.object_id;
        const group = root.querySelector('[data-plot-link="' + key + '"]');
        if (group) {
            group.classList.toggle("is-veiled", !data.is_visible);
            const chip = group.querySelector(".dramaturgy-chip");
            if (chip) {
                chip.classList.toggle("is-veiled", !data.is_visible);
            }
            const eye = group.querySelector(".dramaturgy-chip-tool.is-eye");
            if (eye) {
                eye.setAttribute("aria-pressed", data.is_visible ? "true" : "false");
                eye.title = data.is_visible ? eye.dataset.titleVisible : eye.dataset.titleHidden;
                setIcon(eye, data.is_visible ? "fa-eye" : "fa-eye-slash");
            }
        }
        const entry = root.querySelector(
            '[data-plot-register-item="' + data.kind + "-" + data.object_id + '"]',
        );
        if (entry) {
            entry.classList.toggle("is-veiled", !data.register_visible);
            const mark = entry.querySelector("[data-visibility-mark]");
            if (mark) {
                mark.hidden = data.register_visible;
            }
        }
    }

    document.addEventListener("plot-visibility-toggled", function (event) {
        const data = event.detail && event.detail.data;
        const trigger = event.detail && event.detail.trigger;
        const root = trigger && trigger.closest("[data-dramaturgy]");
        if (!data || !root) {
            return;
        }
        Object.keys(data.parts || {}).forEach(function (elementId) {
            applyPartState(root, elementId, data.parts[elementId]);
        });
        if (data.kind) {
            applyLinkState(root, data);
        }
        // The trigger is disabled while its request runs, which may drop
        // focus; give it back once it is enabled again.
        setTimeout(function () {
            const active = document.activeElement;
            if (active && active !== document.body && active !== trigger) {
                return;
            }
            const main = trigger.closest(".spine-node-main");
            if (main && trigger.matches(NODE_ITEMS)) {
                focusItem(main, trigger);
            } else {
                trigger.focus();
            }
        });
    });

    // A quick-created element: re-render the plot and open its drawer.
    document.addEventListener("spine-element-created", function (event) {
        const data = event.detail && event.detail.data;
        const root = document.querySelector("[data-dramaturgy]");
        if (!data || !root) {
            return;
        }
        rememberOpenDrawers(root);
        drawersToOpen.push(String(data.element_id));
        if (data.parent_id && data.parent_id !== "root") {
            const parent = root.querySelector('[data-spine-node="' + data.parent_id + '"]');
            if (parent) {
                setNodeOpen(parent, true);
                saveState(root);
            }
        }
        document.dispatchEvent(new CustomEvent("refresh-campaign-plot"));
    });

    document.addEventListener("htmx:beforeSwap", function (event) {
        const target = event.detail.target;
        if (target && target.matches && target.matches("[data-dramaturgy]")) {
            if (!drawersToOpen.length) {
                rememberOpenDrawers(target);
            }
        }
    });

    document.addEventListener("htmx:afterSwap", function (event) {
        const target = event.detail.target;
        if (!target || !target.matches) {
            return;
        }
        // An edited node changes what the register lists.
        if (target.matches(".spine-node-main")) {
            document.dispatchEvent(new CustomEvent("refresh-plot-register"));
        }
    });

    // The plot preview modal fills its body by fetch(), not by an HTMX swap.
    document.addEventListener("plot-preview-shown", function () {
        requestAnimationFrame(function () {
            clampAll();
            initRoving();
        });
    });

    document.addEventListener("htmx:afterSettle", function (event) {
        restoreAll();
        clampAll();
        initRoving();
        const root = document.querySelector("[data-dramaturgy]");
        if (!root) {
            return;
        }
        if (focusAfterRefresh) {
            const title = root.querySelector(
                '[data-spine-node="' + focusAfterRefresh + '"] > .spine-node-main .spine-node-title',
            );
            focusAfterRefresh = null;
            if (title) {
                focusItem(title.closest(".spine-node-main"), title);
            }
        }
        if (drawersToOpen.length) {
            const ids = drawersToOpen;
            drawersToOpen = [];
            ids.forEach(function (id, index) {
                openDrawer(id, index === ids.length - 1);
            });
        }
        // Edit buttons in re-rendered nodes reflect their open drawer.
        root.querySelectorAll("[data-spine-drawer].show").forEach(function (drawer) {
            syncEditButtons(drawer.id.replace("spine-drawer-", ""), true);
        });
    });

    document.addEventListener("DOMContentLoaded", function () {
        restoreAll();
        clampAll();
        initRoving();
    });
})();
