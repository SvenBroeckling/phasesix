import io
import re

from django.conf import settings
from django.db import models, transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import activate
from django.utils.translation import gettext_lazy as gt
from pdf2image import convert_from_path
from sorl.thumbnail import get_thumbnail
from transmeta import TransMeta
from weasyprint import HTML
from weasyprint.text.fonts import FontConfiguration

from apps.homebrew.models import HomebrewModel
from apps.rulebook.font_utils import get_font_choices
from phasesix.models import ModelWithImage, PhaseSixModel

HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


def heading_anchor(title, seen):
    """The id of a heading titled ``title`` (plain text), unique in ``seen``.

    The chapter page (``heading_anchors`` filter) and the search index
    (``markdown_sections``) number the headings alike, so search hits link to
    the section.
    """
    base = slugify(title) or "section"
    anchor, number = base, 2
    while anchor in seen:
        anchor, number = f"{base}-{number}", number + 1
    seen.add(anchor)
    return anchor


def markdown_sections(text):
    """``text`` split at its Markdown headings: ``(anchor, title, body)`` per
    section, the part before the first heading with an empty anchor and title."""
    from phasesix.utils import plain_text

    sections, seen = [["", "", []]], set()
    in_fence = False
    for line in (text or "").splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
        heading = None if in_fence else HEADING_RE.match(line)
        if heading:
            title = plain_text(heading.group(2))
            sections.append([heading_anchor(title, seen), title, []])
        else:
            sections[-1][2].append(line)
    return [(anchor, title, "\n".join(body)) for anchor, title, body in sections]


class ModelWithCreationInfo(PhaseSixModel):
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=gt("created by"),
    )

    class Meta:
        abstract = True


BOOK_VARIANTS = ["online", "print"]


