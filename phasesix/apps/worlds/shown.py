"""The text and image an object shows: its own, else those of its wiki page.

A foe, an entity or a character may have a wiki page (``wiki_page``). While its
own text or image is empty, the site shows the opening of that page and the
page's image instead. The fields themselves stay empty, so forms and the
admin keep showing the object's own value.

``ShowsWikiPage`` gives a model ``shown_text`` and ``shown_image_owner``. Both
ask for whom they work: a user (``AnonymousUser`` for a visitor),
``NO_VIEWER`` for output nobody in particular reads (the search index, the
JSON export), or a ``Reader``, which can also stand for a campaign's whole
group and remembers what it looked up.

This module imports no models, so any app's models can use it.
"""

import html
import re
from functools import lru_cache
from typing import NamedTuple

from django.apps import apps
from django.db.models import Q
from django.utils.html import strip_tags
from django.utils.translation import get_language
from transmeta import (
    fallback_language,
    get_all_translatable_fields,
    get_real_fieldname,
    get_real_fieldname_in_each_language,
)

from phasesix.utils import WIKI_IMAGE_RE, WIKI_LINK_RE, markup_html, plain_text

#: At most this many words of a page's first paragraph are shown elsewhere.
EXCERPT_WORDS = 80


class _NoViewer:
    def __repr__(self):
        return "NO_VIEWER"


#: Nobody in particular reads the output: only pages anyone may open count.
NO_VIEWER = _NoViewer()


class Reader:
    """Who reads the text or image of a wiki page outside the wiki.

    ``viewer`` is a user or ``NO_VIEWER``. With ``campaign`` the output is for
    everyone in that campaign (a table's tokens, a picture shown to the
    players): its own world (``Campaign.world``) is open to all of them. Any
    other private world only counts if ``viewer`` may see it.
    """

    def __init__(self, viewer, campaign=None):
        if viewer is None:
            raise ValueError("Name a user, AnonymousUser() or NO_VIEWER.")
        self.viewer = viewer
        self.campaign = campaign
        self._worlds = {}

    @classmethod
    def of(cls, viewer):
        return viewer if isinstance(viewer, cls) else cls(viewer)

    def may_read(self, page):
        """Whether the page is active and in a world the reader may see."""
        if not page.is_active:
            return False
        world = page.world
        if world.is_active and (
            world.is_core or world.visibility == world.Visibility.PUBLIC
        ):
            return True
        if (
            self.campaign is not None
            and world.is_active
            and self.campaign.world_id == world.pk
        ):
            return True
        if self.viewer is NO_VIEWER:
            return False
        if world.pk not in self._worlds:
            World = apps.get_model("worlds", "World")
            self._worlds[world.pk] = (
                World.objects.visible_to(self.viewer).filter(pk=world.pk).exists()
            )
        return self._worlds[world.pk]


# The excerpt of a page

