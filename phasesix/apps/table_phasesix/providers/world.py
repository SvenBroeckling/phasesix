"""The world library (Taflor ``LibraryProvider`` ``world``, SPEC §8.6): pages of the
table's world wiki on the table.

``browse`` lists the active pages of the campaign's or plot's world (``apps.worlds
.resolve``) by name, searched in every language, at most ``MAX_PAGES`` of them: a page's
picture (entry ``page:<pk>``) and its text as a note (``page_text:<pk>``), with its wiki
links and without gallery images (``wiki_text``). Pages with neither are left out. The ids are
what the MCP's ``wiki_item`` creator takes from sources.md.
"""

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
from apps.table_phasesix.wiki_text import without_wiki_images

#: The most pages one browse lists; a search finds the others.
MAX_PAGES = 30
MAX_QUERY_LENGTH = 100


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
    """The page's text with its wiki links and without gallery images: the table shows
    the links (``PhaseSixHost.note_text``)."""
    return without_wiki_images(page.text or "")


def note_link_world(table):
    """The world whose pages the wiki links of the table's notes and GM info lead to
    (``PhaseSixHost.note_text``), or None for labels only.

    Taflor caches the text per role, not per user, so the world must be one that
    everyone who sees the table may open: the campaign's own world (``World.objects
    .visible_to`` gives it to whoever may view the campaign) or a world anyone may see.
    A private world that comes from a world extension, such as a master plot's that
    others preview, gets labels."""
    from django.contrib.auth.models import AnonymousUser

    from apps.worlds.models import World

    world = table_world(table)
    if world is None:
        return None
    campaign = bridge.scope_of(table).campaign
    if campaign is not None and campaign.world_id == world.pk:
        return world
    if World.objects.visible_to(AnonymousUser()).filter(pk=world.pk).exists():
        return world
    return None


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
