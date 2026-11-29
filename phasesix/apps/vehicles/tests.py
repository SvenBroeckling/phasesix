from urllib.parse import urlencode

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from apps.armory.models import ProtectionType, Weapon, WeaponType
from apps.armory.tests import WORLD_HOST, MaterialWorldMixin
from apps.characters.character_objects import VehicleObject
from apps.characters.models import CharacterVehicle
from apps.characters.tests import make_character
from apps.rules.models import Extension
from apps.vehicles.models import (
    Vehicle,
    VehicleMachinery,
    VehicleMount,
    VehicleType,
)


class VehicleTestCase(TestCase):
    """A ground vehicle of an epoch, with a protection pool and two mounts, and a character of that epoch."""

    @classmethod
    def setUpTestData(cls):
        cls.epoch = Extension.objects.create(
            name_de="Moderne", identifier="vh-modern", type="e"
        )
        cls.other_epoch = Extension.objects.create(
            name_de="Mittelalter", identifier="vh-middle", type="e"
        )
        cls.vehicles = Extension.objects.create(
            name_de="Fahrzeuge", identifier="vehicles", type="x"
        )
        cls.cars = VehicleType.objects.create(name_de="Auto", kind="ground")
        cls.cars.extensions.add(cls.epoch)
        cls.car = Vehicle.objects.create(
            name_de="Stadtauto",
            type=cls.cars,
            handling=0,
            speed=3,
            size=2,
            structure=12,
            sensors=1,
            autopilot=2,
            seats=4,
            shields=2,
            price=500,
        )
        cls.car.extensions.add(cls.epoch)
        cls.normal = ProtectionType.objects.create(name_de="Normal", letter_de="N")
        cls.car.vehicleprotection_set.create(protection_type=cls.normal, value=2)
        cls.roof = VehicleMount.objects.create(
            vehicle=cls.car, name_de="Dach", kind="weapon", size=2, ordering=1
        )
        cls.rack = VehicleMount.objects.create(
            vehicle=cls.car, kind="equipment", size=1, ordering=2
        )
        cls.gun = VehicleMachinery.objects.create(
            name_de="MG-Lafette", kind="weapon", size=2
        )
        cls.cannon = VehicleMachinery.objects.create(
            name_de="Kanone", kind="weapon", size=3
        )
        cls.cart = Vehicle.objects.create(
            name_de="Ochsenkarren", type=cls.cars, speed=1, structure=8
        )
        cls.cart.extensions.add(cls.other_epoch)
        cls.user = User.objects.create_user("driver")

    def setUp(self):
        self.character = make_character(self.user, name="Fahrerin")
        self.character.extensions.add(self.epoch)

    def sheet(self):
        request = RequestFactory().post("/")
        request.user = self.user
        request.world = None
        return VehicleObject(request, self.character)


class VehicleCatalogTests(VehicleTestCase):
    def test_values_stay_in_the_rules_ranges(self):
        for field, value in (
            ("handling", 4),
            ("handling", -4),
            ("speed", 0),
            ("speed", 7),
            ("size", 0),
            ("size", 6),
        ):
            with self.subTest(field=field, value=value):
                vehicle = Vehicle(name_de="Test", type=self.cars, **{field: value})
                with self.assertRaises(ValidationError) as caught:
                    vehicle.full_clean()
                self.assertIn(field, caught.exception.message_dict)

    def test_the_catalog_filters_by_extensions(self):
        self.assertEqual(
            list(
                Vehicle.objects.for_extensions(
                    Extension.objects.filter(pk=self.epoch.pk)
                )
            ),
            [self.car],
        )
        self.assertEqual(
            list(
                self.cars.child_item_qs(
                    Extension.objects.filter(pk=self.other_epoch.pk)
                )
            ),
            [self.cart],
        )

    def test_machinery_fits_a_mount_of_its_kind_that_is_not_smaller(self):
        self.assertTrue(self.roof.fits(self.gun))
        self.assertFalse(self.roof.fits(self.cannon))  # too large
        self.assertFalse(self.rack.fits(self.gun))  # equipment mount


