/* The plot kickoff wizard (plots/kickoff/_form.html): one form shown as steps.
 *
 * The form's data-step names the visible step; the stylesheet hides the
 * others. Back, Next and the progress buttons move between the steps, Skip
 * clears the step's fields first. The server re-renders the form with errors
 * on the step of the first error, so there is nothing to set up on load. */
document.addEventListener("DOMContentLoaded", function () {
    function showStep(form, step) {
        const last = Number(form.dataset.lastStep);
        step = Math.min(Math.max(step, 1), last);
        form.dataset.step = String(step);
        form.querySelectorAll("[data-plot-kickoff-goto]").forEach(function (button) {
            if (Number(button.dataset.plotKickoffGoto) === step) {
                button.setAttribute("aria-current", "step");
            } else {
                button.removeAttribute("aria-current");
            }
        });
        const title = form.querySelector(
            '[data-kickoff-step="' + step + '"] .plot-kickoff-step-title',
        );
        if (title) {
            title.focus({ preventScroll: true });
        }
    }

    function currentStep(form) {
        return Number(form.dataset.step) || 1;
    }

    document.addEventListener("click", function (event) {
        const button = event.target.closest(
            "[data-plot-kickoff-goto], [data-plot-kickoff-back], [data-plot-kickoff-next], [data-plot-kickoff-skip]",
        );
        const form = button && button.closest("[data-plot-kickoff]");
        if (!form) {
            return;
        }
        const step = currentStep(form);
        if (button.hasAttribute("data-plot-kickoff-goto")) {
            showStep(form, Number(button.dataset.plotKickoffGoto));
        } else if (button.hasAttribute("data-plot-kickoff-back")) {
            showStep(form, step - 1);
        } else {
            if (button.hasAttribute("data-plot-kickoff-skip")) {
                form.querySelectorAll(
                    '[data-kickoff-step="' + step + '"] input[type=text], [data-kickoff-step="' + step + '"] textarea',
                ).forEach(function (field) {
                    field.value = "";
                });
            }
            showStep(form, step + 1);
        }
    });

    // Enter in a text field goes to the next step instead of creating the plot early.
    document.addEventListener("keydown", function (event) {
        const form = event.target.closest && event.target.closest("[data-plot-kickoff]");
        if (!form || event.key !== "Enter" || event.target.tagName !== "INPUT") {
            return;
        }
        if (event.target.type === "text" && currentStep(form) < Number(form.dataset.lastStep)) {
            event.preventDefault();
            showStep(form, currentStep(form) + 1);
        }
    });
});
