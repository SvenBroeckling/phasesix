from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.test import RequestFactory, TestCase

from apps.armory.models import ProtectionType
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