class VehicleGateTests(VehicleTestCase):
    """The sheet offers vehicles only with the extension vehicles (as body modifications need bodymod)."""

    def test_without_vehicles_nothing_is_offered_or_added(self):
        sheet = self.sheet()
        self.assertFalse(sheet.enabled)
        self.assertFalse(sheet.catalog().exists())
        with self.assertRaises(Http404):
            sheet.add(self.car.pk)
        self.assertFalse(self.character.charactervehicle_set.exists())

    def test_with_vehicles_the_epochs_vehicles_are_offered_and_bought(self):
        self.character.extensions.add(self.vehicles)
        sheet = self.sheet()
        self.assertTrue(sheet.enabled)
        self.assertEqual(list(sheet.catalog()), [self.car])
        self.assertEqual(sheet.get_price(self.car.pk), 500)
        with self.assertRaises(Http404):
            sheet.add(self.cart.pk)  # another epoch's
        sheet.add(self.car.pk)
        owned = self.character.charactervehicle_set.get()
        self.assertEqual(
            (owned.vehicle, owned.fuel, owned.structure), (self.car, 3, 12)
        )


class CharacterVehicleStateTests(VehicleTestCase):
    def setUp(self):
        super().setUp()
        self.owned = CharacterVehicle.objects.create(
            character=self.character, vehicle=self.car
        )

    def test_damage_results_and_structure_change_the_values(self):
        owned = self.owned
        owned.engine_hits = 1
        owned.steering_hits = 2
        owned.structure_damage = 6
        owned.shields_used = 1
        self.assertEqual(
            (owned.speed, owned.handling, owned.structure, owned.shields),
            (2, -2, 6, 1),
        )
        # At half structure the damage table is rolled; at 0 it is a wreck.
        self.assertTrue(owned.is_badly_damaged)
        self.assertFalse(owned.is_wreck)
        owned.structure_damage = 5
        self.assertFalse(owned.is_badly_damaged)
        owned.structure_damage = 12
        self.assertTrue(owned.is_wreck)
        owned.engine_hits = 5
        self.assertEqual(owned.speed, 0)

    def test_damage_and_fuel_stay_in_range(self):
        self.owned.structure_damage = 13
        with self.assertRaises(ValidationError):
            self.owned.full_clean()
        with transaction.atomic(), self.assertRaises(IntegrityError):
            CharacterVehicle.objects.filter(pk=self.owned.pk).update(fuel=4)

    def test_machinery_is_installed_only_where_it_fits(self):
        installed = self.owned.install(self.roof, self.gun)
        self.assertTrue(installed.is_operational)
        with self.assertRaises(ValueError):
            self.owned.install(self.roof, self.cannon)
        other_mount = VehicleMount.objects.create(
            vehicle=self.cart, kind="weapon", size=3
        )
        with self.assertRaises(ValueError):
            self.owned.install(other_mount, self.gun)
        # A second machinery on the same mount replaces the first.
        light_gun = VehicleMachinery.objects.create(
            name_de="Leichtes MG", kind="weapon", size=1
        )
        self.owned.install(self.roof, light_gun)
        self.assertEqual(
            list(
                self.owned.charactervehiclemachinery_set.values_list(
                    "machinery", flat=True
                )
            ),
            [light_gun.pk],
        )

    def test_protection_and_shields_are_full_again_after_the_fight(self):
        self.owned.charactervehicleprotectionused_set.create(
            protection_type=self.normal, value=2
        )
        self.owned.shields_used = 2
        self.owned.structure_damage = 3
        self.owned.save()
        self.owned.recover_after_fight()
        self.owned.refresh_from_db()
        self.assertFalse(self.owned.charactervehicleprotectionused_set.exists())
        self.assertEqual((self.owned.shields_used, self.owned.structure_damage), (0, 3))

    def test_a_copied_character_keeps_its_vehicles_state(self):
        self.owned.install(self.roof, self.gun)
        self.owned.charactervehicleprotectionused_set.create(
            protection_type=self.normal, value=1
        )
        CharacterVehicle.objects.filter(pk=self.owned.pk).update(
            name="Rostlaube", structure_damage=4, fuel=1, engine_hits=1, is_burning=True
        )
        clone = self.character.clone()
        copy = clone.charactervehicle_set.get()
        self.assertEqual(
            (
                copy.vehicle,
                copy.name,
                copy.structure_damage,
                copy.fuel,
                copy.engine_hits,
                copy.is_burning,
            ),
            (self.car, "Rostlaube", 4, 1, 1, True),
        )
        self.assertEqual(
            list(copy.charactervehiclemachinery_set.values_list("mount", "machinery")),
            [(self.roof.pk, self.gun.pk)],
        )
        self.assertEqual(copy.charactervehicleprotectionused_set.get().value, 1)


