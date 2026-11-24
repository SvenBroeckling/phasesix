// Folded ledgers in the character sidebars (characters/sidebar/_breakdown_fold.html).
// Where a value comes from is a closed <details> by default. Each fold names its ledger in
// `data-breakdown-fold` ("evasion", "attribute", "dice_values"), and the browser remembers
// which ledgers the reader left open: a fold opened stays open, one closed stays closed,
// through a refresh of the sidebar, in the next sidebar of the same kind and after a page
// load. Nothing else opens or closes a fold. Without storage (blocked, private mode) the folds
// start closed and still open and close.
(function () {
    const STORAGE_KEY = "phasesix.breakdown-folds";
    const FOLD = "details[data-breakdown-fold]";
    // Where sidebar content is swapped in (sidebar_right.js fills the offcanvas body).
    const ROOTS = ".offcanvas-body";

    // The ledgers left open, as {name: true}; anything else (an older "open"/"closed" value,
    // broken JSON, no storage) counts as none.
    function openLedgers() {
        try {
            const stored = JSON.parse(window.localStorage.getItem(STORAGE_KEY));
            return stored && typeof stored === "object" && !Array.isArray(stored) ? stored : {};
        } catch {
            return {};
        }
    }

    function remember(name, open) {
        const ledgers = openLedgers();
        if (Boolean(ledgers[name]) === open) {
            return;
        }
        // Closed is the default, so only the open ledgers are kept.
        if (open) {
            ledgers[name] = true;
        } else {
            delete ledgers[name];
        }
        try {
            window.localStorage.setItem(STORAGE_KEY, JSON.stringify(ledgers));
        } catch {
            // Storage is blocked: the choice holds for this sidebar only.
        }
    }

    // Opens the folds in `root` whose ledger the reader left open. Runs before the new content
    // is first painted, so these folds appear open instead of sliding open.
    function applyPreference(root) {
        const ledgers = openLedgers();
        root.querySelectorAll(FOLD).forEach((fold) => {
            if (ledgers[fold.dataset.breakdownFold] === true) {
                fold.open = true;
            }
        });
    }

    // `toggle` does not bubble, so it is caught on the way down. The toggle that follows an
    // open by applyPreference stores what is stored already.
    document.addEventListener(
        "toggle",
        (event) => {
            const fold = event.target;
            if (fold.matches && fold.matches(FOLD) && fold.isConnected) {
                remember(fold.dataset.breakdownFold, fold.open);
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