_HEADING = re.compile(r"\s{0,3}#")
_UNDERLINE = re.compile(r"\s{0,3}(=+|-+)\s*$")
_RULE = re.compile(r"\s{0,3}([-*_])\s*(\1\s*){2,}$")
_TABLE_RULE = re.compile(r"\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_SENTENCE_END = re.compile(r"[.!?…][\"'”“’‘»«)\]]*$")
# A full stop that ends no sentence: "z. B.", "3. Mai", "ca. 30", "Dr. Wolf".
_ABBREVIATION = re.compile(
    r"\W*(?:(?:[^\W\d_]\.)+|\d{1,2}\.|(?:bzw|ca|dr|etc|evtl|geb|gest|ggf|inkl|jh|"
    r"jhd|mr|mrs|ms|nr|no|sog|st|usw|vgl)\.)$",
    re.IGNORECASE,
)
# Stand in for the wiki links while the Markdown around them is rendered.
_MARK = re.compile("\ue000(\\d+)\ue001")
_MARK_CHARACTERS = re.compile("[\ue000\ue001]")


class Excerpt(NamedTuple):
    """The opening of a page without Markdown: ``plain``, and ``linked`` with
    its ``[[slug|Label]]`` links."""

    plain: str = ""
    linked: str = ""


def _is_table_row(line):
    return "|" in WIKI_LINK_RE.sub("", WIKI_IMAGE_RE.sub("", line))


def _blocks(text):
    """The blocks of Markdown ``text`` without its headings, tables and rules."""
    block, in_quote = [], False
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        following = lines[index + 1] if index + 1 < len(lines) else ""
        if not line.strip() or _HEADING.match(line) or _RULE.match(line):
            skipped = 1
        elif _is_table_row(line) and (
            line.lstrip().startswith("|")
            or ("|" in following and _TABLE_RULE.match(following))
        ):
            skipped = 1
            while index + skipped < len(lines) and _is_table_row(
                lines[index + skipped]
            ):
                skipped += 1
        elif _UNDERLINE.match(following):
            skipped = 2
        else:
            # A line after a quote starts a new block, as ``markup_html`` has it.
            quote = line.startswith(">")
            if block and in_quote and not quote:
                yield "\n".join(block)
                block = []
            in_quote = quote
            block.append(line)
            index += 1
            continue
        if block:
            yield "\n".join(block)
            block = []
        index += skipped
    if block:
        yield "\n".join(block)


def _ends_sentence(word, following):
    return (
        _SENTENCE_END.search(word) is not None
        and not _ABBREVIATION.match(word)
        and not following[:1].islower()
    )


@lru_cache(maxsize=1024)
def _block_excerpt(block):
    """``Excerpt`` of one Markdown block; empty if it only holds pictures."""
    links = []

    def mark(match):
        links.append((match.group(1).strip(), plain_text(match.group(2))))
        return f"\ue000{len(links) - 1}\ue001"

    def label(match):
        slug, text = links[int(match.group(1))]
        return text or slug

    def link(match):
        slug, text = links[int(match.group(1))]
        return f"[[{slug}|{text}]]" if text else f"[[{slug}]]"

    marked = _MARK_CHARACTERS.sub("", WIKI_IMAGE_RE.sub("", block))
    marked = markup_html(WIKI_LINK_RE.sub(mark, marked), strip=True)
    words = html.unescape(strip_tags(marked)).split()
    labels = [_MARK.sub(label, word) for word in words]

    count, fitting, end = 0, 0, 0
    for index, word in enumerate(labels):
        count += len(word.split())
        if count > EXCERPT_WORDS:
            break
        fitting = index + 1
        following = labels[index + 1] if index + 1 < len(labels) else ""
        if _ends_sentence(word, following):
            end = index + 1
    rest = ""
    if fitting == len(words):
        end = fitting
    elif not end:
        # Not one sentence ends in time.
        end, rest = fitting, " …"
    return Excerpt(
        " ".join(labels[:end]) + rest,
        " ".join(_MARK.sub(link, word) for word in words[:end]) + rest,
    )


def excerpt(text):
    """The first paragraph of Markdown ``text`` as an ``Excerpt``: at most
    ``EXCERPT_WORDS`` words, cut at the end of a sentence. Headings, tables and
    pictures are skipped."""
    for block in _blocks(text or ""):
        found = _block_excerpt(block)
        if found.plain:
            return found
    return Excerpt()


# What an object shows


class ShownText(NamedTuple):
    """The text an object shows. Its own text is in ``plain`` and ``linked``
    just as it is stored. An inherited one has no Markdown, and ``page`` is the
    wiki page it comes from."""

    plain: str = ""
    linked: str = ""
    page: object = None


class ShowsWikiPage:
    """An object that shows the opening and the image of its ``wiki_page``
    while its own text (``shown_text_field``) or its ``image`` is empty."""

    shown_text_field = "description"

    def _readable_page(self, viewer):
        if self.wiki_page_id is None:
            return None
        page = self.wiki_page
        return page if Reader.of(viewer).may_read(page) else None

    def _own_text(self, language):
        name = self.shown_text_field
        if name in get_all_translatable_fields(type(self)):
            name = get_real_fieldname(name, language)
        return getattr(self, name) or ""

    def shown_text(self, viewer):
        """The ``ShownText`` for ``viewer`` in the active language: the own
        text, the page's, and then both in the default language."""
        default = fallback_language()
        reader = Reader.of(viewer)
        for language in dict.fromkeys((get_language() or default, default)):
            own = self._own_text(language)
            if own.strip():
                return ShownText(own, own)
            page = self._readable_page(reader)
            if page is not None:
                found = excerpt(getattr(page, get_real_fieldname("text", language)))
                if found.plain:
                    return ShownText(found.plain, found.linked, page)
        return ShownText()

    def shown_image_owner(self, viewer):
        """The object whose ``image`` (and focal point) is shown to ``viewer``:
        this one, its page or None. Only the page's own image counts, not the
        one ``WikiPage.get_image`` borrows from a parent page or the world."""
        if self.image:
            return self
        page = self._readable_page(viewer)
        return page if page is not None and page.image else None


def shown_image_owner(obj, viewer):
    """``obj.shown_image_owner(viewer)``; for an object that inherits nothing,
    ``obj`` itself if it has an image."""
    if hasattr(obj, "shown_image_owner"):
        return obj.shown_image_owner(viewer)
    return obj if getattr(obj, "image", None) else None


def inherited_text_matches(model, query, viewer):
    """The ids of the ``model`` objects that show ``viewer`` a page's text with
    ``query`` in it. A search on the fields alone misses them."""
    name = model.shown_text_field
    fields = (
        get_real_fieldname_in_each_language(name)
        if name in get_all_translatable_fields(model)
        else [name]
    )
    empty = Q()
    for field in fields:
        empty |= Q(**{f"{field}__isnull": True}) | Q(**{f"{field}__regex": r"^\s*$"})
    reader = Reader.of(viewer)
    query = query.casefold()
    found = []
    for obj in model.objects.filter(empty, wiki_page__is_active=True).select_related(
        "wiki_page__world"
    ):
        text = obj.shown_text(reader)
        if text.page is not None and query in text.plain.casefold():
            found.append(obj.pk)
    return found
