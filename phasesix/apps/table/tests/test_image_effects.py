"""Animated effects on single images and battlemaps (``data.effect``)."""

from django.test import TestCase

from apps.table.cloning import clone_table
from apps.table.models import TableObject
from apps.table.protocol import (
    GM_FIELDS,
    ProtocolError,
    clean_object_effect,
    clean_patch,
)
from apps.table.table_settings import EFFECT_KINDS
from apps.table.tests.sockets import TableSocketTestMixin, receive_until
from apps.table.tests.utils import create_table_world, has_message


class ImageEffectValidationTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_effects_are_cleaned_refused_and_kept_by_clones(self):
        for value in (
            "rain",
            ["rain"],
            {"kind": "volcano"},
            {"kind": ["rain"]},
            {"intensity": 0},
            {"intensity": 0.05},
            {"intensity": 1.5},
            {"intensity": True},
            {"intensity": "1"},
            {"intensity": float("nan")},
            {"kind": "rain", "layer": "above"},
        ):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                clean_object_effect(value)

        # Every table effect is accepted.
        for kind in EFFECT_KINDS:
            with self.subTest(kind=kind):
                self.assertEqual(
                    clean_object_effect({"kind": kind, "intensity": 0.5}),
                    {"kind": kind, "intensity": 0.5},
                )

        # Missing keys are completed and intensity rounded.
        self.assertEqual(
            clean_object_effect({"kind": "fog"}), {"kind": "fog", "intensity": 0.6}
        )
        self.assertEqual(
            clean_object_effect({"intensity": 0.333}),
            {"kind": "none", "intensity": 0.33},
        )
        self.assertIsNone(clean_object_effect(None))

        # Data patches clean the effect and keep other keys.
        cleaned = clean_patch(
            self.table,
            {
                "data": {
                    "effect": {"kind": "rain", "intensity": 1},
                    "grid": {"size": 64},
                }
            },
            GM_FIELDS,
        )

        self.assertEqual(
            cleaned["data"],
            {"effect": {"kind": "rain", "intensity": 1}, "grid": {"size": 64}},
        )
        with self.assertRaises(ProtocolError):
            clean_patch(self.table, {"data": {"effect": {"kind": "lava"}}}, GM_FIELDS)

        # Cloned tables keep image effects.
        effect = {"kind": "snow", "intensity": 0.8}
        TableObject.objects.create(
            table=self.table, kind="map", layer="map", data={"effect": effect}
        )

        copy = clone_table(self.table, campaign=self.campaign)

        self.assertEqual(copy.tableobject_set.get(kind="map").data["effect"], effect)


class ImageEffectUpdateTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.image = TableObject.objects.create(
            table=cls.table, kind="image", width=200, height=100, data={"x": 1}
        )

    def update(self, socket, data):
        socket.send_json_to(
            {"type": "object.update", "id": str(self.image.pk), "patch": {"data": data}}
        )

    def test_gm_sets_an_image_effect_for_everyone(self):
        gm = self.join(self.gm)
        player = self.join(self.player)

        self.update(gm, {"effect": {"kind": "fog", "intensity": 0.4}})

        for socket in (gm, player):
            messages = receive_until(socket, has_message("object.upserted"))
            upserted = next(m for m in messages if m["type"] == "object.upserted")
            self.assertEqual(
                upserted["object"]["data"],
                {"x": 1, "effect": {"kind": "fog", "intensity": 0.4}},
            )
        self.image.refresh_from_db()
        self.assertEqual(self.image.data["effect"]["kind"], "fog")

    def test_unknown_effects_are_refused(self):
        gm = self.join(self.gm)

        self.update(gm, {"effect": {"kind": "lava", "intensity": 0.4}})

        messages = receive_until(gm, has_message("error"))
        self.assertTrue(any(m["type"] == "error" for m in messages))
        self.image.refresh_from_db()
        self.assertEqual(self.image.data, {"x": 1})

    def test_players_may_not_set_an_image_effect(self):
        self.image.controlled_by.add(self.player)
        player = self.join(self.player)

        self.update(player, {"effect": {"kind": "rain", "intensity": 1}})

        messages = receive_until(player, has_message("error"))
        self.assertTrue(any(m["type"] == "error" for m in messages))
        self.image.refresh_from_db()
        self.assertNotIn("effect", self.image.data)

    def test_duplicates_keep_the_effect(self):
        effect = {"kind": "embers", "intensity": 0.7}
        self.image.data = {"effect": effect}
        self.image.save()
        gm = self.join(self.gm)

        gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.image.pk)],
                "x": 0,
                "y": 0,
                "request": "r1",
            }
        )

        messages = receive_until(gm, has_message("object.duplicated"))
        reply = next(m for m in messages if m["type"] == "object.duplicated")
        copy = TableObject.objects.get(pk=reply["ids"][0])
        self.assertEqual(copy.data["effect"], effect)
