// Wiki link suggestions for textareas outside the wiki, such as character
// notes. In a textarea with data-wiki-links-url, typing [[ opens a list of
// the world's wiki pages at the caret; typing on filters it, and choosing a
// page inserts [[slug|Label]]. A [data-wiki-link-insert] button in the same
// [data-wiki-link-field] types the [[ for touch keyboards.
(function () {
    // The [[ before the caret and what was typed after it.
    const TRIGGER = /\[\[([^[\]|\n]{0,40})$/;
    const DELAY = 120;
    // Styles the caret position depends on, copied to the measuring mirror.
    const MIRRORED = [
        "boxSizing", "width", "borderTopWidth", "borderRightWidth",
        "borderBottomWidth", "borderLeftWidth", "paddingTop", "paddingRight",
        "paddingBottom", "paddingLeft", "fontFamily", "fontSize", "fontStyle",
        "fontVariant", "fontWeight", "fontStretch", "lineHeight", "letterSpacing",
        "wordSpacing", "textIndent", "textTransform", "tabSize",
    ];

    const cache = new Map();
    let open = null; // {textarea, start, menu, pages, active}
    let timer = null;
    let controller = null;
    let menuCount = 0;

    function trigger(textarea) {
        if (textarea.selectionStart !== textarea.selectionEnd) {
            return null;
        }
        const before = textarea.value.slice(0, textarea.selectionStart);
        const match = before.match(TRIGGER);
        if (!match) {
            return null;
        }
        return {start: before.length - match[0].length, query: match[1].trim()};
    }

    // The caret's offset in the textarea's box, below its line.
    function caretOffset(textarea, position) {
        const style = getComputedStyle(textarea);
        const mirror = document.createElement("div");
        for (const property of MIRRORED) {
            mirror.style[property] = style[property];
        }
        Object.assign(mirror.style, {
            position: "absolute",
            visibility: "hidden",
            top: "0",
            left: "-9999px",
            whiteSpace: "pre-wrap",
            overflowWrap: "break-word",
        });
        mirror.textContent = textarea.value.slice(0, position);
        const marker = document.createElement("span");
        marker.textContent = "​";
        mirror.appendChild(marker);
        document.body.appendChild(mirror);
        const offset = {
            top: marker.offsetTop + marker.offsetHeight - textarea.scrollTop,
            left: marker.offsetLeft - textarea.scrollLeft,
        };
        mirror.remove();
        return offset;
    }

    function close() {
        clearTimeout(timer);
        if (controller) {
            controller.abort();
            controller = null;
        }
        if (!open) {
            return;
        }
        open.menu.remove();
        open.textarea.setAttribute("aria-expanded", "false");
        open.textarea.removeAttribute("aria-activedescendant");
        open = null;
    }

    function ensureMenu(textarea, start) {
        if (open && open.textarea === textarea && open.start === start) {
            return;
        }
        close();
        const menu = document.createElement("div");
        menu.className = "dropdown-menu show shadow";
        menu.id = `wiki-link-menu-${++menuCount}`;
        menu.setAttribute("role", "listbox");
        // Keep the focus in the textarea when a page is clicked.
        menu.addEventListener("mousedown", (event) => event.preventDefault());
        menu.addEventListener("click", (event) => {
            const item = event.target.closest("[data-index]");
            if (item) {
                choose(Number(item.dataset.index));
            }
        });
        textarea.insertAdjacentElement("afterend", menu);
        textarea.setAttribute("aria-autocomplete", "list");
        textarea.setAttribute("aria-controls", menu.id);
        textarea.setAttribute("aria-expanded", "true");
        open = {textarea, start, menu, pages: [], active: 0};
        place();
    }

    function place() {
        const {textarea, start, menu} = open;
        const caret = caretOffset(textarea, start);
        const field = textarea.parentElement;
        const top = textarea.offsetTop + Math.min(caret.top, textarea.clientHeight);
        const maxLeft = Math.max(0, field.clientWidth - menu.offsetWidth);
        menu.style.top = `${top + 2}px`;
        menu.style.left = `${Math.min(textarea.offsetLeft + caret.left, maxLeft)}px`;
    }

    function render(pages) {
        const {menu, textarea} = open;
        open.pages = pages;
        open.active = 0;
        menu.replaceChildren();
        if (!pages.length) {
            const empty = document.createElement("span");
            empty.className = "dropdown-item-text text-body-secondary small";
            empty.textContent = textarea.dataset.wikiLinksEmpty || "";
            menu.appendChild(empty);
        }
        pages.forEach((page, index) => {
            const item = document.createElement("button");
            item.type = "button";
            item.className = "dropdown-item";
            item.id = `${menu.id}-${index}`;
            item.dataset.index = index;
            item.setAttribute("role", "option");
            item.textContent = page.name;
            if (page.parent) {
                const parent = document.createElement("small");
                parent.className = "text-body-secondary ms-2";
                parent.textContent = page.parent;
                item.appendChild(parent);
            }
            menu.appendChild(item);
        });
        highlight();
        place();
    }

    function highlight() {
        const {menu, textarea, active} = open;
        menu.querySelectorAll("[data-index]").forEach((item) => {
            const isActive = Number(item.dataset.index) === active;
            item.classList.toggle("active", isActive);
            item.setAttribute("aria-selected", isActive ? "true" : "false");
            if (isActive) {
                textarea.setAttribute("aria-activedescendant", item.id);
                item.scrollIntoView({block: "nearest"});
            }
        });
    }

    function search(textarea, query) {
        const url = `${textarea.dataset.wikiLinksUrl}?q=${encodeURIComponent(query)}`;
        if (cache.has(url)) {
            render(cache.get(url));
            return;
        }
        clearTimeout(timer);
        timer = setTimeout(() => {
            if (controller) {
                controller.abort();
            }
            controller = new AbortController();
            fetch(url, {signal: controller.signal, headers: {Accept: "application/json"}})
                .then((response) => (response.ok ? response.json() : {pages: []}))
                .then((data) => {
                    cache.set(url, data.pages);
                    if (open && open.textarea === textarea) {
                        render(data.pages);
                    }
                })
                .catch((error) => {
                    if (error.name !== "AbortError") {
                        console.error("Wiki link suggestions failed", error);
                    }
                });
        }, DELAY);
    }

    function update(textarea) {
        const found = trigger(textarea);
        if (!found) {
            close();
            return;
        }
        ensureMenu(textarea, found.start);
        search(textarea, found.query);
    }

    function choose(index) {
        const page = open && open.pages[index];
        if (!page) {
            return;
        }
        const {textarea, start} = open;
        let end = textarea.selectionStart;
        if (textarea.value.startsWith("]]", end)) {
            end += 2;
        }
        const tag = `[[${page.slug}|${page.label}]]`;
        close();
        textarea.focus();
        textarea.setSelectionRange(start, end);
        // insertText keeps the browser's undo history; setRangeText is the fallback.
        if (!document.execCommand("insertText", false, tag)) {
            textarea.setRangeText(tag, start, end, "end");
            textarea.dispatchEvent(new Event("input", {bubbles: true}));
        }
    }

    function isField(element) {
        return element instanceof HTMLTextAreaElement && element.dataset.wikiLinksUrl;
    }

    document.addEventListener("input", (event) => {
        if (isField(event.target)) {
            update(event.target);
        }
    });

    // Moving the caret out of the [[ closes the list, moving it back opens it.
    document.addEventListener("click", (event) => {
        if (isField(event.target)) {
            update(event.target);
        }
    });

    document.addEventListener("keyup", (event) => {
        if (isField(event.target) && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
            update(event.target);
        }
    });

    // Captured, so Escape closes the list and not the sidebar around it.
    document.addEventListener(
        "keydown",
        (event) => {
            if (!open || event.target !== open.textarea) {
                return;
            }
            const count = open.pages.length;
            if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                if (count) {
                    const step = event.key === "ArrowDown" ? 1 : -1;
                    open.active = (open.active + step + count) % count;
                    highlight();
                }
            } else if (event.key === "Enter" || event.key === "Tab") {
                if (!count) {
                    close();
                    return;
                }
                choose(open.active);
            } else if (event.key === "Escape") {
                close();
            } else {
                return;
            }
            event.preventDefault();
            event.stopPropagation();
        },
        true,
    );

    document.addEventListener("focusout", (event) => {
        if (open && event.target === open.textarea) {
            close();
        }
    });

    document.addEventListener("click", (event) => {
        const button = event.target.closest("[data-wiki-link-insert]");
        if (!button) {
            return;
        }
        const field = button.closest("[data-wiki-link-field]");
        const textarea = field && field.querySelector("textarea[data-wiki-links-url]");
        if (!textarea) {
            return;
        }
        event.preventDefault();
        textarea.focus();
        const end = textarea.selectionEnd;
        // A space keeps the link apart from the word before it.
        const text = end && /\S/.test(textarea.value[end - 1]) ? " [[" : "[[";
        textarea.setSelectionRange(end, end);
        if (!document.execCommand("insertText", false, text)) {
            textarea.setRangeText(text, end, end, "end");
            update(textarea);
        }
    });
})();
