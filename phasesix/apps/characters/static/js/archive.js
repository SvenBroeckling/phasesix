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
    // sections that are open now stay open (apps.portal.profile).
    document.body.addEventListener("htmx:configRequest", (event) => {
        if (!event.detail.elt.matches("[data-archive-toggle]")) return;
        const open = [...document.querySelectorAll(".profile-archived .collapse.show")].map((section) => section.id);
        if (open.length) event.detail.parameters.open = open;
    });
})();
