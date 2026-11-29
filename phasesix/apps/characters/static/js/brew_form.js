// The recipe sidebar's brew form (characters/sidebar/_brew_form.html): the brew button shows
// the dice of the chosen knowledge (its pool, nothing below 1), and the hint for a pool of 0
// or less shows only while such a knowledge is chosen. The sidebar's content is fetched and
// swapped in, so the listener is delegated.
(function () {
    document.addEventListener("change", (event) => {
        const select = event.target.closest("[data-brew-knowledge]");
        if (!select) {
            return;
        }
        const form = select.closest("form");
        const option = select.selectedOptions[0];
        const pool = parseInt(option?.dataset.brewPool ?? "0", 10) || 0;
        const dice = form.querySelector("[data-brew-dice]");
        if (dice) {
            dice.textContent = String(Math.max(pool, 0));
        }
        const hint = form.querySelector("[data-brew-zero-hint]");
        if (hint) {
            hint.hidden = pool > 0;
        }
    });
})();
