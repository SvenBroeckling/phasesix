// Campaign dramaturgy: collapsible plot spine and the register that marks
// where its cast and material appear. The fragment is swapped in by HTMX, so
// every handler is delegated and state is restored after each swap.
(function () {
    function readCollapsed(storageKey) {
        try {
            return JSON.parse(localStorage.getItem(storageKey)) || [];
        } catch (e) {
            return [];
        }
    }

    function writeCollapsed(storageKey, ids) {
        try {
            localStorage.setItem(storageKey, JSON.stringify(ids));
        } catch (e) {
            // Storage may be unavailable (private mode); collapse still works.
        }
    }

    function setBranchOpen(branch, open) {
        branch.classList.toggle("show", open);
        document
            .querySelectorAll('[data-bs-target="#' + branch.id + '"]')
            .forEach(function (toggle) {
                toggle.setAttribute("aria-expanded", open ? "true" : "false");
                toggle.classList.toggle("collapsed", !open);
            });
    }

    function restore(root) {
        const storageKey = root.dataset.dramaturgyStorageKey;
        readCollapsed(storageKey).forEach(function (id) {
            const branch = root.querySelector("#" + CSS.escape(id));
            if (branch) {
                setBranchOpen(branch, false);
            }
        });
    }

    function restoreAll() {
        document.querySelectorAll("[data-dramaturgy]").forEach(restore);
    }

    function saveState(root) {
        const collapsed = Array.from(
            root.querySelectorAll("[data-spine-branch]:not(.show)"),
        ).map(function (branch) {
            return branch.id;
        });
        writeCollapsed(root.dataset.dramaturgyStorageKey, collapsed);
    }

    function setAll(root, open) {
        root.querySelectorAll("[data-spine-branch]").forEach(function (branch) {
            bootstrap.Collapse.getOrCreateInstance(branch, { toggle: false })[
                open ? "show" : "hide"
            ]();
        });
        writeCollapsed(
            root.dataset.dramaturgyStorageKey,
            open
                ? []
                : Array.from(root.querySelectorAll("[data-spine-branch]")).map(
                      function (branch) {
                          return branch.id;
                      },
                  ),
        );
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
            // Open every branch on the way down so the marked node is visible.
            let branch = node.parentElement.closest("[data-spine-branch]");
            while (branch) {
                setBranchOpen(branch, true);
                branch = branch.parentElement.closest("[data-spine-branch]");
            }
        });
        saveState(root);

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

    ["shown.bs.collapse", "hidden.bs.collapse"].forEach(function (eventName) {
        document.addEventListener(eventName, function (event) {
            if (!event.target.matches("[data-spine-branch]")) {
                return;
            }
            const root = event.target.closest("[data-dramaturgy]");
            if (root) {
                saveState(root);
            }
        });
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

    let sortRefresh = null;

    function initSortable(root) {
        if (!root.dataset.dramaturgyReorderUrl || typeof $ === "undefined") {
            return;
        }
        const $lists = $(root).find(".spine-sortable");
        if (!$lists.length || !$lists.sortable) {
            return;
        }
        $lists
            .sortable({
                connectWith: ".spine-sortable",
                items: ".spine-node",
                handle: ".spine-drag-handle",
                placeholderClass: "spine-placeholder",
                forcePlaceholderSize: true,
            })
            .on("sortstart", function () {
                root.classList.add("is-sorting");
            })
            .on("sortstop", function () {
                root.classList.remove("is-sorting");
            })
            .on("sortupdate", function () {
                const list = this;
                postReorder(root, list).then(function () {
                    // Moving between lists updates both; refresh once afterwards.
                    clearTimeout(sortRefresh);
                    sortRefresh = setTimeout(function () {
                        refreshPlot(root);
                    }, 250);
                });
            });
    }

    function initAll() {
        document.querySelectorAll("[data-dramaturgy]").forEach(function (root) {
            if (!root.dataset.sortableReady) {
                root.dataset.sortableReady = "1";
                initSortable(root);
            }
        });
    }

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

    // Keep every segmented switch of an element in step with the server.
    document.addEventListener("plot-visibility-updated", function (event) {
        const data = event.detail && event.detail.data;
        if (!data || !data.visibility) {
            return;
        }
        document
            .querySelectorAll('[data-visibility-switch="' + data.element_id + '"]')
            .forEach(function (option) {
                const current = data.visibility[option.dataset.visibilityField];
                option.setAttribute(
                    "aria-pressed",
                    current === option.dataset.visibilityValue ? "true" : "false",
                );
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
            const branch = document.getElementById("spine-branch-" + data.parent_id);
            if (branch) {
                setBranchOpen(branch, true);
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

    // Branches opened later reveal texts that could not be measured yet.
    document.addEventListener("shown.bs.collapse", clampAll);
    // The plot preview modal fills its body by fetch(), not by an HTMX swap.
    document.addEventListener("plot-preview-shown", function () {
        requestAnimationFrame(clampAll);
    });

    document.addEventListener("htmx:afterSettle", function (event) {
        restoreAll();
        clampAll();
        initAll();
        const root = document.querySelector("[data-dramaturgy]");
        if (!root) {
            return;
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
        initAll();
        clampAll();
    });
})();
