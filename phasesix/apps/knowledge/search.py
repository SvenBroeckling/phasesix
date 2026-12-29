"""The site search (``apps.search``) for LLMs: in the ``search`` tool and as
``GET /llm/search`` (JSON) and ``GET /llm/search.md`` (the tool's Markdown).

Hits are what the token's user may see on the site, own content first
(user decision 4). Of the rulebooks only the one of the called brand domain is
searched, elsewhere the one of Phase Six. A hit gets the path of its document
when this server has one the user may read, else only its web address.
"""

from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.knowledge.docs import Entry, absolute_url, link
from apps.pantheon.models import Entity
from apps.rules.models import Foe
from apps.search import service
from apps.worlds.middleware import renamed_world_slug
from apps.worlds.models import WikiPage, World

# The first path segment of a ``search`` scope and the kinds found below it.
SCOPE_KINDS = {
    "worlds": ["world", "wiki", "entity"],
    "characters": ["character"],
    "campaigns": ["campaign"],
    "foes": ["foe"],
    "items": ["item"],
}
MAX_LIMIT = 50


def _wiki_paths(ids):
    return {
        pk: link("wiki", world=world, slug=slug)
        for pk, slug, world in WikiPage.objects.filter(pk__in=ids).values_list(
            "pk", "slug", "world__slug"
        )
    }


def _entity_paths(ids):
    return {
        pk: link("wiki", world=world, slug=slug)
        for pk, slug, world in Entity.objects.filter(
            pk__in=ids, wiki_page__isnull=False
        ).values_list("pk", "wiki_page__slug", "wiki_page__world__slug")
    }


def _slug_paths(model, name):
    def paths(ids):
        return {
            pk: link(name, slug=slug)
            for pk, slug in model.objects.filter(pk__in=ids).values_list("pk", "slug")
        }

    return paths


def _world_paths(ids):
    return {
        pk: link("world", world=slug)
        for pk, slug in World.objects.filter(pk__in=ids).values_list("pk", "slug")
    }


def _item_paths(ids):
    return {pk: link("item", id=pk) for pk in ids}


def _plot_paths(ids, user):
    # Only staff may read a master plot's document (PlotView).
    return {pk: link("plot", plot=pk) for pk in ids} if user.is_staff else {}


# Kinds with a document on this server whose read check is the site's
# visibility (or narrower, see _plot_paths).
PATHS = {
    "wiki": _wiki_paths,
    "entity": _entity_paths,
    "world": _world_paths,
    "character": _slug_paths(Character, "character"),
    "campaign": _slug_paths(Campaign, "campaign"),
    "foe": _slug_paths(Foe, "foe"),
    "item": _item_paths,
}


def document_paths(hits, user):
    """``{(kind, object_id): path}`` of the hits that have a readable document."""
    ids = {}
    for hit in hits:
        ids.setdefault(hit.kind, set()).add(hit.object_id)
    paths = {}
    for kind, kind_ids in ids.items():
        if kind == "plot":
            found = _plot_paths(kind_ids, user)
        elif kind in PATHS:
            found = PATHS[kind](kind_ids)
        else:
            continue
        paths.update({(kind, pk): path for pk, path in found.items()})
    return paths


def scope_filters(user, scope):
    """The ``search`` filters of a tool scope ("/", "/worlds/<slug>", ...), or
    None when the site search has nothing below it (a plot, a table)."""
    parts = [part for part in scope.strip("/").split("/") if part]
    if not parts:
        return {}
    kinds = SCOPE_KINDS.get(parts[0].removesuffix(".md"))
    if kinds is None:
        return None
    filters = {"kinds": kinds}
    if parts[0] == "worlds" and len(parts) > 1:
        world = (
            World.objects.visible_to(user)
            .filter(slug=parts[1].removesuffix(".md"))
            .first()
        )
        if world is None:
            return None
        filters["worlds"] = [world.pk]
    return filters


def labels():
    return {kind.key: kind.label for kind in service.kinds()}


