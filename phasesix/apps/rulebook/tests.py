from io import BytesIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from django.core.files.uploadedfile import SimpleUploadedFile
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.rulebook.appendixes import FoesAppendix, QuirksAppendix
from apps.rulebook.models import Book, Chapter, WorldBook
from apps.worlds.models import World

STERNLOS_HOST = "sternlos.test"


class AppendixTests(TestCase):
    def test_appendixes_list_canon_content_only(self):
        """A campaign's or character's homebrew and plot lore may carry the
        world's extensions, but the rulebook's appendixes leave them out."""
        from apps.horror.models import Quirk, QuirkCategory
        from apps.knowledge.tests.utils import create_campaign, create_user
        from apps.rules.models import Foe, FoeType

        campaign = create_campaign("Moor", create_user("appendix-gm"))
        world = campaign.world_extension
        beasts = FoeType.objects.create(name_de="Beasts")
        category = QuirkCategory.objects.create(name_de="Fears")
        for name, fields in (
            ("Canon", {}),
            ("Campaign", {"is_homebrew": True, "homebrew_campaign": campaign}),
            ("Hidden", {"is_homebrew": True, "visible_to_players": False}),
        ):
            foe = Foe.objects.create(name_de=name, type=beasts, **fields)
            foe.extensions.add(world)
            Quirk.objects.create(name_de=name, category=category, **fields)
        # A canon foe hidden in this world is missing as well.
        officer = Foe.objects.create(name_de="Officer", type=beasts)
        officer.extensions.add(world)
        officer.hidden_in_worlds.add(world)

        book = SimpleNamespace(world=SimpleNamespace(extension=world))
        for appendix in (FoesAppendix, QuirksAppendix):
            with self.subTest(appendix=appendix.name):
                self.assertEqual(
                    [obj.name_de for obj in appendix(book).get_queryset()], ["Canon"]
                )

    def test_the_foes_appendix_sorts_by_type_tier_role_and_name(self):
        from apps.knowledge.tests.utils import create_campaign, create_user
        from apps.rules.models import Extension, Foe, FoeType

        world = create_campaign("Heath", create_user("order-gm")).world_extension
        core = Extension.objects.create(
            name_de="Kern", identifier="order-core", is_mandatory=True
        )
        undead = FoeType.objects.create(name_de="Untote")
        beasts = FoeType.objects.create(name_de="Bestien")
        for name, foe_type, tier, role in (
            ("Zombie", undead, None, ""),
            ("Ghul", undead, 1, "standard"),
            ("Wolf", beasts, 2, "bruiser"),
            ("Ärgerling", beasts, 2, ""),
            ("Bär", beasts, None, "solo"),
            ("Ratte", beasts, 1, "horde"),
            ("Kobold", beasts, 2, "bruiser"),
            ("Alpha", beasts, 2, "minion"),
        ):
            foe = Foe.objects.create(name_de=name, type=foe_type, tier=tier, role=role)
            # In the world and the core: listed once.
            foe.extensions.add(world, core)
        foe.foefeature_set.create(name_de="Rudel", description_de=".")

        book = SimpleNamespace(world=SimpleNamespace(extension=world))
        foes = FoesAppendix(book).get_queryset()

        self.assertEqual(
            [foe.name_de for foe in foes],
            [
                # Bestien: tier 1, then 2 by role (minion, bruiser, none), no tier.
                "Ratte",
                "Alpha",
                "Kobold",
                "Wolf",
                "Ärgerling",
                "Bär",
                # Untote
                "Ghul",
                "Zombie",
            ],
        )
        # What the blocks show is loaded with them.
        with self.assertNumQueries(0):
            [
                (
                    foe.type.name,
                    list(foe.foefeature_set.all()),
                    [p.protection_type for p in foe.foeprotection_set.all()],
                    list(foe.foeaction_set.all()),
                    list(foe.resistances.all()),
                )
                for foe in foes
            ]

    def test_the_rules_of_a_lineage_stand_once_above_its_variants(self):
        from apps.rulebook.appendixes import TemplatesAppendix
        from apps.rules.models import Extension, Lineage, Template, TemplateCategory

        world = Extension.objects.create(name_de="Welt", identifier="book-w", type="w")
        category = TemplateCategory.objects.create(name_de="Abstammung")
        android = Lineage.objects.create(name_de="Android", rules_de="Atmet nicht.")
        human = Lineage.objects.create(name_de="Mensch")
        for name, lineage in (
            ("A", android),
            ("B", human),
            ("C", android),
            ("D", None),
        ):
            Template.objects.create(
                name_de=name, category=category, variant_of=lineage
            ).extensions.add(world)

        book = SimpleNamespace(world=SimpleNamespace(extension=world))
        templates = TemplatesAppendix(book).get_queryset()
        self.assertEqual([t.name_de for t in templates], ["A", "C", "B", "D"])
        html = render_to_string(
            "rulebook/pdf/appendix/templates.html", {"object_list": templates}
        )
        self.assertEqual(html.count("Atmet nicht."), 1)
        self.assertLess(html.index("Atmet nicht."), html.index(">A<"))

    def test_the_magic_appendixes_list_the_worlds_spells_once(self):
        from apps.magic.models import (
            BaseSpell,
            SpellTemplate,
            SpellTemplateCategory,
            SpellType,
            SpellVariant,
        )
        from apps.rulebook.appendixes import SpellsAppendix, SpellTemplatesAppendix
        from apps.rules.models import Attribute, Extension

        magic = Extension.objects.create(name_de="Magie", identifier="book-magic")
        world = Extension.objects.create(name_de="Welt", identifier="book-w", type="w")
        world.fixed_extensions.add(magic)
        elsewhere = Extension.objects.create(
            name_de="Anderswo", identifier="book-x", type="w"
        )
        spell_fields = {
            "type": SpellType.objects.create(
                name_de="Hexerei",
                reference_attribute=Attribute.objects.create(
                    name_de="Geist", identifier="mind", kind="per"
                ),
            ),
            "variant": SpellVariant.objects.create(name_de="Angriff"),
            "spell_point_cost": 1,
        }
        category = SpellTemplateCategory.objects.create(name_de="Form")
        for name, extensions, homebrew in (
            # In the world and in its magic: listed once.
            ("Both", (world, magic), False),
            ("Magic", (magic,), False),
            ("Elsewhere", (elsewhere,), False),
            ("Homebrew", (world,), True),
        ):
            BaseSpell.objects.create(
                name_de=name, rules_de=".", is_homebrew=homebrew, **spell_fields
            ).extensions.add(*extensions)
            if not homebrew:
                SpellTemplate.objects.create(
                    name_de=name, category=category
                ).extensions.add(*extensions)

        book = SimpleNamespace(world=SimpleNamespace(extension=world))
        for appendix in (SpellsAppendix, SpellTemplatesAppendix):
            with self.subTest(appendix=appendix.name):
                self.assertCountEqual(
                    [obj.name_de for obj in appendix(book).get_queryset()],
                    ["Both", "Magic"],
                )


