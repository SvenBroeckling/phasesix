// The searchable object card list (portal/_searchable_object_card_list.html): the rules and
// material pages and the "add" modals of characters and campaigns.
//
// The server renders the open tab's first cards; every other tab loads its cards when it is
// shown (?pane=<key>), 30 at a time with "Show more". The search and the filters ask the server
// (?search=1): it answers with the number of matches of every tab, the tab to show and that
// tab's first cards, and the list hides the tabs without matches. The URLs and the answers are
// described in .claude-herdr/contract-L1.md (CharacterObject in apps/characters/character_objects.py).
//
// The helpers up to the "page wiring" mark are pure, so the node tests (js_tests) run them
// without a page.

const SEARCH_DELAY_MS = 250;

/**
 * The URL of the list (`base`, its data-list-url with the query it already has) with the
 * search's normalised `query` string and the `extra` parameters on top. Empty values are left
 * out. Returns the path and query, as the base is a path.
 */
function cardListUrl(base, query = "", extra = {}) {
    const url = new URL(base, "http://list.invalid");
    for (const [name, value] of new URLSearchParams(query)) {
        url.searchParams.append(name, value);
    }
    for (const [name, value] of Object.entries(extra)) {
        if (value !== null && value !== undefined && value !== "") {
            url.searchParams.set(name, String(value));
        }
    }
    return url.pathname + url.search;
}

/**
 * The parameters of a search request: the search text, the chosen filters (`filters` as
 * [name, value] pairs of the filter form; "" is "Any" and left out) and the open tab.
 */
function searchParams(q, filters, open) {
    const params = { search: 1 };
    if (q.trim() !== "") {
        params.q = q;
    }
    for (const [name, value] of filters) {
        if (value !== "" && !(name in params)) {
            params[name] = value;
        }
    }
    if (open) {
        params.open = open;
    }
    return params;
}

/**
 * Which tabs a search answer hides: `{key: hidden}` for every pane in its counts. A tab hides
 * exactly when the search or a filter narrows the list and it has no match, so without
 * narrowing even an empty tab (a spell origin without spells) stays.
 */
function hiddenPanes(answer) {
    const hidden = {};
    for (const [key, count] of Object.entries(answer.counts || {})) {
        hidden[key] = Boolean(answer.narrowed) && count === 0;
    }
    return hidden;
}

/**
 * Whether the list says "Nothing matches": the search or a filter narrows a list that has
 * objects, and no tab has a match. A match in the homebrew tab alone counts too, although
 * that tab never opens by itself.
 */
function showsEmptyState(answer, hasObjects) {
    const matches = Object.values(answer.counts || {}).reduce((sum, count) => sum + count, 0);
    return Boolean(answer.narrowed) && hasObjects && matches === 0;
}

/** Whether a pane holds the cards of the current search (`query`): loaded for exactly that query. */
function paneIsFresh(pane, query) {
    return pane.loaded && pane.query === query;
}

/**
 * Whether a failed tab load shows its error and "Try again": not when the load was cancelled
 * (a newer load of the tab, a search), was replaced by a newer load, or a search started
 * meanwhile, which fills or re-marks the panes itself.
 */
function loadFailureShowsError(aborted, stillCurrent, sameQuery) {
    return !aborted && stillCurrent && sameQuery;
}

// ---- page wiring ----

