/* The "show all spoilers" button of a chronicle (plots/_chronicle_page.html, on the
 * world's chronicle page and the library page).
 *
 * It opens or closes every [data-chronicle-spoiler] block of the page at once.
 * It stays hidden without JavaScript or when the page has no spoilers; its
 * label follows whether all spoilers are open, also after opening one by hand. */
document.addEventListener("DOMContentLoaded", function () {
    const button = document.querySelector("[data-chronicle-spoilers-toggle]");
    const spoilers = Array.from(document.querySelectorAll("[data-chronicle-spoiler]"));
    if (!button || !spoilers.length) {
        return;
    }
    const label = button.querySelector("[data-chronicle-spoilers-toggle-label]");

    function allOpen() {
        return spoilers.every(function (spoiler) {
            return spoiler.open;
        });
    }

    function update() {
        const open = allOpen();
        label.textContent = open ? button.dataset.labelClose : button.dataset.labelOpen;
        button.setAttribute("aria-pressed", String(open));
    }

    button.addEventListener("click", function () {
        const open = !allOpen();
        spoilers.forEach(function (spoiler) {
            spoiler.open = open;
        });
        update();
    });
    spoilers.forEach(function (spoiler) {
        spoiler.addEventListener("toggle", update);
    });
    button.classList.remove("d-none");
    update();
});