class WorldBook(models.Model, metaclass=TransMeta):
    world = models.ForeignKey("worlds.World", on_delete=models.CASCADE)
    book = models.ForeignKey("rulebook.Book", on_delete=models.CASCADE)
    description = models.TextField(gt("description"), blank=True, null=True)

    ordering = models.IntegerField(gt("ordering"), default=0)

    pdf_online_de = models.FileField(
        gt("PDF german online"), upload_to="rulebook_pdf", blank=True, null=True
    )
    pdf_online_en = models.FileField(
        gt("PDF english online"), upload_to="rulebook_pdf", blank=True, null=True
    )
    pdf_print_de = models.FileField(
        gt("PDF german print"), upload_to="rulebook_pdf", blank=True, null=True
    )
    pdf_print_en = models.FileField(
        gt("PDF english print"), upload_to="rulebook_pdf", blank=True, null=True
    )
    character_sheet_pdf_de = models.FileField(
        gt("character sheet PDF german"),
        upload_to="character_sheet_pdf",
        blank=True,
        null=True,
    )
    character_sheet_pdf_en = models.FileField(
        gt("character sheet PDF english"),
        upload_to="character_sheet_pdf",
        blank=True,
        null=True,
    )
    preview_image_de = models.ImageField(
        gt("preview image german"),
        upload_to="rulebook_preview_images",
        blank=True,
        null=True,
    )
    preview_image_en = models.ImageField(
        gt("preview image english"),
        upload_to="rulebook_preview_images",
        blank=True,
        null=True,
    )

    disabled_chapters = models.ManyToManyField("rulebook.Chapter", blank=True)

    book_title = models.CharField(gt("book title"), max_length=80)
    book_claim = models.CharField(gt("book claim"), max_length=80)
    book_title_image = models.ImageField(
        gt("book title image"), upload_to="rulebook_title_images", max_length=256
    )
    book_website = models.URLField(gt("book website"), blank=True, null=True)
    book_heading_font = models.CharField(
        gt("book heading font"),
        max_length=40,
        default="Oxanium",
        choices=get_font_choices(),
    )
    book_body_font = models.CharField(
        gt("book body font"),
        max_length=40,
        default="Playfair Display",
        choices=get_font_choices(),
    )

    def __str__(self):
        return f"{self.world} - {self.book}"

    class Meta:
        ordering = ("ordering",)
        translate = "book_title", "book_claim", "description"

    def save(self, *args, **kwargs):
        """Sections belong to one PDF: they go when an online PDF changes."""
        with transaction.atomic():
            replaced = self._replaced_online_pdfs()
            super().save(*args, **kwargs)
            if replaced:
                self.sections.filter(language__in=replaced).delete()

    def _replaced_online_pdfs(self):
        """The languages whose online PDF differs from the stored one."""
        names = [f"pdf_online_{code}" for code, _name in settings.LANGUAGES]
        stored = type(self).objects.filter(pk=self.pk).values(*names).first()
        if stored is None:
            return []
        return [
            name.removeprefix("pdf_online_")
            for name in names
            # A new file may get the name of the old one if that is gone.
            if (getattr(self, name).name or "") != (stored[name] or "")
            or not getattr(self, name)._committed
        ]

    def store_online_pdf(self, language, upload, pdf_sha256="", sections=None):
        """Replace the online PDF and its sections, both or neither.

        Without ``sections`` (None) the book has none in ``language`` until
        the next upload."""
        name = f"pdf_online_{language}"
        old_name = getattr(self, name).name
        try:
            with transaction.atomic():
                setattr(self, name, upload)
                self.save()
                if sections is not None:
                    self.sections.create(
                        language=language, pdf_sha256=pdf_sha256, sections=sections
                    )
        except Exception:
            file = getattr(self, name)
            if file._committed and file.name and file.name != old_name:
                file.storage.delete(file.name)
            raise

    @property
    def identifier(self):
        return self.world.identifier

    @property
    def chapters(self):
        return self.book.chapter_set.exclude(id__in=self.disabled_chapters.all())

    def create_preview_images(self):
        """
        Create preview images for the online variant of this rulebook.
        """
        for language_code, _description in settings.LANGUAGES:
            pdf = getattr(self, f"pdf_online_{language_code}")
            if pdf:
                buf = io.BytesIO()
                image = convert_from_path(pdf.path, last_page=1, dpi=96)[0]
                image.save(buf, format="PNG")
                buf.seek(0)
                getattr(self, f"preview_image_{language_code}").save(
                    f"{self.book_title}_{language_code}.png", buf
                )

    def render_pdf(self, language=None, variant=None):
        languages = [(language, language)] if language else settings.LANGUAGES
        variants = [variant] if variant else BOOK_VARIANTS

        for language_code, _description in languages:
            activate(language_code)
            for variant in variants:
                if settings.DEBUG:
                    print(f"Rendering PDF for {self} ({language_code}, {variant})")

                title = self._render_pdf_title(variant, language_code)
                document = self._render_pdf_content(variant, language_code)
                toc = self._render_pdf_toc(variant, document, language_code)

                for page in reversed(toc.pages):
                    document.pages.insert(0, page)
                document.pages.insert(0, title.pages[0])

                buf = io.BytesIO()
                font_config = FontConfiguration()
                document.write_pdf(buf, font_config=font_config)
                buf.seek(0)

                getattr(self, f"pdf_{variant}_{language_code}").save(
                    f"{self.book_title}_{variant}_{language_code}.pdf", buf
                )

                if settings.DEBUG:
                    import webbrowser

                    webbrowser.open(
                        f"file://{getattr(self, f'pdf_{variant}_{language_code}').path}"
                    )

    def _render_pdf_title(self, variant: str = "online", language_code: str = "en"):
        title_html = render_to_string(
            "rulebook/pdf/title.html",
            {
                "world_book": self,
                "variant": variant,
            },
        )
        if settings.DEBUG:
            with open(f"/tmp/last_title_render_{language_code}.html", "w") as of:
                of.write(title_html)

        return HTML(string=title_html, base_url="src/").render()

    def _render_pdf_content(self, variant: str = "online", language_code: str = "en"):
        book_html = render_to_string(
            "rulebook/pdf/book.html",
            {
                "world_book": self,
                "variant": variant,
            },
        )

        if settings.DEBUG:
            with open(f"/tmp/last_book_render_{language_code}.html", "w") as of:
                of.write(book_html)

        return HTML(string=book_html, base_url="src/").render()

    def _render_pdf_toc(
        self, variant: str = "online", document=None, language_code: str = "en"
    ):
        table_of_contents_html = render_to_string(
            "rulebook/pdf/toc.html",
            {
                "world_book": self,
                "variant": variant,
                "bookmark_tree": document.make_bookmark_tree(),
            },
        )

        if settings.DEBUG:
            with open(f"/tmp/last_toc_render_{language_code}.html", "w") as of:
                of.write(table_of_contents_html)

        return HTML(string=table_of_contents_html).render()


