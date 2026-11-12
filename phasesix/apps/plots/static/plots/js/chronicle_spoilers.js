/* The "show all spoilers" button of a chronicle (plots/_chronicle_page.html, on the
 * world's chronicle page and the library page).
 *
 * The sealed GM texts are native <details> ([data-chronicle-spoiler], see
 * plots/_chronicle_spoiler.html): each opens by click or keyboard without any
 * script, and its <summary> tells assistive technology whether it is open. This
 * script only adds the buttons ([data-chronicle-spoilers-toggle], one in the notice
 * on top and one in the table of contents) that open or close all of them at once.
 * They stay hidden without JavaScript or when the page has no spoilers; their label
 * and aria-pressed follow whether all of them are open, also after opening one by
 * hand. */
document.addEventListener("DOMContentLoaded", function () {
    const buttons = Array.from(document.querySelectorAll("[data-chronicle-spoilers-toggle]"));
    const spoilers = Array.from(document.querySelectorAll("[data-chronicle-spoiler]"));
    if (!buttons.length || !spoilers.length) {
        return;
    }

    function allOpen() {
        return spoilers.every(function (spoiler) {
            return spoiler.open;
        });
    }

    function update() {
        const open = allOpen();
        buttons.forEach(function (button) {
            const label = button.querySelector("[data-chronicle-spoilers-toggle-label]");
            label.textContent = open ? button.dataset.labelClose : button.dataset.labelOpen;
            button.setAttribute("aria-pressed", String(open));
        });
    }

    buttons.forEach(function (button) {
        button.addEventListener("click", function () {
            const open = !allOpen();
            spoilers.forEach(function (spoiler) {
                spoiler.open = open;
            });
            update();
        });
        button.classList.remove("d-none");
    });
    spoilers.forEach(function (spoiler) {
        spoiler.addEventListener("toggle", update);
    });
    update();
});
