"""The search UI: the palette (Ctrl/Cmd+K, ``search/palette.html`` in every page)
and the results page ``/search/``. Both read ``apps.search.service.search``, which
only returns what the user may see; nothing here filters for permissions."""

from django.views.generic import TemplateView

from apps.search.service import MAX_QUERY_LENGTH, kinds, search

#: Fewer characters find too much to be useful while typing.
MIN_QUERY_LENGTH = 2
PALETTE_LIMIT = 10
PAGE_SIZE = 20


def kind_info():
    """``{kind key: Kind}`` of the registered providers."""
    return {kind.key: kind for kind in kinds()}


def grouped(hits, info):
    """The palette's groups, in the order of their best hit: the user's own
    objects first under "Mine", then one group per kind."""
    groups = {}
    for hit in hits:
        key = "mine" if hit.is_own else hit.kind
        if key not in groups:
            kind = info.get(hit.kind)
            groups[key] = {
                "key": key,
                "label": kind.label_plural if kind else hit.kind,
                "icon": kind.icon if kind else hit.icon,
                "hits": [],
            }
        groups[key]["hits"].append(hit)
    ordered = list(groups.values())
    ordered.sort(key=lambda group: group["key"] != "mine")
    return ordered


def label_hits(hits, info):
    """Give every hit and its twins the singular label of their kind, for badges."""
    for hit in hits:
        kind = info.get(hit.kind)
        hit.label = kind.label if kind else hit.kind
        for twin in hit.also:
            kind = info.get(twin.kind)
            twin.label = kind.label if kind else twin.kind
    return hits


class PaletteResultsView(TemplateView):
    """The palette's live results (HTMX), as you type: every word a prefix."""

    template_name = "search/_palette_results.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        query = self.request.GET.get("q", "").strip()[:MAX_QUERY_LENGTH]
        context["query"] = query
        if len(query) < MIN_QUERY_LENGTH:
            context["too_short"] = True
            return context
        results = search(
            query,
            user=self.request.user,
            world=self.request.world,
            syntax="prefix",
            limit=PALETTE_LIMIT,
        )
        info = kind_info()
        hits = label_hits(results.hits, info)
        context["results"] = results
        context["groups"] = grouped(hits, info)
        context["preview"] = hits[0] if hits else None
        return context


class SearchView(TemplateView):
    """The results page: ``?q=`` with ``type``, ``world`` and ``mine`` facets.

    ``offset`` pages on; an HTMX request ("Load more") gets only the next rows.
    The query is read with web search syntax (quotes, ``-word``, ``or``)."""

    template_name = "search/results.html"

    def get_template_names(self):
        if self.request.htmx:
            return ["search/_result_rows.html"]
        return [self.template_name]

    def int_param(self, name):
        try:
            return max(0, int(self.request.GET.get(name, "")))
        except ValueError:
            return None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        query = self.request.GET.get("q", "").strip()[:MAX_QUERY_LENGTH]
        info = kind_info()
        kind = self.request.GET.get("type", "")
        if kind not in info:
            kind = ""
        world_id = self.int_param("world")
        mine = self.request.user.is_authenticated and bool(self.request.GET.get("mine"))
        offset = self.int_param("offset") or 0
        context.update(
            {
                "query": query,
                "active_kind": kind,
                "active_world": world_id,
                "mine": mine,
                "offset": offset,
            }
        )
        if not query:
            return context
        results = search(
            query,
            user=self.request.user,
            world=self.request.world,
            kinds=[kind] if kind else None,
            worlds=[world_id] if world_id else None,
            mine=mine,
            syntax="websearch",
            limit=PAGE_SIZE,
            offset=offset,
        )
        hits = label_hits(results.hits, info)
        # The best match leads the first page, unless a facet already narrowed it.
        best = hits[0] if hits and not offset and not (kind or world_id) else None
        next_offset = offset + PAGE_SIZE
        context.update(
            {
                "results": results,
                "best": best,
                "hits": hits[1:] if best else hits,
                "facets": [
                    {"kind": info[key], "count": count}
                    for key, count in sorted(
                        results.kind_counts.items(),
                        key=lambda item: (-item[1], str(info[item[0]].label_plural)),
                    )
                    if key in info
                ],
                # Twins make the kind counts add up to more than the hits shown.
                "all_count": None if kind else results.total,
                "world_facets": results.worlds,
                "next_offset": next_offset if next_offset < results.total else None,
                # Without hits the facets only matter to undo a filter.
                "show_facets": bool(results.total or kind or world_id or mine),
            }
        )
        return context
