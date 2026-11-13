// Plot create/edit sidebars (plots/sidebar/create_*.html, edit_material.html):
// a chosen image shows in the preview before saving, and a role suggestion
// fills the role field. The sidebars are fetched in, so handlers are delegated.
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
