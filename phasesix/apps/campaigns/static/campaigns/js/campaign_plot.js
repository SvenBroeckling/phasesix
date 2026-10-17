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

    document.addEventListener("htmx:afterSettle", restoreAll);
    document.addEventListener("DOMContentLoaded", restoreAll);
})();
