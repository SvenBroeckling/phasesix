"""Wiki links in texts outside the wiki, such as plots, character notes and
the texts of canon content (foes, items, ...).

The rule for content of several worlds (WL1, 2026-11-28): ``[[slug|Label]]``
resolves across the worlds of ``object_worlds``: the context's world first
(the brand's, the campaign's, the rulebook's), then the object's own worlds
(the worlds of its world extensions) in ``WORLD_ORDER``: the world's
``ordering``, then the oldest. The first world with an active page of that
slug wins. The world an object is shown with (the MCP's ``world``) is the
first of the same list.
"""

from django.contrib.auth.models import AnonymousUser
from django.db.models import QuerySet
from django.utils.functional import cached_property
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe
from transmeta import get_real_fieldname_in_each_language

from apps.worlds import resolve
from apps.worlds.models import WikiPage, World
from phasesix.utils import WIKI_LINK_RE

#: The stable order of an object's worlds after the context's world.
WORLD_ORDER = ("ordering", "pk")


def _linkable(world):
    return world is not None and bool(world.slug) and world.is_active


def world_extension_ids(obj):
    """The ids of the world extensions among ``obj``'s extensions (prefetched
    ones are used as they are)."""
    if not any(m2m.name == "extensions" for m2m in obj._meta.many_to_many):
        return []
    return [extension.pk for extension in obj.extensions.all() if extension.type == "w"]


def ordered_worlds(extension_ids, worlds=None):
    """The worlds of the world extensions ``extension_ids``, in ``WORLD_ORDER``;
    out of ``worlds``, a queryset or a list of loaded worlds: the worlds the
    viewer may see (``World.objects.visible_to``). Default: those anyone may
    see, so a private world's pages never show by accident."""
    if not extension_ids:
        return []
    if worlds is None:
        worlds = World.objects.visible_to(AnonymousUser()).filter(is_active=True)
    if isinstance(worlds, QuerySet):
        return list(
            worlds.filter(extension_id__in=extension_ids)
            .exclude(slug=None)
            .order_by(*WORLD_ORDER)
        )
    ids = set(extension_ids)
    return sorted(
        (world for world in worlds if world.extension_id in ids and world.slug),
        key=lambda world: tuple(getattr(world, name) for name in WORLD_ORDER),
    )


def object_worlds(obj, context_world=None, worlds=None):
    """The worlds whose wikis ``obj``'s links resolve in, in order: the
    context's world (the viewer sees it already), then ``obj``'s own out of
    ``worlds`` (``ordered_worlds``)."""
    found = [context_world] if context_world is not None else []
    for world in ordered_worlds(world_extension_ids(obj), worlds):
        if world not in found:
            found.append(world)
    return found


class WikiLinks:
    """Resolves ``[[slug|Label]]`` to the wiki pages of one world or several.

    With several worlds, the first in the given order with an active page of
    the slug wins (``object_worlds``). The pages are loaded with one query at
    the first link, so a view renders all its texts through one instance.
    Without a world, and for an unknown or inactive page, a link shows its
    label (or its slug). ``world`` is the first linkable world.
    """

    def __init__(self, world=None, worlds=()):
        self.worlds = []
        for candidate in (world, *worlds):
            if _linkable(candidate) and candidate not in self.worlds:
                self.worlds.append(candidate)
        self.world = self.worlds[0] if self.worlds else None

    @classmethod
    def for_object(cls, obj, context_world=None, user=None):
        """The links of ``obj``'s texts (canon content of one or more worlds)
        for ``user``: only worlds the user may see (anyone without a user)."""
        worlds = World.objects.visible_to(user or AnonymousUser()).filter(
            is_active=True
        )
        return cls(worlds=object_worlds(obj, context_world, worlds))

    @classmethod
    def for_plot(cls, plot, campaign=None):
        """The links of the world of the plot's campaign (or ``campaign``)."""
        return cls(resolve.plot_world(plot, campaign))

    @classmethod
    def for_character(cls, character):
        """The links of the character's world."""
        return cls(resolve.character_world(character))

    @cached_property
    def pages(self):
        """``{slug: page}``; a slug of several worlds is the earlier world's."""
        if not self.worlds:
            return {}
        names = [
            name
            for field in ("name", "short_name")
            for name in get_real_fieldname_in_each_language(field)
        ]
        pages = (
            WikiPage.objects.filter(world__in=self.worlds, is_active=True)
            .select_related("world")
            .only("slug", "world__slug", *names)
        )
        rank = {world.pk: index for index, world in enumerate(self.worlds)}
        found = {}
        for page in sorted(pages, key=lambda page: rank[page.world_id]):
            found.setdefault(page.slug, page)
        return found

    def linked_pages(self, *texts):
        """The pages that ``[[slug|Label]]`` links in ``texts`` name, in order."""
        slugs = dict.fromkeys(
            match.group(1).strip()
            for text in texts
            for match in WIKI_LINK_RE.finditer(text or "")
        )
        return [self.pages[slug] for slug in slugs if slug in self.pages]

    def replace(self, value):
        """Link the wiki tags in ``value``, which must already be safe HTML.

        Labels are part of the safe ``value`` and are kept as they are; a
        page's own name is escaped.
        """
        if not value:
            return ""

        def link(match):
            slug, label = match.group(1).strip(), match.group(2)
            page = self.pages.get(slug)
            if page is None:
                return label or slug
            if not label:
                label = escape(page.get_wiki_link_text())
            return format_html(
                '<a href="{}">{}</a>', page.get_absolute_url(), mark_safe(label)
            )

        return mark_safe(WIKI_LINK_RE.sub(link, value))
