// The vehicle tab (characters/fragments/vehicles.html, _vehicle_panel.html). Delegated on the document, so the
// sheet, the table's panels and the campaign sidebar all get it.
// - The switcher: the chosen vehicle stays chosen when the tab reloads after a change (refresh-character-vehicles),
//   per character and for this browser session.
// - The name: an inline editor (modals_sidebars/js/inline_edit.js). The ⋮ menu's "Rename" and Space (the name is a
//   role="button") open it too; a saved name updates the switcher's tab, without reloading the tab.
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

    const openName = (region) =>
        region.dispatchEvent(new CustomEvent("inline-edit:open", { bubbles: true, detail: { select: true } }));

    document.addEventListener("click", (event) => {
        const item = event.target instanceof Element && event.target.closest("[data-vehicle-rename]");
        if (!item) return;
        const region = document.querySelector(`[data-vehicle-name="${CSS.escape(item.dataset.vehicleRename)}"]`);
        // After the menu has closed and given focus back to its toggle.
        if (region) setTimeout(() => openName(region), 0);
    });

    document.addEventListener("keydown", (event) => {
        if (event.key !== " " || !(event.target instanceof Element) || !event.target.matches("[data-vehicle-name]")) return;
        event.preventDefault();
        openName(event.target);
    });

    document.addEventListener("inline-edit:saved", (event) => {
        const region = event.target instanceof Element && event.target.closest("[data-vehicle-name]");
        if (!region) return;
        const name = region.querySelector("[data-inline-edit-display]").textContent;
        const tab = document.querySelector(`#vehicle-tab-${CSS.escape(region.dataset.vehicleName)} > span`);
        if (tab) tab.textContent = name;
        region.closest(".vehicle-panel")?.setAttribute("aria-label", name);
    });
})();
