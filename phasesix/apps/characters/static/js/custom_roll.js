// Custom roll in the dice sidebar (characters/sidebar/_custom_roll.html).
// The sidebar's content is fetched and swapped in, so everything is bound by delegation.
// The roll button is an ordinary `.dice-roll`: campaign_socket.js sends its data-dice-*
// attributes, which this script keeps on the chosen number of dice.
(function () {
    const MIN_DICE = 1;

    function widgetOf(element) {
        return element.closest("[data-custom-roll]");
    }

    function clamp(widget, value) {
        const input = widget.querySelector("[data-custom-roll-input]");
        const max = parseInt(input.max, 10) || 36;
        if (!Number.isFinite(value)) {
            return null;
        }
        return Math.min(Math.max(Math.round(value), MIN_DICE), max);
    }

    function setCount(widget, value, {updateInput = true} = {}) {
        const count = clamp(widget, value);
        const button = widget.querySelector("[data-custom-roll-button]");
        const input = widget.querySelector("[data-custom-roll-input]");
        if (count === null) {
            button.disabled = true;
            return;
        }
        button.disabled = false;
        if (updateInput) {
            input.value = count;
        }
        const roll = `${count}d6`;
        button.dataset.diceRoll = roll;
        button.dataset.diceHeader = roll;
        // The label in the page's language ("5W6" in German); the roll itself stays "5d6".
        const label = widget.querySelector("[data-custom-roll-label]");
        label.textContent = `${count}${label.dataset.customRollDie || "d6"}`;
        // campaign_socket.js reads the attributes through jQuery's .data(), which caches them.
        if (window.jQuery) {
            window.jQuery(button).removeData();
        }
        widget.querySelectorAll("[data-custom-roll-pick]").forEach((pick) => {
            pick.setAttribute("aria-pressed", String(parseInt(pick.dataset.customRollPick, 10) === count));
        });
    }

    function currentCount(widget) {
        return parseInt(widget.querySelector("[data-custom-roll-input]").value, 10);
    }

    document.addEventListener("click", (event) => {
        const pick = event.target.closest("[data-custom-roll-pick]");
        if (pick && widgetOf(pick)) {
            setCount(widgetOf(pick), parseInt(pick.dataset.customRollPick, 10));
            return;
        }
        const step = event.target.closest("[data-custom-roll-step]");
        if (step && widgetOf(step)) {
            const widget = widgetOf(step);
            const count = currentCount(widget);
            const delta = parseInt(step.dataset.customRollStep, 10);
            setCount(widget, Number.isFinite(count) ? count + delta : MIN_DICE);
        }
    });

    document.addEventListener("input", (event) => {
        const input = event.target.closest("[data-custom-roll-input]");
        if (input && widgetOf(input)) {
            setCount(widgetOf(input), parseInt(input.value, 10), {updateInput: false});
        }
    });

    document.addEventListener("change", (event) => {
        const input = event.target.closest("[data-custom-roll-input]");
        if (input && widgetOf(input)) {
            setCount(widgetOf(input), parseInt(input.value, 10));
        }
    });

    // Enter in the number field rolls, as the button does.
    document.addEventListener("keydown", (event) => {
        const input = event.target.closest("[data-custom-roll-input]");
        if (input && widgetOf(input) && event.key === "Enter") {
            event.preventDefault();
            const widget = widgetOf(input);
            setCount(widget, parseInt(input.value, 10));
            const button = widget.querySelector("[data-custom-roll-button]");
            if (!button.disabled) {
                button.click();
            }
        }
    });
})();