class DefaultMachineryAndModifierTests(VehicleTestCase):
    """VH4: a mount's default machinery comes with the vehicle; working
    machinery changes the instance's values (``apps.vehicles.values``)."""

    def setUp(self):
        super().setUp()
        self.character.extensions.add(self.vehicles)
        self.plating = VehicleMachinery.objects.create(
            name_de="Zusatzpanzerung",
            kind="equipment",
            size=1,
            handling_modifier=-1,
            structure_modifier=4,
            size_modifier=1,
            sensors_modifier=2,
            shields_modifier=1,
        )
        self.heavy = ProtectionType.objects.create(name_de="Kinetisch", letter_de="K")
        self.plating.vehiclemachineryprotection_set.create(
            protection_type=self.normal, value=2
        )
        self.plating.vehiclemachineryprotection_set.create(
            protection_type=self.heavy, value=1
        )

    def test_a_default_must_fit_its_mount(self):
        self.roof.default_machinery = self.cannon
        with self.assertRaises(ValidationError):
            self.roof.full_clean()
        self.roof.default_machinery = self.gun
        self.roof.full_clean()

    def test_an_added_vehicle_comes_with_its_default_machinery(self):
        VehicleMount.objects.filter(pk=self.roof.pk).update(default_machinery=self.gun)
        VehicleMount.objects.filter(pk=self.rack.pk).update(
            default_machinery=self.plating
        )
        self.sheet().add(self.car.pk)
        owned = self.character.charactervehicle_set.get()
        self.assertEqual(
            sorted(
                owned.charactervehiclemachinery_set.values_list(
                    "mount__ordering", "machinery__name_de", "is_operational"
                )
            ),
            [(1, "MG-Lafette", True), (2, "Zusatzpanzerung", True)],
        )
        # A copy keeps what is installed, without adding the defaults again.
        copy = self.character.clone()
        self.assertEqual(
            copy.charactervehicle_set.get().charactervehiclemachinery_set.count(), 2
        )

    def test_working_machinery_changes_the_values(self):
        owned = CharacterVehicle.objects.create(
            character=self.character, vehicle=self.car
        )
        before = owned.values()
        self.assertEqual(
            (before.handling, before.size, before.structure_max, before.sensors),
            (0, 2, 12, 1),
        )
        installed = owned.install(self.rack, self.plating)
        values = owned.values()
        self.assertEqual(
            (
                values.handling,
                values.size,
                values.structure,
                values.structure_max,
                values.sensors,
                values.shields_max,
            ),
            (-1, 3, 16, 16, 3, 3),
        )
        self.assertEqual(
            {str(p): v for p, v in values.protection.items()},
            {"Normal": 4, "Kinetisch": 1},
        )
        self.assertEqual(values.sources[0][0], "Zusatzpanzerung")
        # Damage counts on top, and the checks use the larger maximum.
        owned.structure_damage = 14
        owned.steering_hits = 1
        owned.full_clean()
        self.assertEqual((owned.structure, owned.handling), (2, -2))
        # Failed machinery gives nothing; the damage may then exceed the vehicle.
        installed.is_operational = False
        installed.save()
        owned.refresh_from_db()
        values = owned.values()
        self.assertEqual((values.structure_max, values.handling), (12, 0))
        self.assertEqual(
            {str(p): v for p, v in values.protection.items()}, {"Normal": 2}
        )

    def test_values_stay_in_their_ranges(self):
        fast = VehicleMachinery.objects.create(
            name_de="Nachbrenner",
            kind="equipment",
            size=1,
            speed_modifier=5,
            size_modifier=-4,
        )
        owned = CharacterVehicle.objects.create(
            character=self.character, vehicle=self.car
        )
        owned.install(self.rack, fast)
        values = owned.values()
        self.assertEqual((values.speed, values.size), (6, 1))

    def test_the_mount_kinds_have_german_labels(self):
        from django.utils import translation

        with translation.override("de"):
            labels = [
                str(label)
                for _kind, label in VehicleMount._meta.get_field("kind").choices
            ]
        self.assertEqual(labels, ["Waffe", "Ausrüstung", "Panzerung"])