class WorldBookSections(models.Model):
    """The text of an online PDF, section by section, for the search.

    Uploaded with the PDF (``apps.rulebook.sections`` describes the entries of
    ``sections``) and deleted when somebody replaces it (``WorldBook.save``).
    """

    world_book = models.ForeignKey(
        WorldBook, on_delete=models.CASCADE, related_name="sections"
    )
    language = models.CharField(gt("language"), max_length=2)
    pdf_sha256 = models.CharField(max_length=64)
    sections = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["world_book", "language"], name="unique_world_book_sections"
            )
        ]

    def __str__(self):
        return f"{self.world_book} ({self.language})"


class Book(ModelWithCreationInfo, ModelWithImage, HomebrewModel, metaclass=TransMeta):
    name = models.CharField(gt("name"), max_length=40)
    ordering = models.IntegerField(gt("ordering"), default=0)
    image_upload_to = "book_images"

    def __str__(self):
        return self.name

    class Meta:
        ordering = ("ordering",)
        translate = ("name",)
        verbose_name = gt("book")
        verbose_name_plural = gt("books")


class Chapter(
    ModelWithCreationInfo, ModelWithImage, HomebrewModel, metaclass=TransMeta
):
    book = models.ForeignKey(Book, on_delete=models.CASCADE)
    image_upload_to = "chapter_images"
    name = models.CharField(gt("name"), max_length=40)
    number = models.IntegerField(gt("number"), default=1)
    identifier = models.CharField(gt("identifier"), max_length=40, unique=True)
    fa_icon_class = models.CharField(gt("fa icon class"), max_length=32)

    rules_file = models.FileField(
        gt("rules file"), upload_to="rulebook/", blank=True, null=True
    )

    def __str__(self):
        return self.name

    class Meta:
        ordering = ("number",)
        translate = "name", "rules_file"
        verbose_name = gt("chapter")
        verbose_name_plural = gt("chapters")

    def get_absolute_url(self):
        return reverse("rulebook:detail", kwargs={"pk": self.id})

    def get_image_url(self, geometry="180", crop="center"):
        return None

    def get_backdrop_image_url(self, geometry="1800x500", crop="center"):
        if self.image:
            return get_thumbnail(
                self.image, geometry, crop=self.get_image_crop(crop), quality=99
            ).url

    @property
    def text(self):
        with open(self.rules_file.path) as f:
            return f.read()

    def sections(self, world_book=None):
        """The chapter's text in the active language, rendered for
        ``world_book`` (the default world's when None, as on the generic site)
        and split at its headings (``markdown_sections``). Empty without a
        readable file."""
        from django.template import Context, Template, TemplateSyntaxError

        if not self.rules_file:
            return []
        try:
            text = self.text
        except OSError:
            return []
        if world_book is None:
            world_book = WorldBook.objects.filter(world__is_default=True).first()
        try:
            text = Template(text).render(Context({"world_book": world_book}))
        except TemplateSyntaxError:
            pass
        return markdown_sections(text)
