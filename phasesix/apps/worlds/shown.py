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

Losing the page must not lose what the object showed: ``take_from_page`` writes
the page's opening and image into the empty fields, but only what everyone the
object is there for (``wiki_audience``) could read before. The text of a private
or inactive world would get out otherwise. A save that clears ``wiki_page`` does
so by itself; ``apps.worlds.wiki_page_links`` does it for pages and worlds that go.

This module imports no models, so any app's models can use it.
"""

import html
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from django.apps import apps
from django.conf import settings
from django.core.files.base import ContentFile
from django.db.models import Q
from django.utils import translation
from django.utils.html import strip_tags
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from transmeta import (
    fallback_language,
    get_all_translatable_fields,
    get_real_fieldname,
    get_real_fieldname_in_each_language,
)

from phasesix.utils import (
    WIKI_IMAGE_RE,
    WIKI_LINK_RE,
    markup_html,
    plain_text,
    strip_wiki_tags,
)

logger = logging.getLogger(__name__)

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
_LIST_ITEM = re.compile(r"\s*([-*+]|\d+[.)])\s")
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
        # A line after a quote starts a new block, as ``markup_html`` has it.
        quote = line.startswith(">")
        starts = not block or (in_quote and not quote)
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
        elif _UNDERLINE.match(following) and (
            starts or not (in_quote or _LIST_ITEM.match(block[0]))
        ):
            # The underline makes a heading of the whole paragraph above it.
            skipped = 2
            if not starts:
                block = []
        else:
            if block and starts:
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


def _opening_block(text):
    """The Markdown block of ``text`` that ``excerpt`` takes, or None."""
    return next(
        (block for block in _blocks(text or "") if _block_excerpt(block).plain), None
    )


def page_opening(text):
    """The first paragraph of Markdown ``text`` as it is stored, or ""."""
    return _opening_block(text) or ""


def shown_opening(opening):
    """The ``Excerpt`` of one paragraph, as a page with it in front gives it."""
    return _block_excerpt("\n".join(opening.strip().splitlines()))


def opening_problem(text):
    """Why ``text`` can't be the opening of a page that others show whole, or ""."""
    lines = text.strip().splitlines()
    if not lines:
        return "it is empty"
    if WIKI_IMAGE_RE.search(text):
        return "it holds a picture"
    if any(not line.strip() for line in lines):
        return "it has more than one paragraph"
    if list(_blocks(text.strip())) != ["\n".join(lines)] or any(
        _LIST_ITEM.match(line) or line.lstrip().startswith(">") for line in lines
    ):
        return "it holds a heading, a list, a quote or a table"
    words = len(plain_text(text).split())
    if words > EXCERPT_WORDS:
        return f"it has {words} words, {EXCERPT_WORDS} at most"
    return ""


def shown_texts(obj):
    """``{language: text}`` with wiki links: what everyone sees at ``obj``, or the
    opening if it is a wiki page."""
    texts = {}
    for language, _name in settings.LANGUAGES:
        if hasattr(obj, "shown_text"):
            with translation.override(language):
                texts[language] = obj.shown_text(NO_VIEWER).linked
        else:
            field = get_real_fieldname("text", language)
            texts[language] = excerpt(getattr(obj, field)).linked
    return texts


def excerpt(text):
    """The first paragraph of Markdown ``text`` as an ``Excerpt``: at most
    ``EXCERPT_WORDS`` words, cut at the end of a sentence. Headings, tables and
    pictures are skipped."""
    block = _opening_block(text)
    return Excerpt() if block is None else _block_excerpt(block)


#: What Markdown reads as markup within a line, and at the start of a text.
_MARKUP = re.compile(r"([\\`*_])")
_MARKUP_START = re.compile(r"\A(\s*(?:\d+(?=[.)])|(?=[-+#>|])))")


def as_markdown(text):
    """``Excerpt.linked`` as Markdown that shows the same text: characters that
    Markdown would read as markup are escaped, wiki links stay."""
    if plain_text(text) == strip_wiki_tags(text):
        return text
    links = []

    def mark(match):
        slug, label = match.groups()
        label = "" if label is None else "|" + _MARKUP.sub(r"\\\1", label)
        links.append(f"[[{slug}{label}]]")
        return f"\ue000{len(links) - 1}\ue001"

    escaped = _MARKUP.sub(r"\\\1", WIKI_LINK_RE.sub(mark, text))
    escaped = _MARKUP_START.sub(r"\1\\", escaped)
    return _MARK.sub(lambda match: links[int(match.group(1))], escaped)


