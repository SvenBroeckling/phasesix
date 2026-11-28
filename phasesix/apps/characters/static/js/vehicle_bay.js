// The vehicle tab's switcher (characters/fragments/vehicles.html): the chosen vehicle stays chosen when the tab
// reloads after a change (refresh-character-vehicles), per character and for this browser session. Delegated on
// the document, so the sheet, the table's panel and the campaign sidebar all keep it.
(() => {
    const key = (bay) => `vehicle-bay-${bay.dataset.vehicleBay}`;

    document.addEventListener("shown.bs.tab", (event) => {
        const bay = event.target instanceof Element && event.target.closest("[data-vehicle-bay]");
        if (bay) sessionStorage.setItem(key(bay), event.target.dataset.bsTarget);
    });

    function restore(root) {
        root.querySelectorAll("[data-vehicle-bay]").forEach((bay) => {
            const target = sessionStorage.getItem(key(bay));
            const tab = target && bay.querySelector(`.vehicle-bay-switcher [data-bs-target="${CSS.escape(target)}"]`);
            if (tab && !tab.classList.contains("active")) bootstrap.Tab.getOrCreateInstance(tab).show();
        });
    }

    document.addEventListener("htmx:afterSettle", (event) => restore(event.detail.elt));
})();
