import io

from django.conf import settings
from django.db import models, transaction
from django.utils.translation import gettext_lazy as gt
from pdf2image import convert_from_path
from transmeta import TransMeta

from apps.homebrew.models import HomebrewModel
from apps.rulebook.font_utils import get_font_choices
from phasesix.models import ModelWithImage, PhaseSixModel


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
            replaced = self._replaced_online_pdfs(kwargs.get("update_fields"))
            super().save(*args, **kwargs)
            if replaced:
                self.sections.filter(language__in=replaced).delete()

    def _replaced_online_pdfs(self, update_fields=None):
        """The languages whose online PDF differs from the stored one, among the
        fields to save. Locks the row until the save is through."""
        names = [
            f"pdf_online_{code}"
            for code, _name in settings.LANGUAGES
            if update_fields is None or f"pdf_online_{code}" in update_fields
        ]
        if not names:
            return []
        books = type(self).objects.select_for_update()
        stored = books.filter(pk=self.pk).values(*names).first()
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
        the next upload. Reads the row again first: another upload may have
        changed it since this instance was loaded."""
        name = f"pdf_online_{language}"
        old_name = getattr(self, name).name
        try:
            with transaction.atomic():
                self.refresh_from_db(
                    from_queryset=WorldBook.objects.select_for_update()
                )
                old_name = getattr(self, name).name
                setattr(self, name, upload)
                self.save(update_fields=[name])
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
                name = f"preview_image_{language_code}"
                getattr(self, name).save(
                    f"{self.book_title}_{language_code}.png", buf, save=False
                )
                self.save(update_fields=[name])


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
