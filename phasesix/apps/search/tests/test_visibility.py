"""What each kind shows to whom: the search must find exactly what the user
could open on the brand, never homebrew, inactive or private content."""

from django.contrib.auth.models import AnonymousUser, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from apps.armory.models import CurrencyMap, Item, ItemType
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.forum.models import Board, Thread
from apps.magic.models import BaseSpell, SpellType, SpellVariant
from apps.pantheon.models import Entity, EntityCategory
from apps.plots.models import Plot
from apps.rulebook.models import Book, Chapter, WorldBook
from apps.rules.models import (
    Attribute,
    Extension,
    Foe,
    FoeType,
    Lineage,
    Template,
    TemplateCategory,
)
from apps.search.service import rebuild, search
from apps.search.tests.utils import found
from apps.worlds.models import WikiPage, World


class SearchVisibilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = User.objects.create_user("member")
        cls.reader = User.objects.create_user("reader")
        core = Extension.objects.create(
            name_en="Core", identifier="core", is_mandatory=True
        )
        cls.tirakan_ext = Extension.objects.create(
            name_en="Tirakan", identifier="tirakan", type="w"
        )
        nexus_ext = Extension.objects.create(
            name_en="Nexus", identifier="nexus", type="w"
        )
        cls.tirakan = World.objects.create(
            name_en="Tirakan", slug="tirakan", extension=cls.tirakan_ext, is_core=True
        )
        hidden = World.objects.create(
            name_en="Hidden", slug="hidden", created_by=cls.member
        )
        shown = World.objects.create(name_en="Shown", slug="shown")
        Campaign.objects.create(
            name="Open table",
            slug="open-table",
            created_by=cls.member,
            world=shown,
            world_extension=cls.tirakan_ext,
            epoch_extension=Extension.objects.create(
                name_en="Epoch", identifier="epoch", type="e"
            ),
            currency_map=CurrencyMap.objects.create(name="Coins"),
            visibility=Campaign.Visibility.PUBLIC,
        )

        def page(name, world, **fields):
            return WikiPage.objects.create(
                name_de=name, slug=name.lower(), world=world, text_de=name, **fields
            )

        hoard = page("Drachenhort", cls.tirakan)
        grave = page("Drachengrab", cls.tirakan, is_active=False)
        page("Drachenversteck", hidden)
        page("Drachenmarkt", shown)

        item_type = ItemType.objects.create(name_de="Beute")
        for name, extension, homebrew in [
            ("Drachenschuppe", core, False),
            ("Drachenzahn", cls.tirakan_ext, False),
            ("Drachendrohne", nexus_ext, False),
            ("Drachenei", core, True),
        ]:
            Item.objects.create(
                name_de=name,
                rules_de="Funkelt im Mondlicht.",
                type=item_type,
                is_homebrew=homebrew,
                weight=1,
                price=1,
            ).extensions.add(extension)

        for name, listed in [("Drachentöter", True), ("Drachenblut", False)]:
            category = TemplateCategory.objects.create(
                name_de=name, allow_for_reputation=listed
            )
            Template.objects.create(name_de=name, category=category).extensions.add(
                core
            )
        # A variant comes with its lineage, whatever its category allows.
        Template.objects.create(
            name_de="Drachenmodell",
            category=TemplateCategory.objects.create(name_de="Drachenmodelle"),
            variant_of=Lineage.objects.create(name_de="Android"),
        ).extensions.add(core)

        spell_type = SpellType.objects.create(
            name_de="Hexerei",
            reference_attribute=Attribute.objects.create(
                name_de="Geist", identifier="mind", kind="per"
            ),
        )
        variant = SpellVariant.objects.create(name_de="Angriff")
        for name, extension, homebrew in [
            ("Drachenatem", core, False),
            ("Drachenflug", nexus_ext, False),
            ("Drachenruf", core, True),
        ]:
            BaseSpell.objects.create(
                name_de=name,
                type=spell_type,
                variant=variant,
                spell_point_cost=1,
                is_homebrew=homebrew,
            ).extensions.add(extension)

        Foe.objects.create(
            name_de="Drachling",
            type=FoeType.objects.create(name_de="Echsen"),
            wiki_page=hoard,
        ).extensions.add(core)
        category = EntityCategory.objects.create(name_de="Götter")
        Entity.objects.create(
            name_de="Drachengott", category=category, wiki_page=grave
        ).extensions.add(core)
        Entity.objects.create(
            name_de="Drachenmutter", category=category, wiki_page=hoard
        ).extensions.add(core)
        rebuild()

    def setUp(self):
        # search() uses the active language; other tests may leave English active.
        self.enterContext(translation.override("de"))

    def test_each_kind_finds_what_its_detail_page_shows(self):
        public = {
            ("wiki", "Drachenhort"),
            # A public campaign makes its private world visible to everyone.
            ("wiki", "Drachenmarkt"),
            ("item", "Drachenschuppe"),
            ("template", "Drachentöter"),
            ("spell", "Drachenatem"),
        }
        for user, world, expected in [
            (
                AnonymousUser(),
                None,
                public
                | {
                    ("item", "Drachenzahn"),
                    ("item", "Drachendrohne"),
                    ("spell", "Drachenflug"),
                },
            ),
            (
                self.reader,
                None,
                public
                | {
                    ("item", "Drachenzahn"),
                    ("item", "Drachendrohne"),
                    ("spell", "Drachenflug"),
                },
            ),
            # The brand's material is its extensions and the core only.
            (AnonymousUser(), self.tirakan, public | {("item", "Drachenzahn")}),
            (
                self.member,
                None,
                public
                | {
                    ("item", "Drachenzahn"),
                    ("item", "Drachendrohne"),
                    ("spell", "Drachenflug"),
                    ("wiki", "Drachenversteck"),
                },
            ),
        ]:
            with self.subTest(user=str(user), world=world):
                # Never: inactive pages, homebrew, unlisted template categories,
                # entities of inactive pages; the foe and the entity of a found
                # page show as that page.
                self.assertEqual(found("drach", user, world=world), expected)
                # The rules of an item are found where its name is.
                self.assertEqual(
                    found("mondlicht", user, world=world),
                    {hit for hit in expected if hit[0] == "item"},
                )

    def test_a_foe_or_entity_shows_as_its_wiki_page_unless_filtered_by_kind(self):
        results = search("drach", user=AnonymousUser())
        hoard = next(hit for hit in results.hits if hit.title == "Drachenhort")
        self.assertEqual(
            [(twin.kind, twin.title) for twin in hoard.also],
            [("entity", "Drachenmutter"), ("foe", "Drachling")],
        )
        self.assertEqual(results.kind_counts["foe"], 1)

        self.assertEqual(
            found("drach", AnonymousUser(), kinds=["foe"]), {("foe", "Drachling")}
        )

    def test_a_foe_hidden_in_a_world_is_not_found_on_that_brand(self):
        nexus = World.objects.create(
            name_en="Nexus",
            slug="nexus",
            extension=Extension.objects.get(identifier="nexus"),
        )
        worm = Foe.objects.create(name_de="Lindwurm", type=FoeType.objects.get())
        worm.extensions.add(Extension.objects.get(identifier="core"))
        worm.hidden_in_worlds.add(self.tirakan_ext)
        rebuild()

        for world, expected in (
            (None, {("foe", "Lindwurm")}),
            (nexus, {("foe", "Lindwurm")}),
            (self.tirakan, set()),
        ):
            with self.subTest(world=world):
                self.assertEqual(
                    found("lindwurm", AnonymousUser(), world=world), expected
                )


