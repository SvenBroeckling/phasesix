// Archive toggles (characters:xhr_archive, campaigns:xhr_archive) answer in place.
(function () {
    function escapeHtml(text) {
        const element = document.createElement("span");
        element.textContent = text;
        return element.innerHTML;
    }

    // The toggle's toast: the toaster sets the message as HTML, so escape it.
    document.body.addEventListener("archive-done", (event) => {
        Toast.setPlacement(TOAST_PLACEMENT.BOTTOM_LEFT);
        Toast.setMaxCount(5);
        Toast.create({
            title: event.detail.title,
            message: escapeHtml(event.detail.message),
            status: TOAST_STATUS.SUCCESS,
            timeout: 5000,
        });
    });

    // A profile card's toggle swaps the profile's lists: the "Archived"
    // sections that are open now stay open (apps.portal.profile), and the
    // focus follows the card to its new place.
    let refocus = null;
    document.body.addEventListener("htmx:configRequest", (event) => {
        const toggle = event.detail.elt;
        if (!toggle.matches("[data-archive-toggle]")) return;
        const open = [...document.querySelectorAll(".profile-archived .collapse.show")].map((section) => section.id);
        if (open.length) event.detail.parameters.open = open;
        // Only a keyboard user is scrolled along to the card.
        refocus = { key: toggle.dataset.archiveToggle, scroll: toggle.matches(":focus-visible") };
    });

    // A failed toggle swaps nothing: forget it, so the next swap keeps its focus.
    // Network errors, aborts and timeouts end in afterRequest too, without
    // ``successful``.
    document.body.addEventListener("htmx:afterRequest", (event) => {
        if (event.detail.elt.matches("[data-archive-toggle]") && !event.detail.successful) refocus = null;
    });

    document.body.addEventListener("htmx:afterSettle", () => {
        if (!refocus) return;
        const { key, scroll } = refocus;
        refocus = null;
        const toggle = document.querySelector(`[data-archive-toggle="${CSS.escape(key)}"]`);
        if (!toggle) return;
        // In a collapsed "Archived" section the card is hidden: its heading takes the focus.
        const target = toggle.closest(".collapse:not(.show)")
            ? toggle.closest(".profile-archived").querySelector(".profile-archived-toggle")
            : toggle;
        target.focus({ preventScroll: !scroll });
    });
})();
