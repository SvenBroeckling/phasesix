// "Canon from this plot" on a master's editor: the header button opens the
// confirm modal for the cards whose "Select" box is checked
// (curators_desk/fragments/master_plot_canon.html). Each card's own button
// opens it for that object alone (data-modal-url).
(() => {
    "use strict";

    const button = (form) => form.querySelector("[data-canon-to-lore-url]");

    document.addEventListener("change", (event) => {
        const form = event.target.closest("[data-canon-to-lore-form]");
        if (form) {
            button(form).disabled = !form.querySelector("input[name=object]:checked");
        }
    });

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-canon-to-lore-url]");
        if (!trigger) {
            return;
        }
        const form = trigger.closest("[data-canon-to-lore-form]");
        const query = new URLSearchParams();
        form.querySelectorAll("input[name=object]:checked").forEach((input) => {
            query.append("object", input.value);
        });
        document.dispatchEvent(
            new CustomEvent("modal-fetch-and-show", {
                detail: {
                    modalTitle: trigger.dataset.canonToLoreTitle,
                    modalUrl: `${trigger.dataset.canonToLoreUrl}?${query}`,
                },
            })
        );
    });
})();
