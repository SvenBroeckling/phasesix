"""Wiki links in texts outside the wiki, such as plots and character notes."""

from django.utils.functional import cached_property
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe
from transmeta import get_real_fieldname_in_each_language

from apps.worlds import resolve
from apps.worlds.models import WikiPage
from phasesix.utils import WIKI_LINK_RE


class WikiLinks:
    """Resolves ``[[slug|Label]]`` to the wiki pages of one world.

    The pages are loaded with one query at the first link, so a view renders
    all its texts through one instance. Without a world, and for an unknown or
    inactive page, a link shows its label (or its slug).
    """

    def __init__(self, world=None):
        linkable = world is not None and world.slug and world.is_active
        self.world = world if linkable else None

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
        if self.world is None:
            return {}
        names = [
            name
            for field in ("name", "short_name")
            for name in get_real_fieldname_in_each_language(field)
        ]
        pages = (
            WikiPage.objects.filter(world=self.world, is_active=True)
            .select_related("world")
            .only("slug", "world__slug", *names)
        )
        return {page.slug: page for page in pages}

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
