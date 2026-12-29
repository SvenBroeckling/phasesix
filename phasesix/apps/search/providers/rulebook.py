"""The rulebooks, one document per section, linked to its page in the PDF.

The text comes from the sections uploaded with a book's online PDF. A book
without them in a language is searched through the old chapters: their text only
finds the hit and is never shown, because the PDF may say something else.
"""

import re

from django.urls import reverse
from django.utils import translation
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from apps.rulebook.models import Chapter, WorldBook, WorldBookSections
from apps.search.registry import LANGUAGES, Provider, register
from phasesix.utils import plain_text

#: The anchors of sections from a PDF, "<chapter>:<position in the book>". Those
#: of the old chapters start with "old-".
SECTION_ANCHOR_RE = re.compile(r"\d+:\d+")


def _books_of_chapter(chapter):
    return WorldBook.objects.filter(book_id=chapter.book_id).values_list(
        "pk", flat=True
    )


@register
class RulebookProvider(Provider):
    kind = "rulebook"
    model = WorldBook
    label = _("Rulebook")
    label_plural = _("Rulebook")
    icon = "gi-delapouite-book-cover"
    # The sections of one chapter would crowd out everything else.
    max_hits_per_object = 2
    # Sections change only with their book, whose save reindexes them.
    related = {Chapter: _books_of_chapter}

    def index_queryset(self):
        return WorldBook.objects.select_related("world", "book").prefetch_related(
            "sections"
        )

    def documents(self, world_book):
        stored = {s.language: s.sections for s in world_book.sections.all()}
        for lang in LANGUAGES:
            with translation.override(lang):
                if stored.get(lang):
                    documents = self.section_documents(world_book, stored[lang])
                else:
                    documents = self.chapter_documents(world_book)
                for data in documents:
                    yield lang, data

    def section_documents(self, world_book, sections):
        chapter, chapter_title = 0, None
        for position, section in enumerate(sections, 1):
            if section["level"] == 1 or section["path"][0] != chapter_title:
                chapter, chapter_title = chapter + 1, section["path"][0]
            page = section["printed_page"]
            yield {
                "title": " › ".join(section["path"]),
                "body": section["text"],
                "context": gettext("Page %(page)s") % {"page": page}
                if page
                else str(world_book.book),
                # ``complete`` puts the address of the PDF in front.
                "url": f"#page={section['pdf_page']}",
                "anchor": f"{chapter}:{position}",
            }

    def chapter_documents(self, world_book):
        # Never homebrew or plot lore chapters.
        for chapter in world_book.chapters.filter(is_homebrew=False):
            for position, (_anchor, title, body) in enumerate(
                chapter.sections(world_book)
            ):
                text = plain_text(body)
                if not text:
                    continue
                yield {
                    "title": f"{chapter.name} › {title}" if title else chapter.name,
                    "body": text,
                    "context": str(world_book.book),
                    "url": reverse("rulebook:download"),
                    "anchor": f"old-{chapter.pk}:{position}",
                }

    def hit_group(self, anchor):
        return anchor.partition(":")[0]

    def complete(self, hits):
        books = WorldBook.objects.in_bulk({doc.object_id for _hit, doc in hits})
        with_sections = set(
            WorldBookSections.objects.filter(world_book__in=books).values_list(
                "world_book_id", "language"
            )
        )
        for hit, doc in hits:
            pdf = getattr(books.get(doc.object_id), f"pdf_online_{doc.lang}", None)
            hit.url = pdf.url if pdf else reverse("rulebook:download")
            if not SECTION_ANCHOR_RE.fullmatch(doc.anchor):
                hit.lead = hit.snippet = ""
            elif pdf and (doc.object_id, doc.lang) in with_sections:
                hit.url += doc.url

    def visible(self, user, world):
        # The brand's own book, on PhaseSix the default world's: the same rule
        # stands in every book and would show once for each.
        if world is None:
            return WorldBook.objects.filter(world__is_default=True)
        return WorldBook.objects.filter(world=world)
