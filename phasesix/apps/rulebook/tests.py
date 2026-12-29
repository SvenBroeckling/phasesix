from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.rulebook.models import Book, Chapter, WorldBook
from apps.worlds.models import World

STERNLOS_HOST = "sternlos.test"


def png_upload(name):
    buffer = BytesIO()
    Image.new("RGB", (40, 56), "navy").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue())


def pdf_upload(name):
    return SimpleUploadedFile(name, b"%PDF-1.4 " + name.encode())


@override_settings(ALLOWED_HOSTS=["testserver", STERNLOS_HOST])
class DownloadViewTests(TestCase):
    """The download page shows every world book with the files it has."""

    @classmethod
    def setUpTestData(cls):
        book = Book.objects.create(name_de="Regelwerk", name_en="Rulebook")
        cls.books = {}
        for ordering, (brand, title, files) in enumerate(
            (
                ("phasesix", "Phase Six", "all"),
                ("tirakan", "Realms of Tirakan", "all"),
                ("nexus", "NEXUS", "some"),
                ("sternlos", "Sternlos", "none"),
            )
        ):
            world = World.objects.create(
                name_de=title,
                name_en=title,
                brand_name_de=title,
                slug=brand,
                scss_file=f"theme/{brand}.scss",
                brand_logo=f"brand_logos/{brand}.png",
                dns_domain_name=STERNLOS_HOST if brand == "sternlos" else None,
            )
            world_book = WorldBook(
                world=world,
                book=book,
                ordering=ordering,
                book_title_de=title,
                book_title_en=title,
                book_claim_en=f"{title} claim",
                book_title_image=png_upload(f"{brand}_title.png"),
                book_website=f"https://{STERNLOS_HOST}" if brand == "sternlos" else "",
                book_heading_font="Morris Roman" if brand == "tirakan" else "Oxanium",
            )
            if files == "all":
                for prefix in ("pdf_online", "pdf_print", "character_sheet_pdf"):
                    for code in ("de", "en"):
                        setattr(
                            world_book,
                            f"{prefix}_{code}",
                            pdf_upload(f"{brand}_{prefix}_{code}.pdf"),
                        )
                world_book.preview_image_de = png_upload(f"{brand}_de.png")
                world_book.preview_image_en = png_upload(f"{brand}_en.png")
            elif files == "some":
                world_book.pdf_online_de = pdf_upload(f"{brand}_online_de.pdf")
                world_book.character_sheet_pdf_en = pdf_upload(f"{brand}_sheet_en.pdf")
                world_book.preview_image_de = png_upload(f"{brand}_de.png")
            world_book.save()
            cls.books[brand] = world_book

    def get_books(self, language, **headers):
        response = self.client.get(
            reverse("rulebook:download"), HTTP_ACCEPT_LANGUAGE=language, **headers
        )
        self.assertEqual(response.status_code, 200)
        return response

    def test_every_book_with_the_files_it_has_in_the_visitors_language_first(self):
        for language, columns in (("en", ["en", "de"]), ("de", ["de", "en"])):
            with self.subTest(language=language):
                response = self.get_books(language)
                entries = {entry.brand: entry for entry in response.context["books"]}
                self.assertEqual(
                    [entry.brand for entry in response.context["books"]],
                    ["phasesix", "tirakan", "nexus", "sternlos"],
                )

                full = entries["tirakan"]
                self.assertEqual([code for code, _name in full.languages], columns)
                self.assertEqual(len(full.rows), 3)
                self.assertTrue(all(all(row.cells) for row in full.rows))
                self.assertEqual(
                    full.rows[0].cells[0].url,
                    getattr(self.books["tirakan"], f"pdf_online_{columns[0]}").url,
                )
                self.assertEqual(
                    full.rows[0].cells[0].size,
                    len(b"%PDF-1.4 ") + len(f"tirakan_pdf_online_{columns[0]}.pdf"),
                )
                self.assertEqual(
                    full.preview_image,
                    getattr(self.books["tirakan"], f"preview_image_{columns[0]}"),
                )

                # Only some files: the print row is left out, a missing file is an empty cell,
                # the only preview stands in for the other language's.
                some = entries["nexus"]
                cells = {
                    row.label: [cell and cell.language for cell in row.cells]
                    for row in some.rows
                }
                self.assertEqual(len(cells), 2)
                self.assertEqual(
                    list(cells.values()),
                    [
                        [None, "de"] if language == "en" else ["de", None],
                        ["en", None] if language == "en" else [None, "en"],
                    ],
                )
                self.assertEqual(
                    some.preview_image, self.books["nexus"].preview_image_de
                )

                # No files at all: no table, no preview; the cover is made from the title image.
                none = entries["sternlos"]
                self.assertEqual(
                    (none.rows, none.languages, none.preview_image), ([], [], None)
                )
                self.assertEqual(none.website_host, STERNLOS_HOST)

        self.assertIn(
            "theme/fonts/MorrisRoman/stylesheet.css",
            response.context["book_font_stylesheets"],
        )

    def test_the_old_chapter_pages_lead_to_the_books(self):
        chapter = Chapter.objects.create(
            book=Book.objects.get(), identifier="kampf", fa_icon_class="fas fa-book"
        )
        for number in (chapter.pk, 9999):
            with self.subTest(number=number):
                self.assertRedirects(
                    self.client.get(f"/rulebook/chapter/{number}"),
                    chapter.get_absolute_url(),
                    status_code=301,
                )

    def test_a_brand_domain_shows_only_its_own_book(self):
        response = self.get_books("de", HTTP_HOST=STERNLOS_HOST)

        books = response.context["books"]
        self.assertEqual([entry.brand for entry in books], ["sternlos"])
        # The book's website is this site: no link to it.
        self.assertEqual(books[0].website_host, "")