if (typeof document !== "undefined") {
    (function () {
        // Per list element: the current search's query string (as the server normalised it),
        // its debounce timer and request, and the running pane loads.
        const states = new WeakMap();

        function stateOf(list) {
            let state = states.get(list);
            if (!state) {
                state = { query: "", timer: null, search: null, paneLoads: new Map() };
                states.set(list, state);
            }
            return state;
        }

        function listOf(element) {
            return element.closest(".searchable-object-card-list");
        }

        function panes(list) {
            return list.querySelectorAll("[data-pane]");
        }

        function paneByKey(list, key) {
            return [...panes(list)].find((pane) => pane.dataset.pane === key) || null;
        }

        function navItem(list, key) {
            return [...list.querySelectorAll("[data-pane-nav]")].find((item) => item.dataset.paneNav === key) || null;
        }

        function gridOf(pane) {
            return pane.querySelector(".searchable-object-card-list-grid");
        }

        /** The key of the open tab: a pane key, "create", or null. */
        function openKey(list) {
            const link = list.querySelector(".searchable-object-card-list-nav-item .nav-link.active");
            if (!link) {
                return null;
            }
            const item = link.closest(".searchable-object-card-list-nav-item");
            if (item.dataset.paneNav) {
                return item.dataset.paneNav;
            }
            return item.id === "nav-item-create" ? "create" : null;
        }

        function filterEntries(list) {
            const form = list.querySelector("[data-card-filters]");
            return form ? [...new FormData(form).entries()] : [];
        }

        /** Shows on the phone's filter toggle how many filters are chosen, as they fold away there. */
        function setFilterCount(list, filters) {
            const count = list.querySelector("[data-card-filters-count]");
            const number = count?.querySelector("[data-card-filters-count-number]");
            if (number) {
                const chosen = filters.filter(([, value]) => value !== "").length;
                number.textContent = chosen ? String(chosen) : "";
                count.hidden = !chosen;
            }
        }

        function setMobileToggle(list, link) {
            const toggle = list.querySelector(".btn-searchable-object-card-list-mobile-nav-toggle");
            if (toggle && link) {
                toggle.textContent = link.textContent.trim();
            }
        }

        function setBusy(element, busy) {
            if (!element) {
                return;
            }
            if (busy) {
                element.setAttribute("aria-busy", "true");
            } else {
                element.removeAttribute("aria-busy");
            }
        }

        /** Tells object_modal.js (and anything else) that cards came into `pane`. */
        function announceInserted(pane) {
            pane.dispatchEvent(
                new CustomEvent("object-cards:inserted", { bubbles: true, detail: { container: gridOf(pane) } }),
            );
        }

        function clearLoadError(pane) {
            pane.querySelector("[data-pane-error]")?.remove();
        }

        /** A failed tab load says so in the tab, with a button that loads it again. */
        function showLoadError(list, pane) {
            clearLoadError(pane);
            const box = document.createElement("div");
            box.className = "searchable-object-card-list-load-error alert alert-warning d-flex flex-wrap align-items-center gap-2";
            box.setAttribute("role", "alert");
            box.dataset.paneError = "";
            const text = document.createElement("span");
            text.textContent = list.dataset.loadErrorLabel || "The cards could not be loaded.";
            const retry = document.createElement("button");
            retry.type = "button";
            retry.className = "btn btn-sm btn-outline-primary";
            retry.dataset.paneRetry = "";
            retry.textContent = list.dataset.retryLabel || "Try again";
            box.append(text, retry);
            pane.insertBefore(box, gridOf(pane));
        }

        function fillPane(pane, html, query) {
            clearLoadError(pane);
            gridOf(pane).innerHTML = html;
            pane.setAttribute("data-loaded", "");
            pane.dataset.query = query;
            announceInserted(pane);
            observeSentinels(pane);
        }

        function stopPaneLoads(list) {
            const state = stateOf(list);
            for (const controller of state.paneLoads.values()) {
                controller.abort();
            }
            state.paneLoads.clear();
        }

        /** Loads the first cards of `pane` for the current search. */
        function loadPane(list, pane) {
            const state = stateOf(list);
            const key = pane.dataset.pane;
            state.paneLoads.get(key)?.abort();
            const controller = new AbortController();
            state.paneLoads.set(key, controller);
            const query = state.query;
            clearLoadError(pane);
            setBusy(pane, true);
            fetch(cardListUrl(list.dataset.listUrl, query, { pane: key }), { signal: controller.signal })
                .then((response) => (response.ok ? response.text() : Promise.reject(response.status)))
                .then((html) => {
                    // A search that started meanwhile fills or re-marks the panes itself.
                    if (state.query === query) {
                        fillPane(pane, html, query);
                    }
                })
                .catch(() => {
                    // Not marked loaded, so opening the tab again also retries.
                    const current = state.paneLoads.get(key) === controller;
                    if (loadFailureShowsError(controller.signal.aborted, current, state.query === query)) {
                        showLoadError(list, pane);
                    }
                })
                .finally(() => {
                    if (state.paneLoads.get(key) === controller) {
                        state.paneLoads.delete(key);
                        setBusy(pane, false);
                    }
                });
        }

        /** "Show more": the next cards of the sentinel's pane take the sentinel's place. */
        function loadMore(sentinel) {
            if (sentinel.dataset.loading) {
                return;
            }
            const pane = sentinel.closest("[data-pane]");
            const list = pane && listOf(pane);
            if (!list) {
                return;
            }
            const button = sentinel.querySelector("[data-pane-more-button]");
            sentinel.dataset.loading = "true";
            if (button) {
                button.disabled = true;
            }
            setBusy(pane, true);
            const query = pane.dataset.query || "";
            const url = cardListUrl(list.dataset.listUrl, query, { pane: pane.dataset.pane, offset: sentinel.dataset.offset });
            fetch(url)
                .then((response) => (response.ok ? response.text() : Promise.reject(response.status)))
                .then((html) => {
                    // A search may have replaced the pane's cards meanwhile.
                    if (!sentinel.isConnected || pane.dataset.query !== query) {
                        return;
                    }
                    sentinel.insertAdjacentHTML("afterend", html);
                    sentinel.remove();
                    announceInserted(pane);
                    observeSentinels(pane);
                })
                .catch(() => {
                    delete sentinel.dataset.loading;
                    if (button) {
                        button.disabled = false;
                    }
                })
                .finally(() => setBusy(pane, false));
        }

        // "Show more" also loads by itself once its button nears the visible part of the list.
        const sentinelObserver =
            typeof IntersectionObserver === "undefined"
                ? null
                : new IntersectionObserver(
                      (entries) => {
                          for (const entry of entries) {
                              if (entry.isIntersecting) {
                                  sentinelObserver.unobserve(entry.target);
                                  loadMore(entry.target);
                              }
                          }
                      },
                      { rootMargin: "400px 0px" },
                  );

        function observeSentinels(root) {
            if (!sentinelObserver) {
                return;
            }
            const sentinels = root.matches?.("[data-pane-more]") ? [root] : root.querySelectorAll("[data-pane-more]");
            for (const sentinel of sentinels) {
                if (listOf(sentinel)) {
                    sentinelObserver.observe(sentinel);
                }
            }
        }

        /** Applies a search answer: the tabs to hide, the cards of the tab to show, the empty state. */
        function applySearch(list, answer) {
            const state = stateOf(list);
            state.query = answer.query || "";
            const hidden = hiddenPanes(answer);
            for (const pane of panes(list)) {
                const key = pane.dataset.pane;
                const hide = hidden[key] === true;
                pane.classList.toggle("d-none", hide);
                navItem(list, key)?.classList.toggle("d-none", hide);
            }
            if (answer.open && answer.open !== "create") {
                const pane = paneByKey(list, answer.open);
                if (pane) {
                    fillPane(pane, answer.html || "", state.query);
                    const link = navItem(list, answer.open)?.querySelector(".nav-link");
                    if (link) {
                        // Shown after it is filled, so showing it loads nothing more.
                        if (!link.classList.contains("active")) {
                            bootstrap.Tab.getOrCreateInstance(link).show();
                        }
                        setMobileToggle(list, link);
                    }
                }
            }
            const empty = list.querySelector("[data-card-filters-empty]");
            if (empty) {
                empty.hidden = !showsEmptyState(answer, list.hasAttribute("data-has-objects"));
            }
        }

        /** Asks the server for the matches of the search and the filters; a newer search cancels it. */
        function search(list) {
            const state = stateOf(list);
            clearTimeout(state.timer);
            state.timer = null;
            state.search?.abort();
            stopPaneLoads(list);
            const controller = new AbortController();
            state.search = controller;
            const input = list.querySelector(".search-objects-input");
            const filters = filterEntries(list);
            setFilterCount(list, filters);
            const params = searchParams(input ? input.value : "", filters, openKey(list));
            const content = list.querySelector(".tab-content");
            setBusy(content, true);
            list.classList.add("is-searching");
            fetch(cardListUrl(list.dataset.listUrl, "", params), {
                signal: controller.signal,
                headers: { Accept: "application/json" },
            })
                .then((response) => (response.ok ? response.json() : Promise.reject(response.status)))
                .then((answer) => applySearch(list, answer))
                .catch(() => {})
                .finally(() => {
                    if (state.search === controller) {
                        state.search = null;
                        setBusy(content, false);
                        list.classList.remove("is-searching");
                    }
                });
        }

        function searchable(element) {
            const list = listOf(element);
            return list && list.dataset.listUrl ? list : null;
        }

        document.addEventListener("input", (event) => {
            if (!event.target.matches(".search-objects-input")) {
                return;
            }
            const list = searchable(event.target);
            if (!list) {
                return;
            }
            const state = stateOf(list);
            clearTimeout(state.timer);
            state.timer = setTimeout(() => search(list), SEARCH_DELAY_MS);
        });

        document.addEventListener("change", (event) => {
            if (!event.target.closest("[data-card-filters]")) {
                return;
            }
            const list = searchable(event.target);
            if (list) {
                search(list);
            }
        });

        // The filters live in a form only to group their radios; Enter never submits it.
        document.addEventListener("submit", (event) => {
            if (event.target.matches("[data-card-filters]")) {
                event.preventDefault();
            }
        });

        document.addEventListener("click", (event) => {
            const clear = event.target.closest("[data-card-filters-clear]");
            if (clear) {
                const list = searchable(clear);
                if (!list) {
                    return;
                }
                const input = list.querySelector(".search-objects-input");
                if (input) {
                    input.value = "";
                }
                list.querySelector("[data-card-filters]")?.reset();
                search(list);
                input?.focus();
                return;
            }

            const retry = event.target.closest("[data-pane-retry]");
            if (retry) {
                const pane = retry.closest("[data-pane]");
                const list = pane && searchable(pane);
                if (list) {
                    loadPane(list, pane);
                }
                return;
            }

            const more = event.target.closest("[data-pane-more-button]");
            if (more) {
                const sentinel = more.closest("[data-pane-more]");
                if (sentinel) {
                    loadMore(sentinel);
                }
                return;
            }

            // A chosen tab closes the phone's category menu, whose button then names the tab.
            const item = event.target.closest(".searchable-object-card-list-nav-item");
            const list = item && listOf(item);
            if (list) {
                const menu = list.querySelector("#searchable-object-card-list-mobile-nav");
                if (menu) {
                    bootstrap.Collapse.getOrCreateInstance(menu, { toggle: false }).hide();
                }
                setMobileToggle(list, item.querySelector(".nav-link"));
            }
        });

        // A tab whose cards are missing or belong to another search loads them as it opens.
        document.addEventListener("show.bs.tab", (event) => {
            const list = searchable(event.target);
            if (!list) {
                return;
            }
            const pane = list.querySelector(event.target.getAttribute("href"));
            if (!pane || !pane.dataset.pane) {
                return;
            }
            const fresh = paneIsFresh(
                { loaded: pane.hasAttribute("data-loaded"), query: pane.dataset.query || "" },
                stateOf(list).query,
            );
            if (!fresh) {
                loadPane(list, pane);
            }
        });

        // A list opened with filters chosen (data-preset-search: the body tab's per-socket add,
        // ?socket=) searches once at the start, so its tabs and counts follow the filters too.
        function startPresetSearches(root) {
            const lists = root.matches?.("[data-preset-search]")
                ? [root]
                : [...root.querySelectorAll("[data-preset-search]")];
            for (const list of lists) {
                list.removeAttribute("data-preset-search");
                search(list);
            }
        }

        // "Show more" of panes the server rendered: in the page, and in modals and sidebars
        // filled later.
        observeSentinels(document);
        startPresetSearches(document);
        if (typeof MutationObserver !== "undefined") {
            new MutationObserver((records) => {
                for (const record of records) {
                    for (const node of record.addedNodes) {
                        if (node.nodeType === 1) {
                            observeSentinels(node);
                            startPresetSearches(node);
                        }
                    }
                }
            }).observe(document.documentElement, { childList: true, subtree: true });
        }
    })();
}
