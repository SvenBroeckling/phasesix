"""The world library (Taflor ``LibraryProvider`` ``world``, SPEC §8.6): pages of the
table's world wiki on the table.

``browse`` lists the active pages of the campaign's or plot's world (``apps.worlds
.resolve``) by name, searched in every language, at most ``MAX_PAGES`` of them: a page's
picture (entry ``page:<pk>``) and its text as a note (``page_text:<pk>``), wiki links as
their link text and gallery images left out. Pages with neither are left out. The ids are
what the MCP's ``wiki_item`` creator takes from sources.md.
"""

import re

from django.db.models import Q
from django.utils.translation import gettext as _
from transmeta import get_real_fieldname, get_real_fieldname_in_each_language

from apps.table_phasesix import bridge
from apps.table_phasesix.providers.adventure import (
    has_text,
    image_spec,
    library_entry,
    note_spec,
    thumbnail_url,
)

#: The most pages one browse lists; a search finds the others.
MAX_PAGES = 30
MAX_QUERY_LENGTH = 100
#: ``[[slug]]`` or ``[[slug|text]]`` link another page; ``{{slug|css}}`` shows a gallery
#: image.
WIKI_LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]")
WIKI_IMAGE_RE = re.compile(r"\{\{[^{}]*\}\}")


def table_world(table, user=None):
    """The active world of the table's campaign or plot, or None; also None when ``user``
    is given and may not read the world (``World.may_view``: a world that turned
    private, or one the GM was never invited to)."""
    from apps.worlds import resolve

    scope = bridge.scope_of(table)
    if scope.campaign is not None:
        world = resolve.campaign_world(scope.campaign)
    elif scope.plot is not None:
        world = resolve.plot_world(scope.plot)
    else:
        return None
    if world is None or not world.is_active:
        return None
    if user is not None and not world.may_view(user):
        return None
    return world


def pages_of(world):
    from apps.worlds.models import WikiPage

    return WikiPage.objects.filter(world=world, is_active=True)


def note_text(page):
    """The page's text with wiki links as their link text and gallery images left out."""
    names = {}

    def link(match):
        slug, text = match.group(1).strip(), match.group(2)
        if text and text.strip():
            return text.strip()
        if slug not in names:
            target = pages_of(page.world).filter(slug=slug).first()
            names[slug] = target.get_wiki_link_text() if target else slug
        return names[slug]

    return WIKI_LINK_RE.sub(link, WIKI_IMAGE_RE.sub("", page.text or ""))


class WorldLibrary:
    """The table's world wiki as a library (module docstring)."""

    id = "world"

    @property
    def label(self):
        return _("World")

    def browse(self, table, user, query, path):
        world = table_world(table, user)
        if world is None or path:
            return []
        pages = pages_of(world)
        query = (query or "").strip()[:MAX_QUERY_LENGTH]
        if query:
            matches = Q()
            for field in get_real_fieldname_in_each_language("name"):
                matches |= Q(**{f"{field}__icontains": query})
            pages = pages.filter(matches)
        entries = []
        listed = 0
        for page in pages.order_by(get_real_fieldname("name"), "pk"):
            text = has_text(page.text)
            if not page.image and not text:
                continue
            if listed == MAX_PAGES:
                break
            listed += 1
            if page.image:
                entries.append(
                    library_entry(
                        f"page:{page.pk}",
                        page.name,
                        "wiki_image",
                        _("Wiki image"),
                        "image",
                        image_url=thumbnail_url(page),
                    )
                )
            if text:
                entries.append(
                    library_entry(
                        f"page_text:{page.pk}",
                        page.name,
                        "wiki_text",
                        _("Wiki text"),
                        "note",
                    )
                )
        return entries

    def add(self, table, user, entry_id, at):
        """The page's picture or text. ``LookupError`` for a page of another world, an
        inactive one, a picture or text it doesn't have and a world ``user`` may not read.
        Without a user (the MCP sizing an entry) the world isn't checked: the creating
        call that follows has one."""
        what, _sep, pk = str(entry_id).partition(":")
        world = table_world(table, user)
        if world is None or what not in ("page", "page_text"):
            raise LookupError(entry_id)
        if not pk.isascii() or not pk.isdigit():
            raise LookupError(entry_id)
        page = pages_of(world).filter(pk=int(pk)).first()
        if page is None:
            raise LookupError(entry_id)
        if what == "page":
            if not page.image:
                raise LookupError(entry_id)
            return [image_spec(page.name, page.image)]
        if not has_text(page.text):
            raise LookupError(entry_id)
        return [note_spec(page.name, note_text(page))]