def replace_opening(text, opening):
    """Markdown ``text`` with ``opening`` in place of the paragraph that ``excerpt``
    takes, or in front if it has none. Raises ``ValueError`` if a picture would
    get lost with the old paragraph."""
    text = text or ""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = "\n".join(text.splitlines())
    block = _opening_block(lines)
    if block is None:
        lines = f"{opening}\n\n{lines}".rstrip()
    elif WIKI_IMAGE_RE.search(block):
        raise ValueError("The first paragraph holds a picture.")
    else:
        lines = lines.replace(block, opening, 1)
    if text.endswith(("\n", "\r")):
        lines += "\n"
    return lines.replace("\n", newline)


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
    #: Whether the own text is Markdown; else it is plain text with wiki links.
    shown_text_is_markdown = False
    #: The ``wiki_page_id`` in the database, as far as this instance knows.
    stored_wiki_page_id = None

    @classmethod
    def from_db(cls, *args, **kwargs):
        instance = super().from_db(*args, **kwargs)
        # Not loaded (``only``, ``defer``), it is unknown.
        instance.stored_wiki_page_id = instance.__dict__.get("wiki_page_id")
        return instance

    def refresh_from_db(self, using=None, fields=None, **kwargs):
        super().refresh_from_db(using=using, fields=fields, **kwargs)
        if fields is None or "wiki_page" in fields or "wiki_page_id" in fields:
            self.stored_wiki_page_id = self.wiki_page_id

    def save(self, **kwargs):
        """A save that unlinks the wiki page first takes over what it gave
        everyone (``take_from_page``)."""
        update_fields = kwargs.get("update_fields")
        saves_page = update_fields is None or bool(
            {"wiki_page", "wiki_page_id"}.intersection(update_fields)
        )
        if saves_page and self.wiki_page_id is None and self.stored_wiki_page_id:
            WikiPage = apps.get_model("worlds", "WikiPage")
            page = WikiPage.objects.filter(pk=self.stored_wiki_page_id).first()
            taken = [] if page is None else self.take_from_page(page)
            if update_fields is not None:
                kwargs["update_fields"] = [*update_fields, *taken]
        super().save(**kwargs)
        if saves_page:
            self.stored_wiki_page_id = self.wiki_page_id

    def _texts_from(self, page):
        """``{field: text}``: the openings of ``page`` for the empty text fields."""
        name = self.shown_text_field
        languages = [
            fallback_language(),
            *(
                code
                for code, _name in settings.LANGUAGES
                if code != fallback_language()
            ),
        ]
        translated = name in get_all_translatable_fields(type(self))
        texts = {}
        for language in languages:
            field = get_real_fieldname(name, language) if translated else name
            if field in texts or (getattr(self, field) or "").strip():
                continue
            found = excerpt(getattr(page, get_real_fieldname("text", language))).linked
            if found:
                texts[field] = found
        return texts

    def wiki_audience(self):
        """The ``Reader`` who stands for everyone this object is shown to. What
        it can't read must not get into the object's own fields."""
        return Reader(NO_VIEWER)

    def inherits_from(self, page):
        """Whether ``page`` gives this object a text or its image."""
        return page.is_active and bool(
            (page.image and not self.image) or self._texts_from(page)
        )

    def would_lose(self, page):
        """Whether ``page`` gives this object something that ``take_from_page``
        doesn't write, as it would show it to people who can't read the page."""
        return self.inherits_from(page) and not self.wiki_audience().may_read(page)

    def take_from_page(self, page, publish=False):
        """Write the opening and a copy of the image of ``page`` into the empty
        fields, and return the names of those it filled; the caller saves. A text
        that isn't translated takes the default language's opening, else another
        one. An inactive page gave nobody anything, so nothing is taken. Nor is
        anything the ``wiki_audience`` can't read, except with ``publish``."""
        if not self.inherits_from(page) or (not publish and self.would_lose(page)):
            return []
        texts = self._texts_from(page)
        for field, text in texts.items():
            setattr(
                self, field, as_markdown(text) if self.shown_text_is_markdown else text
            )
        return [*texts, *self._take_image(page)]

    def leave_page(self, publish=False):
        """Unlink the wiki page after ``take_from_page``, and return the names of
        the changed fields; the caller saves."""
        taken = self.take_from_page(self.wiki_page, publish=publish)
        self.wiki_page = None
        # ``save`` has nothing left to take.
        self.stored_wiki_page_id = None
        return ["wiki_page", *taken]

    def _take_image(self, page):
        if self.image or not page.image:
            return []
        try:
            with page.image.open("rb") as file:
                content = ContentFile(file.read())
        except FileNotFoundError:
            # Without its file the page showed no picture either. Any other error
            # stops the caller, or the image would be lost.
            logger.warning("The image file of wiki page %s is missing", page.pk)
            return []
        self.image.save(Path(page.image.name).name, content, save=False)
        fields = [
            "image_copyright",
            "image_copyright_url",
            "image_focal_x",
            "image_focal_y",
        ]
        for field in fields:
            setattr(self, field, getattr(page, field))
        return ["image", *fields]

    @property
    def linked_page(self):
        """The wiki page that links from this object lead to: none to an inactive
        one, which only its editors can open."""
        if self.wiki_page_id is None or not self.wiki_page.is_active:
            return None
        return self.wiki_page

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


def add_fallback_hints(form, viewer):
    """Say at the text and image fields of ``form`` what shows while they are empty:
    whoever writes a figure in disguise has to know it. ``viewer`` edits it."""
    obj = form.instance
    page = obj._readable_page(viewer)
    if page is None:
        return
    hints = {}
    if excerpt(page.text).plain:
        hints[obj.shown_text_field] = _(
            "While this is empty, the opening of the wiki page “%(page)s” is shown."
        )
    if page.image:
        hints["image"] = _(
            "Without an image, the one of the wiki page “%(page)s” is shown."
        )
    for name, hint in hints.items():
        if name in form.fields:
            form.fields[name].help_text = hint % {"page": page.name}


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
