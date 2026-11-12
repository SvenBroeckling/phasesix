"""What each kind shows to whom: the search must find exactly what the user
could open on the brand, never homebrew, inactive or private content."""

from django.contrib.auth.models import AnonymousUser, User
from django.test import TestCase
from django.utils import translation

from apps.armory.models import CurrencyMap, Item, ItemType
from apps.campaigns.models import Campaign
from apps.magic.models import BaseSpell, SpellType, SpellVariant
from apps.pantheon.models import Entity, EntityCategory
from apps.rules.models import (
    Attribute,
    Extension,
    Foe,
    FoeType,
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
                name_de=name, type=item_type, is_homebrew=homebrew, weight=1, price=1
            ).extensions.add(extension)

        for name, listed in [("Drachentöter", True), ("Drachenblut", False)]:
            category = TemplateCategory.objects.create(
                name_de=name, allow_for_reputation=listed
            )
            Template.objects.create(name_de=name, category=category).extensions.add(
                core
            )

        spell_type = SpellType.objects.create(
            name_de="Hexerei",
            reference_attribute=Attribute.objects.create(
                name_de="Geist", identifier="mind", kind="per"
            ),
        )
        variant = SpellVariant.objects.create(name_de="Angriff")
        for name, homebrew in [("Drachenatem", False), ("Drachenruf", True)]:
            BaseSpell.objects.create(
                name_de=name,
                type=spell_type,
                variant=variant,
                spell_point_cost=1,
                is_homebrew=homebrew,
            )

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
                public | {("item", "Drachenzahn"), ("item", "Drachendrohne")},
            ),
            (
                self.reader,
                None,
                public | {("item", "Drachenzahn"), ("item", "Drachendrohne")},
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
                    ("wiki", "Drachenversteck"),
                },
            ),
        ]:
            with self.subTest(user=str(user), world=world):
                # Never: inactive pages, homebrew, unlisted template categories,
                # entities of inactive pages; the foe and the entity of a found
                # page show as that page.
                self.assertEqual(found("drach", user, world=world), expected)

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
