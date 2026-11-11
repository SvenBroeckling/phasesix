/* The "show all spoilers" button of a chronicle (plots/_chronicle_page.html, on the
 * world's chronicle page and the library page).
 *
 * The sealed GM texts are native <details> ([data-chronicle-spoiler], see
 * plots/_chronicle_spoiler.html): each opens by click or keyboard without any
 * script, and its <summary> tells assistive technology whether it is open. This
 * script only adds the button ([data-chronicle-spoilers-toggle]) that opens or
 * closes all of them at once. It stays hidden without JavaScript or when the page
 * has no spoilers; its label and aria-pressed follow whether all of them are open,
 * also after opening one by hand. */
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
