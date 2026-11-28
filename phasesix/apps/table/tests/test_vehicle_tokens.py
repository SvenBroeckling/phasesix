"""Vehicle tokens (VT1a): the vehicles of the table's characters as square tokens,
sized by the vehicle's size, controlled by the character's player, with a
simple panel."""

from django.test import TestCase
from django.urls import reverse

from apps.characters.models import Character, CharacterVehicle
from apps.table.models import TableObject
from apps.table.sources import (
    cells_for_size,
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
                    "cells": 3,
                },
                {
                    "kind": "vehicle",
                    "id": self.car.pk,
                    "name": "Stadtauto (Player character)",
                    "image_url": None,
                    "owner_user_id": self.player.pk,
                    "health": None,
                    "cells": 2,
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

    def test_a_vehicle_token_is_square_and_sized_by_the_vehicle(self):
        self.assertEqual([cells_for_size(n) for n in range(1, 6)], [1, 2, 2, 3, 3])
        defaults = token_defaults("vehicle", self.car)
        self.assertEqual(defaults["character_vehicle_id"], self.car.pk)
        self.assertIsNone(defaults["character_id"])
        self.assertEqual((defaults["width"], defaults["height"]), (200, 200))
        self.assertEqual(defaults["data"]["shape"], "square")
        self.assertNotIn("health", defaults["data"])
        self.assertEqual(defaults["controlled_by"], [self.player.pk])
        self.assertEqual(token_defaults("vehicle", self.truck)["width"], 300)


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
        # Two cells of 100 px, centred on the drop point.
        self.assertEqual(
            (token["x"], token["y"], token["width"], token["height"]),
            (200, 200, 200, 200),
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
        # The client snaps a drop into a cell's centre (75, 75).
        token = self.create(gm, x=75, y=75, character_vehicle_id=self.truck.pk)[
            "object"
        ]
        self.assertEqual(
            (token["x"], token["y"], token["width"], token["height"]),
            (0, 0, 150, 150),
        )

    def test_vehicles_of_other_characters_are_refused(self):
        gm = self.join(self.gm)
        message = self.create(gm, character_vehicle_id=self.foreign.pk)
        self.assertEqual(message["type"], "error")
        self.assertFalse(TableObject.objects.filter(kind="token").exists())


class VehiclePanelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        create_vehicles(cls)
        cls.token = TableObject.objects.create(
            table=cls.table, kind=TableObject.KIND_TOKEN, character_vehicle=cls.car
        )

    def get(self, user):
        self.client.force_login(user)
        return self.client.get(reverse("table:vehicle_panel", args=[self.token.pk]))

    def test_the_gm_and_the_owner_see_the_vehicles_values(self):
        for user in (self.gm, self.player):
            with self.subTest(user=user.username):
                response = self.get(user)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Stadtauto")
                self.assertContains(response, "12 / 12")
        self.assertEqual(self.get(self.other_player).status_code, 403)
        TableObject.objects.filter(pk=self.token.pk).update(hidden=True)
        self.assertEqual(self.get(self.player).status_code, 403)
        self.assertEqual(self.get(self.gm).status_code, 200)

    def test_the_table_page_knows_the_vehicle_panel(self):
        self.client.force_login(self.gm)
        response = self.client.get(self.table.get_absolute_url())
        self.assertContains(response, "vehicle_panel_url")
