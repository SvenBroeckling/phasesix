from django.contrib.auth.models import AnonymousUser
from django.template import Context, Template
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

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
from apps.worlds.models import World

WORLD_HOST = "material.example.org"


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
        return self.client.get(url, HTTP_HOST=WORLD_HOST)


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

    def test_detail_page_shows_visible_weapon(self):
        response = self.get_world(self.weapon.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "armory/weapon_detail.html")
        self.assertContains(response, "Langschwert")
        self.assertContains(response, "Sternenstahl")
        self.assertEqual(response.context["navigation"], "weapon_list")
        self.assertEqual(response.context["list_url"], reverse("armory:weapon_list"))

    def test_detail_page_has_object_opengraph_tags(self):
        response = self.get_world(self.weapon.get_absolute_url())

        self.assertContains(
            response, '<meta property="og:title" content="Langschwert"/>', html=False
        )
        self.assertContains(
            response,
            '<meta property="og:description" content="Eine **lange** Klinge aus Sternenstahl."/>',
            html=False,
        )
        # Without an image the default og image is used and the sigil is shown.
        self.assertContains(response, "img/default-background.jpg")
        self.assertContains(response, "material-detail-sigil")

    def test_detail_page_lists_weapons_of_the_same_type(self):
        response = self.get_world(self.weapon.get_absolute_url())

        self.assertEqual(list(response.context["related_objects"]), [self.sibling])
        self.assertContains(response, self.sibling.get_absolute_url())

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

    def test_weapon_of_another_world_is_not_found(self):
        response = self.get_world(self.foreign.get_absolute_url())

        self.assertEqual(response.status_code, 404)

    def test_homebrew_weapon_is_not_found(self):
        response = self.get_world(self.homebrew.get_absolute_url())

        self.assertEqual(response.status_code, 404)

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
        self.assertEqual(response.context["navigation"], "riot_gear_list")

    def test_list_page_links_cards_to_detail_pages(self):
        response = self.get_world(reverse("armory:riot_gear_list"))

        self.assertContains(response, f'href="{self.riot_gear.get_absolute_url()}"')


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

    def test_unprefetched_protections_follow_the_protection_type_ordering(self):
        riot_gear = RiotGear.objects.get(pk=self.riot_gear.pk)

        self.assertEqual(
            self.names(riot_gear.get_protection()), ["Cut", "Blunt", "Fire"]
        )

    def test_unordered_prefetch_is_sorted_without_queries(self):
        riot_gear = RiotGear.objects.prefetch_related(
            "riotgearprotection_set__protection_type"
        ).get(pk=self.riot_gear.pk)

        with self.assertNumQueries(0):
            names = self.names(riot_gear.get_protection())

        self.assertEqual(names, ["Cut", "Blunt", "Fire"])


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

    def test_detail_page_shows_visible_item(self):
        response = self.get_world(self.item.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<meta property="og:title" content="Seil"/>')
        self.assertContains(response, "Zehn Meter Hanf.")
        self.assertEqual(response.context["navigation"], "item_list")

    def test_item_of_another_world_is_not_found_on_the_world_domain(self):
        self.item.extensions.set([self.foreign_extension])

        response = self.get_world(self.item.get_absolute_url())

        self.assertEqual(response.status_code, 404)

    def test_cards_outside_list_pages_do_not_link_to_detail_pages(self):
        with translation.override("de"):
            rendered = Template(
                "{% load armory_extras %}{% object_widget item %}"
            ).render(Context({"item": self.item, "user": AnonymousUser()}))

        self.assertIn("Seil", rendered)
        self.assertNotIn(self.item.get_absolute_url(), rendered)
