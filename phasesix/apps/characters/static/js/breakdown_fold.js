// Folded ledgers in the character sidebars (characters/sidebar/_breakdown_fold.html).
// Where a value comes from is a closed <details> by default. Whoever opens one finds the
// ledgers open in the next sidebar too: the last fold opened or closed sets one preference
// per browser, applied to every sidebar's content when it is swapped in. Without storage
// (blocked, private mode) the folds simply start closed and still open and close.
(function () {
    const STORAGE_KEY = "phasesix.breakdown-folds";
    const FOLD = "details[data-breakdown-fold]";
    // Where sidebar content is swapped in (sidebar_right.js fills the offcanvas body).
    const ROOTS = ".offcanvas-body";

    function prefersOpen() {
        try {
            return window.localStorage.getItem(STORAGE_KEY) === "open";
        } catch {
            return false;
        }
    }

    function remember(open) {
        try {
            window.localStorage.setItem(STORAGE_KEY, open ? "open" : "closed");
        } catch {
            // Storage is blocked: the choice holds for this sidebar only.
        }
    }

    // Opens the folds in `root` when the reader left them open. Runs before the new content
    // is first painted, so the folds appear open instead of sliding open.
    function applyPreference(root) {
        if (!prefersOpen()) {
            return;
        }
        root.querySelectorAll(FOLD).forEach((fold) => {
            fold.open = true;
        });
    }

    // `toggle` does not bubble, so it is caught on the way down.
    document.addEventListener(
        "toggle",
        (event) => {
            const fold = event.target;
            if (fold.matches && fold.matches(FOLD) && fold.isConnected) {
                remember(fold.open);
            }
        },
        true,
    );

    function start() {
        applyPreference(document);
        const observer = new MutationObserver((mutations) => {
            new Set(mutations.map((mutation) => mutation.target)).forEach(applyPreference);
        });
        document.querySelectorAll(ROOTS).forEach((root) => {
            observer.observe(root, {childList: true});
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", start);
    } else {
        start();
    }
})();
