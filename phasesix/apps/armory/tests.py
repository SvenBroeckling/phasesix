from importlib import import_module
from unittest.mock import patch

from django.apps import apps as django_apps
from django.test import TestCase, override_settings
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


class ForceKeywordMigrationTests(TestCase):
    """0045 and 0046 add Force without overwriting what exists already."""

    def setUp(self):
        self.keyword_migration = import_module(
            "apps.armory.migrations.0045_force_keyword"
        )
        self.migration = import_module("apps.armory.migrations.0046_force_weapons")
        self.force = Keyword.objects.get(identifier="force")
        self.weapon_type = WeaponType.objects.create(name_de="Hiebwaffen")

    def create_weapon(self, pk, name_en):
        return Weapon.objects.create(
            pk=pk,
            name_de=name_en,
            name_en=name_en,
            description_de="Unverändert",
            type=self.weapon_type,
            weight=1,
            price=1,
        )

    def force_values(self):
        return dict(self.force.weaponkeyword_set.values_list("weapon_id", "value"))

    def run_quietly(self, function, *args, **kwargs):
        with patch("builtins.print"):
            return function(django_apps, None, *args, **kwargs)

    def test_the_force_keyword_carries_its_rule(self):
        self.assertEqual(self.force.name_de, "Wucht")
        self.assertEqual(self.force.name_en, "Force")
        self.assertIn("{X} m vom Angreifer", self.force.description_de)
        self.assertTrue(self.force.show_in_dice_rolls)
        self.assertTrue(self.force.show_in_summary)

    def test_an_existing_force_keyword_is_not_overwritten_nor_deleted(self):
        Keyword.objects.filter(pk=self.force.pk).update(
            name_de="Eigene Wucht", description_de="Eigene Regel", ordering=5
        )

        self.run_quietly(self.keyword_migration.create_force_keyword)
        self.run_quietly(self.keyword_migration.delete_force_keyword)

        force = Keyword.objects.get(identifier="force")
        self.assertEqual(force.pk, self.force.pk)
        self.assertEqual(
            (force.name_de, force.description_de, force.ordering),
            ("Eigene Wucht", "Eigene Regel", 5),
        )

    def test_the_reverse_deletes_the_unchanged_force_keyword(self):
        self.run_quietly(self.keyword_migration.delete_force_keyword)

        self.assertFalse(Keyword.objects.filter(identifier="force").exists())

    def test_the_reverse_keeps_force_while_a_weapon_outside_the_list_uses_it(self):
        listed = self.create_weapon(71, "Crowbar")
        homebrew = self.create_weapon(87, "Scattergun")
        homebrew.weaponkeyword_set.create(keyword=self.force, value=3)
        rows = [(71, "Crowbar", 1)]
        self.run_quietly(self.migration.add_force, rows=rows)

        self.run_quietly(self.migration.remove_force, rows=rows)
        with patch("builtins.print") as printed:
            self.keyword_migration.delete_force_keyword(django_apps, None)

        self.assertTrue(Keyword.objects.filter(pk=self.force.pk).exists())
        self.assertEqual(self.force_values(), {87: 3})
        self.assertFalse(listed.weaponkeyword_set.exists())
        self.assertIn("still used by 1 weapon", printed.call_args.args[0])

    def test_the_reverse_keeps_force_while_a_modification_uses_it(self):
        modification = WeaponModification.objects.create(
            name_de="Wuchtkopf",
            type=WeaponModificationType.objects.create(name_de="Kopf"),
            price=5,
        )
        modification.weaponmodificationkeyword_set.create(keyword=self.force, value=1)

        self.run_quietly(self.keyword_migration.delete_force_keyword)

        self.assertTrue(Keyword.objects.filter(pk=self.force.pk).exists())
        self.assertTrue(modification.weaponmodificationkeyword_set.exists())

    def test_rows_match_by_id_and_english_name(self):
        crowbar = self.create_weapon(71, "Crowbar")
        self.create_weapon(15, "Not a warhammer")

        matched, skipped = self.migration.matching_weapons(
            Weapon,
            rows=[(71, "Crowbar", 1), (15, "Warhammer", 2), (999999, "Ghost", 1)],
        )

        self.assertEqual(matched, [(crowbar, 1)])
        self.assertEqual(
            skipped,
            [
                (15, "Warhammer", "name is 'Not a warhammer'"),
                (999999, "Ghost", "no weapon with this id"),
            ],
        )

    def test_forward_keeps_existing_force_and_other_keywords(self):
        crowbar = self.create_weapon(71, "Crowbar")
        piercing = Keyword.objects.create(identifier="test-piercing", name_de="Test")
        crowbar.weaponkeyword_set.create(keyword=piercing, value=2)
        self.create_weapon(15, "Not a warhammer")
        maul = self.create_weapon(14, "Maul")
        maul.weaponkeyword_set.create(keyword=self.force, value=3)
        rows = [(71, "Crowbar", 1), (15, "Warhammer", 2), (14, "Maul", 2)]

        skipped = self.run_quietly(self.migration.add_force, rows=rows)
        self.run_quietly(self.migration.add_force, rows=rows)

        self.assertEqual(self.force_values(), {71: 1, 14: 3})
        self.assertEqual(
            skipped,
            [
                (15, "Warhammer", "name is 'Not a warhammer'"),
                (14, "Maul", "has force 3 already"),
            ],
        )
        self.assertEqual(
            list(
                crowbar.weaponkeyword_set.filter(keyword=piercing).values_list("value")
            ),
            [(2,)],
        )
        crowbar.refresh_from_db()
        self.assertEqual(crowbar.description_de, "Unverändert")

        self.run_quietly(self.migration.remove_force, rows=rows)

        # Only the Force this migration gave goes; Maul's own Force 3 stays.
        self.assertEqual(self.force_values(), {14: 3})
        self.assertTrue(crowbar.weaponkeyword_set.filter(keyword=piercing).exists())

    def test_every_row_has_a_positive_value_and_a_unique_weapon(self):
        rows = self.migration.FORCE_WEAPONS
        self.assertTrue(rows)
        self.assertEqual(len({pk for pk, _name, _value in rows}), len(rows))
        self.assertTrue(all(name and value > 0 for _pk, name, value in rows))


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
        weapon.weaponkeyword_set.create(
            keyword=Keyword.objects.get(identifier="force"), value=2
        )

        response = self.get_world(weapon.get_absolute_url())

        content = response.content.decode()
        tiles = content.split('class="material-detail-stats"')[1]
        tiles = tiles.split('class="material-detail-text"')[0]
        self.assertIn("Testdurchschlag", tiles)
        self.assertIn("Wucht", tiles)
        # The rule with the weapon's value, as tile tooltip and in the keyword list.
        self.assertEqual(content.count("Schutzpool um 2, und er wird 2 m"), 2)
        self.assertNotIn("{X}", content)
