"""Authenticated, campaign-scoped dice history for the table panel."""

from django.test import TestCase
from django.urls import reverse
from django.utils.translation import gettext as _

from apps.campaigns.models import Campaign, Roll
from apps.characters.models import CharacterFoe
from apps.plots.models import Plot
from apps.rules.models import Foe, FoeType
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
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(self.gm)
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_public_campaign_still_requires_login_and_roll_visibility(self):
        detail_url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.client.force_login(self.stranger)
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["role"], Table.ROLE_VIEWER)
        self.assertNotIn("dice_log_url", response.context["config"])
        self.assertEqual(self.client.get(self.url).status_code, 403)

        self.campaign.may_appear_on_start_page = True
        self.campaign.save(update_fields=["may_appear_on_start_page"])
        self.assertEqual(
            self.client.get(detail_url).context["config"]["dice_log_url"],
            self.url,
        )
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.client.logout()
        self.assertNotIn("dice_log_url", self.client.get(detail_url).context["config"])
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_pagination_is_stable_and_cannot_leak_other_campaign_or_plot(self):
        other = Campaign.objects.create(
            name="Another campaign",
            created_by=self.stranger,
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

    def test_serializes_roller_character_pet_dice_total_and_time(self):
        foe = Foe.objects.create(
            name_en="Wolf", type=FoeType.objects.create(name_en="Beast")
        )
        pet = CharacterFoe.objects.create(
            character=self.character, foe=foe, name="Hound"
        )
        pet_roll = self.add_roll(
            character=self.character,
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
        self.assertEqual(entries[gm_roll.pk]["roller"], _("GM"))
        self.assertIsNone(entries[gm_roll.pk]["character"])
        self.assertIsNone(entries[gm_roll.pk]["pet"])
        self.assertEqual(entries[character_roll.pk]["roller"], self.character.name)
        self.assertIsNone(entries[character_roll.pk]["pet"])
        self.assertEqual(
            entries[pet_roll.pk]["character"],
            {"id": self.character.pk, "name": self.character.name},
        )
        self.assertEqual(
            entries[pet_roll.pk]["pet"], {"id": str(pet.pk), "name": "Hound"}
        )
        self.assertEqual(entries[pet_roll.pk]["label"], "Hound: Bite")
        self.assertEqual(
            entries[pet_roll.pk]["dice"],
            [
                {"value": 11, "chain": [6, 5]},
                {"value": 2, "chain": [2]},
            ],
        )
        self.assertEqual(entries[pet_roll.pk]["total"], 12)
        self.assertEqual(
            entries[pet_roll.pk]["at"], int(pet_roll.created_at.timestamp() * 1000)
        )

    def test_ambiguous_or_deleted_pets_have_no_inferred_identity(self):
        foe = Foe.objects.create(
            name_en="Wolf", type=FoeType.objects.create(name_en="Beast")
        )
        first = CharacterFoe.objects.create(
            character=self.character, foe=foe, name="Hound"
        )
        second = CharacterFoe.objects.create(
            character=self.character, foe=foe, name="Hound"
        )
        roll = self.add_roll(character=self.character, header="Hound: Bite")
        self.client.force_login(self.player)
        entry = self.client.get(self.url).json()["rolls"][0]
        self.assertEqual(entry["roll_id"], roll.pk)
        self.assertIsNone(entry["pet"])
        self.assertEqual(entry["label"], "Hound: Bite")
        self.assertNotIn("by_user_id", entry)

        first.delete()
        second.delete()
        entry = self.client.get(self.url).json()["rolls"][0]
        self.assertIsNone(entry["pet"])
        self.assertEqual(entry["roller"], self.character.name)
