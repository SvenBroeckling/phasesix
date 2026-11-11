"""Campaign-scoped dice history for the table panel, for everyone at the table."""

from django.test import TestCase
from django.urls import reverse

from apps.campaigns.models import Campaign, Roll
from apps.characters.models import CharacterFoe
from apps.plots.models import Plot
from apps.rules.models import Foe, FoeType
from apps.table import dice
from apps.table.models import Table
from apps.table.tests.utils import create_table_world


class TableDiceLogTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:dice_log", kwargs={"pk": self.table.pk})

    def add_roll(self, campaign=None, **fields):
        return Roll.objects.create(
            campaign=campaign or self.campaign,
            results_csv=fields.pop("results_csv", "2,5"),
            **fields,
        )

    def test_private_campaign_access_and_get_only(self):
        self.campaign.visibility = Campaign.Visibility.PARTICIPANTS
        self.campaign.save(update_fields=["visibility"])
        self.add_roll(header="Secret roll")
        for user in (self.gm, self.player):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.url).status_code, 200)
                self.assertEqual(
                    self.client.get(
                        reverse("table:detail", kwargs={"pk": self.table.pk})
                    ).context["config"]["dice_log_url"],
                    self.url,
                )
        for user in (self.stranger, None):
            with self.subTest(user=user and user.username):
                if user:
                    self.client.force_login(user)
                else:
                    self.client.logout()
                self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(self.gm)
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_viewers_of_a_public_table_read_the_log_too(self):
        """Spectators see every roll live, so they read the log as well,
        logged in or not."""
        detail_url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.add_roll(header="Public roll")
        for user in (self.stranger, None):
            with self.subTest(user=user and user.username):
                if user:
                    self.client.force_login(user)
                else:
                    self.client.logout()
                response = self.client.get(detail_url)
                self.assertEqual(response.context["role"], Table.ROLE_VIEWER)
                self.assertEqual(response.context["config"]["dice_log_url"], self.url)
                self.assertEqual(
                    [
                        roll["header"]
                        for roll in self.client.get(self.url).json()["rolls"]
                    ],
                    ["Public roll"],
                )

    def test_pagination_is_stable_and_cannot_leak_other_campaign_or_plot(self):
        other = Campaign.objects.create(
            name="Another campaign",
            created_by=self.stranger,
            visibility=Campaign.Visibility.PARTICIPANTS,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        other_table = Table.objects.create(campaign=other, name="Elsewhere")
        foreign_roll = self.add_roll(campaign=other, header="Foreign")
        own_rolls = [self.add_roll(header=f"Roll {i}") for i in range(25)]
        master_plot = Plot.objects.create(
            name="Master plot",
            player_abstract="",
            gm_description="",
            epoch_extension=self.campaign.epoch_extension,
            world_extension=self.campaign.world_extension,
            created_by=self.gm,
        )
        master_table = Table.objects.create(plot=master_plot, name="Template")
        self.client.force_login(self.gm)
        first = self.client.get(self.url).json()
        self.assertEqual(
            [roll["roll_id"] for roll in first["rolls"]],
            [roll.pk for roll in reversed(own_rolls[5:])],
        )
        self.assertEqual(first["next_before"], own_rolls[5].pk)
        newest = self.add_roll(header="New live roll")
        second = self.client.get(self.url, {"before": first["next_before"]}).json()
        self.assertEqual(
            [roll["roll_id"] for roll in second["rolls"]],
            [roll.pk for roll in reversed(own_rolls[:5])],
        )
        self.assertIsNone(second["next_before"])
        self.assertNotIn(foreign_roll.pk, [r["roll_id"] for r in first["rolls"]])
        self.assertNotIn(newest.pk, [r["roll_id"] for r in second["rolls"]])
        other_url = reverse("table:dice_log", kwargs={"pk": other_table.pk})
        self.assertEqual(self.client.get(other_url).status_code, 403)
        self.client.force_login(self.stranger)
        foreign_entries = self.client.get(other_url).json()["rolls"]
        self.assertEqual(
            [entry["roll_id"] for entry in foreign_entries], [foreign_roll.pk]
        )
        self.campaign.visibility = Campaign.Visibility.PARTICIPANTS
        self.campaign.save(update_fields=["visibility"])
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(self.gm)
        self.assertNotIn(
            "dice_log_url",
            self.client.get(
                reverse("table:detail", kwargs={"pk": master_table.pk})
            ).context["config"],
        )
        self.assertEqual(
            self.client.get(
                reverse("table:dice_log", kwargs={"pk": master_table.pk})
            ).status_code,
            404,
        )

    def test_cursor_validation_and_empty_page(self):
        self.client.force_login(self.gm)
        for cursor in ("", "0", "-1", "abc", "9" * 30):
            with self.subTest(cursor=cursor):
                self.assertEqual(
                    self.client.get(self.url, {"before": cursor}).status_code, 400
                )
        self.assertEqual(
            self.client.get(self.url).json(), {"rolls": [], "next_before": None}
        )

    def test_history_and_live_rolls_share_one_entry_with_the_saved_pet(self):
        foe = Foe.objects.create(
            name_en="Wolf", type=FoeType.objects.create(name_en="Beast")
        )
        pet = CharacterFoe.objects.create(
            character=self.character, foe=foe, name="Hound"
        )
        pet_roll = self.add_roll(
            character=self.character,
            character_foe=pet,
            header="Hound: Bite",
            description="A quick attack",
            roll_string="2d6",
            results_csv="11,2",
            modifier=-1,
        )
        character_roll = self.add_roll(character=self.character, header="Perception")
        gm_roll = self.add_roll(header="Weather")
        self.client.force_login(self.player)
        entries = {
            entry["roll_id"]: entry
            for entry in self.client.get(self.url).json()["rolls"]
        }
        self.assertEqual(
            entries[pet_roll.pk],
            {
                "roll_id": pet_roll.pk,
                "at": int(pet_roll.created_at.timestamp() * 1000),
                "roller": self.character.name,
                "color_user_id": self.player.pk,
                "pet": "Hound",
                "header": "Hound: Bite",
                "description": "A quick attack",
                "roll_string": "2d6",
                "modifier": -1,
                "minimum_roll": 5,
                "total": 12,
                "dice": [
                    {"value": 11, "chain": [6, 5]},
                    {"value": 2, "chain": [2]},
                ],
            },
        )
        self.assertEqual(
            (entries[character_roll.pk]["roller"], entries[character_roll.pk]["pet"]),
            (self.character.name, None),
        )
        self.assertEqual(
            (entries[gm_roll.pk]["roller"], entries[gm_roll.pk]["pet"]), (None, None)
        )
        # The live message is the same entry plus what the dice tray needs.
        message = dice.roll_message(pet_roll, self.player)
        self.assertEqual(
            {key: message[key] for key in entries[pet_roll.pk]}, entries[pet_roll.pk]
        )
        self.assertEqual(message["character_foe_id"], pet.pk)

        # A deleted pet leaves its rolls, without a name.
        pet.delete()
        pet_roll.refresh_from_db()
        self.assertIsNone(dice.roll_entry(pet_roll)["pet"])
