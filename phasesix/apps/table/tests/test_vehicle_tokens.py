"""Vehicle tokens (VT1a): the vehicles of the table's characters as tokens,
rectangles by the vehicle's kind and size (VH7), controlled by the
character's player, with a simple panel."""

from unittest import mock

from django.test import TestCase
from django.urls import reverse

from apps.characters.models import Character, CharacterVehicle
from apps.table.models import TableObject
from apps.table.sources import (
    cells_for_size,
    footprint_for,
    get_source,
    resolve_source,
    token_defaults,
    token_sources,
)
from apps.table.tests.sockets import TableSocketTestMixin, receive_until
from apps.table.tests.utils import create_table_world, has_message
from apps.vehicles.models import Vehicle, VehicleType


def create_vehicles(test):
    """A car of the player's character, a truck of an NPC and a stranger's bike."""
    cars = VehicleType.objects.create(name_de="Autos")
    test.car_model = Vehicle.objects.create(
        name_de="Stadtauto", type=cars, size=2, structure=12
    )
    truck = Vehicle.objects.create(name_de="Laster", type=cars, size=5, structure=30)
    bike = Vehicle.objects.create(name_de="Motorrad", type=cars, size=1)
    test.car = CharacterVehicle.objects.create(
        character=test.character, vehicle=test.car_model
    )
    test.npc = Character.objects.create(
        name="Innkeeper",
        created_by=test.gm,
        plot=test.campaign.get_or_create_plot(),
        lineage=test.character.lineage,
        pronoun=test.character.pronoun,
        currency_map=test.character.currency_map,
    )
    test.truck = CharacterVehicle.objects.create(
        character=test.npc, vehicle=truck, name="Die Fuhre"
    )
    stranger = Character.objects.create(
        name="Stranger",
        created_by=test.stranger,
        lineage=test.character.lineage,
        pronoun=test.character.pronoun,
        currency_map=test.character.currency_map,
    )
    test.foreign = CharacterVehicle.objects.create(character=stranger, vehicle=bike)


class VehicleSourceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        create_vehicles(cls)

    def test_the_vehicles_of_the_tables_characters_are_sources(self):
        vehicles = [s for s in token_sources(self.campaign) if s["kind"] == "vehicle"]
        self.assertEqual(
            vehicles,
            [
                {
                    "kind": "vehicle",
                    "id": self.truck.pk,
                    "name": "Die Fuhre",
                    "image_url": None,
                    "owner_user_id": self.gm.pk,
                    "health": None,
                    "cells": 5,
                    "cells_down": 3,
                },
                {
                    "kind": "vehicle",
                    "id": self.car.pk,
                    "name": "Stadtauto (Player character)",
                    "image_url": None,
                    "owner_user_id": self.player.pk,
                    "health": None,
                    "cells": 3,
                    "cells_down": 2,
                },
            ],
        )
        self.assertEqual(
            resolve_source(self.campaign, character_vehicle_id=self.car.pk),
            ("vehicle", self.car),
        )
        self.assertEqual(get_source(self.campaign, "vehicle", self.car.pk), self.car)
        for kwargs in (
            {"character_vehicle_id": self.foreign.pk},
            {"character_vehicle_id": "x"},
            {"character_vehicle_id": self.car.pk, "character_id": self.character.pk},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(LookupError):
                resolve_source(self.campaign, **kwargs)

    def test_a_vehicle_token_is_a_rectangle_by_the_vehicles_kind_and_size(self):
        self.assertEqual([cells_for_size(n) for n in range(1, 6)], [1, 2, 2, 3, 3])
        for kind, expected in (
            ("ground", [(2, 1), (3, 2), (3, 2), (5, 3), (5, 3)]),
            ("space", [(2, 1), (3, 2), (3, 2), (5, 3), (5, 3)]),
            ("water", [(2, 1), (4, 2), (4, 2), (6, 3), (6, 3)]),
            ("air", [(1, 1), (2, 2), (2, 2), (3, 3), (3, 3)]),
            ("drone", [(1, 1), (2, 2), (2, 2), (3, 3), (3, 3)]),
        ):
            with self.subTest(kind=kind):
                self.assertEqual(
                    [footprint_for(kind, size) for size in range(1, 6)], expected
                )
        defaults = token_defaults("vehicle", self.car)
        self.assertEqual(defaults["character_vehicle_id"], self.car.pk)
        self.assertIsNone(defaults["character_id"])
        self.assertEqual((defaults["width"], defaults["height"]), (300, 200))
        self.assertEqual(defaults["data"]["shape"], "square")
        self.assertNotIn("health", defaults["data"])
        self.assertEqual(defaults["controlled_by"], [self.player.pk])
        truck = token_defaults("vehicle", self.truck)
        self.assertEqual((truck["width"], truck["height"]), (500, 300))

    def test_the_image_is_cropped_to_the_tokens_rectangle(self):
        self.car_model.image = "vehicle_images/car.jpg"
        with mock.patch.object(
            Vehicle, "get_image_url", autospec=True, return_value="/thumb.jpg"
        ) as thumbnail:
            self.assertEqual(token_defaults("vehicle", self.car)["url"], "/thumb.jpg")
        # 3 x 2 cells: 384 x 256, cropped around the focal point
        # (``get_image_url``'s default crop).
        thumbnail.assert_called_once_with(self.car_model, geometry="384x256")


class VehicleSubtitleTests(TestCase):
    """The panel's subtitle names the catalog vehicle only beside an own
    name that differs from it and from the type (VH5: no "Van  Van")."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        create_vehicles(cls)

    def test_the_catalog_name_only_when_it_says_something(self):
        from apps.characters.vehicle_sheet import vehicle_panels

        def subtitle(own, catalog, type_name):
            Vehicle.objects.filter(pk=self.car_model.pk).update(name_de=catalog)
            VehicleType.objects.filter(pk=self.car_model.type_id).update(
                name_de=type_name
            )
            CharacterVehicle.objects.filter(pk=self.car.pk).update(name=own)
            return vehicle_panels(Character.objects.get(pk=self.character.pk))[
                0
            ].catalog_name

        self.assertIsNone(subtitle("", "Van", "Van"))
        self.assertIsNone(subtitle("Meine Kiste", "Van", "van"))
        self.assertIsNone(subtitle("van", "Van", "Lieferwagen"))
        self.assertEqual(subtitle("Meine Kiste", "Van", "Lieferwagen"), "Van")


class VehicleTokenConsumerTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        create_vehicles(cls)

    def create(self, socket, **fields):
        socket.send_json_to({"type": "object.create", "kind": "token", **fields})
        return socket.receive_json_from()

    def test_gm_places_a_vehicle_its_player_moves_it(self):
        gm = self.join(self.gm)
        message = self.create(gm, x=300, y=300, character_vehicle_id=self.car.pk)
        token = message["object"]
        self.assertEqual(token["name"], "Stadtauto (Player character)")
        self.assertEqual(token["character_vehicle_id"], self.car.pk)
        self.assertEqual(token["owner_character_id"], self.character.pk)
        self.assertEqual(token["controlled_by"], [self.player.pk])
        self.assertEqual(token["data"]["shape"], "square")
        # Three by two cells of 100 px, centred on the drop point.
        self.assertEqual(
            (token["x"], token["y"], token["width"], token["height"]),
            (150, 200, 300, 200),
        )

        player = self.join(self.player)
        player.send_json_to(
            {"type": "object.update", "id": token["id"], "patch": {"x": 10, "y": 20}}
        )
        receive_until(player, has_message("object.upserted"))
        self.assertEqual(
            TableObject.objects.values_list("x", "y").get(pk=token["id"]), (10, 20)
        )
        other = self.join(self.other_player)
        other.send_json_to(
            {"type": "object.update", "id": token["id"], "patch": {"x": 99}}
        )
        receive_until(other, has_message("error"))
        self.assertEqual(TableObject.objects.get(pk=token["id"]).x, 10)

    def test_a_vehicle_dropped_on_a_grid_lines_up_with_its_cells(self):
        TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            x=0,
            y=0,
            width=1000,
            height=1000,
            data={"grid": {"size": 50}},
        )
        gm = self.join(self.gm)
        # The client snaps a drop into a cell's centre (175, 75); the truck,
        # five by three cells, lines up with the grid lines around it.
        token = self.create(gm, x=175, y=75, character_vehicle_id=self.truck.pk)[
            "object"
        ]
        self.assertEqual(
            (token["x"], token["y"], token["width"], token["height"]),
            (50, 0, 250, 150),
        )

    def test_vehicles_of_other_characters_are_refused(self):
        gm = self.join(self.gm)
        message = self.create(gm, character_vehicle_id=self.foreign.pk)
        self.assertEqual(message["type"], "error")
        self.assertFalse(TableObject.objects.filter(kind="token").exists())


class VehiclePanelTests(TestCase):
    """The vehicle token's panel (VT1b): the sheet's vehicle panel with its
    controls for the vehicle's editors and a Fahren roll with a driver."""

    @classmethod
    def setUpTestData(cls):
        from apps.characters.models import CharacterAttribute, CharacterSkill
        from apps.rules.models import Attribute, Skill

        create_table_world(cls)
        create_vehicles(cls)
        cls.token = TableObject.objects.create(
            table=cls.table, kind=TableObject.KIND_TOKEN, character_vehicle=cls.car
        )
        Vehicle.objects.filter(pk=cls.car_model.pk).update(handling=1)
        deftness = Attribute.objects.create(name_de="Geschick", identifier="deftness")
        driving = Skill.objects.create(
            name_de="Fahren",
            name_en="Driving",
            reference_attribute_1=deftness,
            reference_attribute_2=deftness,
        )
        cls.other_character = Character.objects.get(name="Other character")
        for character, modifier in ((cls.character, 2), (cls.other_character, 0)):
            CharacterSkill.objects.create(character=character, skill=driving)
            CharacterAttribute.objects.create(
                character=character, attribute=deftness, modifier=modifier
            )

    def get(self, user, fragment=False):
        self.client.force_login(user)
        url = reverse("table:vehicle_panel", args=[self.token.pk])
        return self.client.get(url + ("?fragment=1" if fragment else ""))

    def drivers(self, response):
        return [
            (driver.character.name, driver.dice)
            for driver in response.context["drivers"]
        ]

    def test_the_gm_and_the_owner_get_the_sheets_vehicle_panel(self):
        controls = reverse(
            "characters:xhr_character_vehicle",
            kwargs={
                "pk": self.character.pk,
                "vehicle_pk": self.car.pk,
                "mode": "damage",
            },
        )
        for user in (self.gm, self.player):
            with self.subTest(user=user.username):
                response = self.get(user)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'class="vehicle-panel')
                self.assertContains(response, controls)
                # Adding and removing stay on the sheet.
                self.assertNotContains(response, "vehicle-remove")
        self.assertEqual(self.get(self.other_player).status_code, 403)
        TableObject.objects.filter(pk=self.token.pk).update(hidden=True)
        self.assertEqual(self.get(self.player).status_code, 403)
        self.assertEqual(self.get(self.gm).status_code, 200)

    def test_the_driver_is_a_character_the_user_may_roll_for(self):
        response = self.get(self.player)
        # Their own character only: Driving (skill row) + handling 1.
        driving = self.character.characterskill_set.get(skill__name_en="Driving").value
        self.assertEqual(self.drivers(response), [("Player character", driving + 1)])
        self.assertContains(response, "data-vehicle-driver-roll")
        # Fahren with its driver choice leads the panel's actions block.
        html = response.content.decode()
        actions = html.index('class="vehicle-actions"')
        self.assertLess(actions, html.index("data-vehicle-driver-roll"))
        self.assertLess(
            html.index("data-vehicle-driver-roll"), html.index("vehicle-structure")
        )
        self.assertContains(response, f'data-dice-roll="{driving + 1}d6"')
        self.assertContains(response, "data-free")
        # The panel's own Fahren roll (the owner's) gives way to it.
        self.assertNotIn(
            "drive", [roll.key for roll in response.context["panel"].rolls]
        )
        # The GM may roll for every character at the table.
        names = [name for name, _dice in self.drivers(self.get(self.gm))]
        self.assertEqual(names, ["Player character", "Other character"])

    def test_drivers_roll_at_least_one_die_in_the_vehicles_room(self):
        # A character of no campaign rolls in a room of its own: its roll would
        # be dropped on the vehicle's socket, so it is no driver here.
        loner = Character.objects.create(
            name="Loner",
            created_by=self.gm,
            lineage=self.character.lineage,
            pronoun=self.character.pronoun,
            currency_map=self.character.currency_map,
        )
        TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_TOKEN, character=loner
        )
        Vehicle.objects.filter(pk=self.car_model.pk).update(handling=-3)
        drivers = self.drivers(self.get(self.gm))
        self.assertEqual(
            [name for name, _dice in drivers], ["Player character", "Other character"]
        )
        self.assertTrue(all(dice >= 1 for _name, dice in drivers), drivers)

    def test_the_panel_reloads_as_a_fragment(self):
        response = self.get(self.player, fragment=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "<html")
        self.assertContains(response, 'class="vehicle-panel')
        page = self.get(self.player)
        self.assertContains(page, "refresh-character-vehicles from:document")
        self.assertContains(page, "vehicle_driver.js")

    def test_the_table_page_knows_the_vehicle_panel(self):
        self.client.force_login(self.gm)
        response = self.client.get(self.table.get_absolute_url())
        self.assertContains(response, "vehicle_panel_url")