def describe(hit, label):
    parts = [str(label)]
    if hit.is_own:
        parts.append("yours")
    if hit.context:
        parts.append(hit.context)
    return f"{', '.join(parts)}: {hit.snippet or hit.lead}"


def tool_entries(ctx, query, scope, limit):
    """The site search's hits for the ``search`` tool, best first: entries
    with a document path, and at the top level also web pages without one
    (their absolute URL)."""
    filters = scope_filters(ctx.user, scope)
    if filters is None:
        return []
    results = service.search(
        query,
        user=ctx.user,
        lang=ctx.lang,
        kind_worlds={"rulebook": ctx.site_world},
        own_first=True,
        limit=limit,
        **filters,
    )
    paths = document_paths(results.hits, ctx.user)
    kind_labels = labels()
    entries = []
    for hit in results.hits:
        path = paths.get((hit.kind, hit.object_id))
        description = describe(hit, kind_labels.get(hit.kind, hit.kind))
        if path is None:
            # Web pages only at the top level: below a path, documents count.
            if scope.strip("/"):
                continue
            path = absolute_url(hit.url)
            description += " (web page, not a document)"
        entries.append(Entry(path, hit.title, description))
    return entries


def search_json(user, lang, params, site_world=None):
    """The ``GET /llm/search`` payload, or ``(error, status)``."""
    query = (params.get("q") or "").strip()[: service.MAX_QUERY_LENGTH]
    if not query:
        return {"error": "Missing parameter: q"}, 400
    known = {kind.key for kind in service.kinds()}
    kinds = [kind for kind in (params.get("type") or "").split(",") if kind]
    unknown = sorted(set(kinds) - known)
    if unknown:
        return {
            "error": f"Unknown type '{unknown[0]}'; one of {', '.join(sorted(known))}"
        }, 400
    worlds = None
    if params.get("world"):
        slug = renamed_world_slug(params["world"]) or params["world"]
        world = World.objects.visible_to(user).filter(slug=slug).first()
        if world is None:
            return {"error": f"No world '{params['world']}'"}, 404
        worlds = [world.pk]
    try:
        limit = min(max(int(params.get("limit") or 20), 1), MAX_LIMIT)
        offset = max(int(params.get("cursor") or 0), 0)
    except ValueError:
        return {"error": "limit and cursor must be numbers"}, 400

    results = service.search(
        query,
        user=user,
        lang=lang,
        kind_worlds={"rulebook": site_world},
        kinds=kinds or None,
        worlds=worlds,
        own_first=True,
        limit=limit,
        offset=offset,
    )
    # Hits and facets carry only worlds the user may view (apps.search).
    world_ids = {hit.world_id for hit in results.hits} | {
        facet.id for facet in results.worlds
    }
    slugs = dict(
        World.objects.visible_to(user)
        .filter(pk__in=world_ids)
        .values_list("pk", "slug")
    )
    paths = document_paths(results.hits, user)
    end = offset + len(results.hits)
    return {
        "query": query,
        "lang": lang,
        "total": results.total,
        "results": [
            {
                "type": hit.kind,
                "title": hit.title,
                "url": absolute_url(hit.url),
                "path": paths.get((hit.kind, hit.object_id)),
                "world": slugs.get(hit.world_id),
                "context": hit.context,
                "snippet": hit.snippet or hit.lead,
                "is_own": hit.is_own,
                "also": [
                    {
                        "type": twin.kind,
                        "title": twin.title,
                        "url": absolute_url(twin.url),
                    }
                    for twin in hit.also
                ],
                "score": hit.score,
            }
            for hit in results.hits
        ],
        "facets": {
            "types": results.kind_counts,
            "worlds": [
                {"world": slugs[facet.id], "name": facet.name, "count": facet.count}
                for facet in results.worlds
                if facet.id in slugs
            ],
        },
        "suggestion": results.suggestion,
        "next": str(end) if end < results.total else None,
    }, 200
