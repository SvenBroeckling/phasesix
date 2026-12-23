from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.armory.models import (
    Item,
    ItemType,
    Keyword,
    ProtectionType,
    RiotGear,
    RiotGearType,
    Weapon,
    WeaponModification,
    WeaponModificationType,
    WeaponType,
)
from apps.rules.models import Extension
from apps.worlds.models import WikiPage, World

WORLD_HOST = "material.example.org"


def force_keyword():
    """Force as armory 0045 creates it, with a shortened rule."""
    return Keyword.objects.create(
        identifier="force",
        name_de="Wucht",
        name_en="Force",
        description_de=(
            "Kommt ein Treffer an, verringert sich sein Schutzpool um {X}, "
            "und er wird {X} m weggestoßen."
        ),
        ordering=996,
        is_evergreen=True,
        show_in_dice_rolls=True,
        show_in_summary=True,
    )


class MaterialWorldMixin:
    """A core extension, a world brand served on WORLD_HOST and a foreign world."""

    def setUp(self):
        self.core = Extension.objects.create(
            name_de="Kern", name_en="Core", identifier="core", is_mandatory=True
        )
        self.world_extension = Extension.objects.create(
            name_de="Welt", name_en="World", identifier="world", type="w"
        )
        self.foreign_extension = Extension.objects.create(
            name_de="Fremd", name_en="Foreign", identifier="foreign", type="w"
        )
        self.world = World.objects.create(
            name_de="Welt",
            name_en="World",
            brand_name_de="Welt",
            slug="material-world",
            extension=self.world_extension,
            dns_domain_name=WORLD_HOST,
            brand_logo="brand_logos/material.png",
        )

    def get_world(self, url):
        return self.client.get(url, headers={"host": WORLD_HOST})


