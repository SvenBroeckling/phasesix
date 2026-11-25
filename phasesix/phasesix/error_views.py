"""Error pages for 400, 403, 404 and 500 (``handler400`` ... in ``phasesix.urls``).

The 4xx pages use the normal site layout, or a compact fragment when a script fetched the page into a modal or
sidebar (``wants_fragment``). The 500 page must render when the database, the cache or a context
processor is what failed, so it is a standalone template rendered without the request (no context processors), without
database queries and without the compressor or the import map; the brand comes from ``request.world`` if the
middleware got that far, else from the host name.
"""

import logging
from urllib.parse import urlsplit

from django.core.exceptions import DisallowedHost
from django.db import connections
from django.http import HttpResponseServerError
from django.shortcuts import render
from django.template import loader
from django.templatetags.static import static
from django.utils import translation
from django.utils.cache import patch_vary_headers
from django.utils.http import url_has_allowed_host_and_scheme

logger = logging.getLogger(__name__)

# The brand palettes of the 500 page, from apps/characters/static/theme/_palette_*.scss.
ERROR_PAGE_THEMES = {
    "phasesix": {
        "bg": "#0a0d12",
        "panel": "#10151b",
        "text": "#d8e1eb",
        "muted": "#9aa8b8",
        "heading": "#edf5fc",
        "primary": "#5e86ba",
        "primary_rgb": "94, 134, 186",
        "button": "#4671aa",
        "link": "#82a4ce",
        "border": "#2c343f",
        "heading_font": '"Noto Sans", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
    },
    "tirakan": {
        "bg": "#080808",
        "panel": "#101112",
        "text": "#d2ccc3",
        "muted": "#a39b90",
        "heading": "#e2d8c9",
        "primary": "#9f784f",
        "primary_rgb": "159, 120, 79",
        "button": "#7e5d3b",
        "link": "#bea078",
        "border": "#383633",
        "heading_font": 'Georgia, "Times New Roman", serif',
    },
    "nexus": {
        "bg": "#0e1217",
        "panel": "#0e1113",
        "text": "#dee2e6",
        "muted": "#a7b1ba",
        "heading": "#f1f5f8",
        "primary": "#3db7e8",
        "primary_rgb": "61, 183, 232",
        "button": "#267e89",
        "link": "#6fcbef",
        "border": "#495057",
        "heading_font": '"Oxanium", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
    },
}

# Brand hosts for the 500 page when the world middleware could not run (database down). They mirror the worlds'
# ``dns_domain_name`` and ``brand_name``; a host missing here falls back to Phase Six.
ERROR_PAGE_HOST_BRANDS = {
    "tirakans-reiche.de": (
        "tirakan",
        {"de": "Tirakans Reiche", "en": "Realms of Tirakan"},
    ),
    "division-v.de": ("nexus", {"de": "NEXUS Abteilung V", "en": "NEXUS Division V"}),
}

DEFAULT_BRAND = ("phasesix", "Phase Six")


def _back_url(request):
    """The page the visitor came from, if it is on this site and not the failing page itself."""
    referer = request.headers.get("referer", "")
    if not referer:
        return ""
    try:
        host = request.get_host()
    except DisallowedHost:  # the 400 for a host outside ALLOWED_HOSTS
        return ""
    if url_has_allowed_host_and_scheme(
        referer, allowed_hosts={host}, require_https=request.is_secure()
    ) and not referer.endswith(request.get_full_path()):
        return referer
    return ""


#: Request headers that tell a fetch (modal, sidebar, HTMX) from a top-level page load.
FRAGMENT_HEADERS = ("Sec-Fetch-Dest", "HX-Request", "X-Requested-With")


def wants_fragment(request):
    """Whether the 4xx answer goes into part of a page, not a browser tab.

    ``modals.js`` and ``sidebar_right.js`` use a plain ``fetch()`` and put any answer into the page, which browsers
    send with ``Sec-Fetch-Dest: empty``; a navigation sends ``document`` (or ``iframe`` for the iframe modals).
    Without the header (old browsers, scripts) the full page is the safe choice.
    """
    headers = request.headers
    destination = headers.get("sec-fetch-dest", "")
    return (
        bool(destination and destination not in ("document", "iframe", "frame"))
        or headers.get("hx-request") == "true"
        or headers.get("x-requested-with") == "XMLHttpRequest"
    )


