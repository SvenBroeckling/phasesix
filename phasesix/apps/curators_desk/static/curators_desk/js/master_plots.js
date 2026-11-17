/*
 * The world chips of the curators desk's master plots tab (curators_desk/fragments/master_plots.html).
 *
 * "All" or one world: the chip is pressed (aria-pressed, btn-primary) and the other worlds' sections are hidden.
 * The choice is kept in sessionStorage, so it outlives the tab's htmx refreshes (after a Play order save, a publish,
 * a delete); it is applied again right after each swap, before the browser paints. A world that is gone falls back
 * to "All". Without storage the tab simply starts at "All".
 */
(function () {
    "use strict";

    const KEY = "curators-desk-master-plots-world";

    function stored() {
        try {
            return sessionStorage.getItem(KEY) || "";
        } catch (error) {
            return "";
        }
    }

    function store(world) {
        try {
            if (world) sessionStorage.setItem(KEY, world);
            else sessionStorage.removeItem(KEY);
        } catch (error) {
            // Private mode or blocked storage: the choice lasts until the next refresh.
        }
    }

    function apply(filter, world) {
        const container = filter.parentElement;
        const chips = [...filter.querySelectorAll("[data-master-plot-world]")];
        if (!chips.some((chip) => chip.dataset.masterPlotWorld === world)) world = "";
        for (const chip of chips) {
            const pressed = chip.dataset.masterPlotWorld === world;
            chip.setAttribute("aria-pressed", String(pressed));
            chip.classList.toggle("btn-primary", pressed);
            chip.classList.toggle("btn-outline-primary", !pressed);
        }
        for (const section of container.querySelectorAll("[data-master-plot-world-section]")) {
            section.hidden = Boolean(world) && section.dataset.masterPlotWorldSection !== world;
        }
        return world;
    }

    document.addEventListener("click", (event) => {
        const chip = event.target.closest("[data-master-plot-filter] [data-master-plot-world]");
        if (!chip) return;
        const filter = chip.closest("[data-master-plot-filter]");
        store(apply(filter, chip.dataset.masterPlotWorld));
    });

    // The tab arrives (and comes back after every refresh) as an htmx swap.
    document.addEventListener("htmx:afterSwap", (event) => {
        const filter = event.detail.target.querySelector?.("[data-master-plot-filter]");
        if (filter) apply(filter, stored());
    });
})();