class VehicleTabIconTests(VehicleTestCase):
    """VI1: the vehicle tab's icon is the world's, else the epoch's, else the car."""

    def test_the_world_then_the_epoch_then_the_car(self):
        from apps.vehicles.icons import DEFAULT_VEHICLE_ICON, vehicle_icon

        world = Extension.objects.create(
            name_de="Welt", identifier="vi-world", type="w"
        )
        self.character.extensions.add(world)
        self.assertEqual(vehicle_icon(self.character), DEFAULT_VEHICLE_ICON)
        Extension.objects.filter(pk=self.epoch.pk).update(
            vehicle_icon="gi gi-delapouite-sailboat"
        )
        self.assertEqual(vehicle_icon(self.character), "gi gi-delapouite-sailboat")
        Extension.objects.filter(pk=world.pk).update(vehicle_icon="fas fa-ship")
        self.assertEqual(vehicle_icon(self.character), "fas fa-ship")

    def test_only_icon_classes_are_accepted(self):
        for value, valid in (
            ("fas fa-ship", True),
            ("gi gi-delapouite-sailboat", True),
            ("", True),
            ("fa-ship", False),
            ('gi" onmouseover="x', False),
        ):
            with self.subTest(value=value):
                self.epoch.vehicle_icon = value
                others = [
                    f.name for f in Extension._meta.fields if f.name != "vehicle_icon"
                ]
                if valid:
                    self.epoch.clean_fields(exclude=others)
                else:
                    with self.assertRaises(ValidationError):
                        self.epoch.clean_fields(exclude=others)

    def test_the_tabs_show_it(self):
        from django.template import Context, Template

        Extension.objects.filter(pk=self.epoch.pk).update(
            vehicle_icon="gi gi-delapouite-sailboat"
        )
        html = Template(
            "{% load characters_extras %}{% vehicle_tab_icon object %}|"
            "{% panel_tabs as tabs %}{% for tab in tabs %}{{ tab.key }}={{ tab.icon }};{% endfor %}"
        ).render(Context({"object": self.character, "show_vehicles": True}))
        self.assertTrue(html.startswith("gi gi-delapouite-sailboat|"))
        self.assertIn("vehicles=gi gi-delapouite-sailboat;", html)
        self.assertIn("combat=gi gi-lorc-crossed-swords;", html)

    def test_the_defaults_exist_and_the_migration_keeps_set_icons(self):
        import importlib
        from pathlib import Path

        from django.apps import apps as django_apps
        from django.conf import settings

        from apps.vehicles.icons import DEFAULT_VEHICLE_ICON

        migration = importlib.import_module(
            "apps.rules.migrations.0041_vehicle_icon_defaults"
        )
        static = Path(settings.BASE_DIR) / "apps/characters/static/vendor"
        css = {
            "gi": (static / "game-icons/gameicons.css").read_text(),
            "fa": (static / "fontawesome/css/all.min.css").read_text(),
        }
        for icon in {*migration.DEFAULTS.values(), DEFAULT_VEHICLE_ICON}:
            with self.subTest(icon=icon):
                prefix, name = icon.split()
                sheet = css["gi" if prefix == "gi" else "fa"]
                self.assertIn(f".{name}:before", sheet)

        victorian = Extension.objects.create(
            name_de="Viktorianisch", identifier="victorian", type="e"
        )
        modern = Extension.objects.create(
            name_de="Moderne", identifier="modern", type="e", vehicle_icon="fas fa-car"
        )
        migration.set_defaults(django_apps, None)
        victorian.refresh_from_db()
        modern.refresh_from_db()
        self.assertEqual(victorian.vehicle_icon, "gi gi-delapouite-sailboat")
        self.assertEqual(modern.vehicle_icon, "fas fa-car")


