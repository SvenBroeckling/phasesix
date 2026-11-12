// The search palette (search/palette.html): Ctrl/Cmd+K or any [data-search-palette] opens it.
// HTMX loads the hits as you type; the arrow keys move the active option and its preview,
// Enter opens it, Ctrl/Cmd+Enter (or Enter without an active option) the results page.
// Recent searches live in this browser only.
(function () {
  const modalEl = document.getElementById("search-palette");
  if (!modalEl) return;
  const input = modalEl.querySelector(".search-palette-input");
  const results = modalEl.querySelector("#search-palette-results");
  const allLink = modalEl.querySelector("[data-search-all]");
  const resultsUrl = allLink.getAttribute("href");
  const modal = () => bootstrap.Modal.getOrCreateInstance(modalEl);
  // In a table panel (an iframe) a hit opens in a new tab instead of replacing the panel.
  const embedded = window.top !== window.self;
  const RECENT_KEY = "phasesix.search.recent";
  const RECENT_MAX = 6;
  const MIN_LENGTH = 2;

  if (/Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent)) {
    document.querySelectorAll("[data-search-modifier]").forEach((kbd) => (kbd.textContent = "⌘"));
  }

  // Recent searches: a convenience in this browser, so every storage access may fail.
  function recent() {
    try {
      const saved = JSON.parse(window.localStorage.getItem(RECENT_KEY) || "[]");
      return Array.isArray(saved) ? saved.filter((q) => typeof q === "string") : [];
    } catch {
      return [];
    }
  }

  function remember(query) {
    query = (query || "").trim();
    if (query.length < MIN_LENGTH) return;
    const list = [query, ...recent().filter((q) => q.toLowerCase() !== query.toLowerCase())];
    try {
      window.localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, RECENT_MAX)));
    } catch {
      // Storage blocked: nothing to remember.
    }
  }

  function showRecent(root) {
    root.querySelectorAll("[data-search-recent]").forEach((block) => {
      const list = block.querySelector("ul");
      const queries = recent();
      list.replaceChildren(
        ...queries.map((query) => {
          const item = document.createElement("li");
          const link = document.createElement("a");
          link.href = resultsUrl + "?q=" + encodeURIComponent(query);
          link.dataset.searchRecent = query;
          const icon = document.createElement("i");
          icon.className = "fas fa-history";
          icon.setAttribute("aria-hidden", "true");
          link.append(icon, document.createTextNode(query));
          item.append(link);
          return item;
        }),
      );
      block.hidden = !queries.length;
    });
  }

  function open() {
    const other = document.querySelector(".modal.show:not(#search-palette)");
    if (other) return; // Another dialog is open: stay out of its way.
    modal().show();
  }

  function search(query) {
    input.value = query;
    syncAllLink();
    htmx.trigger(input, "search");
    input.focus();
  }

  function go(url, query) {
    remember(query ?? input.value);
    if (embedded) {
      window.open(url, "_blank", "noopener");
    } else {
      window.location.assign(url);
    }
  }

  function syncAllLink() {
    const query = input.value.trim();
    allLink.href = query ? resultsUrl + "?q=" + encodeURIComponent(query) : resultsUrl;
  }

  const options = () => [...results.querySelectorAll("[role=option]")];

  function activate(option) {
    options().forEach((o) => {
      const on = o === option;
      o.classList.toggle("active", on);
      o.setAttribute("aria-selected", on ? "true" : "false");
    });
    if (!option) {
      input.removeAttribute("aria-activedescendant");
      return;
    }
    input.setAttribute("aria-activedescendant", option.id);
    option.scrollIntoView({ block: "nearest" });
    results.querySelectorAll(".search-preview").forEach((preview) => {
      preview.hidden = preview.id !== option.dataset.preview;
    });
  }

  modalEl.addEventListener("shown.bs.modal", () => {
    input.focus();
    input.select();
  });
  modalEl.addEventListener("show.bs.modal", () => showRecent(modalEl));

  document.addEventListener("keydown", (event) => {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
    if (event.key.toLowerCase() !== "k") return;
    event.preventDefault();
    if (modalEl.classList.contains("show")) {
      input.focus();
      input.select();
    } else {
      open();
    }
  });

  document.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-search-palette]");
    if (trigger && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
      event.preventDefault();
      open();
      return;
    }
    // A recent search: in the palette search again, on the results page follow the link.
    const recentLink = event.target.closest("a[data-search-recent]");
    if (recentLink && modalEl.contains(recentLink)) {
      event.preventDefault();
      search(recentLink.dataset.searchRecent);
    }
  });

  results.addEventListener("click", (event) => {
    const suggestion = event.target.closest("[data-search-suggestion]");
    if (suggestion) {
      search(suggestion.dataset.searchSuggestion);
      return;
    }
    const link = event.target.closest("[role=option] a");
    if (link && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
      event.preventDefault();
      go(link.href);
    }
  });

  allLink.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    go(allLink.href);
  });

  input.addEventListener("input", syncAllLink);

  input.addEventListener("keydown", (event) => {
    const list = options();
    const current = list.findIndex((o) => o.classList.contains("active"));
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!list.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      activate(list[(current + step + list.length) % list.length]);
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (!event.ctrlKey && !event.metaKey && current >= 0) {
        go(list[current].querySelector("a").href);
      } else if (input.value.trim().length >= MIN_LENGTH) {
        go(allLink.href);
      }
    }
  });

  results.addEventListener("mousemove", (event) => {
    const option = event.target.closest("[role=option]");
    if (option && !option.classList.contains("active")) activate(option);
  });

  // New hits: the first one is active, its preview shown; the empty state shows recent searches.
  results.addEventListener("htmx:afterSwap", () => {
    const list = options();
    input.setAttribute("aria-expanded", list.length ? "true" : "false");
    activate(list.find((o) => o.classList.contains("active")) || list[0] || null);
    showRecent(results);
  });

  // The results page remembers what it searched and lists the same recent searches.
  const page = document.querySelector(".search-page");
  if (page) {
    page.querySelector(".search-page-form")?.addEventListener("submit", (event) => {
      remember(event.target.elements.q.value);
    });
    showRecent(page);
  }
})();