class MasterTablePregenTests(TableSocketTestMixin, TestCase):
    """A master plot's table offers its pregens as characters and their
    vehicles (VH5), without controllers, as its NPCs."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.plots.models import Plot
        from apps.table.models import Table

        create_table_world(cls)
        create_vehicles(cls)
        cls.staff = User.objects.create_superuser("master-staff")
        cls.master = Plot.objects.create(
            name="Hausgeist",
            player_abstract="",
            gm_description="",
            world_extension=cls.campaign.world_extension,
            epoch_extension=cls.campaign.epoch_extension,
            created_by=cls.staff,
        )
        fields = {
            "lineage": cls.character.lineage,
            "pronoun": cls.character.pronoun,
            "currency_map": cls.character.currency_map,
            "created_by": cls.staff,
            "plot": cls.master,
        }
        cls.pregen = Character.objects.create(
            name="Vorgefertigt", is_pregen=True, **fields
        )
        cls.master_npc = Character.objects.create(name="Spuk", **fields)
        cls.van = CharacterVehicle.objects.create(
            character=cls.pregen, vehicle=cls.car_model
        )
        cls.master_table = Table.objects.create(plot=cls.master, name="Master table")

    def test_pregens_and_their_vehicles_are_sources(self):
        sources = {
            (s["kind"], s["id"]): s["owner_user_id"] for s in token_sources(self.master)
        }
        self.assertEqual(
            sources,
            {
                ("character", self.pregen.pk): None,
                ("vehicle", self.van.pk): None,
                ("npc", self.master_npc.pk): None,
            },
        )
        self.assertEqual(
            resolve_source(self.master, character_id=self.pregen.pk),
            ("character", self.pregen),
        )
        self.assertEqual(
            resolve_source(self.master, character_id=self.master_npc.pk),
            ("npc", self.master_npc),
        )
        self.assertEqual(token_defaults("character", self.pregen)["controlled_by"], [])
        self.assertEqual(token_defaults("vehicle", self.van)["controlled_by"], [])

    def test_the_gm_places_a_pregen_and_its_vehicle(self):
        gm = self.join(self.staff, table=self.master_table)
        for fields in (
            {"character_id": self.pregen.pk},
            {"character_vehicle_id": self.van.pk},
        ):
            with self.subTest(fields=fields):
                gm.send_json_to({"type": "object.create", "kind": "token", **fields})
                message = gm.receive_json_from()
                self.assertEqual(message["type"], "object.upserted", message)
                self.assertEqual(message["object"]["controlled_by"], [])
