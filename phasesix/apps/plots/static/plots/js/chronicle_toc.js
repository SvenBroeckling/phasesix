/* The table of contents of a chronicle (plots/_chronicle_toc.html, on the world's
 * chronicle page and the library page).
 *
 * Marks the passage being read: the last chapter, scene or appendix whose start has
 * passed the upper third of the window, together with its chapter (class "active"
 * and aria-current). Bootstrap's scrollspy lost track on the long, nested chapter
 * sections, so this follows the scroll position directly. On wide screens, where the
 * contents stand sticky beside the story and list only the marked chapter's scenes
 * ("is-following"), it also scrolls the contents, never the page, to keep the mark
 * in view. Without JavaScript the contents simply list everything. On narrow screens,
 * where the contents are folded above the story (a Bootstrap collapse), choosing an
 * entry folds them again first and then jumps, so the jump lands on the passage
 * instead of where it was before the contents closed. */
document.addEventListener("DOMContentLoaded", function () {
    const contents = document.querySelector("[data-chronicle-toc]");
    if (!contents) {
        return;
    }
    const entries = Array.from(contents.querySelectorAll('a[href^="#"]'))
        .map(function (link) {
            const scenes = link.closest(".story-toc-scenes");
            return {
                link: link,
                section: document.getElementById(decodeURIComponent(link.hash.slice(1))),
                chapter: scenes ? scenes.previousElementSibling : null,
            };
        })
        .filter(function (entry) {
            return entry.section;
        });
    if (!entries.length) {
        return;
    }
    let marked = [];
    let pending = false;

    function keepInView(link) {
        if (contents.scrollHeight <= contents.clientHeight) {
            return;
        }
        const top = link.getBoundingClientRect().top - contents.getBoundingClientRect().top;
        const bottom = top + link.offsetHeight;
        if (top < 0) {
            contents.scrollTop += top - 8;
        } else if (bottom > contents.clientHeight) {
            contents.scrollTop += bottom - contents.clientHeight + 8;
        }
    }

    function update() {
        pending = false;
        const line = window.innerHeight * 0.3;
        let current = null;
        for (const entry of entries) {
            if (entry.section.getBoundingClientRect().top > line) {
                break;
            }
            current = entry;
        }
        const links = current ? [current.chapter, current.link].filter(Boolean) : [];
        if (links.length === marked.length && links.every((link, index) => link === marked[index])) {
            return;
        }
        marked.forEach(function (link) {
            link.classList.remove("active");
            link.removeAttribute("aria-current");
        });
        links.forEach(function (link) {
            link.classList.add("active");
        });
        if (current) {
            current.link.setAttribute("aria-current", "true");
            keepInView(current.link);
        }
        marked = links;
    }

    function schedule() {
        if (!pending) {
            pending = true;
            window.requestAnimationFrame(update);
        }
    }

    // Narrow screens: fold the open contents before jumping to the chosen entry.
    const toggle = document.querySelector('[aria-controls="' + contents.id + '"]');
    contents.addEventListener("click", function (event) {
        const link = event.target.closest('a[href^="#"]');
        const target = link && document.getElementById(decodeURIComponent(link.hash.slice(1)));
        const folding = toggle && toggle.offsetParent !== null && contents.classList.contains("show");
        if (!target || !folding || !window.bootstrap) {
            return;
        }
        event.preventDefault();
        contents.addEventListener(
            "hidden.bs.collapse",
            function () {
                history.pushState(null, "", link.hash);
                target.scrollIntoView();
            },
            { once: true },
        );
        bootstrap.Collapse.getOrCreateInstance(contents, { toggle: false }).hide();
    });

    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    // Opening or closing a spoiler moves every passage below it.
    document.addEventListener("toggle", schedule, true);
    contents.classList.add("is-following");
    update();
});