@override_settings(ALLOWED_HOSTS=["testserver", WORLD_HOST])
class WeaponDetailTests(MaterialWorldMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.weapon_type = WeaponType.objects.create(
            name_de="Klingen", name_en="Blades"
        )
        self.weapon = self.create_weapon(
            "Langschwert", "Long sword", self.world_extension
        )
        self.weapon.description_de = "Eine **lange** Klinge aus Sternenstahl."
        self.weapon.save()
        self.sibling = self.create_weapon("Dolch", "Dagger", self.core)
        self.foreign = self.create_weapon(
            "Laserklinge", "Laser blade", self.foreign_extension
        )
        self.homebrew = self.create_weapon("Eigenbau", "Homebrew", self.core)
        self.homebrew.is_homebrew = True
        self.homebrew.save()

    def create_weapon(self, name_de, name_en, extension):
        weapon = Weapon.objects.create(
            name_de=name_de,
            name_en=name_en,
            type=self.weapon_type,
            weight=1,
            price=10,
        )
        weapon.extensions.add(extension)
        return weapon

    def test_detail_page_shows_keyword_values_as_stat_tiles(self):
        piercing = Keyword.objects.create(
            identifier="test-piercing", name_de="Testdurchschlag", name_en="Piercing"
        )
        bleeding = Keyword.objects.create(
            identifier="test-bleeding",
            name_de="Testblutung",
            name_en="Bleeding",
            is_rare=True,
        )
        self.weapon.weaponkeyword_set.create(keyword=piercing, value=2)
        self.weapon.weaponkeyword_set.create(keyword=bleeding, value=1)

        response = self.get_world(self.weapon.get_absolute_url())

        tiles = response.content.decode().split('class="material-detail-stats"')[1]
        tiles = tiles.split('class="material-detail-text"')[0]
        self.assertIn("Testdurchschlag", tiles)
        self.assertNotIn("Testblutung", tiles)
        self.assertContains(response, "Testblutung")

    def test_rules_show_with_wiki_links_and_only_when_there_are_some(self):
        page = WikiPage.objects.create(
            name_de="Sternenstahl", slug="sternenstahl", world=self.world, text_de="."
        )
        urls = [self.weapon.get_absolute_url(), reverse("armory:weapon_list")]
        for url in urls:
            with self.subTest(url=url):
                response = self.get_world(url)
                self.assertNotContains(response, "material-detail-rules")
                self.assertNotContains(response, "catalog-card-rules")

        self.weapon.rules_de = "Bricht nie, dank [[sternenstahl|Sternenstahl]]."
        self.weapon.save()

        for url in urls:
            with self.subTest(url=url, rules=True):
                response = self.get_world(url)
                self.assertContains(response, "Bricht nie, dank")
                self.assertContains(response, page.get_absolute_url())

    def test_detail_page_lists_compatible_modifications(self):
        modification = WeaponModification.objects.create(
            name_de="Zielfernrohr",
            name_en="Scope",
            type=WeaponModificationType.objects.create(
                name_de="Optik", name_en="Optics"
            ),
            price=5,
        )
        modification.extensions.add(self.core)
        modification.available_for_weapon_types.add(self.weapon_type)

        response = self.get_world(self.weapon.get_absolute_url())

        self.assertContains(response, "Zielfernrohr")
        # Related weapons leave out foreign-world and homebrew weapons.
        self.assertEqual(list(response.context["related_objects"]), [self.sibling])

    def test_list_page_links_cards_to_detail_pages(self):
        response = self.get_world(reverse("armory:weapon_list"))

        self.assertContains(response, f'href="{self.weapon.get_absolute_url()}"')
        self.assertNotContains(response, self.foreign.get_absolute_url())


@override_settings(ALLOWED_HOSTS=["testserver", WORLD_HOST])
class RiotGearDetailTests(MaterialWorldMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.riot_gear = RiotGear.objects.create(
            name_de="Kettenhemd",
            name_en="Chain mail",
            description_de="Klirrende Ringe.",
            type=RiotGearType.objects.create(name_de="Rüstung", name_en="Armor"),
            weight=10,
            price=100,
        )
        self.riot_gear.extensions.add(self.core)

    def test_detail_page_shows_visible_riot_gear(self):
        response = self.get_world(self.riot_gear.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Kettenhemd")
        self.assertContains(
            response,
            '<meta property="og:description" content="Klirrende Ringe."/>',
            html=False,
        )
        # Without a description its rules describe the page.
        self.riot_gear.description_de = ""
        self.riot_gear.rules_de = "Klirrt beim **Schleichen**."
        self.riot_gear.save()
        self.assertContains(
            self.get_world(self.riot_gear.get_absolute_url()),
            '<meta property="og:description" content="Klirrt beim',
            html=False,
        )

    def test_list_page_links_cards_to_detail_pages(self):
        response = self.get_world(reverse("armory:riot_gear_list"))

        self.assertContains(response, f'href="{self.riot_gear.get_absolute_url()}"')


@override_settings(ALLOWED_HOSTS=["testserver", WORLD_HOST])
class MaterialListQueryTests(MaterialWorldMixin, TestCase):
    """The material lists cost the same queries however many cards and
    categories they show, extension badges included."""

    def add(self, model, category_model, category, extension=None, **fields):
        obj = model.objects.create(
            name_de=f"{category} {model.__name__}",
            type=category_model.objects.get_or_create(name_de=category)[0],
            rules_de="Hält in der [[festung|Festung]].",
            weight=1,
            price=1,
            **fields,
        )
        obj.extensions.add(extension or self.core, self.world_extension)
        return obj

    def test_queries_grow_neither_with_cards_nor_with_categories(self):
        for url_name, model, category_model in (
            ("armory:weapon_list", Weapon, WeaponType),
            ("armory:item_list", Item, ItemType),
            ("armory:riot_gear_list", RiotGear, RiotGearType),
        ):
            with self.subTest(url_name=url_name):
                foreign = self.add(
                    model, category_model, "Fremd", self.foreign_extension
                )
                foreign.extensions.remove(self.world_extension)
                self.add(model, category_model, "Fremd", is_homebrew=True)
                for category in ("Eins", "Zwei"):
                    self.add(model, category_model, category)

                def listing(url_name=url_name):
                    with CaptureQueriesContext(connection) as queries:
                        response = self.get_world(reverse(url_name))
                    self.assertEqual(response.status_code, 200)
                    character_object = response.context["character_object"]
                    return len(queries), [
                        (
                            pane.label,
                            [
                                obj.pk
                                for obj in character_object.pane_page(pane.key).objects
                            ],
                        )
                        for pane in character_object.panes
                    ]

                few, _listing = listing()
                for _number in range(3):
                    for category in ("Eins", "Zwei", "Drei"):
                        self.add(model, category_model, category)
                many, categories = listing()

                self.assertEqual(few, many)
                # Foreign-world and homebrew objects stay out, each object
                # once although it is in two of the world's extensions.
                self.assertEqual(
                    sorted((name, len(pks)) for name, pks in categories),
                    [("Drei", 3), ("Eins", 4), ("Zwei", 4)],
                )
                for _name, pks in categories:
                    self.assertEqual(pks, sorted(pks))


class RiotGearProtectionOrderTests(TestCase):
    """get_protection orders by protection type, prefetched or not."""

    @classmethod
    def setUpTestData(cls):
        cls.riot_gear = RiotGear.objects.create(
            name_de="Plattenpanzer",
            type=RiotGearType.objects.create(name_de="Rüstung"),
            weight=10,
            price=100,
        )
        # Inserted in another order than the protection type ordering.
        for name, ordering in (("Fire", 30), ("Cut", 10), ("Blunt", 20)):
            cls.riot_gear.riotgearprotection_set.create(
                protection_type=ProtectionType.objects.create(
                    name_de=name, ordering=ordering
                )
            )

    def names(self, protections):
        return [protection.protection_type.name_de for protection in protections]

    def test_unordered_prefetch_is_sorted_without_queries(self):
        riot_gear = RiotGear.objects.prefetch_related(
            "riotgearprotection_set__protection_type"
        ).get(pk=self.riot_gear.pk)

        with self.assertNumQueries(0):
            names = self.names(riot_gear.get_protection())

        self.assertEqual(names, ["Cut", "Blunt", "Fire"])
        unprefetched = RiotGear.objects.get(pk=self.riot_gear.pk)
        self.assertEqual(
            self.names(unprefetched.get_protection()), ["Cut", "Blunt", "Fire"]
        )


@override_settings(ALLOWED_HOSTS=["testserver", WORLD_HOST])
class ItemDetailTests(MaterialWorldMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.item = Item.objects.create(
            name_de="Seil",
            name_en="Rope",
            description_de="Zehn Meter Hanf.",
            type=ItemType.objects.create(name_de="Werkzeug", name_en="Tools"),
            weight=2,
            price=3,
        )
        self.item.extensions.add(self.world_extension)

    def test_the_old_material_url_opens_the_foe_list(self):
        # The main navigation marks "Material" on every page of the section:
        # apps.portal.tests.test_navigation.
        response = self.client.get("/armory/marterial/")
        self.assertRedirects(
            response,
            reverse("rules:foe_list"),
            status_code=301,
            fetch_redirect_response=False,
        )

    def test_detail_page_shows_visible_item(self):
        response = self.get_world(self.item.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<meta property="og:title" content="Seil"/>')
        self.assertContains(response, "Zehn Meter Hanf.")


@override_settings(ALLOWED_HOSTS=["testserver", WORLD_HOST])
class ForceOnWeaponPageTests(MaterialWorldMixin, TestCase):
    def test_weapon_page_shows_force_next_to_piercing_with_its_rule(self):
        weapon = Weapon.objects.create(
            name_de="Streitkolben",
            name_en="Mace",
            type=WeaponType.objects.create(name_de="Hiebwaffen"),
            weight=2,
            price=10,
        )
        weapon.extensions.add(self.world_extension)
        weapon.weaponkeyword_set.create(
            keyword=Keyword.objects.create(
                identifier="test-piercing", name_de="Testdurchschlag", ordering=998
            ),
            value=1,
        )
        weapon.weaponkeyword_set.create(keyword=force_keyword(), value=2)

        response = self.get_world(weapon.get_absolute_url())

        content = response.content.decode()
        tiles = content.split('class="material-detail-stats"')[1]
        tiles = tiles.split('class="material-detail-text"')[0]
        self.assertIn("Testdurchschlag", tiles)
        self.assertIn("Wucht", tiles)
        # The rule with the weapon's value, as tile tooltip and in the keyword list.
        self.assertEqual(content.count("Schutzpool um 2, und er wird 2 m"), 2)
        self.assertNotIn("{X}", content)


class ItemMergeTests(TestCase):
    """``merge_objects armory.Item <old> <new>`` (``phasesix.merge`` with the rules of
    ``apps.armory.item_merge``): every relation kind moves to the item that stays."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.characters.tests import make_character
        from apps.potions.models import (
            Recipe,
            RecipeCategory,
            RecipeDifficulty,
            RecipeIngredientUnit,
        )
        from apps.vehicles.models import VehicleMachinery

        cls.admin = User.objects.create_superuser("item-merge-admin")
        item_type = ItemType.objects.create(name_de="Werkzeug")
        cls.core = Extension.objects.create(
            name_de="Kern", identifier="merge-core", is_mandatory=True
        )
        cls.scifi = Extension.objects.create(
            name_de="Scifi", identifier="merge-scifi", type="e"
        )
        cls.old = Item.objects.create(
            name_de="Handschnellen", type=item_type, weight=1, price=5
        )
        cls.old.extensions.add(cls.scifi)
        cls.new = Item.objects.create(
            name_de="Handschellen", type=item_type, weight=1, price=5
        )
        cls.new.extensions.add(cls.core)
        cls.character = make_character(cls.admin)
        cls.character.characteritem_set.create(item=cls.old, quantity=2)
        cls.character.characteritem_set.create(item=cls.new, quantity=1)
        recipe = Recipe.objects.create(
            category=RecipeCategory.objects.create(name_de="Tränke"),
            difficulty=RecipeDifficulty.objects.create(name_de="Leicht"),
            name_de="Trank",
            expected_amount=1,
        )
        cls.bundle = RecipeIngredientUnit.objects.create(name_de="Bund")
        cls.gram = RecipeIngredientUnit.objects.create(name_de="Gramm")
        for item, quantity, unit in (
            (cls.old, 2, cls.bundle),
            (cls.new, 3, cls.bundle),
            (cls.old, 50, cls.gram),
        ):
            recipe.recipeingredient_set.create(
                ingredient=item, quantity=quantity, unit=unit
            )
        cls.recipe = recipe
        cls.machinery = VehicleMachinery.objects.create(
            name_de="Werkzeugkiste", kind="equipment", item=cls.old
        )
        cls.copy = Item.objects.create(
            name_de="Handschnellen (Kopie)",
            type=item_type,
            weight=1,
            price=5,
            copied_from=cls.old,
        )
        cls.note = cls.character.characternote_set.create(
            text=(
                f"/items/{cls.old.pk}.md: [Fesseln](/items/{cls.old.pk}.md), "
                f"[Seite](https://phasesix.org/armory/items/{cls.old.pk}/) und "
                f"[anderes](/items/{cls.old.pk}0.md), "
                f"[Zeile](/characters/{cls.character.slug}/items/{cls.old.pk}.md)"
            )
        )

    def merge(self, *args, dry_run=False):
        from io import StringIO

        from django.core.management import call_command

        out = StringIO()
        options = ["--dry-run"] if dry_run else []
        call_command(
            "merge_objects",
            "armory.Item",
            *(str(a) for a in args),
            *options,
            stdout=out,
        )
        return out.getvalue()

    def state(self):
        return (
            list(self.character.characteritem_set.values_list("item", "quantity")),
            list(
                self.recipe.recipeingredient_set.order_by("pk").values_list(
                    "ingredient", "quantity", "unit"
                )
            ),
            self.machinery.__class__.objects.get(pk=self.machinery.pk).item_id,
            Item.objects.filter(pk=self.copy.pk).values_list("copied_from", flat=True)[
                0
            ],
            self.note.__class__.objects.get(pk=self.note.pk).text,
            Item.objects.filter(pk=self.old.pk).exists(),
        )

    def test_every_relation_moves_to_the_item_that_stays(self):
        text = self.merge(self.old.pk, self.new.pk)
        self.assertIn(
            "potions.RecipeIngredient.ingredient: repoint 1, merge 1 clashing", text
        )
        self.assertIn("characters.CharacterNote.text: rewrite links in 1", text)
        items, ingredients, machinery, copied_from, note, old_exists = self.state()
        # Characters keep a row per item (each with its own quantity and state).
        self.assertCountEqual(items, [(self.new.pk, 2), (self.new.pk, 1)])
        # One recipe row per unit: the same unit adds up, another unit stays.
        self.assertCountEqual(
            ingredients,
            [(self.new.pk, 5, self.bundle.pk), (self.new.pk, 50, self.gram.pk)],
        )
        self.assertEqual((machinery, copied_from), (self.new.pk, self.new.pk))
        # The item's document and page; not a longer id, and not a character's
        # item row of the same number (/characters/<slug>/items/<row id>.md).
        self.assertEqual(
            note,
            f"/items/{self.new.pk}.md: [Fesseln](/items/{self.new.pk}.md), "
            f"[Seite](https://phasesix.org/armory/items/{self.new.pk}/) und "
            f"[anderes](/items/{self.old.pk}0.md), "
            f"[Zeile](/characters/{self.character.slug}/items/{self.old.pk}.md)",
        )
        self.assertFalse(old_exists)
        # The item that stays keeps its own extensions.
        self.assertEqual(list(self.new.extensions.all()), [self.core])

    def test_a_dry_run_and_a_refused_merge_change_nothing(self):
        from django.core.management.base import CommandError

        from apps.characters.models import CharacterItem
        from phasesix import merge

        before = self.state()
        text = self.merge(self.old.pk, self.new.pk, dry_run=True)
        self.assertIn("(dry run)", text)
        self.assertIn("would delete Handschnellen", text)
        self.assertEqual(self.state(), before)
        for old, new, message in (
            (999999, self.new.pk, "no armory.Item with the pk '999999'"),
            (self.old.pk, self.old.pk, "into itself"),
            ("abc", self.new.pk, "'abc' is not an id"),
        ):
            with self.subTest(old=old):
                with self.assertRaisesMessage(CommandError, message):
                    self.merge(old, new)
        # A reference the merge would miss stops the delete.
        found = [
            (model, field)
            for model, field in merge.references(Item)
            if model is not CharacterItem
        ]
        with self.assertRaisesMessage(
            merge.MergeError, "would also delete rows of characters.CharacterItem"
        ):
            merge.merge_objects(
                self.old, self.new, found=found, **merge.options_for(Item)
            )
        self.assertEqual(self.state(), before)

    def test_the_admin_action_previews_then_merges(self):
        self.client.force_login(self.admin)
        url = reverse("admin:armory_item_changelist")
        post = {
            "action": "merge_into",
            "_selected_action": [self.old.pk],
            "new": self.new.pk,
        }
        response = self.client.post(url, post)
        self.assertContains(response, "would repoint")
        self.assertTrue(Item.objects.filter(pk=self.old.pk).exists())
        self.client.post(url, {**post, "confirm": f"{self.old.pk}:{self.new.pk}"})
        self.assertFalse(Item.objects.filter(pk=self.old.pk).exists())
