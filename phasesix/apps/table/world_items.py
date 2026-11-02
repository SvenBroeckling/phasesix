"""Wiki pages of the campaign's world, added to the table.

``wiki_listing`` feeds the GM's "From world" picker with the active pages
of the campaign's world (``apps.worlds.resolve``), searched by name;
``get_wiki_addition`` resolves what the picker asked for. The page's image
becomes an image object and its text a note, created with the helpers of
``plot_items``.
"""

import re

from django.db.models import Q
from transmeta import get_real_fieldname, get_real_fieldname_in_each_language

from apps.plots.models import Plot
from apps.table.plot_items import thumbnail_url
from apps.worlds import resolve
from apps.worlds.models import WikiPage

# Most pages one search lists.
MAX_RESULTS = 30
MAX_QUERY_LENGTH = 100
WIKI_WHATS = ("image", "text")
# ``[[slug]]`` or ``[[slug|text]]`` link another page; ``{{slug|css}}`` shows a gallery image.
WIKI_LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]")
WIKI_IMAGE_RE = re.compile(r"\{\{[^{}]*\}\}")


def campaign_world(campaign):
    """The active world of the campaign (or of the master plot), or None."""
    if isinstance(campaign, Plot):
        world = resolve.plot_world(campaign)
    else:
        world = resolve.campaign_world(campaign)
    return world if world is not None and world.is_active else None


def _has_text(text):
    return bool(text and text.strip())


def _pages(world):
    return WikiPage.objects.filter(world=world, is_active=True)


def wiki_listing(campaign, query=""):
    """The world's pages whose name contains ``query``, with what they offer.

    Pages with neither an image nor a text are left out. ``world`` is None
    when the campaign has no (active) world; ``more`` tells that there are
    more matches than the ``MAX_RESULTS`` listed.
    """
    world = campaign_world(campaign)
    if world is None:
        return {"world": None, "pages": [], "more": False}
    pages = _pages(world)
    query = (query or "").strip()[:MAX_QUERY_LENGTH]
    if query:
        matches = Q()
        for field in get_real_fieldname_in_each_language("name"):
            matches |= Q(**{f"{field}__icontains": query})
        pages = pages.filter(matches)
    found = []
    for page in pages.select_related("parent").order_by(
        get_real_fieldname("name"), "pk"
    ):
        has_text = _has_text(page.text)
        if not page.image and not has_text:
            continue
        if len(found) == MAX_RESULTS:
            return {"world": {"name": world.name}, "pages": found, "more": True}
        found.append(
            {
                "id": page.id,
                "name": page.name,
                "parent": page.parent.name if page.parent else None,
                "image_url": thumbnail_url(page),
                "has_text": has_text,
            }
        )
    return {"world": {"name": world.name}, "pages": found, "more": False}


def note_text(page):
    """The page's text with wiki links as their link text and gallery images left out."""
    names = {}

    def link(match):
        slug, text = match.group(1).strip(), match.group(2)
        if text and text.strip():
            return text.strip()
        if slug not in names:
            target = _pages(page.world).filter(slug=slug).first()
            names[slug] = target.get_wiki_link_text() if target else slug
        return names[slug]

    return WIKI_LINK_RE.sub(link, WIKI_IMAGE_RE.sub("", page.text or ""))


def get_wiki_addition(campaign, page_id, what):
    """What the picker asked for: ``("image", page)`` or ``("note", name, text)``.

    Raises ``LookupError`` for an unknown ``what``, a malformed id, a page
    that is inactive or of another world, and for an image or text that is
    missing.
    """
    if what not in WIKI_WHATS:
        raise LookupError("Unknown addition.")
    world = campaign_world(campaign)
    if world is None:
        raise LookupError("The campaign has no world.")
    try:
        page = _pages(world).get(pk=int(page_id))
    except (TypeError, ValueError, WikiPage.DoesNotExist) as e:
        raise LookupError("Unknown wiki page.") from e
    if what == "image":
        if not page.image:
            raise LookupError("The page has no image.")
        return "image", page
    if not _has_text(page.text):
        raise LookupError("The page has no text.")
    return "note", page.name, note_text(page)
