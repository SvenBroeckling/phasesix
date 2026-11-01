"""Wiki links in texts outside the wiki, such as plots and character notes."""

from django.utils.functional import cached_property
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe
from transmeta import get_real_fieldname_in_each_language

from apps.worlds.models import WikiPage, World
from phasesix.utils import WIKI_LINK_RE


class WikiLinks:
    """Resolves ``[[slug|Label]]`` to the wiki pages of one world extension.

    The pages are loaded with one query at the first link, so a view renders
    all its texts through one instance. Without an extension, and for an
    unknown or inactive page, a link shows its label (or its slug).
    """

    def __init__(self, extension_id=None):
        self.extension_id = extension_id

    @classmethod
    def for_plot(cls, plot, campaign=None):
        """The links of the plot's world, or of the campaign's."""
        return cls(
            getattr(plot, "world_extension_id", None)
            or getattr(campaign, "world_extension_id", None)
        )

    @classmethod
    def for_character(cls, character):
        """The links of the character's world."""
        world = character.world
        return cls(world.pk if world else None)

    @cached_property
    def world(self):
        """The world whose wiki the links point to; ``None`` without one."""
        if self.extension_id is None:
            return None
        return (
            World.objects.filter(extension_id=self.extension_id)
            .exclude(slug=None)
            .first()
        )

    @cached_property
    def pages(self):
        if self.extension_id is None:
            return {}
        names = [
            name
            for field in ("name", "short_name")
            for name in get_real_fieldname_in_each_language(field)
        ]
        pages = (
            WikiPage.objects.filter(
                world__extension_id=self.extension_id, is_active=True
            )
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
