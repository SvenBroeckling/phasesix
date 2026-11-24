// Campaign dramaturgy: collapsible plot spine and the register of its cast
// and material. The fragment is swapped in by HTMX, so every handler is
// delegated and state is restored after each swap.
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

    // Expand/collapse all: every node, and every "Read more" text in it. Texts
    // that only became visible are measured first (clampAll), then opened.
    function setAll(root, open) {
        collapsibleNodes(root).forEach(function (node) {
            setNodeOpen(node, open);
        });
        saveState(root);
        clampAll();
        root.querySelectorAll("[data-spine-clamp]").forEach(function (clamp) {
            if (clampToggle(clamp)) {
                setClampOpen(clamp, open);
            }
        });
    }

    function openAncestors(node) {
        let parent = node.parentElement.closest(".spine-node");
        while (parent) {
            setNodeOpen(parent, true);
            parent = parent.parentElement.closest(".spine-node");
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
        // Register entries open their sidebar (sidebar_right.js); the spine stays put.
        const expand = event.target.closest("[data-dramaturgy-expand-all]");
        const collapse = event.target.closest("[data-dramaturgy-collapse-all]");
        const trigger = expand || collapse;
        const root = trigger && trigger.closest("[data-dramaturgy]");
        if (root) {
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
        ".spine-node-body [data-inline-edit]",
        ".spine-part-eye",
        ".spine-node-controls button",
        ".spine-collapse-toggle",
        ".spine-clamp-toggle",
        ".spine-node-content button",
        // A foe chip's count (campaigns/plot/_foe_count.html): reached with the arrows like
        // the chip's tools, it keeps the arrow keys for itself once focused.
        ".spine-node-content input[data-foe-count]",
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
        // Hidden items too (a folded node's chips): unfolded, they must not be Tab stops.
        main.querySelectorAll(NODE_ITEMS).forEach(function (item) {
            if (item.closest(".dropdown-menu")) {
                return;
            }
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
        // A foe chip's count keeps its keys: arrows and Home/End move the caret or step the
        // number; Tab leaves it.
        if (item.matches("input[data-foe-count]")) {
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

    // Long texts and long register groups ------------------------------

    // The "Read more" button clampAll() put after a clamped text, or null.
    function clampToggle(clamp) {
        const toggle = clamp.nextElementSibling;
        return toggle && toggle.matches(".spine-clamp-toggle") ? toggle : null;
    }

    function setClampOpen(clamp, open) {
        clamp.classList.toggle("is-expanded", open);
        const toggle = clampToggle(clamp);
        if (toggle) {
            toggle.setAttribute("aria-expanded", open ? "true" : "false");
            toggle.textContent = open ? clamp.dataset.lessLabel : clamp.dataset.moreLabel;
        }
    }

    function clampAll() {
        document.querySelectorAll("[data-spine-clamp]").forEach(function (clamp) {
            // A clamp being edited is measured once its editor closes.
            if (
                clamp.dataset.clampReady ||
                !clamp.offsetParent ||
                clamp.classList.contains("is-inline-editing")
            ) {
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
                setClampOpen(clamp, !clamp.classList.contains("is-expanded"));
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

    // Register groups ----------------------------------------------------
    //
    // At lg every group folds on its title; the folded groups are stored per
    // plot. Below lg a row of chips (a tab list) shows one group at a time;
    // the chosen chip is stored too. Both survive the register's HTMX refresh.

    const SEGMENTED = window.matchMedia("(max-width: 991.98px)");

    function registerKey(register) {
        return "plot-register:" + register.dataset.register;
    }

    function readRegisterState(register) {
        try {
            const stored = JSON.parse(localStorage.getItem(registerKey(register)));
            if (stored && typeof stored === "object") {
                return {
                    collapsed: Array.isArray(stored.collapsed) ? stored.collapsed : [],
                    tab: typeof stored.tab === "string" ? stored.tab : "",
                };
            }
        } catch (e) {
            // Unreadable or unavailable storage: start with every group open.
        }
        return { collapsed: [], tab: "" };
    }

    function writeRegisterState(register, state) {
        try {
            localStorage.setItem(registerKey(register), JSON.stringify(state));
        } catch (e) {
            // Storage may be unavailable (private mode); the register still works.
        }
    }

    function registerGroups(register) {
        return Array.from(register.querySelectorAll("[data-register-group]"));
    }

    function registerChips(register) {
        return Array.from(register.querySelectorAll("[data-register-chip]"));
    }

    function setGroupOpen(group, open) {
        group.classList.toggle("is-collapsed", !open);
        const toggle = group.querySelector("[data-register-toggle]");
        if (toggle) {
            toggle.setAttribute("aria-expanded", open ? "true" : "false");
        }
    }

    function selectChip(register, chip, focus) {
        registerChips(register).forEach(function (other) {
            const selected = other === chip;
            other.setAttribute("aria-selected", selected ? "true" : "false");
            other.tabIndex = selected ? 0 : -1;
        });
        registerGroups(register).forEach(function (group) {
            group.hidden =
                register.classList.contains("is-segmented") &&
                group.dataset.registerGroup !== chip.dataset.registerChip;
        });
        if (focus) {
            chip.focus();
        }
    }

    // The stored chip, else the first group with entries, else the first one.
    function initialChip(register) {
        const chips = registerChips(register);
        const stored = readRegisterState(register).tab;
        return (
            chips.find(function (chip) {
                return chip.dataset.registerChip === stored;
            }) ||
            chips.find(function (chip) {
                return !chip.classList.contains("is-empty");
            }) ||
            chips[0]
        );
    }

    function applyRegisterMode(register) {
        const segmented = SEGMENTED.matches;
        register.classList.toggle("is-segmented", segmented);
        registerGroups(register).forEach(function (group) {
            const kind = group.dataset.registerGroup;
            if (segmented) {
                group.setAttribute("role", "tabpanel");
                group.setAttribute("aria-labelledby", "register-chip-" + kind);
            } else {
                group.removeAttribute("role");
                group.setAttribute("aria-labelledby", "register-" + kind);
                group.hidden = false;
            }
        });
        const selected =
            register.querySelector('[data-register-chip][aria-selected="true"]') ||
            initialChip(register);
        if (selected) {
            selectChip(register, selected, false);
        }
    }

    function setupRegister(register) {
        if (register.dataset.registerReady) {
            return;
        }
        register.dataset.registerReady = "1";
        const collapsed = readRegisterState(register).collapsed;
        registerGroups(register).forEach(function (group) {
            setGroupOpen(group, !collapsed.includes(group.dataset.registerGroup));
        });
        const chips = register.querySelector("[data-register-chips]");
        if (chips && registerChips(register).length) {
            chips.hidden = false;
        }
        applyRegisterMode(register);
    }

    function setupRegisters() {
        document.querySelectorAll("[data-register]").forEach(setupRegister);
    }

    SEGMENTED.addEventListener("change", function () {
        document.querySelectorAll("[data-register]").forEach(applyRegisterMode);
    });

    document.addEventListener("click", function (event) {
        const toggle = event.target.closest("[data-register-toggle]");
        const chip = event.target.closest("[data-register-chip]");
        const register = (toggle || chip) && (toggle || chip).closest("[data-register]");
        if (!register) {
            return;
        }
        const state = readRegisterState(register);
        if (toggle) {
            const group = toggle.closest("[data-register-group]");
            const kind = group.dataset.registerGroup;
            const open = group.classList.contains("is-collapsed");
            setGroupOpen(group, open);
            state.collapsed = state.collapsed.filter(function (other) {
                return other !== kind;
            });
            if (!open) {
                state.collapsed.push(kind);
            }
        } else {
            selectChip(register, chip, false);
            state.tab = chip.dataset.registerChip;
        }
        writeRegisterState(register, state);
    });

    // The chips are one tab stop: the arrow keys, Home and End choose a group.
    document.addEventListener("keydown", function (event) {
        const chip = event.target.closest && event.target.closest("[data-register-chip]");
        if (!chip) {
            return;
        }
        const register = chip.closest("[data-register]");
        const chips = registerChips(register);
        const index = chips.indexOf(chip);
        let next = null;
        if (event.key === "ArrowRight" || event.key === "ArrowDown") {
            next = chips[(index + 1) % chips.length];
        } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
            next = chips[(index - 1 + chips.length) % chips.length];
        } else if (event.key === "Home") {
            next = chips[0];
        } else if (event.key === "End") {
            next = chips[chips.length - 1];
        }
        if (!next) {
            return;
        }
        event.preventDefault();
        selectChip(register, next, true);
        const state = readRegisterState(register);
        state.tab = next.dataset.registerChip;
        writeRegisterState(register, state);
    });

    // Game master editing ------------------------------------------------

    function csrfToken() {
        return document.body.dataset.csrfToken;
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

    function refreshPlot() {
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
            refreshPlot();
        });
    }

    // Drag to reorder a node among its siblings. While dragging, the sibling
    // list shrinks to title rows so every drop position is close at hand.

    let drag = null;
    // After a reorder re-renders the plot, the moved node gets focus back.
    let focusAfterRefresh = null;
    // A quick-created part starts with its name in edit mode.
    let editAfterRefresh = null;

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
                refreshPlot();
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

    // Move up and down in a part's menu.
    document.addEventListener("click", function (event) {
        const move = event.target.closest("[data-spine-move]");
        const root = move && move.closest("[data-dramaturgy]");
        if (root) {
            focusAfterRefresh = move.dataset.spineMoveElement;
            moveNode(root, move.dataset.spineMoveElement, move.dataset.spineMove);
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

    // The register's switch of an object: shown as visible when players see
    // any of its links. Its entry is veiled by applyLinkState.
    function applyRegisterSwitch(root, kind, objectId, visible) {
        const button = root.querySelector(
            '[data-register-visibility="' + kind + "-" + objectId + '"]',
        );
        if (!button) {
            return;
        }
        button.setAttribute("aria-pressed", visible ? "true" : "false");
        button.title = visible ? button.dataset.titleVisible : button.dataset.titleHidden;
        setIcon(button, visible ? "fa-eye" : "fa-eye-slash");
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
            // A campaign foe players see on the Homebrew tab all the same (its
            // locked eye, data-shown-anyway) is never veiled by its scenes.
            const row = entry.closest(".dramaturgy-register-row");
            const shown = data.register_visible || !!(row && row.querySelector("[data-shown-anyway]"));
            entry.classList.toggle("is-veiled", !shown);
            const mark = entry.querySelector("[data-visibility-mark]");
            if (mark) {
                mark.hidden = shown;
            }
        }
        applyRegisterSwitch(root, data.kind, data.object_id, data.register_visible);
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

    // The register's switch showed or hid an object in every part that links
    // it: its chips, the eyes of their parts and the register entry follow in
    // place.
    document.addEventListener("plot-object-visibility-toggled", function (event) {
        const data = event.detail && event.detail.data;
        const trigger = event.detail && event.detail.trigger;
        const root = trigger && trigger.closest("[data-dramaturgy]");
        if (!data || !root) {
            return;
        }
        (data.element_ids || []).forEach(function (elementId) {
            applyLinkState(root, {
                element_id: elementId,
                kind: data.kind,
                object_id: data.object_id,
                is_visible: data.is_visible,
                register_visible: data.is_visible,
            });
        });
        Object.keys(data.parts || {}).forEach(function (elementId) {
            applyPartState(root, elementId, data.parts[elementId]);
        });
        if (data.kind === "item") {
            // A campaign item is in no scene (no element_ids): its eye and
            // entry follow what players see now. An item a player character
            // holds stays shown; the answer's message says so below the row.
            applyRegisterSwitch(root, data.kind, data.object_id, data.is_visible);
            const entry = root.querySelector('[data-plot-register-item="item-' + data.object_id + '"]');
            if (entry) {
                entry.classList.toggle("is-veiled", !data.is_visible);
            }
            const row = trigger.closest(".dramaturgy-register-row");
            const old = row && row.nextElementSibling;
            if (old && old.matches("[data-register-note]")) {
                old.remove();
            }
            if (row && data.message) {
                const note = document.createElement("li");
                note.className = "dramaturgy-register-note";
                note.dataset.registerNote = "";
                note.textContent = data.message;
                row.after(note);
                document.dispatchEvent(
                    new CustomEvent("campaign-announce", { detail: { message: data.message } }),
                );
            }
        }
        // The trigger is disabled while its request runs, which may drop
        // focus. Nothing here may scroll, fold or re-render the spine.
        setTimeout(function () {
            const active = document.activeElement;
            if (!active || active === document.body) {
                trigger.focus({ preventScroll: true });
            }
        });
    });

    // A quick-created element: re-render the plot and edit its name.
    document.addEventListener("spine-element-created", function (event) {
        const data = event.detail && event.detail.data;
        const root = document.querySelector("[data-dramaturgy]");
        if (!data || !root) {
            return;
        }
        editAfterRefresh = String(data.element_id);
        if (data.parent_id && data.parent_id !== "root") {
            const parent = root.querySelector('[data-spine-node="' + data.parent_id + '"]');
            if (parent) {
                setNodeOpen(parent, true);
                saveState(root);
            }
        }
        document.dispatchEvent(new CustomEvent("refresh-campaign-plot"));
    });

    // A plot NPC made a predefined character leaves the parts that linked it:
    // only those parts are fetched again, and their ancestors' eyes updated.
    // The spine keeps its folds and scroll position.
    document.addEventListener("plot-pregen-switched", function (event) {
        const data = event.detail && event.detail.data;
        const root = document.querySelector("[data-dramaturgy]");
        if (!data || !root) {
            return;
        }
        (data.unlinked || []).forEach(function (elementId) {
            document.dispatchEvent(new CustomEvent("refresh-campaign-plot-element-" + elementId));
        });
        Object.keys(data.parts || {}).forEach(function (elementId) {
            applyPartState(root, elementId, data.parts[elementId]);
        });
    });

    // An editor reopened after a refresh may sit in a part that was rendered
    // collapsed; open it so the editor is visible and can take focus.
    document.addEventListener("inline-edit:opened", function (event) {
        const node = event.target.closest(".spine-node");
        const root = event.target.closest("[data-dramaturgy]");
        if (!node || !root) {
            return;
        }
        if (node.classList.contains("is-collapsed")) {
            setNodeOpen(node, true);
        }
        openAncestors(node);
        saveState(root);
        clampAll();
    });

    // A saved or closed text may now be longer or shorter than its clamp.
    function reclamp(event) {
        const clamp = event.target.closest("[data-spine-clamp]");
        if (!clamp) {
            return;
        }
        delete clamp.dataset.clampReady;
        clamp.classList.remove("is-short", "is-expanded");
        const toggle = clampToggle(clamp);
        if (toggle) {
            toggle.remove();
        }
        clampAll();
    }

    document.addEventListener("inline-edit:saved", reclamp);
    document.addEventListener("inline-edit:closed", reclamp);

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

    // Whether a swap put new spine content on the page: the plot, or one of
    // its nodes. The register, its getting-started box and the sidebars are
    // swapped often; the spine stays exactly as it is for them.
    function swappedSpine(element) {
        if (!element || !element.closest || !element.isConnected) {
            return false;
        }
        if (element.closest("[data-dramaturgy-aside]")) {
            return false;
        }
        return Boolean(
            element.closest("[data-dramaturgy]") || element.querySelector("[data-dramaturgy]"),
        );
    }

    document.addEventListener("htmx:afterSettle", function (event) {
        setupRegisters();
        if (!swappedSpine(event.target)) {
            return;
        }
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
        if (editAfterRefresh) {
            const name = root.querySelector(
                '[data-spine-node="' + editAfterRefresh + '"] > .spine-node-main .spine-node-title[data-inline-edit]',
            );
            editAfterRefresh = null;
            if (name) {
                setRovingItem(name.closest(".spine-node-main"), name);
                name.dispatchEvent(
                    new CustomEvent("inline-edit:open", { bubbles: true, detail: { select: true } }),
                );
            }
        }
    });

    // How many of a foe a part has (campaigns/plot/_foe_count.html) --------------------
    // Saved as soon as the number is changed (typed, stepped, or left), once per new value;
    // every field of the same link (the chip and its modal) and the part's foe total follow.
    // Requests are numbered per link: only the answer to the latest one is applied, and a
    // field the user is typing into again keeps what they typed (its own save follows).
    const countTimers = new WeakMap();
    const countRequests = new Map();

    function countMessage(input, text) {
        const message = document.getElementById(input.getAttribute("aria-describedby") || "");
        if (message) {
            message.textContent = text;
        }
        input.title = text;
        if (text) {
            input.setAttribute("aria-invalid", "true");
        } else {
            input.removeAttribute("aria-invalid");
        }
    }

    function applyFoeCount(key, count, total, elementId, sent) {
        document.querySelectorAll('input[data-foe-count="' + key + '"]').forEach(function (input) {
            input.dataset.foeCountSaved = String(count);
            if (input.value.trim() === sent || document.activeElement !== input) {
                input.value = count;
                countMessage(input, "");
            } else if (input.value.trim() !== "" && input.value.trim() !== String(count)) {
                // Typed on while this one was saved: the newer number is saved now.
                saveFoeCount(input);
            }
            input.closest(".dramaturgy-foe-count")?.classList.toggle("is-many", count > 1);
            dropSingleChipCount(input);
        });
        document.querySelectorAll('[data-foe-total="' + elementId + '"]').forEach(function (slot) {
            const pattern = total === 1 ? slot.dataset.labelOne : slot.dataset.labelOther;
            const label = (pattern || "").replace(total === 1 ? "1" : "99", String(total));
            slot.title = label;
            const value = slot.querySelector("[data-foe-total-value]");
            const hidden = slot.querySelector("[data-foe-total-label]");
            if (value) value.textContent = String(total);
            if (hidden) hidden.textContent = " " + label;
        });
    }

    // A chip shows its count only for a group (campaigns/plot/_content_link.html). Set to 1
    // there, the field stays while the game master is on the chip (focus or pointer), so
    // nothing moves under the caret or a click, and they can still step it up again; once
    // they have left it, the chip looks like any single foe's. The modal's field stays.
    function dropSingleChipCount(input) {
        const group = input.closest(".dramaturgy-chip-group");
        if (
            !group ||
            !input.isConnected ||
            input.dataset.foeCountSaved !== "1" ||
            input.value.trim() !== "1" ||
            group.contains(document.activeElement) ||
            group.matches(":hover")
        ) {
            return;
        }
        const main = input.closest(".spine-node-main");
        const heldStop = input.hasAttribute("data-roving-current");
        document.getElementById(input.getAttribute("aria-describedby") || "")?.remove();
        input.closest(".dramaturgy-foe-count")?.remove();
        if (heldStop && main) {
            setRovingItem(main, group.querySelector(".dramaturgy-chip") || main.querySelector(".spine-node-title"));
        }
    }

    // Leaving a chip (focus or pointer) lets a field set to 1 go; checked once the focus or
    // the hover has moved on.
    function leaveFoeChip(event) {
        const group = event.target instanceof Element ? event.target.closest(".dramaturgy-chip-group") : null;
        const input = group?.querySelector("input[data-foe-count]");
        if (!input || (event.relatedTarget instanceof Node && group.contains(event.relatedTarget))) {
            return;
        }
        setTimeout(function () {
            dropSingleChipCount(input);
        }, 0);
    }

    document.addEventListener("pointerout", leaveFoeChip);

    document.addEventListener("focusout", function (event) {
        const input = event.target;
        // A field left empty shows its saved number again.
        if (input instanceof HTMLInputElement && input.matches("[data-foe-count]") && input.value.trim() === "") {
            input.value = input.dataset.foeCountSaved || "";
            countMessage(input, "");
        }
        leaveFoeChip(event);
    });

    function saveFoeCount(input) {
        clearTimeout(countTimers.get(input));
        const value = input.value.trim();
        if (value === "" || value === input.dataset.foeCountSaved) {
            return;
        }
        const key = input.dataset.foeCount;
        const request = (countRequests.get(key) || 0) + 1;
        countRequests.set(key, request);
        const body = new FormData();
        body.append("count", value);
        const box = input.closest(".dramaturgy-foe-count");
        box?.classList.add("is-saving");
        fetch(input.dataset.foeCountUrl, {
            method: "POST",
            body: body,
            headers: { "X-CSRFToken": csrfToken() },
        })
            .then(function (response) {
                // An answer that is no JSON (a server error page) has no message of its own.
                return response
                    .json()
                    .catch(function () {
                        return null;
                    })
                    .then(function (data) {
                        return { ok: response.ok && data !== null, data: data };
                    });
            })
            .then(function (result) {
                if (countRequests.get(key) !== request) {
                    return; // a newer number is on its way
                }
                if (!result.ok) {
                    countMessage(input, (result.data && result.data.error) || input.dataset.foeCountError || "");
                    return;
                }
                const data = result.data;
                applyFoeCount(key, data.count, data.foe_count, data.element_id, value);
            })
            .catch(function () {
                if (countRequests.get(key) === request) {
                    countMessage(input, input.dataset.foeCountError || "");
                }
            })
            .finally(function () {
                if (countRequests.get(key) === request) {
                    box?.classList.remove("is-saving");
                }
            });
    }

    document.addEventListener("input", function (event) {
        const input = event.target;
        if (!(input instanceof HTMLInputElement) || !input.matches("[data-foe-count]")) {
            return;
        }
        clearTimeout(countTimers.get(input));
        countTimers.set(
            input,
            setTimeout(function () {
                saveFoeCount(input);
            }, 600),
        );
    });

    document.addEventListener("change", function (event) {
        const input = event.target;
        if (input instanceof HTMLInputElement && input.matches("[data-foe-count]")) {
            saveFoeCount(input);
        }
    });

    // Enter saves the number in place, it never submits a surrounding form.
    document.addEventListener("keydown", function (event) {
        const input = event.target;
        if (event.key === "Enter" && input instanceof HTMLInputElement && input.matches("[data-foe-count]")) {
            event.preventDefault();
            saveFoeCount(input);
        }
    });

    document.addEventListener("DOMContentLoaded", function () {
        restoreAll();
        clampAll();
        initRoving();
        setupRegisters();
    });
})();