def _close_old_connections():
    """Drop this thread's broken or expired database connections, as Django does around each request.

    Under ASGI, Django renders the 4xx handlers in a ``sync_to_async(thread_sensitive=False)`` worker thread, where
    neither ``request_started`` nor ``request_finished`` closes connections. A connection opened there stayed open
    and went stale (the server or the network dropped it while idle), and from then on every 4xx page that queries
    the database (a brand world's extension in the footer, the user's session) raised and became a 500. A
    connection inside an atomic block (a test's transaction) stays as it is.
    """
    for conn in connections.all(initialized_only=True):
        if not conn.in_atomic_block:
            conn.close_if_unusable_or_obsolete()


def _error_page(request, status):
    _close_old_connections()
    try:
        return _render_error_page(request, status)
    except Exception:
        # Django answers with handler500 then, without logging why: keep the traceback.
        logger.exception("The %s page failed for %s", status, request.path)
        raise
    finally:
        _close_old_connections()


def _render_error_page(request, status):
    fragment = wants_fragment(request)
    back_url = _back_url(request)
    if fragment:
        # In a modal or sidebar, logging in returns to the page that opened it.
        login_next = (
            urlsplit(back_url)._replace(scheme="", netloc="").geturl()
            if back_url
            else "/"
        )
    else:
        login_next = request.get_full_path()
    context = {"status_code": status, "back_url": back_url, "login_next": login_next}
    if not fragment:
        context["error_backdrop_url"] = _world_backdrop_url(
            getattr(request, "world", None)
        )
    response = render(
        request,
        "errors/fragment.html" if fragment else "errors/error.html",
        context,
        status=status,
    )
    patch_vary_headers(response, FRAGMENT_HEADERS)
    return response


def _world_backdrop_url(world):
    """The brand world's picture for the header, or "" for the stock Phase Six art."""
    if world is None or not world.image:
        return ""
    try:
        return world.get_backdrop_image_url("1900x600")
    except Exception:  # a broken thumbnail must not turn a 404 into a 500
        logger.exception("No backdrop for the error page of world %s", world.pk)
        return ""


def bad_request(request, exception):
    return _error_page(request, 400)


def permission_denied(request, exception):
    return _error_page(request, 403)


def page_not_found(request, exception):
    return _error_page(request, 404)


def _host_name(request):
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    host = host.split(",")[0].strip().lower().rsplit(":", 1)[0]
    return host.removeprefix("www.")


def _brand(request, language):
    """(theme key, brand name) without touching the database."""
    world = getattr(request, "world", None)
    if world is not None:
        # Plain fields of the already loaded world: no query.
        scss_file = world.scss_file or ""
        theme = next((key for key in ERROR_PAGE_THEMES if key in scss_file), "phasesix")
        return theme, world.brand_name or DEFAULT_BRAND[1]
    theme, names = ERROR_PAGE_HOST_BRANDS.get(_host_name(request), (None, None))
    if theme:
        return theme, names.get(language) or names["de"]
    return DEFAULT_BRAND


def _favicon_url():
    try:
        return static("favicon/favicon-32x32.png")
    except Exception:  # e.g. a missing static files manifest
        return ""


def server_error(request):
    """The 500 page; falls back to plain text should even this template fail."""
    try:
        language = translation.get_language_from_request(request)
        with translation.override(language):
            theme, brand_name = _brand(request, language)
            html = loader.get_template("errors/500.html").render(
                {
                    "brand_name": brand_name,
                    "theme": ERROR_PAGE_THEMES[theme],
                    "language": translation.get_language(),
                    "favicon_url": _favicon_url(),
                }
            )
        return HttpResponseServerError(html)
    except Exception:
        logger.exception("The 500 page failed to render")
        return HttpResponseServerError(
            "<!doctype html><title>Server Error (500)</title><h1>Server Error (500)</h1>",
        )
