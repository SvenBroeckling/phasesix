from django.conf import settings
from django.http import HttpResponsePermanentRedirect

from apps.worlds.models import World


def renamed_world_slug(slug):
    """The current slug of a world that was renamed from ``slug``, else ``None``.

    ``settings.WORLD_SLUG_REDIRECTS`` maps old slugs to new ones (SL1).
    """
    return settings.WORLD_SLUG_REDIRECTS.get(slug)


class WorldFromDomainNameMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def _get_world(request):
        try:
            return World.objects.get(
                dns_domain_name=request.headers["x-forwarded-host"]
            )
        except (World.DoesNotExist, KeyError):
            try:
                return World.objects.get(dns_domain_name=request.headers["host"])
            except (World.DoesNotExist, KeyError):
                return None

    def __call__(self, request):
        request.world = self._get_world(request)
        return self.get_response(request)


class WorldSlugRedirectMiddleware:
    """A URL of the worlds app that names a renamed world by its old slug
    answers 301 with the new slug, rest of the path and query string kept (SL1).

    Only GET and HEAD, and only the world's own URL argument: ``world_slug``,
    or ``slug`` on the URLs in ``WORLD_SLUG_URL_NAMES`` (on the others ``slug``
    is a wiki page's). The view doesn't run, so pages that would render under
    any world slug (wiki pages) move as well. Other apps that take a world
    slug redirect on their own (the LLM mirror).
    """

    # The URL names of apps.worlds whose ``slug`` argument is a world's slug.
    WORLD_SLUG_URL_NAMES = frozenset(
        {
            "kickoff",
            "join",
            "xhr_remove_member",
            "xhr_renew_invite",
            "xhr_promote_master_world",
            "xhr_toggle_showcase",
            "detail",
            "xhr_world_sort_sidebar",
            "xhr_world_settings",
        }
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method not in ("GET", "HEAD"):
            return None
        match = request.resolver_match
        if match is None or match.app_name != "worlds":
            return None
        old = view_kwargs.get("world_slug")
        if old is None and match.url_name in self.WORLD_SLUG_URL_NAMES:
            old = view_kwargs.get("slug")
        new = renamed_world_slug(old) if isinstance(old, str) else None
        if new is None:
            return None
        # slug/str converters pass the path segment through unchanged.
        segments = request.path.split("/")
        segments[segments.index(old)] = new
        path = "/".join(segments)
        query = request.META.get("QUERY_STRING")
        return HttpResponsePermanentRedirect(f"{path}?{query}" if query else path)
