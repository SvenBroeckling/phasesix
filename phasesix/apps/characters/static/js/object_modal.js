// Feedback in the searchable object modal (portal/_searchable_object_card_list.html):
// celebrates every added or bought object, blocks adding objects the character can only
// have once and already has, blocks spending on unaffordable cards and keeps the shown
// budget current after each purchase. The list loads its cards in pages and again after a
// search (searchable_object_card_list.js), so what was added is remembered per object
// (data-object-id) and put back on cards that come in later (object-cards:inserted).
(function () {
    // Per list element: how often each object (by data-object-id) was added in this modal.
    const addedCounts = new WeakMap();

    function countsOf(list) {
        let counts = addedCounts.get(list);
        if (!counts) {
            counts = new Map();
            addedCounts.set(list, counts);
        }
        return counts;
    }

    function formAction(form) {
        const actionInput = form.querySelector('input[name="action"]');
        return actionInput ? actionInput.value : "add";
    }

    function budgetContext(form) {
        const list = form.closest(".searchable-object-card-list[data-budget-available]");
        const card = form.closest(".searchable-object-card[data-budget-cost]");
        if (!list || !card || formAction(form) !== list.dataset.budgetSpendAction) {
            return null;
        }
        return { list, card, cost: Number(card.dataset.budgetCost) || 0 };
    }

    function ownedContext(form) {
        const list = form.closest(".searchable-object-card-list[data-unique-objects]");
        const card = form.closest(".searchable-object-card");
        if (!list || !card) {
            return null;
        }
        return { list, card };
    }

    function available(list) {
        return Number(list.dataset.budgetAvailable) || 0;
    }

    function restartAnimation(element, className) {
        if (!element) {
            return;
        }
        element.classList.remove(className);
        void element.offsetWidth; // restart the CSS animation on repeated clicks
        element.classList.add(className);
    }

    function showMessage(list, text) {
        const message = list.querySelector("[data-budget-message]");
        if (message) {
            message.textContent = text;
        }
    }

    function announce(list, text) {
        const announcer = list.querySelector("[data-object-announcer]");
        if (announcer) {
            announcer.textContent = text;
        }
    }

    function setAvailable(list, value, spent) {
        list.dataset.budgetAvailable = value;
        const display = list.querySelector("[data-budget-display]");
        if (display) {
            display.textContent = value;
        }
        const delta = list.querySelector("[data-budget-delta]");
        if (delta) {
            delta.textContent = `−${spent}`;
            restartAnimation(delta, "is-visible");
        }
        list.querySelectorAll(".searchable-object-card[data-budget-cost]").forEach((card) => {
            card.classList.toggle("is-unaffordable", Number(card.dataset.budgetCost) > value);
        });
    }

    function deny(context) {
        const missing = context.cost - available(context.list);
        const amount = `${missing} ${context.list.dataset.budgetUnit || ""}`.trim();
        const text = context.list.dataset.budgetMissingTemplate.replace("{missing}", amount);
        showMessage(context.list, text);
        announce(context.list, text);
        restartAnimation(context.card, "is-denied");
        restartAnimation(context.list.querySelector(".object-budget"), "is-denied");
    }

    function denyOwned(context) {
        showMessage(context.list, context.list.dataset.ownedLabel);
        announce(context.list, context.list.dataset.ownedLabel);
        restartAnimation(context.card, "is-denied");
    }

    function childElement(card, className, html) {
        let element = card.querySelector(`:scope > .${className}`);
        if (!element) {
            element = document.createElement("span");
            element.className = className;
            element.setAttribute("aria-hidden", "true");
            element.innerHTML = html;
            card.prepend(element);
        }
        return element;
    }

    function showTally(card, count) {
        const tally = childElement(card, "object-card-tally", '<i class="fas fa-check" aria-hidden="true"></i> <span></span>');
        tally.querySelector("span").textContent = `×${count}`;
    }

    function celebrate(list, card, label, spent) {
        const id = card.dataset.objectId;
        const counts = countsOf(list);
        const count = ((id ? counts.get(id) : 0) || Number(card.dataset.addedCount) || 0) + 1;
        card.dataset.addedCount = count;
        if (id) {
            counts.set(id, count);
        }

        const stamp = childElement(
            card,
            "object-card-stamp",
            '<i class="fas fa-check" aria-hidden="true"></i><span class="object-card-stamp-label"></span>',
        );
        const cost = `${spent} ${list.dataset.budgetUnit || ""}`.trim();
        stamp.querySelector(".object-card-stamp-label").textContent = spent ? `${label} −${cost}` : label;

        showTally(card, count);

        restartAnimation(card, "is-added");
        restartAnimation(stamp, "is-visible");
        announce(list, count > 1 ? `${label} ×${count}` : label);
    }

    // Capture phase, so this runs before fetch_form.js sends the form.
    document.addEventListener(
        "submit",
        (event) => {
            const owned = ownedContext(event.target);
            if (owned && owned.card.classList.contains("is-owned")) {
                event.preventDefault();
                event.stopImmediatePropagation();
                denyOwned(owned);
                return;
            }
            const context = budgetContext(event.target);
            if (context && context.cost > available(context.list)) {
                event.preventDefault();
                event.stopImmediatePropagation();
                deny(context);
            }
        },
        true,
    );

    document.addEventListener("fetch-form:success", (event) => {
        const form = event.target;
        const list = form.closest(".searchable-object-card-list");
        const card = form.closest(".searchable-object-card");
        if (!list || !card) {
            return;
        }

        const context = budgetContext(form);
        const spent = context ? context.cost : 0;
        if (spent) {
            showMessage(list, "");
            setAvailable(list, available(list) - spent, spent);
        }

        const label = formAction(form) === "buy" ? list.dataset.boughtLabel : list.dataset.addedLabel;
        celebrate(list, card, label, spent);
        if (list.hasAttribute("data-unique-objects")) {
            card.classList.add("is-owned");
        }
    });

    // Cards that came in after a search or with "Show more": the tally of what was added
    // here and the affordability against the budget as it stands now, without animations.
    document.addEventListener("object-cards:inserted", (event) => {
        const list = event.target.closest(".searchable-object-card-list");
        const container = event.detail && event.detail.container;
        if (!list || !container) {
            return;
        }
        const counts = addedCounts.get(list);
        const budget = list.hasAttribute("data-budget-available") ? available(list) : null;
        container.querySelectorAll(".searchable-object-card").forEach((card) => {
            const count = counts && counts.get(card.dataset.objectId);
            if (count) {
                card.dataset.addedCount = count;
                showTally(card, count);
                if (list.hasAttribute("data-unique-objects")) {
                    card.classList.add("is-owned");
                }
            }
            if (budget !== null && card.hasAttribute("data-budget-cost")) {
                card.classList.toggle("is-unaffordable", Number(card.dataset.budgetCost) > budget);
            }
        });
    });
})();
