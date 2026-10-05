// Sticky page toolbar (shared/page_toolbar.html): stuck state, tabs that fit the row, active tab in the URL hash.
// Runs after DOMContentLoaded so htmx listens for the refresh events a restored tab dispatches.
document.addEventListener("DOMContentLoaded", function () {
    const toolbar = document.querySelector("[data-page-toolbar]");
    if (!toolbar) return;

    const sentinel = toolbar.previousElementSibling;
    const tabStrip = toolbar.querySelector(".page-toolbar-tabs");

    // Sticky elements below the toolbar (index rails, card list filters) offset themselves by its height.
    function updateHeight() {
        document.documentElement.style.setProperty("--page-toolbar-height", `${toolbar.offsetHeight}px`);
    }
    updateHeight();
    if ("ResizeObserver" in window) new ResizeObserver(updateHeight).observe(toolbar);

    if (sentinel && "IntersectionObserver" in window) {
        new IntersectionObserver(([entry]) => {
            toolbar.classList.toggle("is-stuck", !entry.isIntersecting && entry.boundingClientRect.top < 0);
        }).observe(sentinel);
    }

    // Priority navigation: tabs that do not fit into the row move into the "More" menu.
    // The active tab always stays in the row, so the reader sees where they are.
    const tabList = tabStrip && tabStrip.querySelector(".nav");
    const more = tabStrip && tabStrip.querySelector(".page-toolbar-more");
    const moreMenu = more && more.querySelector(".dropdown-menu");

    function overflowEntry(link) {
        const item = document.createElement("li");
        const entry = document.createElement(link.tagName === "A" ? "a" : "button");
        entry.className = "dropdown-item";
        entry.innerHTML = link.innerHTML;
        if (link.tagName === "A") {
            entry.href = link.href;
        } else {
            entry.type = "button";
            entry.addEventListener("click", () => bootstrap.Tab.getOrCreateInstance(link).show());
        }
        item.append(entry);
        return item;
    }

    function layoutTabs() {
        const items = [...tabList.children];
        items.forEach((item) => {
            item.hidden = false;
            item.style.maxWidth = "";
        });
        more.hidden = true;
        moreMenu.replaceChildren();

        const available = tabStrip.clientWidth;
        const gap = parseFloat(getComputedStyle(tabList).columnGap) || 0;
        const widths = items.map((item) => item.offsetWidth + gap);
        if (widths.reduce((sum, width) => sum + width, 0) - gap <= available) return;

        more.hidden = false;
        const budget = available - more.offsetWidth;
        const kept = [];
        let used = 0;
        for (let index = 0; index < items.length && used + widths[index] <= budget; index++) {
            kept.push(index);
            used += widths[index];
        }
        const activeIndex = items.findIndex((item) => item.querySelector(".nav-link.active"));
        if (activeIndex >= 0 && !kept.includes(activeIndex)) {
            while (kept.length && used + widths[activeIndex] > budget) used -= widths[kept.pop()];
            kept.push(activeIndex);
            // On very narrow screens even the active tab alone is too wide: its label is shortened.
            if (widths[activeIndex] > budget) items[activeIndex].style.maxWidth = `${Math.max(budget - gap, 0)}px`;
        }

        items.forEach((item, index) => {
            if (kept.includes(index)) return;
            item.hidden = true;
            moreMenu.append(overflowEntry(item.querySelector(".nav-link")));
        });
    }

    if (tabList && more) {
        tabStrip.classList.add("has-priority-nav");
        layoutTabs();
        if ("ResizeObserver" in window) new ResizeObserver(layoutTabs).observe(tabStrip);
        document.fonts?.ready.then(layoutTabs);
        tabList.addEventListener("shown.bs.tab", layoutTabs);
    }

    // Tabs can ask their pane to reload whenever they are shown.
    toolbar.addEventListener("shown.bs.tab", (event) => {
        const refreshEvent = event.target.dataset.tabRefreshEvent;
        if (refreshEvent) document.dispatchEvent(new CustomEvent(refreshEvent));
    });

    toolbar.querySelectorAll("[data-tab-hash]").forEach((tabList) => {
        const findTab = (name) => tabList.querySelector(`[data-hash="${CSS.escape(name)}"]`);

        function showTabFromHash() {
            const name = decodeURIComponent(window.location.hash.slice(1));
            const tab = name && findTab(name);
            if (tab) bootstrap.Tab.getOrCreateInstance(tab).show();
        }

        tabList.addEventListener("shown.bs.tab", (event) => {
            const name = event.target.dataset.hash;
            if (name) history.replaceState(null, "", `#${name}`);
            // Keep the reader at the start of the new section instead of deep inside the old one.
            if (toolbar.classList.contains("is-stuck") && sentinel) {
                window.scrollTo({ top: sentinel.getBoundingClientRect().top + window.scrollY });
            }
        });

        window.addEventListener("hashchange", showTabFromHash);
        showTabFromHash();
    });
});
