/*
 * The "Add to campaign" picker of a foe on a world wiki page
 * (campaigns/modals/foe_campaign_picker.html, loaded into the site modal).
 *
 * The filter field hides the campaigns whose name does not contain the typed text; the archived campaigns open while
 * one of them matches. An add button posts with htmx and its row comes back marked as added: the result is announced
 * and focus moves to the row's link to the campaign. A refused add shows the picker's error line.
 */
(function () {
    "use strict";

    function filterPicker(input) {
        const picker = input.closest("[data-foe-campaign-picker]");
        const query = input.value.trim().toLocaleLowerCase();
        let visible = 0;
        for (const row of picker.querySelectorAll("[data-foe-campaign-row]")) {
            row.hidden = !row.dataset.foeCampaignName.includes(query);
            if (!row.hidden) visible++;
        }
        picker.querySelector("[data-foe-campaign-none]").hidden = visible > 0;

        const archived = picker.querySelector("[data-foe-campaign-archived]");
        if (archived) {
            if (!("initiallyOpen" in archived.dataset)) {
                archived.dataset.initiallyOpen = String(archived.open);
            }
            const matches = archived.querySelector("[data-foe-campaign-row]:not([hidden])");
            archived.open = query ? Boolean(matches) : archived.dataset.initiallyOpen === "true";
        }
    }

    document.addEventListener("input", (event) => {
        if (event.target.matches("[data-foe-campaign-filter]")) filterPicker(event.target);
    });

    // A row swapped in after an add.
    document.addEventListener("htmx:load", (event) => {
        const row = event.target.closest?.("[data-foe-campaign-row]");
        const added = row?.querySelector("[data-foe-campaign-added]");
        if (!added) return;
        const picker = row.closest("[data-foe-campaign-picker]");
        picker.querySelector("[data-foe-campaign-error]").hidden = true;
        picker.querySelector("[data-foe-campaign-live]").textContent =
            `${row.querySelector(".foe-campaign-name").textContent.trim()}: ${added.textContent.trim()}`;
        row.querySelector(".foe-campaign-open")?.focus();
    });

    document.addEventListener("htmx:responseError", (event) => {
        const picker = event.target.closest?.("[data-foe-campaign-picker]");
        if (!picker) return;
        const error = picker.querySelector("[data-foe-campaign-error]");
        error.hidden = false;
        picker.querySelector("[data-foe-campaign-live]").textContent = error.textContent.trim();
    });
})();
