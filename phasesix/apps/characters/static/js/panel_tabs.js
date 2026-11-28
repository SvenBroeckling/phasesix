// The character panel's tabs (characters/includes/character_panel_sections.html). The open tab's pane loads with
// the panel; any other loads its sheet fragment when its tab is first shown ("panel-shown"). Refresh events
// (refresh-fragments, refresh-character-*) reach only the panes loaded so far, so an edit fetches no pane nobody
// opened. Delegated on the document: a panel inserted later (the campaign page's character sidebar) works too.
(() => {
    document.addEventListener("shown.bs.tab", (event) => {
        const tab = event.target;
        if (!(tab instanceof Element) || !tab.closest("[data-panel-tabs]")) return;
        const pane = document.getElementById((tab.dataset.bsTarget || "").replace(/^#/, ""));
        pane?.querySelectorAll("[data-panel-loader]:not([data-panel-loaded])").forEach((loader) => {
            loader.dataset.panelLoaded = "";
            htmx.trigger(loader, "panel-shown");
        });
    });

    document.addEventListener("htmx:confirm", (event) => {
        const loader = event.detail.elt;
        if (
            loader instanceof Element
            && loader.matches("[data-panel-loader]:not([data-panel-loaded])")
            && event.detail.triggeringEvent?.type !== "panel-shown"
        ) {
            event.preventDefault();
        }
    });
})();
