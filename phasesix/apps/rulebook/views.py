import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from django.conf import settings
from django.utils.translation import get_language, get_language_info
from django.utils.translation import gettext_lazy as _
from django.views.generic import DetailView, ListView

from apps.rulebook.font_utils import font_stylesheets
from apps.rulebook.models import Chapter, WorldBook

#: The rows of a book's download table: the file field prefix and its label.
DOWNLOAD_KINDS = (
    ("pdf_online", _("Rulebook for screens")),
    ("pdf_print", _("Rulebook for printing")),
    ("character_sheet_pdf", _("Character sheet")),
)


@dataclass
class Download:
    url: str
    size: int | None
    language: str
    language_name: str


@dataclass
class DownloadRow:
    label: str
    #: One entry per column of ``BookDownloads.languages``; None where the file is missing.
    cells: list


@dataclass
class BookDownloads:
    book: WorldBook
    #: ``phasesix``, ``tirakan``, ``nexus``, ``sternlos``, ...: the world's site theme.
    brand: str
    #: ``(code, name in that language)`` of the languages that have a file, the visitor's first.
    languages: list
    rows: list = field(default_factory=list)
    #: The rendered first page in the visitor's language (or the other one), else None.
    preview_image: object = None
    #: The host of ``book.book_website`` when it is another site than this one.
    website_host: str = ""


def visitor_languages():
    """The site's language codes, the visitor's first."""
    current = (get_language() or settings.LANGUAGE_CODE).split("-")[0]
    codes = [code for code, _name in settings.LANGUAGES]
    return sorted(codes, key=lambda code: code != current)


def book_brand(book):
    """The world's site theme (``theme/<brand>.scss``) names the book's look."""
    return (
        os.path.splitext(os.path.basename(book.world.scss_file or ""))[0] or "phasesix"
    )


def file_size(file):
    try:
        return file.size
    except OSError:
        return None


def book_downloads(book, languages, host):
    rows = []
    for prefix, label in DOWNLOAD_KINDS:
        cells = {}
        for code in languages:
            file = getattr(book, f"{prefix}_{code}", None)
            if file:
                cells[code] = Download(
                    url=file.url,
                    size=file_size(file),
                    language=code,
                    language_name=get_language_info(code)["name_local"],
                )
        if cells:
            rows.append((label, cells))

    present = [code for code in languages if any(code in cells for _l, cells in rows)]
    preview = next(
        (
            getattr(book, f"preview_image_{code}")
            for code in languages
            if getattr(book, f"preview_image_{code}", None)
        ),
        None,
    )
    website_host = urlsplit(book.book_website or "").hostname or ""
    if website_host == host:
        website_host = ""

    return BookDownloads(
        book=book,
        brand=book_brand(book),
        languages=[(code, get_language_info(code)["name_local"]) for code in present],
        rows=[
            DownloadRow(label=label, cells=[cells.get(code) for code in present])
            for label, cells in rows
        ],
        preview_image=preview,
        website_host=website_host,
    )


class DownloadView(ListView):
    """Every world book with its downloads; on a world's own domain its book comes first."""

    template_name = "rulebook/download.html"
    model = WorldBook

    def get_queryset(self):
        return WorldBook.objects.select_related("world")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        world = self.request.world
        books = sorted(
            context["object_list"],
            key=lambda book: (not world or book.world_id != world.pk, book.ordering),
        )
        languages = visitor_languages()
        host = self.request.get_host().partition(":")[0]
        context["books"] = [book_downloads(book, languages, host) for book in books]
        context["book_font_stylesheets"] = font_stylesheets(
            family
            for book in books
            for family in (book.book_heading_font, book.book_body_font)
        )
        return context


class ChapterDetailView(DetailView):
    template_name = "rulebook/chapter_detail.html"
    model = Chapter

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["chapters"] = Chapter.objects.all()
        return context
