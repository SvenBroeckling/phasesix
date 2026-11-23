// The rows a homebrew or lore form edits with its object (homebrew/_formset.html): "Add" puts a
// new empty row after the others, "Remove" takes an unsaved row out again. Django numbers the
// rows of a formset 0..TOTAL_FORMS-1, so the unsaved rows after a removed one move up a place.
// Saved rows are never removed here: they have their "Delete" switch.
// Also: a foe's group size only matters for minions and hordes, so the field shows only for
// them (CSS) and a role changed to another one leaves it out of the form.
(function () {
    const GROUP_ROLES = ["minion", "horde"];

    function management(fieldset, name) {
        return fieldset.querySelector(`input[name="${fieldset.dataset.formset}-${name}"]`);
    }

    // Rewrites the row's number in every name ("<prefix>-3-name"), id ("id_<prefix>-3-name"),
    // label and reference to it.
    function renumber(row, prefix, to) {
        const pattern = new RegExp(`^(id_)?${prefix}-(?:\\d+|__prefix__)-`);
        const replacement = `$1${prefix}-${to}-`;
        const attributes = ["name", "id", "for", "aria-describedby", "aria-labelledby"];
        row.querySelectorAll("*").forEach((element) => {
            for (const attribute of attributes) {
                const value = element.getAttribute(attribute);
                if (value === null) continue;
                const changed = value
                    .split(" ")
                    .map((part) => part.replace(pattern, replacement))
                    .join(" ");
                if (changed !== value) element.setAttribute(attribute, changed);
            }
        });
    }

    function updateAdd(fieldset) {
        const total = Number(management(fieldset, "TOTAL_FORMS").value);
        const max = Number(management(fieldset, "MAX_NUM_FORMS")?.value || 1000);
        const add = fieldset.querySelector("[data-formset-add]");
        if (add) add.disabled = total >= max;
    }

    function addRow(fieldset) {
        const totalInput = management(fieldset, "TOTAL_FORMS");
        const index = Number(totalInput.value);
        const template = fieldset.querySelector("template[data-formset-empty]");
        const rows = fieldset.querySelector("[data-formset-rows]");
        const fragment = template.content.cloneNode(true);
        const row = fragment.querySelector("[data-formset-row]");
        renumber(row, fieldset.dataset.formset, index);
        rows.appendChild(fragment);
        totalInput.value = index + 1;
        updateAdd(fieldset);
        row.querySelector("input:not([type=hidden]), select, textarea")?.focus();
    }

    function removeRow(fieldset, row) {
        const prefix = fieldset.dataset.formset;
        const totalInput = management(fieldset, "TOTAL_FORMS");
        const initial = Number(management(fieldset, "INITIAL_FORMS").value);
        const rows = [...fieldset.querySelectorAll("[data-formset-rows] > [data-formset-row]")];
        const position = rows.indexOf(row);
        row.remove();
        // The unsaved rows (after the saved ones) take the numbers initial, initial + 1, ...
        rows.filter((other) => other !== row)
            .slice(initial)
            .forEach((other, offset) => renumber(other, prefix, initial + offset));
        totalInput.value = rows.length - 1;
        updateAdd(fieldset);
        // The focus goes to the row that took the removed one's place, else to "Add".
        const remaining = [...fieldset.querySelectorAll("[data-formset-rows] > [data-formset-row]")];
        const next = remaining[position] || remaining[remaining.length - 1];
        const target = next?.querySelector("[data-formset-remove]") || fieldset.querySelector("[data-formset-add]");
        target?.focus();
    }

    document.addEventListener("click", (event) => {
        if (!(event.target instanceof Element)) return;
        const add = event.target.closest("[data-formset-add]");
        if (add) {
            addRow(add.closest("[data-formset]"));
            return;
        }
        const remove = event.target.closest("[data-formset-remove]");
        if (remove) {
            removeRow(remove.closest("[data-formset]"), remove.closest("[data-formset-row]"));
        }
    });

    // A role that has no group: the group size is left out of the form (disabled, so it is not
    // sent and the server stores none); back to a minion or horde, the number typed is there
    // again. Set when the role changes and once more before the form is sent (capture phase,
    // ahead of the fetch-form and htmx handlers), so a size the foe kept from earlier under
    // another role is not sent back either.
    function syncGroupSize(form) {
        const role = form?.querySelector('select[name="role"]');
        const groupSize = form?.querySelector('input[name="group_size"]');
        if (role && groupSize) groupSize.disabled = !GROUP_ROLES.includes(role.value);
    }

    document.addEventListener("change", (event) => {
        const role = event.target;
        if (role instanceof HTMLSelectElement && role.name === "role") syncGroupSize(role.form);
    });

    document.addEventListener(
        "submit",
        (event) => {
            if (event.target instanceof HTMLFormElement) syncGroupSize(event.target);
        },
        true,
    );
})();