class CharacterVehicleAdminTests(VehicleTestCase):
    """VI1: superusers give characters vehicles in the character admin; a new
    one comes with its default machinery."""

    def test_a_vehicle_added_in_the_character_admin(self):
        from django.urls import reverse

        from phasesix.test_utils import admin_change_form_data

        VehicleMount.objects.filter(pk=self.roof.pk).update(default_machinery=self.gun)
        admin = User.objects.create_superuser("vi-admin")
        self.client.force_login(admin)
        url = reverse("admin:characters_character_change", args=[self.character.pk])
        data = admin_change_form_data(self.client.get(url))
        prefix = "charactervehicle_set"
        data.update(
            {
                f"{prefix}-TOTAL_FORMS": "1",
                f"{prefix}-0-vehicle": str(self.car.pk),
                f"{prefix}-0-name": "Rostlaube",
                f"{prefix}-0-structure_damage": "2",
                f"{prefix}-0-shields_used": "0",
                f"{prefix}-0-fuel": "3",
                f"{prefix}-0-current_speed": "1",
                f"{prefix}-0-engine_hits": "0",
                f"{prefix}-0-steering_hits": "0",
            }
        )
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302, response.content[:2000])
        owned = self.character.charactervehicle_set.get()
        self.assertEqual(
            (owned.name, owned.structure_damage, owned.current_speed),
            ("Rostlaube", 2, 1),
        )
        self.assertEqual(
            list(
                owned.charactervehiclemachinery_set.values_list("machinery", flat=True)
            ),
            [self.gun.pk],
        )


class MountPositionTests(VehicleTestCase):
    """VH7: a mount's optional position places it on the blueprint and is named for the vehicle's kind."""

    def test_mounts_with_a_side_take_their_side_and_the_others_flow(self):
        from types import SimpleNamespace

        from apps.characters.vehicle_sheet import slot_places

        def places(*positions):
            return slot_places([SimpleNamespace(position=p) for p in positions])

        # Without positions: today's order, the ninth below the plate.
        self.assertEqual(
            places(*[""] * 9),
            [
                "top",
                "right",
                "bottom",
                "left",
                "top-left",
                "top-right",
                "bottom-right",
                "bottom-left",
                "extra",
            ],
        )
        # Port left, starboard right, bow at the top, stern at the bottom; the rest fills what's free.
        self.assertEqual(
            places("", "left", "right", "front", "rear", "top", "center"),
            ["top-left", "left", "right", "top", "bottom", "top-right", "bottom-right"],
        )
        # A full side spills into its corners, then below the plate, never onto another side.
        self.assertEqual(
            places("left", "left", "left", "left", ""),
            ["left", "top-left", "bottom-left", "extra", "top"],
        )

    def test_positions_are_named_for_the_vehicles_kind(self):
        from django.utils import translation

        from apps.vehicles.models import mount_position_label

        with translation.override("de"):
            for kind, expected in (
                ("ground", ["Front", "Heck", "Fahrerseite", "Beifahrerseite", "Dach"]),
                ("water", ["Bug", "Heck", "Backbord", "Steuerbord", "Oben"]),
                ("space", ["Bug", "Heck", "Backbord", "Steuerbord", "Oben"]),
                ("drone", ["Vorne", "Hinten", "Links", "Rechts", "Oben"]),
            ):
                with self.subTest(kind=kind):
                    self.assertEqual(
                        [
                            mount_position_label(p, kind)
                            for p in ("front", "rear", "left", "right", "top")
                        ],
                        expected,
                    )
            self.assertEqual(mount_position_label("", "ground"), "")
        with translation.override("en"):
            self.assertEqual(mount_position_label("left", "air"), "Port")
            self.assertEqual(mount_position_label("right", "ground"), "Passenger side")

    def test_the_sheet_places_and_names_the_mounts(self):
        from django.template.loader import render_to_string
        from django.utils import translation

        from apps.characters.vehicle_sheet import vehicle_panels

        VehicleMount.objects.filter(pk=self.roof.pk).update(position="left")
        VehicleMount.objects.filter(pk=self.rack.pk).update(position="front")
        self.character.charactervehicle_set.create(vehicle=self.car)
        with translation.override("de"):
            panel = vehicle_panels(self.character)[0]
            slots = {slot.mount.pk: slot for slot in panel.slots}
            self.assertEqual(
                (slots[self.roof.pk].place, slots[self.roof.pk].place_text),
                ("left", "Fahrerseite, Dach"),
            )
            self.assertEqual(
                (slots[self.rack.pk].place, slots[self.rack.pk].place_text),
                ("top", "Front"),
            )
            html = render_to_string(
                "characters/fragments/_vehicle_slot.html",
                {"slot": slots[self.roof.pk], "panel": panel, "may_edit": False},
            )
        self.assertIn("is-left", html)
        self.assertIn('<span class="vehicle-slot-place">Fahrerseite, Dach</span>', html)
        # The position's name and the mount's own name only once when they match.
        self.roof.name_de = "Fahrerseite"
        slots[self.roof.pk].mount = self.roof
        with translation.override("de"):
            self.assertEqual(slots[self.roof.pk].place_text, "Fahrerseite")


