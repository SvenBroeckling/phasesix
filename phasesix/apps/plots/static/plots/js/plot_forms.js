// Plot create/edit sidebars (plots/sidebar/create_*.html, edit_material.html):
// a chosen image shows in the preview before saving, a role suggestion fills
// the role field, and the variants on offer follow the lineage. The sidebars are fetched in, so handlers are delegated.
(function () {
    document.addEventListener("change", function (event) {
        const input = event.target;
        const field = input.matches && input.matches('input[type="file"]')
            ? input.closest("[data-plot-form-image]")
            : null;
        if (!field) {
            return;
        }
        const preview = field.querySelector("[data-plot-form-image-preview]");
        const sigil = field.querySelector("[data-plot-form-image-sigil]");
        const file = input.files && input.files[0];
        if (!preview || !file || !file.type.startsWith("image/")) {
            return;
        }
        if (preview.dataset.objectUrl) {
            URL.revokeObjectURL(preview.dataset.objectUrl);
        }
        preview.dataset.objectUrl = URL.createObjectURL(file);
        preview.src = preview.dataset.objectUrl;
        // The saved image's focal point does not apply to the new one.
        preview.style.objectPosition = "";
        preview.hidden = false;
        if (sigil) {
            sigil.hidden = true;
        }
        const clear = field.querySelector('input[type="checkbox"][name$="-clear"]');
        if (clear) {
            clear.checked = false;
        }
    });

    // A quick NPC's variant select (QuickNpcForm) holds the variants of every
    // lineage that has several: show those of the chosen one.
    function syncVariants(select) {
        const lineage = document.getElementById(select.dataset.plotFormLineage);
        if (!lineage) {
            return;
        }
        const variants = JSON.parse(select.dataset.plotFormVariants);
        const offered = (variants[lineage.value] || []).map(String);
        select.querySelectorAll("option").forEach(function (option) {
            const fits = !option.value || offered.includes(option.value);
            option.hidden = option.disabled = !fits;
        });
        select.querySelectorAll("optgroup").forEach(function (group) {
            group.hidden = !group.querySelector("option:not([hidden])");
        });
        if (select.value && !offered.includes(select.value)) {
            select.value = "";
        }
    }

    document.addEventListener("focusin", function (event) {
        if (event.target.matches("select[data-plot-form-variants]")) {
            syncVariants(event.target);
        }
    });

    document.addEventListener("change", function (event) {
        document.querySelectorAll("select[data-plot-form-variants]").forEach(function (select) {
            if (event.target.id === select.dataset.plotFormLineage) {
                syncVariants(select);
            }
        });
    });

    document.addEventListener("click", function (event) {
        const suggestion = event.target.closest("[data-plot-form-fill]");
        if (!suggestion) {
            return;
        }
        const target = document.getElementById(suggestion.dataset.plotFormFill);
        if (target) {
            target.value = suggestion.dataset.value;
            target.dispatchEvent(new Event("input", { bubbles: true }));
            target.focus();
        }
    });
})();