class PeopleAndRulebookVisibilityTests(TestCase):
    """Characters, campaigns, master plots, forum threads, profiles and the
    rulebook, for anonymous visitors, a player, the owner and staff."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner")
        cls.reader = User.objects.create_user("reader")
        cls.staff = User.objects.create_user("staff", is_staff=True)
        User.objects.create_user("drachenfan")
        User.objects.create_user("drachenalt", is_active=False)

        epoch = Extension.objects.create(name_en="Epoch", identifier="epoch", type="e")
        tirakan_ext = Extension.objects.create(
            name_en="Tirakan", identifier="tirakan", type="w"
        )
        cls.secret_ext = secret_ext = Extension.objects.create(
            name_en="Secret", identifier="secret", type="w"
        )
        cls.tirakan = World.objects.create(
            name_en="Tirakan", slug="tirakan", extension=tirakan_ext, is_core=True
        )
        World.objects.create(
            name_de="Secret", slug="secret", extension=secret_ext, created_by=cls.owner
        )
        coins = CurrencyMap.objects.create(name="Coins")

        def campaign(name, visibility):
            return Campaign.objects.create(
                name=name,
                slug=name.lower(),
                created_by=cls.owner,
                world=cls.tirakan,
                world_extension=tirakan_ext,
                epoch_extension=epoch,
                currency_map=coins,
                visibility=visibility,
            )

        campaign("Drachentafel", Campaign.Visibility.PUBLIC)
        closed = campaign("Drachenrunde", Campaign.Visibility.PARTICIPANTS)

        def plot(name, extension, **fields):
            return Plot.objects.create(
                name=name,
                player_abstract=f"{name} für alle",
                gm_description="Drachengeheimnis des Spielleiters",
                world_extension=extension,
                epoch_extension=epoch,
                **fields,
            )

        plot("Drachenjagd", tirakan_ext, created_by=cls.staff)
        plot("Drachenpakt", tirakan_ext, created_by=cls.owner, is_homebrew=True)
        # A master of a private world: only for who may view the world.
        plot("Drachenfluch", secret_ext, created_by=cls.owner)
        master = plot("Drachenfest", tirakan_ext, created_by=cls.staff)
        campaign_plot = plot(
            "Runde", tirakan_ext, campaign=closed, created_by=cls.owner
        )

        lineage = Lineage.objects.create(name_de="Mensch")
        pronoun = Pronoun.objects.create(nominative_de="sie", dative_de="ihr")

        def character(name, **fields):
            return Character.objects.create(
                name=name,
                currency_map=coins,
                lineage=lineage,
                pronoun=pronoun,
                **fields,
            )

        # A player character of a participants-only campaign: its sheet is public.
        character("Drachenreiter", created_by=cls.owner, campaign=closed)
        character("Drachenwirt", created_by=cls.owner, plot=campaign_plot)
        character("Drachenhüter", created_by=cls.staff, plot=master)
        character("Drachenkind")  # without an account: not indexed
        # The originals of wiki pages: found as far as their page is.
        for name, fields in (
            ("Drachenpriester", {"world": cls.tirakan}),
            ("Drachenspion", {"world": World.objects.get(slug="secret")}),
            ("Drachenrest", {"world": cls.tirakan, "is_active": False}),
        ):
            page = WikiPage.objects.create(
                name_de=name[7:], slug=name.lower(), **fields
            )
            character(name, wiki_page=page)

        board = Board.objects.create(name="Allgemein", language="de")
        staff_board = Board.objects.create(
            name="Intern", language="de", is_staff_only=True
        )
        for name, on_board in [
            ("Drachenfragen", board),
            ("Drachenplanung", staff_board),
        ]:
            thread = Thread.objects.create(board=on_board, name=name)
            thread.post_set.create(text=f"{name}?", created_by=cls.reader)

        book = Book.objects.create(name_de="Regelwerk")

        def chapter(identifier, text, **fields):
            return Chapter.objects.create(
                book=book,
                identifier=identifier,
                name_de=identifier.title(),
                fa_icon_class="fas fa-book",
                rules_file_de=SimpleUploadedFile(f"{identifier}.md", text.encode()),
                **fields,
            )

        cls.old_chapter = chapter(
            "regeln",
            "Einleitung.\n\n# Drachenkunde\n\nÜber Drachen.\n\n"
            "## Drachenzähmung\n\nDrachen zähmen.\n\n## Drachenflug\n\nFliegen.",
        )
        chapter("geheim", "# Drachenlore\n\nNur für die Runde.", is_homebrew=True)
        phasesix = World.objects.create(name_de="Phase Six", slug="p6", is_default=True)
        cls.book = WorldBook.objects.create(world=phasesix, book=book)
        cls.tirakan_book = WorldBook.objects.create(world=cls.tirakan, book=book)
        cls.tirakan_book.disabled_chapters.add(
            chapter("anhang", "# Drachenanhang\n\nNicht auf Tirakan.")
        )
        rebuild()

    def setUp(self):
        self.enterContext(translation.override("de"))

    def test_each_kind_finds_what_its_page_shows(self):
        public = {
            ("character", "Drachenreiter"),
            ("character", "Drachenpriester"),
            ("campaign", "Drachentafel"),
            ("plot", "Drachenjagd"),
            ("plot", "Drachenfest"),
            ("thread", "Drachenfragen"),
            ("profile", "drachenfan"),
            ("rulebook", "Regeln › Drachenkunde"),
            ("rulebook", "Regeln › Drachenzähmung"),
            ("rulebook", "Anhang › Drachenanhang"),
        }
        owner = {
            ("character", "Drachenwirt"),
            ("character", "Drachenspion"),
            ("campaign", "Drachenrunde"),
            ("plot", "Drachenpakt"),
            ("plot", "Drachenfluch"),
        }
        staff = {
            ("character", "Drachenhüter"),
            ("plot", "Drachenpakt"),
            ("thread", "Drachenplanung"),
        }
        on_tirakan = public - {
            ("rulebook", "Anhang › Drachenanhang"),
        }
        for user, world, expected in [
            (AnonymousUser(), None, public),
            (self.reader, None, public),
            (self.owner, None, public | owner),
            (self.staff, None, public | staff),
            # The brand's rulebook disables a chapter; its library shows only
            # its own world's masters.
            (self.owner, self.tirakan, on_tirakan | owner - {("plot", "Drachenfluch")}),
        ]:
            with self.subTest(user=str(user), world=world):
                # Never: GM texts, character notes, characters without an
                # account, homebrew chapters, inactive users' profiles; at most
                # two sections of one chapter.
                self.assertEqual(found("drach", user, world=world), expected)

    def test_mine_holds_the_users_own_characters_campaigns_and_masters(self):
        self.assertEqual(
            found("drach", self.owner, mine=True),
            {
                ("character", "Drachenreiter"),
                ("character", "Drachenwirt"),
                ("campaign", "Drachentafel"),
                ("campaign", "Drachenrunde"),
                ("plot", "Drachenpakt"),
                ("plot", "Drachenfluch"),
            },
        )
        self.assertEqual(found("drach", AnonymousUser(), mine=True), set())

    def test_the_world_facet_names_only_worlds_the_user_may_view(self):
        # The owner's public character belongs to the owner's private world.
        Character.objects.get(name="Drachenreiter").extensions.add(self.secret_ext)
        rebuild(["character"])
        facets = {
            user.username or "anonymous": {
                w.name for w in search("drachenreiter", user=user).worlds
            }
            for user in (AnonymousUser(), self.owner)
        }
        self.assertEqual(facets, {"anonymous": set(), "owner": {"Secret"}})
        secret = World.objects.get(slug="secret").pk
        for user, world_id in [(AnonymousUser(), None), (self.owner, secret)]:
            with self.subTest(user=str(user)):
                (hit,) = search("drachenreiter", user=user).hits
                self.assertEqual(hit.world_id, world_id)
                self.assertEqual(
                    len(search("drachenreiter", user=user, worlds=[secret]).hits),
                    1 if world_id else 0,
                )

    def rules(self, query, world=None, **kwargs):
        return [
            (hit.title, hit.context, hit.snippet, hit.url)
            for hit in search(
                query, user=AnonymousUser(), world=world, kinds=["rulebook"], **kwargs
            ).hits
        ]

    def store(self, world_book, language, *sections):
        with self.captureOnCommitCallbacks(execute=True):
            world_book.store_online_pdf(
                language,
                SimpleUploadedFile("buch.pdf", b"%PDF"),
                "0" * 64,
                [
                    {
                        "level": len(path),
                        "path": list(path),
                        "title": path[-1],
                        "pdf_page": page + 2,
                        "printed_page": str(page) if page else None,
                        "text": text,
                    }
                    for path, page, text in sections
                ],
            )

    def test_the_old_chapters_find_hits_but_never_show_their_text(self):
        download = reverse("rulebook:download")
        hit = ("Regeln › Drachenflug", "Regelwerk", "", download)
        self.assertEqual(self.rules("fliegen"), [hit])

        # With a PDF they lead to it, without a page.
        with self.captureOnCommitCallbacks(execute=True):
            self.book.store_online_pdf("de", SimpleUploadedFile("alt.pdf", b"%PDF"))
        self.assertEqual(
            self.rules("fliegen"), [(*hit[:3], self.book.pdf_online_de.url)]
        )

    def test_the_sections_of_a_book_replace_the_old_chapters(self):
        self.store(
            self.book,
            "de",
            (["Drachen"], 0, "Schuppen."),
            (["Drachen", "Der Mindestwurf"], 8, "Drachen fliegen."),
            (["Drachen", "Zähmung"], 9, "Drachen zähmen."),
            (["Kampf"], 20, ""),
            (["Kampf", "Der Mindestwurf"], 21, "Drachen treffen."),
        )
        self.store(self.tirakan_book, "de", (["Lindwurm"], 5, "Drachen auf Tirakan."))
        pdf = self.book.pdf_online_de.url

        # A page without a printed number names the book instead.
        self.assertEqual(
            self.rules("schuppen"),
            [("Drachen", "Regelwerk", "Schuppen.", f"{pdf}#page=2")],
        )
        # Two hits of one chapter at most, and only the book of the brand.
        hits = self.rules("drachen")
        self.assertEqual(len(hits), 3)
        self.assertIn(
            (
                "Kampf › Der Mindestwurf",
                "Seite 21",
                "Drachen treffen.",
                f"{pdf}#page=23",
            ),
            hits,
        )
        self.assertEqual(
            self.rules("drachen", world=self.tirakan),
            [
                (
                    "Lindwurm",
                    "Seite 5",
                    "Drachen auf Tirakan.",
                    f"{self.tirakan_book.pdf_online_de.url}#page=7",
                )
            ],
        )
        # The other language has no sections, the old chapters have no text in it.
        self.assertEqual(self.rules("schuppen", lang="en"), [])
        self.assertEqual(self.rules("drachen", world=World(pk=0)), [])

        # A new address of the same PDF needs no new index.
        WorldBook.objects.filter(pk=self.book.pk).update(pdf_online_de="neu.pdf")
        self.assertTrue(self.rules("schuppen")[0][3].endswith("neu.pdf#page=2"))

    def test_another_pdf_in_the_admin_deletes_the_sections(self):
        section = (["Drachen"], 1, "Schuppen.")
        for name, value in (
            ("replaced", SimpleUploadedFile("neu.pdf", b"%PDF-neu")),
            ("cleared", None),
        ):
            with self.subTest(name):
                self.store(self.book, "de", section)
                self.store(self.book, "en", section)
                book = WorldBook.objects.get(pk=self.book.pk)
                book.book_title_de = "Titel"
                with self.captureOnCommitCallbacks(execute=True):
                    book.save()
                self.assertEqual(len(self.rules("schuppen")), 1)

                book.pdf_online_de = value
                with self.captureOnCommitCallbacks(execute=True):
                    book.save()
                self.assertEqual(
                    [stored.language for stored in book.sections.all()], ["en"]
                )
                self.assertEqual(self.rules("schuppen"), [])
                self.assertEqual(len(self.rules("fliegen")), 1)
                self.book.refresh_from_db()

    def test_a_new_text_of_an_old_chapter_is_found(self):
        self.old_chapter.rules_file_de = SimpleUploadedFile("r.md", b"Lindwurm.")
        with self.captureOnCommitCallbacks(execute=True):
            self.old_chapter.save()
        self.assertEqual([hit[0] for hit in self.rules("lindwurm")], ["Regeln"])