def png_upload(name):
    buffer = BytesIO()
    Image.new("RGB", (40, 56), "navy").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue())


def pdf_upload(name):
    return SimpleUploadedFile(name, b"%PDF-1.4 " + name.encode())


@override_settings(ALLOWED_HOSTS=["testserver", STERNLOS_HOST])
class ChapterLanguageTests(TestCase):
    """A chapter names the language its text is written in: without an English
    file the English page shows the German one."""

    def test_the_text_names_its_language(self):
        World.objects.create(name_de="Standard", slug="standard", is_default=True)
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            chapter = Chapter.objects.create(
                book=Book.objects.create(name_de="Regelwerk"),
                identifier="regeln",
                name_de="Regeln",
                fa_icon_class="fas fa-book",
                rules_file_de=SimpleUploadedFile("de.md", b"Text."),
            )
            for file, language in ((None, "de"), (b"A text.", "en")):
                if file:
                    chapter.rules_file_en = SimpleUploadedFile("en.md", file)
                    chapter.save()
                with self.subTest(language=language):
                    response = self.client.get(
                        chapter.get_absolute_url(), headers={"accept-language": "en"}
                    )
                    self.assertContains(
                        response, f'<div class="rules" lang="{language}">'
                    )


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

    def test_a_brand_domain_shows_only_its_own_book(self):
        response = self.get_books("de", HTTP_HOST=STERNLOS_HOST)

        books = response.context["books"]
        self.assertEqual([entry.brand for entry in books], ["sternlos"])
        # The book's website is this site: no link to it.
        self.assertEqual(books[0].website_host, "")
