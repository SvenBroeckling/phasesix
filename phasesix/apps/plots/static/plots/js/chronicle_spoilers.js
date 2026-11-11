/* The sealed GM texts of a chronicle (plots/_chronicle_spoiler.html and the cast in
 * plots/_chronicle_npcs.html), on the world's chronicle page and the library page.
 *
 * Each [data-chronicle-spoiler] holds a button ([data-chronicle-spoiler-toggle]) and its
 * text ([data-chronicle-spoiler-body], rendered hidden). The button opens and closes it,
 * by click or keyboard, and keeps aria-expanded and aria-controls current.
 *
 * The "show all spoilers" button ([data-chronicle-spoilers-toggle]) opens or closes every
 * seal of the page at once. It stays hidden when the page has no spoilers; its label
 * follows whether all of them are open, also after opening one by hand. */
document.addEventListener("DOMContentLoaded", function () {
    const seals = Array.from(document.querySelectorAll("[data-chronicle-spoiler]"))
        .map(function (seal, index) {
            const toggle = seal.querySelector("[data-chronicle-spoiler-toggle]");
            const body = seal.querySelector("[data-chronicle-spoiler-body]");
            if (!toggle || !body) {
                return null;
            }
            if (!body.id) {
                body.id = "chronicle-spoiler-" + (index + 1);
            }
            toggle.setAttribute("aria-controls", body.id);
            return { seal: seal, toggle: toggle, body: body };
        })
        .filter(Boolean);
    if (!seals.length) {
        return;
    }
    const allButton = document.querySelector("[data-chronicle-spoilers-toggle]");
    const allLabel = allButton ? allButton.querySelector("[data-chronicle-spoilers-toggle-label]") : null;

    function isOpen(item) {
        return item.toggle.getAttribute("aria-expanded") === "true";
    }

    function setOpen(item, open) {
        item.toggle.setAttribute("aria-expanded", String(open));
        item.body.hidden = !open;
        item.seal.classList.toggle("is-open", open);
    }

    function update() {
        if (!allButton) {
            return;
        }
        const open = seals.every(isOpen);
        allLabel.textContent = open ? allButton.dataset.labelClose : allButton.dataset.labelOpen;
        allButton.setAttribute("aria-pressed", String(open));
    }

    seals.forEach(function (item) {
        setOpen(item, false);
        item.toggle.addEventListener("click", function () {
            setOpen(item, !isOpen(item));
            update();
        });
    });

    if (allButton) {
        allButton.addEventListener("click", function () {
            const open = !seals.every(isOpen);
            seals.forEach(function (item) {
                setOpen(item, open);
            });
            update();
        });
        allButton.classList.remove("d-none");
        update();
    }
});