@override_settings(ALLOWED_HOSTS=["testserver", WORLD_HOST])
class VehicleMaterialTests(MaterialWorldMixin, TestCase):
    """VM1: the vehicles' and the machinery's Material pages: card lists with
    filters and server search, detail pages, the brand gate and the search."""

    def setUp(self):
        super().setUp()
        self.vehicles_extension = Extension.objects.create(
            name_de="Fahrzeuge", name_en="Vehicles", identifier="vehicles", type="x"
        )
        self.world_extension.fixed_extensions.add(self.vehicles_extension)
        self.ships = VehicleType.objects.create(name_de="Schiffe", kind="water")
        self.cars = VehicleType.objects.create(name_de="Autos", kind="ground")
        self.gun = VehicleMachinery.objects.create(
            name_de="Deckgeschütz",
            kind="weapon",
            size=2,
            handling_modifier=-1,
            weapon=Weapon.objects.create(
                name_de="Kanone",
                type=WeaponType.objects.create(name_de="Geschütze"),
                weight=1,
                price=1,
            ),
        )
        self.gun.extensions.add(self.world_extension)
        self.gun.weapon.extensions.add(self.world_extension)
        self.drive = VehicleMachinery.objects.create(
            name_de="Sprungantrieb", kind="equipment", size=3
        )
        self.drive.extensions.add(self.foreign_extension)
        self.cog = Vehicle.objects.create(
            name_de="Kogge",
            type=self.ships,
            size=5,
            structure=40,
            seats=12,
            cargo=8000,
            rarity="r",
        )
        self.cog.extensions.add(self.world_extension)
        self.cog.vehicleprotection_set.create(
            protection_type=ProtectionType.objects.create(
                name_de="Normal", letter_de="N"
            ),
            value=3,
        )
        self.cog.vehiclestation_set.create(kind="steering", count=2)
        VehicleMount.objects.create(
            vehicle=self.cog,
            name_de="Geschützdeck",
            kind="weapon",
            size=2,
            position="left",
            default_machinery=self.gun,
        )
        self.cart = Vehicle.objects.create(name_de="Karren", type=self.cars, size=2)
        self.cart.extensions.add(self.core)
        self.shuttle = Vehicle.objects.create(name_de="Fähre", type=self.cars, size=3)
        self.shuttle.extensions.add(self.foreign_extension)
        self.raft = Vehicle.objects.create(
            name_de="Floß", type=self.ships, is_homebrew=True
        )
        self.raft.extensions.add(self.world_extension)

    def test_the_list_shows_the_brands_canon_vehicles_by_type(self):
        response = self.get_world(reverse("vehicles:vehicle_list"))
        self.assertEqual(response.status_code, 200)
        character_object = response.context["character_object"]
        self.assertEqual(
            {
                pane.label: [v.name for v in character_object.pane_queryset(pane.key)]
                for pane in character_object.panes
            },
            {"Autos": ["Karren"], "Schiffe": ["Kogge"]},
        )
        # The first tab's cards link to their pages; the Material tab is active.
        self.assertContains(response, f'href="{self.cart.get_absolute_url()}"')
        self.assertContains(response, 'aria-current="page"')
        # Filters with the values the listed vehicles have.
        filters = {f.param: f.choices for f in character_object.card_filters}
        self.assertEqual(
            [value for value, _label in filters["kind"]], ["ground", "water"]
        )
        self.assertEqual([value for value, _label in filters["size"]], ["2", "5"])
        self.assertNotIn("extension", filters)

    def test_the_server_search_and_the_filters_narrow_the_tabs(self):
        url = reverse("vehicles:vehicle_list")
        for params, counts in (
            ({"q": "kog"}, {str(self.cars.pk): 0, str(self.ships.pk): 1}),
            ({"kind": "ground"}, {str(self.cars.pk): 1, str(self.ships.pk): 0}),
            ({"size": "5"}, {str(self.cars.pk): 0, str(self.ships.pk): 1}),
            ({"rarity": "r"}, {str(self.cars.pk): 0, str(self.ships.pk): 1}),
        ):
            with self.subTest(params=params):
                answer = self.get_world(f"{url}?{urlencode({'search': 1, **params})}")
                self.assertEqual(answer.json()["counts"], counts)

    def test_the_generic_site_filters_by_world_or_epoch(self):
        response = self.client.get(reverse("vehicles:vehicle_list"))
        filters = {
            f.param: f.choices
            for f in response.context["character_object"].card_filters
        }
        self.assertEqual(
            {value for value, _label in filters["extension"]}, {"foreign", "world"}
        )
        answer = self.client.get(
            reverse("vehicles:vehicle_list"), {"search": 1, "extension": "foreign"}
        ).json()
        self.assertEqual(
            answer["counts"], {str(self.cars.pk): 1, str(self.ships.pk): 0}
        )

    def test_the_machinery_list_has_a_tab_per_mount_kind(self):
        response = self.get_world(reverse("vehicles:machinery_list"))
        self.assertEqual(response.status_code, 200)
        character_object = response.context["character_object"]
        self.assertEqual(
            [(pane.key, pane.total) for pane in character_object.panes], [("weapon", 1)]
        )
        self.assertContains(response, f'href="{self.gun.get_absolute_url()}"')
        self.assertContains(response, "Deckgeschütz")
        self.assertNotContains(response, "Sprungantrieb")
        # The generic site has the other world's jump drive as equipment.
        response = self.client.get(reverse("vehicles:machinery_list"))
        self.assertEqual(
            [pane.key for pane in response.context["character_object"].panes],
            ["weapon", "equipment"],
        )
        answer = self.client.get(
            reverse("vehicles:machinery_list"), {"search": 1, "q": "kanone"}
        ).json()
        self.assertEqual(answer["counts"], {"weapon": 1, "equipment": 0})
        self.assertEqual(
            self.client.get(
                reverse("vehicles:machinery_list"), {"pane": "equipment"}
            ).status_code,
            200,
        )

    def test_the_detail_pages_show_values_mounts_and_machinery(self):
        with translation.override("de"):
            response = self.get_world(self.cog.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "vehicles/vehicle_detail.html")
        for text in ("8000 kg", "Backbord", "Geschützdeck", "Steuer"):
            with self.subTest(text=text):
                self.assertContains(response, text)
        self.assertContains(response, f'href="{self.gun.get_absolute_url()}"')

        response = self.get_world(self.gun.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "vehicles/vehiclemachinery_detail.html")
        self.assertContains(response, f'href="{self.gun.weapon.get_absolute_url()}"')
        self.assertContains(response, f'href="{self.cog.get_absolute_url()}"')
        self.assertContains(response, "-1")
        # Another world's, homebrew: no page on this brand.
        for obj in (self.shuttle, self.raft, self.drive):
            with self.subTest(obj=obj):
                self.assertEqual(
                    self.get_world(obj.get_absolute_url()).status_code, 404
                )

    def test_a_brand_without_vehicles_has_no_vehicle_pages(self):
        from apps.search.providers.content import (
            VehicleMachineryProvider,
            VehicleProvider,
        )

        list_url = reverse("vehicles:vehicle_list")
        self.assertContains(self.get_world(reverse("armory:weapon_list")), list_url)
        self.world_extension.fixed_extensions.remove(self.vehicles_extension)
        for url in (
            list_url,
            reverse("vehicles:machinery_list"),
            self.cog.get_absolute_url(),
            self.gun.get_absolute_url(),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.get_world(url).status_code, 404)
        self.assertNotContains(
            self.get_world(reverse("armory:weapon_list")), f'href="{list_url}"'
        )
        for provider in (VehicleProvider(), VehicleMachineryProvider()):
            with self.subTest(provider=provider.kind):
                self.assertFalse(provider.visible(None, self.world).exists())
                self.assertTrue(provider.visible(None, None).exists())
                document = provider.document(provider.index_queryset().first())
                self.assertTrue(document["url"].startswith("/rules/vehicles/"))
